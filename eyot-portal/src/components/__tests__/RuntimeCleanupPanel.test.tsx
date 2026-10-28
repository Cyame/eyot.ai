import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import RuntimeCleanupPanel from '@/components/RuntimeCleanupPanel';
import { listRuntimeCleanups, retryRuntimeCleanup } from '@/lib/api/lifecycle';

vi.mock('@/lib/api/lifecycle', () => ({
  listRuntimeCleanups: vi.fn(),
  listRuntimeOrphans: vi.fn(),
  retryRuntimeCleanup: vi.fn(),
  scanRuntimeOrphans: vi.fn(),
}));

beforeEach(() => {
  vi.resetAllMocks();
});

describe('cleanup receipts', () => {
  it('shows failure instead of an empty list when loading fails', async () => {
    vi.mocked(listRuntimeCleanups).mockRejectedValue(new Error('Observed connection failure'));
    render(<RuntimeCleanupPanel isAdmin={false} />);
    expect(await screen.findByRole('alert')).toHaveTextContent('Observed connection failure');
    expect(screen.queryByText('No cleanup requests.')).not.toBeInTheDocument();
  });

  it('does not show runtime stop as confirmed for a blocked cleanup and retries its receipt', async () => {
    const row = {
      id: 'cleanup-1',
      instance_id: 'instance-1',
      source_kind: 'workspace',
      status: 'blocked' as const,
      attempt: 1,
      stopped_confirmed: false,
      error_code: 'cleanup.uid_changed',
      retained: ['pvc'],
      resources: null,
    };
    vi.mocked(listRuntimeCleanups).mockResolvedValue({ items: [row] });
    vi.mocked(retryRuntimeCleanup).mockResolvedValue({ ...row, status: 'pending' });
    render(<RuntimeCleanupPanel isAdmin={false} />);
    expect(await screen.findByText('Runtime stop not confirmed')).toBeInTheDocument();
    expect(screen.queryByText('Runtime stop confirmed')).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Retry the recorded cleanup' }));
    await waitFor(() => expect(retryRuntimeCleanup).toHaveBeenCalledWith('cleanup-1'));
  });
});
