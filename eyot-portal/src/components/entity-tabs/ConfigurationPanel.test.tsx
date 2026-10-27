import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import i18n from '@/i18n';
import * as configuration from '@/lib/api/configuration';
import type { EntityDetail } from '@/lib/api/entities';
import ConfigurationPanel from './ConfigurationPanel';

vi.mock('@/lib/api/configuration', () => ({
  releases: vi.fn(),
  upgrades: vi.fn(),
  configurationInstances: vi.fn(),
  previewUpgrade: vi.fn(),
  saveUpgrade: vi.fn(),
  applyUpgrade: vi.fn(),
}));
it('saves a target separately from apply and continues displaying the actual hash', async () => {
  const plan = {
    preview_hash: 'preview',
    consumers: ['body'],
    instances: ['body'],
    workspaces: ['ws'],
    targets: {},
  };
  const row = {
    id: 'upgrade',
    status: 'pending',
    phase: 'draining',
    attempt: 0,
    error_code: null,
    plan,
  };
  vi.mocked(configuration.upgrades).mockResolvedValue({ items: [] });
  vi.mocked(configuration.configurationInstances).mockResolvedValue({
    items: [
      {
        id: 'body',
        active_hash: 'old_hash',
        runtime_config: { desired_hash: 'new_hash', configuration_status: 'pending' },
      },
    ],
  });
  vi.mocked(configuration.previewUpgrade).mockResolvedValue(plan);
  vi.mocked(configuration.saveUpgrade).mockImplementation(async () => {
    vi.mocked(configuration.upgrades).mockResolvedValue({ items: [row] });
    return row;
  });
  vi.mocked(configuration.applyUpgrade).mockResolvedValue({ ...row, status: 'running' });
  const entity = { id: 'entity', ai_genes: [], has_knowledge: null } as unknown as EntityDetail;
  const view = render(
    <ConfigurationPanel entity={entity} onRefresh={vi.fn().mockResolvedValue(undefined)} />,
  );
  await screen.findByText(
    i18n.t('configuration.hashes', { current: 'old_hash', target: 'new_hash' }),
  );
  fireEvent.click(screen.getByRole('button', { name: i18n.t('configuration.preview') }));
  fireEvent.click(await screen.findByRole('button', { name: i18n.t('configuration.saveTarget') }));
  await waitFor(() => expect(configuration.saveUpgrade).toHaveBeenCalled());
  expect(configuration.applyUpgrade).not.toHaveBeenCalled();
  fireEvent.click(await screen.findByRole('button', { name: i18n.t('configuration.apply') }));
  await waitFor(() => expect(configuration.applyUpgrade).toHaveBeenCalledWith('upgrade', false));
  expect(
    screen.getByText(i18n.t('configuration.hashes', { current: 'old_hash', target: 'new_hash' })),
  ).toBeInTheDocument();
  view.unmount();
});
it('shows the frozen target and failed state when migration fails before restart', async () => {
  vi.mocked(configuration.upgrades).mockResolvedValue({
    items: [
      {
        id: 'failed',
        status: 'failed',
        phase: 'migrating',
        attempt: 1,
        error_code: 'upgrade.migration_failed',
        plan: {
          preview_hash: 'preview',
          consumers: ['body'],
          instances: ['body'],
          workspaces: ['ws'],
          targets: {},
          configuration_hashes: { body: 'failed_target' },
        },
      },
    ],
  });
  vi.mocked(configuration.configurationInstances).mockResolvedValue({
    items: [
      {
        id: 'body',
        active_hash: 'old_hash',
        runtime_config: { desired_hash: 'old_hash', configuration_status: 'applied' },
      },
    ],
  });
  const view = render(
    <ConfigurationPanel
      entity={{ id: 'entity', ai_genes: [], has_knowledge: null } as unknown as EntityDetail}
      onRefresh={vi.fn()}
    />,
  );
  await screen.findByText(
    i18n.t('configuration.hashes', { current: 'old_hash', target: 'failed_t' }),
  );
  expect(screen.queryByText(i18n.t('configuration.status.applied'))).not.toBeInTheDocument();
  expect(screen.getByRole('button', { name: i18n.t('common.retry') })).toBeInTheDocument();
  view.unmount();
});
