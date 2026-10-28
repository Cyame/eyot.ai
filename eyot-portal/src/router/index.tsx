import type { ReactNode } from 'react';
import { type ComponentType, lazy, Suspense, useEffect } from 'react';
import { useTranslation } from 'react-i18next';
import { createBrowserRouter, Navigate, useNavigate, useParams } from 'react-router';
import { api } from '@/lib/api';
import { fetchWorkspace } from '@/lib/api/workspaces';
import type { Namespace } from '@/lib/types';
import { useSessionStore } from '@/stores/session';

function routePage(load: () => Promise<{ default: ComponentType }>) {
  const Page = lazy(load);
  return function DeferredPage() {
    const { t } = useTranslation();
    return (
      <Suspense
        fallback={
          <p role="status" className="p-8 text-sm text-muted">
            {t('common.loading')}
          </p>
        }
      >
        <Page />
      </Suspense>
    );
  };
}

const AppShell = routePage(() => import('@/components/AppShell'));
const AccountPage = routePage(() => import('@/pages/AccountPage'));
const BaseClassDetailPage = routePage(() => import('@/pages/BaseClassDetailPage'));
const BaseClassesPage = routePage(() => import('@/pages/BaseClassesPage'));
const CapabilitiesPage = routePage(() => import('@/pages/CapabilitiesPage'));
const DashboardPage = routePage(() => import('@/pages/DashboardPage'));
const DebugPage = routePage(() => import('@/pages/DebugPage'));
const ForbiddenPage = routePage(() => import('@/pages/ForbiddenPage'));
const GenesPage = routePage(() => import('@/pages/GenesPage'));
const KnowledgePage = routePage(() => import('@/pages/KnowledgePage'));
const LoginPage = routePage(() => import('@/pages/LoginPage'));
const NamespaceContractsPage = routePage(() => import('@/pages/NamespaceContractsPage'));
const NamespaceEntitiesPage = routePage(() => import('@/pages/NamespaceEntitiesPage'));
const NamespaceInstancesPage = routePage(() => import('@/pages/NamespaceInstancesPage'));
const NamespaceOverviewPage = routePage(() => import('@/pages/NamespaceOverviewPage'));
const NamespacesListPage = routePage(() => import('@/pages/NamespacesListPage'));
const NamespaceWorkspacesPage = routePage(() => import('@/pages/NamespaceWorkspacesPage'));
const OrgPickerPage = routePage(() => import('@/pages/OrgPickerPage'));
const WorkspaceIdePage = routePage(() => import('@/pages/WorkspaceIdePage'));
const WorldMembersPage = routePage(() => import('@/pages/WorldMembersPage'));
const WorldSettingsPage = routePage(() => import('@/pages/WorldSettingsPage'));

function RootRedirect() {
  const token = useSessionStore((state) => state.token);
  const currentOrgId = useSessionStore((state) => state.currentOrgId);
  if (token === null) {
    return <Navigate to="/login" replace />;
  }
  // Persisted org context resumes on the org Dashboard; otherwise the picker.
  return <Navigate to={currentOrgId !== null ? `/orgs/${currentOrgId}` : '/orgs/picker'} replace />;
}

function RequireAuth({ children }: { readonly children: ReactNode }) {
  const token = useSessionStore((state) => state.token);
  if (token === null) {
    return <Navigate to="/login" replace />;
  }
  return children;
}

/**
 * Shared legacy-redirect shell: with an active org we compute the new
 * canonical path (replacing the `:orgId` placeholder); without one there is
 * no org context to attach to, so the safest landing is the org picker
 * (B1 compatibility rule). The template string is compared by value in the
 * dependency list, so a stable literal never retriggers the effect.
 */
function useLegacyOrgRedirect(target: string) {
  const navigate = useNavigate();
  const currentOrgId = useSessionStore((state) => state.currentOrgId);
  const token = useSessionStore((state) => state.token);

  useEffect(() => {
    if (token === null) {
      navigate('/login', { replace: true });
      return;
    }
    if (currentOrgId !== null) {
      navigate(target.replace(':orgId', currentOrgId), { replace: true });
      return;
    }
    navigate('/orgs/picker', { replace: true });
  }, [currentOrgId, navigate, target, token]);
}

export function LegacyNamespacesRedirect() {
  useLegacyOrgRedirect('/orgs/:orgId/namespaces');
  return <RedirectingNote />;
}

export function LegacyOrganizationRedirect() {
  useLegacyOrgRedirect('/orgs/:orgId/settings');
  return <RedirectingNote />;
}

export function LegacyBaseClassRedirect() {
  const { slug } = useParams<{ slug: string }>();
  useLegacyOrgRedirect(`/orgs/:orgId/base-classes/${slug ?? ''}`);
  return <RedirectingNote />;
}

/**
 * /workspaces/:id → /orgs/:orgId/workspaces/:wsId. With an active org the
 * destination is immediate; without one, resolve ws → namespace → org via the
 * API (cheap two hops) and fall back to the picker on failure.
 */
export function LegacyWorkspaceRedirect() {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();
  const currentOrgId = useSessionStore((state) => state.currentOrgId);
  const token = useSessionStore((state) => state.token);

  useEffect(() => {
    if (token === null) {
      navigate('/login', { replace: true });
      return;
    }
    let cancelled = false;
    if (currentOrgId !== null) {
      if (id !== undefined) {
        navigate(`/orgs/${currentOrgId}/workspaces/${id}`, { replace: true });
      } else {
        navigate('/orgs/picker', { replace: true });
      }
      return;
    }
    async function resolve() {
      try {
        if (id === undefined) throw new Error('missing workspace id');
        const workspace = await fetchWorkspace(id);
        const namespace = await api<Namespace>(
          `/namespaces/${encodeURIComponent(workspace.namespace_id)}`,
        );
        if (!cancelled) {
          navigate(`/orgs/${namespace.org_id}/workspaces/${id}`, { replace: true });
        }
      } catch {
        if (!cancelled) navigate('/orgs/picker', { replace: true });
      }
    }
    void resolve();
    return () => {
      cancelled = true;
    };
  }, [currentOrgId, id, navigate, token]);

  return <RedirectingNote />;
}

function RedirectingNote() {
  const { t } = useTranslation();
  return (
    <div className="grid min-h-dvh place-items-center bg-surface-muted text-sm text-muted">
      {t('legacyRedirect.redirecting')}
    </div>
  );
}

const router = createBrowserRouter([
  {
    path: '/',
    Component: RootRedirect,
  },
  {
    path: '/login',
    Component: LoginPage,
  },
  {
    path: '/403',
    Component: ForbiddenPage,
  },
  {
    path: '/orgs/picker',
    element: (
      <RequireAuth>
        <OrgPickerPage />
      </RequireAuth>
    ),
  },
  {
    path: '/account',
    element: (
      <RequireAuth>
        <AccountPage />
      </RequireAuth>
    ),
  },
  {
    path: '/orgs/:orgId',
    Component: AppShell,
    children: [
      {
        index: true,
        Component: DashboardPage,
      },
      { path: 'settings', Component: WorldSettingsPage },
      { path: 'members', Component: WorldMembersPage },
      { path: 'base-classes', Component: BaseClassesPage },
      { path: 'base-classes/:slug', Component: BaseClassDetailPage },
      { path: 'capabilities', Component: CapabilitiesPage },
      { path: 'genes', Component: GenesPage },
      { path: 'knowledge', Component: KnowledgePage },
      { path: 'namespaces', Component: NamespacesListPage },
      { path: 'namespaces/:nsId', Component: NamespaceOverviewPage },
      { path: 'namespaces/:nsId/workspaces', Component: NamespaceWorkspacesPage },
      { path: 'namespaces/:nsId/entities', Component: NamespaceEntitiesPage },
      { path: 'namespaces/:nsId/instances', Component: NamespaceInstancesPage },
      { path: 'namespaces/:nsId/contracts', Component: NamespaceContractsPage },
      // Param named `id` on purpose: WorkspaceIdePage reads useParams<{ id }>.
      { path: 'workspaces/:id', Component: WorkspaceIdePage },
      { path: 'debug', Component: DebugPage },
    ],
  },
  // Legacy URL redirects — nothing 404s (B1 compatibility).
  { path: '/namespaces', Component: LegacyNamespacesRedirect },
  { path: '/organization', Component: LegacyOrganizationRedirect },
  { path: '/workspaces/:id', Component: LegacyWorkspaceRedirect },
  { path: '/base-classes/:slug', Component: LegacyBaseClassRedirect },
]);

export default router;
