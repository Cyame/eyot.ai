import { beforeEach, expect, it, vi } from 'vitest';
import { ApiError, api } from '@/lib/api';
import { learningCommit } from '@/lib/api/learningCommit';

vi.mock('@/lib/api', async (original) => ({
  ...(await original<typeof import('@/lib/api')>()),
  api: vi.fn(),
}));
const mocked = vi.mocked(api);
beforeEach(() => {
  mocked.mockReset();
  vi.spyOn(window, 'confirm').mockReturnValue(true);
});
it('does not commit a cancelled preview', async () => {
  vi.mocked(window.confirm).mockReturnValue(false);
  mocked.mockResolvedValueOnce({
    source_configuration_hash: 'hash',
    capability_candidates: [{ name: 'check' }],
  });
  await expect(learningCommit('/cancel-test', {})).rejects.toThrow();
  expect(mocked).toHaveBeenCalledTimes(1);
  expect(JSON.parse(String(mocked.mock.calls[0][1]?.body)).snapshot_only).toBe(true);
});
it('reuses the same request key after an ambiguous transport failure', async () => {
  mocked
    .mockResolvedValueOnce({ source_configuration_hash: 'hash' })
    .mockRejectedValueOnce(new Error('offline'))
    .mockResolvedValueOnce({ application_status: 'pending_restart' });
  await expect(learningCommit('/retry-test', { mode: 'update' })).rejects.toThrow('offline');
  await learningCommit('/retry-test', { mode: 'update' });
  expect(mocked).toHaveBeenCalledTimes(3);
  const first = JSON.parse(String(mocked.mock.calls[1][1]?.body));
  const retry = JSON.parse(String(mocked.mock.calls[2][1]?.body));
  expect(first.request_key).toBeTruthy();
  expect(retry).toEqual(first);
  expect(first.expected_hash).toBe('hash');
});
it('requires a fresh preview after a conflict', async () => {
  mocked
    .mockResolvedValueOnce({ source_configuration_hash: 'old' })
    .mockRejectedValueOnce(new ApiError(409, {}));
  await expect(learningCommit('/stale-test', {})).rejects.toThrow();
  mocked.mockResolvedValueOnce({ source_configuration_hash: 'new' }).mockResolvedValueOnce({});
  await learningCommit('/stale-test', {});
  expect(JSON.parse(String(mocked.mock.calls[2][1]?.body)).snapshot_only).toBe(true);
  expect(JSON.parse(String(mocked.mock.calls[3][1]?.body)).expected_hash).toBe('new');
});
it('carries the signed preview through commit and transport retries', async () => {
  mocked
    .mockResolvedValueOnce({ source_configuration_hash: 'hash', preview_token: 'signed-result' })
    .mockRejectedValueOnce(new Error('offline'))
    .mockResolvedValueOnce({});
  await expect(learningCommit('/signed-test', { engine: 'llm' })).rejects.toThrow('offline');
  await learningCommit('/signed-test', { engine: 'llm' });
  for (const index of [1, 2]) {
    expect(JSON.parse(String(mocked.mock.calls[index][1]?.body)).preview_token).toBe(
      'signed-result',
    );
  }
});
