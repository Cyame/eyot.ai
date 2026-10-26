/** Authenticated SSE replay with an independent execution cursor per subscriber. */
import { getCurrentOrgId } from '@/stores/session';

const API_BASE_URL = (import.meta.env.VITE_API_BASE ?? '/api/v1').replace(/\/$/, '');
export type ComposerStreamFrame = {
  readonly type?: string;
  readonly turn_id?: string;
  readonly root_turn_id?: string;
  readonly execution_id?: string;
  readonly input_id?: string;
  readonly input_status?: string;
  readonly sequence?: number;
  readonly instance_id?: string;
  readonly target_entity?: string;
  readonly token?: string;
  readonly status?: string;
  readonly message?: string;
  readonly message_key?: string;
  readonly error_code?: string;
  readonly finish_reason?: string;
  readonly text?: string;
  readonly kind?: 'thinking' | 'tool_use';
  readonly tool_name?: string;
  readonly delta?: string;
};
export async function streamComposerTurn(
  workspaceId: string,
  turnId: string,
  token: string | null,
  onFrame: (frame: ComposerStreamFrame) => void,
  signal?: AbortSignal,
): Promise<void> {
  const url = `${API_BASE_URL}/workspaces/${encodeURIComponent(workspaceId)}/composer/stream?turn_id=${encodeURIComponent(turnId)}`;
  let cursor = '';
  const organizationId = getCurrentOrgId();
  let retries = 0;
  const sequences = new Map<string, number>();
  while (!signal?.aborted) {
    const headers: Record<string, string> = { Accept: 'text/event-stream' };
    if (token !== null) headers.Authorization = `Bearer ${token}`;
    if (organizationId) headers['X-Organization-Id'] = organizationId;
    if (cursor) headers['Last-Event-ID'] = cursor;
    let response: Response;
    try {
      response = await fetch(url, { headers, signal });
    } catch (error) {
      if (signal?.aborted || retries++ >= 5) throw error;
      await reconnectDelay(retries, signal);
      continue;
    }
    if (response.status === 410) {
      const result = await response.json();
      const snapshot = result.details?.snapshot;
      if (snapshot) {
        onFrame({ ...snapshot, type: 'runtime.stream.expired' });
        return;
      }
    }
    if (!response.ok || response.body === null)
      throw new Error(`composer stream failed: ${response.status}`);
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';
    let interrupted = false;
    try {
      while (!signal?.aborted) {
        let next: ReadableStreamReadResult<Uint8Array>;
        try {
          next = await reader.read();
        } catch (error) {
          if (signal?.aborted) throw error;
          interrupted = true;
          break;
        }
        if (next.done) break;
        buffer = (buffer + decoder.decode(next.value, { stream: true })).replace(/\r\n/g, '\n');
        const parts = buffer.split('\n\n');
        buffer = parts.pop() ?? '';
        for (const block of parts) {
          const lines = block.split('\n');
          const data = lines
            .filter((line) => line.startsWith('data:'))
            .map((line) => line.slice(5).trimStart())
            .join('\n');
          if (!data) continue;
          let frame: ComposerStreamFrame;
          try {
            frame = JSON.parse(data);
          } catch {
            continue;
          }
          const id = lines
            .find((line) => line.startsWith('id:'))
            ?.slice(3)
            .trim();
          if (frame.execution_id && frame.sequence !== undefined) {
            if (frame.sequence <= (sequences.get(frame.execution_id) ?? 0)) continue;
            sequences.set(frame.execution_id, frame.sequence);
          }
          // Callback failures propagate; they are never mistaken for JSON errors.
          onFrame(frame);
          if (id) cursor = id;
          retries = 0;
          if (
            ['chat.response.done', 'chat.response.error', 'runtime.stream.expired'].includes(
              frame.type ?? '',
            )
          )
            return;
        }
      }
    } finally {
      await reader.cancel().catch(() => {});
    }
    if (signal?.aborted) return;
    // A closed pre-v2 stream has no durable cursor. Preserve legacy behavior.
    if (!cursor && !interrupted) return;
    if (retries++ >= 5) throw new Error('composer stream disconnected');
    await reconnectDelay(retries, signal);
  }
}
function reconnectDelay(attempt: number, signal?: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    const abort = () => {
      clearTimeout(timer);
      reject(new DOMException('Aborted', 'AbortError'));
    };
    const timer = setTimeout(
      () => {
        signal?.removeEventListener('abort', abort);
        resolve();
      },
      Math.min(2000, 100 * 2 ** attempt),
    );
    signal?.addEventListener('abort', abort, { once: true });
  });
}
