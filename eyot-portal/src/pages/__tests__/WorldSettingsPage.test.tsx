import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router';
import { beforeEach, expect, it, vi } from 'vitest';
import { api } from '@/lib/api';
import { fetchMe } from '@/lib/api/auth';
import { fetchOrganization } from '@/lib/api/organizations';
import type { Organization } from '@/lib/types';
import WorldSettingsPage from '@/pages/WorldSettingsPage';
import { useSessionStore } from '@/stores/session';

vi.mock('@/lib/api', () => ({ api: vi.fn() }));
vi.mock('@/lib/api/auth', () => ({ fetchMe: vi.fn() }));
vi.mock('@/lib/api/organizations', () => ({ fetchOrganization: vi.fn() }));
vi.mock('@/pages/organization/OrganizationProvidersPanel', () => ({
  OrganizationProvidersPanel: () => null,
}));
vi.mock('@/pages/organization/OrganizationWorldPanels', () => ({
  OrganizationWorldPanel: () => null,
}));

const organization: Organization = {
  id: 'org-1',
  slug: 'fixture',
  name: 'Fixture',
  description: null,
  system_hub_provider_id: null,
  system_hub_model: null,
  cerebellum_default_provider_id: null,
  cerebellum_default_model: null,
  use_proxy: true,
  proxy_host: null,
  proxy_port: null,
  proxy_username: null,
  proxy_password: null,
  http_proxy: 'http://proxy.invalid:8080',
  https_proxy: 'https://proxy.invalid:8443',
  all_proxy: null,
  no_proxy: 'localhost',
  has_http_proxy_credentials: true,
  has_https_proxy_credentials: true,
  created_at: '2026-10-25T00:00:00Z',
  updated_at: null,
};

beforeEach(() => {
  vi.mocked(api).mockReset();
  vi.mocked(fetchOrganization).mockResolvedValue(organization);
  vi.mocked(fetchMe).mockResolvedValue({
    id: 'user-1',
    username: 'owner',
    email: 'owner@test.invalid',
    is_super_admin: false,
    org_identity: {
      organization_id: 'org-1',
      atoms: ['can_manage_organization'],
      display_label: 'Manager',
    },
  });
  useSessionStore.setState({
    token: 'fixture-jwt',
    currentOrgId: 'org-1',
    user: {
      user_id: 'user-1',
      token: 'fixture-jwt',
      is_super_admin: false,
    },
  });
});

function openSettings() {
  render(
    <MemoryRouter initialEntries={['/orgs/org-1/settings']}>
      <Routes>
        <Route path="/orgs/:orgId/settings" element={<WorldSettingsPage />} />
      </Routes>
    </MemoryRouter>,
  );
}

it('preserves unedited authenticated URLs when changing only NO_PROXY', async () => {
  vi.mocked(api).mockResolvedValue({ ...organization, no_proxy: 'localhost,.internal' });
  openSettings();
  const noProxy = await screen.findByLabelText('NO_PROXY');
  await waitFor(() => expect(noProxy).toBeEnabled());
  fireEvent.change(noProxy, { target: { value: 'localhost,.internal' } });
  const section = noProxy.closest('section');
  expect(section).not.toBeNull();
  fireEvent.click(within(section as HTMLElement).getByRole('button', { name: 'Save' }));
  await waitFor(() => expect(api).toHaveBeenCalledTimes(1));
  const [, options] = vi.mocked(api).mock.calls[0];
  expect(JSON.parse(String(options?.body))).toEqual({
    use_proxy: true,
    no_proxy: 'localhost,.internal',
  });
  expect(screen.queryByDisplayValue(/password@/)).not.toBeInTheDocument();
});

it('explicitly clears an edited empty proxy field while retaining the other configured proxy', async () => {
  vi.mocked(api).mockResolvedValue({
    ...organization,
    http_proxy: null,
    has_http_proxy_credentials: false,
  });
  openSettings();
  const httpProxy = await screen.findByLabelText('HTTP_PROXY', { exact: false });
  await waitFor(() => expect(httpProxy).toBeEnabled());
  fireEvent.change(httpProxy, { target: { value: '' } });
  fireEvent.click(
    within(httpProxy.closest('section') as HTMLElement).getByRole('button', { name: 'Save' }),
  );
  await waitFor(() => expect(api).toHaveBeenCalledTimes(1));
  const [, options] = vi.mocked(api).mock.calls[0];
  expect(JSON.parse(String(options?.body))).toEqual({ use_proxy: true, http_proxy: null });
});
