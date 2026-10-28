import { render, screen } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { ApiError, api } from '@/lib/api';
import { BrainRegionPanel } from '@/pages/WorkspaceIdePage';

vi.mock('@/lib/api', async (original) => ({
  ...(await original<typeof import('@/lib/api')>()),
  api: vi.fn(),
}));

beforeEach(() => {
  vi.mocked(api).mockReset();
});

it.each([new Error('Network unavailable'), new ApiError(403, { message: 'Permission denied' })])(
  'shows the failed request rather than the normal empty region',
  async (error) => {
    vi.mocked(api).mockRejectedValue(error);
    render(<BrainRegionPanel workspaceId="workspace-1" title="Region" empty="No work items" />);
    expect(await screen.findByRole('alert')).toHaveTextContent(error.message);
    expect(screen.queryByText('No work items')).not.toBeInTheDocument();
  },
);
