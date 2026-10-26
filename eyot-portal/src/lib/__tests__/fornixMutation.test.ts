import { afterEach, expect, it, vi } from 'vitest';
import { api } from '@/lib/api';
import { createFornixFile, patchFornixFile } from '@/lib/api/fornix';

vi.mock('@/lib/api', async (original) => ({
  ...(await original<typeof import('@/lib/api')>()),
  api: vi.fn(),
}));
afterEach(() => vi.clearAllMocks());
it('surfaces a saved mutation waiting for its index instead of claiming success', async () => {
  vi.mocked(api).mockResolvedValue({
    mutation_id: 'mutation',
    status: 'pending_index',
    recoverable: true,
  });
  await expect(
    createFornixFile('w', { workspace_id: 'w', name: 'result.md' }),
  ).rejects.toMatchObject({
    status: 202,
    messageKey: 'errors.fornix.index_pending',
  });
});
it('sends the last observed content hash as the edit precondition', async () => {
  vi.mocked(api).mockResolvedValue({ id: 'f' });
  await patchFornixFile('w', 'f', { content: 'new' }, 'observed-hash');
  expect(api).toHaveBeenCalledWith(
    '/central-hubs/w/files/f',
    expect.objectContaining({
      headers: { 'If-Match': 'observed-hash' },
    }),
  );
});
