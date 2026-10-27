import { api } from '@/lib/api';
import type { CollaborationRun } from '@/lib/types';

export function fetchRuns(
  workspaceId: string,
  source: { schedule_id?: string; meeting_id?: string },
  offset = 0,
) {
  const search = new URLSearchParams({
    workspace_id: workspaceId,
    limit: '20',
    offset: String(offset),
    ...source,
  });
  return api<{ items: readonly CollaborationRun[]; total: number }>(
    `/collaboration-runs?${search}`,
  );
}

export function retryRun(runId: string, idempotencyKey: string): Promise<CollaborationRun> {
  return api<CollaborationRun>(`/collaboration-runs/${encodeURIComponent(runId)}/retry`, {
    method: 'POST',
    body: JSON.stringify({ idempotency_key: idempotencyKey }),
  });
}

export function reviewRun(
  runId: string,
  status: 'accepted' | 'rejected',
): Promise<CollaborationRun> {
  return api<CollaborationRun>(`/collaboration-runs/${encodeURIComponent(runId)}/review`, {
    method: 'POST',
    body: JSON.stringify({ status }),
  });
}
