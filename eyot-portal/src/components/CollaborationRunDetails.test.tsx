import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import i18n from '@/i18n';
import { ApiError } from '@/lib/api';
import * as collaboration from '@/lib/api/collaboration';
import type { CollaborationRun } from '@/lib/types';
import { CollaborationRunDetails } from './CollaborationRunDetails';

vi.mock('@/lib/api/collaboration', () => ({ retryRun: vi.fn(), reviewRun: vi.fn() }));
const base = {
  id: 'business',
  status: 'failed',
  review_status: 'unreviewed',
  due_at: '2026-10-27T00:00:00Z',
  error_code: 'collaboration.passage_missing',
  result: null,
  skipped_count: 0,
} as unknown as CollaborationRun;
beforeEach(() => vi.resetAllMocks());

it('keeps a failed execution separate from review and reuses a rerun key after network failure', async () => {
  const onChanged = vi.fn();
  vi.mocked(collaboration.retryRun)
    .mockRejectedValueOnce(new ApiError(503, { message: 'unavailable' }))
    .mockResolvedValueOnce({ ...base, id: 'rerun' });
  render(<CollaborationRunDetails run={base} onChanged={onChanged} />);
  expect(screen.getByText(i18n.t('collaboration.status.failed'))).toBeInTheDocument();
  expect(screen.getByText(i18n.t('collaboration.review.unreviewed'))).toBeInTheDocument();
  expect(
    screen.queryByRole('button', { name: i18n.t('collaboration.accept') }),
  ).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: i18n.t('collaboration.rerun') }));
  await screen.findByRole('alert');
  fireEvent.click(screen.getByRole('button', { name: i18n.t('collaboration.rerun') }));
  await waitFor(() => expect(onChanged).toHaveBeenCalledOnce());
  expect(collaboration.retryRun).toHaveBeenCalledTimes(2);
  expect(vi.mocked(collaboration.retryRun).mock.calls[0]).toEqual(
    vi.mocked(collaboration.retryRun).mock.calls[1],
  );
});

it('shows the observed report and keeps human acceptance as an explicit action', async () => {
  const onChanged = vi.fn();
  const completed = {
    ...base,
    status: 'completed',
    error_code: null,
    result: {
      report: { tldr: 'Actual result', validation: ['Read back shared bytes'] },
      shared_execution: true,
    },
  };
  vi.mocked(collaboration.reviewRun).mockResolvedValue({ ...completed, review_status: 'accepted' });
  render(<CollaborationRunDetails run={completed} onChanged={onChanged} />);
  expect(screen.getByText('Read back shared bytes')).toBeInTheDocument();
  expect(screen.getByText(i18n.t('collaboration.sharedExecution'))).toBeInTheDocument();
  expect(collaboration.reviewRun).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole('button', { name: i18n.t('collaboration.accept') }));
  await waitFor(() => expect(collaboration.reviewRun).toHaveBeenCalledWith('business', 'accepted'));
});
