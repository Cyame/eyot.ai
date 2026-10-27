import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import i18n from '@/i18n';
import { api } from '@/lib/api';
import * as schedules from '@/lib/api/schedules';
import type { BrainstemSchedule } from '@/lib/types';
import SchedulesPanel from './SchedulesPanel';

vi.mock('@/lib/api', () => ({ api: vi.fn() }));
vi.mock('@/lib/api/schedules', () => ({
  fetchSchedules: vi.fn(),
  createSchedule: vi.fn(),
  updateSchedule: vi.fn(),
  deleteSchedule: vi.fn(),
}));

it('submits a stable Entity target, explicit timezone and task instructions', async () => {
  vi.mocked(schedules.fetchSchedules).mockResolvedValue({
    items: [],
    total: 0,
    offset: 0,
    limit: 200,
  });
  vi.mocked(schedules.createSchedule).mockResolvedValue({ id: 'schedule' } as BrainstemSchedule);
  vi.mocked(api).mockImplementation(async (path) =>
    path.startsWith('/workspaces/')
      ? { namespace_id: 'ns' }
      : { items: [{ id: 'entity', name: 'Worker', slug: 'worker' }] },
  );
  const view = render(<SchedulesPanel workspaceId="workspace" />);
  fireEvent.click(screen.getByRole('button', { name: i18n.t('schedules.createTitle') }));
  await screen.findByRole('option', { name: 'Worker (@worker)' });
  fireEvent.change(screen.getByLabelText(i18n.t('schedules.fieldName')), {
    target: { value: 'Daily work' },
  });
  fireEvent.change(screen.getByLabelText(i18n.t('schedules.fieldCron')), {
    target: { value: '0 9 * * *' },
  });
  fireEvent.change(screen.getByLabelText(i18n.t('collaboration.target')), {
    target: { value: 'entity' },
  });
  fireEvent.change(screen.getByLabelText(i18n.t('collaboration.taskText')), {
    target: { value: 'Write and verify report' },
  });
  fireEvent.click(screen.getByRole('button', { name: i18n.t('schedules.create') }));
  await waitFor(() =>
    expect(schedules.createSchedule).toHaveBeenCalledWith(
      'workspace',
      expect.objectContaining({
        target_entity_id: 'entity',
        timezone: 'Asia/Shanghai',
        action_payload: {
          text: 'Write and verify report',
          delivery_mode: 'wake',
          content_refs: [],
        },
      }),
    ),
  );
  view.unmount();
});
