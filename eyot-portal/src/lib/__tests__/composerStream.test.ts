import { afterEach, describe, expect, it, vi } from 'vitest';
import { streamComposerTurn } from '../composerStream';

function response(blocks: string[]) {
  return new Response(
    new ReadableStream({
      start(controller) {
        for (const block of blocks) controller.enqueue(new TextEncoder().encode(block));
        controller.close();
      },
    }),
    { status: 200 },
  );
}
afterEach(() => vi.unstubAllGlobals());
describe('durable Composer stream', () => {
  it('reconnects with Last-Event-ID and ignores duplicate events', async () => {
    const first =
      'id: exec:1\nevent: chunk\ndata: {"type":"chat.response.chunk","execution_id":"exec","sequence":1,"token":"a"}\n\n';
    const last =
      'id: exec:2\ndata: {"type":"chat.response.done","execution_id":"exec","sequence":2,"text":"a"}\n\n';
    const fetch = vi
      .fn()
      .mockResolvedValueOnce(response([first.slice(0, 37), first.slice(37)]))
      .mockResolvedValueOnce(response([first, last]));
    vi.stubGlobal('fetch', fetch);
    const frames: unknown[] = [];
    await streamComposerTurn('w', 't', 'token', (frame) => frames.push(frame));
    expect(frames).toHaveLength(2);
    expect(fetch.mock.calls[1][1].headers['Last-Event-ID']).toBe('exec:1');
  });
  it('propagates application callback failures', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(response(['data: {"type":"chat.response.chunk","token":"a"}\n\n'])),
    );
    await expect(
      streamComposerTurn('w', 't', null, () => {
        throw new Error('render failed');
      }),
    ).rejects.toThrow('render failed');
  });
  it('exposes the saved result after retention expiry', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(
        new Response(
          JSON.stringify({
            details: {
              snapshot: { execution_id: 'exec', text: 'saved', status: 'completed' },
            },
          }),
          { status: 410 },
        ),
      ),
    );
    const frames: unknown[] = [];
    await streamComposerTurn('w', 't', null, (frame) => frames.push(frame));
    expect(frames).toEqual([
      { type: 'runtime.stream.expired', execution_id: 'exec', text: 'saved', status: 'completed' },
    ]);
  });
});
