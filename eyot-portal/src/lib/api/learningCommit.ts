import i18n from '@/i18n';
import { ApiError, api } from '@/lib/api';

type Preview = {
  preview_token?: string | null;
  source_configuration_hash?: string | null;
  capability_candidates?: { name: string }[];
  capability_distilled?: { name?: string }[];
  referenced_capabilities?: string[];
  default_gene_refs?: string[];
  has_knowledge?: string[];
  capability_promoted_count?: number;
};
const pending = new Map<
  string,
  { request_key: string; expected_hash: string; preview_token?: string }
>();
/** Preserve a request key after an ambiguous network failure so Retry replays it. */
export async function learningCommit<T>(path: string, body: Record<string, unknown>): Promise<T> {
  if (body.snapshot_only || body.request_key) {
    return api<T>(path, { method: 'POST', body: JSON.stringify(body) });
  }
  const identity = JSON.stringify([path, body]);
  let commit = pending.get(identity);
  if (!commit) {
    const preview = await api<T & Preview>(path, {
      method: 'POST',
      body: JSON.stringify({ ...body, snapshot_only: true }),
    });
    if (preview.source_configuration_hash) {
      const names =
        preview.capability_candidates?.map((c) => c.name) ??
        preview.capability_distilled?.map((c) => c.name ?? '') ??
        preview.referenced_capabilities ??
        preview.default_gene_refs ??
        [];
      if (
        !window.confirm(
          i18n.t('configuration.learningReview', {
            names: names.join(', ') || i18n.t('configuration.noNamedAssets'),
            count: preview.capability_promoted_count ?? names.length,
            knowledge:
              (preview.has_knowledge ?? []).join(', ') || i18n.t('configuration.noNamedAssets'),
          }),
        )
      ) {
        throw new Error(i18n.t('configuration.learningCancelled'));
      }
      commit = {
        request_key: crypto.randomUUID(),
        expected_hash: preview.source_configuration_hash,
        ...(preview.preview_token ? { preview_token: preview.preview_token } : {}),
      };
      pending.set(identity, commit);
    }
  }
  try {
    const result = await api<T>(path, {
      method: 'POST',
      body: JSON.stringify({ ...body, ...commit, snapshot_only: false }),
    });
    pending.delete(identity);
    return result;
  } catch (error) {
    if (error instanceof ApiError && error.status >= 400 && error.status < 500)
      pending.delete(identity);
    throw error;
  }
}
