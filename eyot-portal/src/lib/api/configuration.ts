import { api } from '@/lib/api';

export type GeneRelease = { id: string; version: string; content_hash: string };
export type UpgradePlan = {
  preview_hash: string;
  configuration_hashes?: Record<string, string>;
  consumers: string[];
  instances: string[];
  workspaces: string[];
  targets: Record<string, { version_id: string; version: string; content_hash: string }>;
};
export type ConfigurationUpgrade = {
  id: string;
  status: string;
  phase: string;
  error_code: string | null;
  attempt: number;
  plan: UpgradePlan;
};
export type ConfigurationInstance = {
  id: string;
  active_hash: string | null;
  runtime_config: {
    desired_hash?: string;
    configuration_status?: string;
    knowledge?: { missing?: string[] };
  } | null;
};
export const releases = (id: string) =>
  api<GeneRelease[]>(`/ai-genes/${encodeURIComponent(id)}/versions`);
export const upgrades = (id: string) =>
  api<{ items: ConfigurationUpgrade[] }>(`/config-upgrades?entity_id=${encodeURIComponent(id)}`);
export const configurationInstances = (id: string) =>
  api<{ items: ConfigurationInstance[] }>(
    `/instances?entity_id=${encodeURIComponent(id)}&limit=200`,
  );
export function previewUpgrade(entityId: string, versions: Record<string, string>) {
  return api<UpgradePlan>('/config-upgrades/preview', {
    method: 'POST',
    body: JSON.stringify({ entity_id: entityId, versions }),
  });
}
export function saveUpgrade(
  entityId: string,
  versions: Record<string, string>,
  plan: UpgradePlan,
  requestKey: string,
) {
  return api<ConfigurationUpgrade>('/config-upgrades', {
    method: 'POST',
    body: JSON.stringify({
      entity_id: entityId,
      versions,
      expected_hash: plan.preview_hash,
      request_key: requestKey,
    }),
  });
}
export const applyUpgrade = (id: string, retry = false) =>
  api<ConfigurationUpgrade>(
    `/config-upgrades/${encodeURIComponent(id)}/${retry ? 'retry' : 'apply'}`,
    { method: 'POST' },
  );
