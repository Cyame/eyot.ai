import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { api } from '@/lib/api';
import { streamComposerTurn } from '@/lib/composerStream';
import ComposerPanel from '../ComposerPanel';

vi.mock('@/lib/api', () => ({ api: vi.fn() }));
vi.mock('@/lib/composerStream', () => ({ streamComposerTurn: vi.fn() }));
vi.mock('@/components/MentionAutocomplete', () => ({ MentionAutocomplete: () => null }));
vi.mock('@/components/CommandAutocomplete', () => ({ CommandAutocomplete: () => null }));
afterEach(() => vi.clearAllMocks());
it('accepts a second input while the first execution stream remains active', async () => {
  Object.defineProperty(HTMLElement.prototype, 'scrollIntoView', {
    configurable: true,
    value: vi.fn(),
  });
  let number = 0;
  const finish: (() => void)[] = [];
  vi.mocked(api).mockImplementation(async (path) => {
    if (path === '/messaging/messages') {
      number++;
      return {
        results: [
          {
            target_entity: 'fox',
            cmd: null,
            delivery: [
              { delivered: true, reason: null, instance_id: 'instance', turn_id: `turn-${number}` },
            ],
          },
        ],
      } as never;
    }
    return { items: [], next_cursor: null } as never;
  });
  vi.mocked(streamComposerTurn).mockImplementation(
    () => new Promise<void>((resolve) => finish.push(resolve)),
  );
  const view = render(<ComposerPanel workspaceId="workspace" />);
  const input = screen.getByRole('textbox');
  fireEvent.change(input, { target: { value: '@fox first' } });
  fireEvent.keyDown(input, { key: 'Enter', ctrlKey: true });
  await waitFor(() => expect(streamComposerTurn).toHaveBeenCalledTimes(1));
  fireEvent.change(input, { target: { value: '@fox second' } });
  fireEvent.keyDown(input, { key: 'Enter', ctrlKey: true });
  await waitFor(() => expect(streamComposerTurn).toHaveBeenCalledTimes(2));
  expect(number).toBe(2);
  await act(async () => {
    for (const resolve of finish) resolve();
  });
  view.unmount();
});
