import { api } from '@/lib/api';

export type RuntimeCleanup = {
  readonly id: string;
  readonly instance_id: string;
  readonly source_kind: string;
  readonly status: 'pending' | 'running' | 'failed' | 'blocked' | 'completed';
  readonly attempt: number;
  readonly stopped_confirmed: boolean;
  readonly error_code: string | null;
  readonly retained: readonly string[];
  readonly resources:
    | readonly {
        readonly kind: string;
        readonly name: string;
        readonly uid: string;
        readonly retained: boolean;
      }[]
    | null;
};

export type RuntimeOrphan = {
  readonly id: string;
  readonly namespace_name: string;
  readonly namespace_uid: string;
  readonly classification: string;
  readonly observed_at: string;
};

export const listRuntimeCleanups = () => api<{ items: RuntimeCleanup[] }>('/runtime-cleanups');
export const retryRuntimeCleanup = (id: string) =>
  api<RuntimeCleanup>(`/runtime-cleanups/${encodeURIComponent(id)}/retry`, { method: 'POST' });
export const listRuntimeOrphans = () => api<{ items: RuntimeOrphan[] }>('/runtime-orphans');
export const scanRuntimeOrphans = () => api('/runtime-orphans/scan', { method: 'POST' });
