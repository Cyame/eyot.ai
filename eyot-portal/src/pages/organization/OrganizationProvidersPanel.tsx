import {
  AlertCircle,
  Check,
  CircleAlert,
  Edit,
  LoaderCircle,
  Plus,
  RefreshCw,
  TestTube2,
  Trash2,
  X,
} from 'lucide-react';
import { useCallback, useEffect, useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { ModelInputCombobox } from '@/components/ModelInputCombobox';
import { fetchBaseClassesPage } from '@/lib/api/baseClasses';
import {
  type CatalogModel,
  createOrganizationProvider,
  deleteOrganizationProvider,
  fetchCerebellumDefaults,
  fetchModelCatalog,
  fetchProviderCatalog,
  fetchSystemHub,
  listOrganizationProviders,
  type ModelOverride,
  type OrganizationProvider,
  type ProviderCatalogEntry,
  previewProviderModels,
  type SetDefaultTarget,
  setProviderDefault,
  testOrganizationProvider,
  updateCerebellumDefaults,
  updateOrganizationProvider,
  updateSystemHub,
} from '@/lib/api/providers';
import { resolveError } from '@/lib/apiError';
import type { BaseClass } from '@/lib/types';
import { cn } from '@/lib/utils';

type ProvidersPanelProps = {
  readonly canWrite: boolean;
  readonly orgId?: string;
};

export function OrganizationProvidersPanel({ canWrite, orgId }: ProvidersPanelProps) {
  const { t } = useTranslation();

  const [providers, setProviders] = useState<readonly OrganizationProvider[]>([]);
  const [baseClasses, setBaseClasses] = useState<readonly BaseClass[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const [systemHubProviderId, setSystemHubProviderId] = useState<string>('');
  const [systemHubModel, setSystemHubModel] = useState<string>('');
  const [cerebellumProviderId, setCerebellumProviderId] = useState<string>('');
  const [cerebellumModel, setCerebellumModel] = useState<string>('');
  const [hubSaving, setHubSaving] = useState(false);
  const [cerebellumSaving, setCerebellumSaving] = useState(false);
  const [hubError, setHubError] = useState<string | null>(null);
  const [cerebellumError, setCerebellumError] = useState<string | null>(null);

  const [savedSystemHubProviderId, setSavedSystemHubProviderId] = useState<string>('');
  const [savedSystemHubModel, setSavedSystemHubModel] = useState<string>('');
  const [savedCerebellumProviderId, setSavedCerebellumProviderId] = useState<string>('');
  const [savedCerebellumModel, setSavedCerebellumModel] = useState<string>('');
  const [saveToast, setSaveToast] = useState<'success' | 'error' | null>(null);

  const [catalogOpen, setCatalogOpen] = useState(false);
  const [customOpen, setCustomOpen] = useState(false);
  const [setDefaultOpen, setSetDefaultOpen] = useState<string | null>(null);
  const [testingId, setTestingId] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [expandedProviderId, setExpandedProviderId] = useState<string | null>(null);
  const [providerCatalogModels, setProviderCatalogModels] = useState<
    Record<string, readonly CatalogModel[]>
  >({});

  const enabledProviders = useMemo(() => providers.filter((p) => p.enabled), [providers]);

  const dirty = useMemo(
    () =>
      systemHubProviderId !== savedSystemHubProviderId ||
      systemHubModel !== savedSystemHubModel ||
      cerebellumProviderId !== savedCerebellumProviderId ||
      cerebellumModel !== savedCerebellumModel,
    [
      systemHubProviderId,
      systemHubModel,
      cerebellumProviderId,
      cerebellumModel,
      savedSystemHubProviderId,
      savedSystemHubModel,
      savedCerebellumProviderId,
      savedCerebellumModel,
    ],
  );

  const loadAll = useCallback(async () => {
    setIsLoading(true);
    setErrorMessage(null);
    try {
      const [providerRows, bcPage, hub, cerebellum] = await Promise.all([
        listOrganizationProviders(undefined, orgId),
        fetchBaseClassesPage({ limit: 100, offset: 0 }),
        fetchSystemHub(orgId),
        fetchCerebellumDefaults(orgId),
      ]);
      setProviders(providerRows);
      setBaseClasses(
        bcPage.items.filter(
          (bc) =>
            bc.slug !== 'cerebellum-baseclass' &&
            !(bc.tags ?? []).some((tag) => tag === 'internal' || tag === 'system'),
        ),
      );
      setSystemHubProviderId(hub.provider_id ?? '');
      setSystemHubModel(hub.model ?? '');
      setCerebellumProviderId(cerebellum.provider_id ?? '');
      setCerebellumModel(cerebellum.model ?? '');
      setSavedSystemHubProviderId(hub.provider_id ?? '');
      setSavedSystemHubModel(hub.model ?? '');
      setSavedCerebellumProviderId(cerebellum.provider_id ?? '');
      setSavedCerebellumModel(cerebellum.model ?? '');
    } catch (error) {
      setErrorMessage(resolveError(t, error));
    } finally {
      setIsLoading(false);
    }
  }, [orgId, t]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  useEffect(() => {
    if (!saveToast) return;
    const id = setTimeout(() => setSaveToast(null), 3000);
    return () => clearTimeout(id);
  }, [saveToast]);

  async function handleTest(providerId: string) {
    if (!canWrite) return;
    setTestingId(providerId);
    setActionError(null);
    try {
      await testOrganizationProvider(providerId, orgId);
      await loadAll();
    } catch (error) {
      setActionError(resolveError(t, error));
    } finally {
      setTestingId(null);
    }
  }

  async function handleToggleEnabled(provider: OrganizationProvider) {
    if (!canWrite) return;
    setActionError(null);
    try {
      await updateOrganizationProvider(provider.id, { enabled: !provider.enabled }, orgId);
      await loadAll();
    } catch (error) {
      setActionError(resolveError(t, error));
    }
  }

  async function handleDelete(providerId: string) {
    if (!canWrite) return;
    setActionError(null);
    try {
      await deleteOrganizationProvider(providerId, orgId);
      await loadAll();
    } catch (error) {
      setActionError(resolveError(t, error));
    }
  }

  async function toggleExpandProvider(provider: OrganizationProvider) {
    if (expandedProviderId === provider.id) {
      setExpandedProviderId(null);
      return;
    }
    setExpandedProviderId(provider.id);
    if (!providerCatalogModels[provider.id]) {
      try {
        const page = await fetchModelCatalog(provider.id);
        setProviderCatalogModels((prev) => ({ ...prev, [provider.id]: page.items }));
      } catch {
        setProviderCatalogModels((prev) => ({ ...prev, [provider.id]: [] }));
      }
    }
  }

  async function saveAll() {
    if (!canWrite || !dirty) return;
    setHubSaving(true);
    setCerebellumSaving(true);
    setHubError(null);
    setCerebellumError(null);
    setSaveToast(null);
    try {
      const hubChanged =
        systemHubProviderId !== savedSystemHubProviderId || systemHubModel !== savedSystemHubModel;
      const cbChanged =
        cerebellumProviderId !== savedCerebellumProviderId ||
        cerebellumModel !== savedCerebellumModel;
      await Promise.all([
        hubChanged
          ? updateSystemHub(
              { provider_id: systemHubProviderId || null, model: systemHubModel || null },
              orgId,
            )
          : Promise.resolve(),
        cbChanged
          ? updateCerebellumDefaults(
              { provider_id: cerebellumProviderId || null, model: cerebellumModel || null },
              orgId,
            )
          : Promise.resolve(),
      ]);
      await loadAll();
      setSaveToast('success');
    } catch (error) {
      setHubError(resolveError(t, error));
      setSaveToast('error');
    } finally {
      setHubSaving(false);
      setCerebellumSaving(false);
    }
  }

  if (isLoading) {
    return (
      <div className="flex items-center gap-3 py-10 text-sm text-muted">
        <LoaderCircle className="size-5 animate-spin" aria-hidden="true" />
        {t('common.loading')}
      </div>
    );
  }

  return (
    <>
      <div className="max-w-xl space-y-8">
        {errorMessage !== null ? (
          <div
            role="alert"
            className="flex gap-3 rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900"
          >
            <AlertCircle className="size-4 shrink-0" aria-hidden="true" />
            <p>{errorMessage}</p>
          </div>
        ) : null}

        {actionError !== null ? (
          <div
            role="alert"
            className="flex gap-3 rounded-lg border border-danger/30 bg-danger-soft px-4 py-3 text-sm text-red-800"
          >
            <AlertCircle className="size-4 shrink-0" aria-hidden="true" />
            <p>{actionError}</p>
          </div>
        ) : null}

        <section className="rounded-xl border border-line bg-surface shadow-sm">
          <header className="flex flex-wrap items-center justify-between gap-3 border-b border-line px-5 py-4">
            <div>
              <h2 className="text-base font-semibold text-ink">
                {t('organization.providers.title')}
              </h2>
              <p className="mt-1 text-xs text-muted">{t('organization.providers.subtitle')}</p>
            </div>
            {canWrite ? (
              <div className="flex flex-wrap gap-2">
                <button
                  type="button"
                  onClick={() => setCatalogOpen(true)}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-line bg-surface px-3 py-1.5 text-xs font-medium text-ink hover:bg-surface-muted"
                >
                  <Plus className="size-3.5" aria-hidden="true" />
                  {t('organization.providers.enableCatalog')}
                </button>
                <button
                  type="button"
                  onClick={() => setCustomOpen(true)}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-brand px-3 py-1.5 text-xs font-semibold text-brand-fg hover:bg-brand-hover"
                >
                  <Plus className="size-3.5" aria-hidden="true" />
                  {t('organization.providers.addCustom')}
                </button>
              </div>
            ) : null}
          </header>

          {providers.length === 0 ? (
            <p className="px-5 py-8 text-sm text-muted">{t('organization.providers.empty')}</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="min-w-full text-sm" data-testid="organization-providers-table">
                <thead className="border-b border-line bg-surface-muted text-left text-xs uppercase tracking-wide text-muted">
                  <tr>
                    <th className="px-4 py-3">{t('organization.providers.columns.name')}</th>
                    <th className="px-4 py-3">{t('organization.providers.columns.origin')}</th>
                    <th className="px-4 py-3">{t('organization.providers.columns.model')}</th>
                    <th className="px-4 py-3">{t('organization.providers.columns.status')}</th>
                    <th className="px-4 py-3">{t('organization.providers.columns.test')}</th>
                    {canWrite ? (
                      <th className="px-4 py-3">{t('organization.providers.columns.actions')}</th>
                    ) : null}
                  </tr>
                </thead>
                <tbody>
                  {providers.map((provider) => (
                    <tr key={provider.id} className="border-b border-line-subtle last:border-0">
                      <td className="px-4 py-3">
                        <p className="font-medium text-ink">{provider.name}</p>
                        <p className="mt-1 text-xs text-muted">
                          {t(
                            (provider.has_api_key ?? Boolean(provider.api_key_ref))
                              ? 'organization.fields.apiKeySaved'
                              : 'organization.fields.apiKeyMissing',
                          )}
                        </p>
                        <p className="font-mono text-xs text-muted">{provider.slug}</p>
                      </td>
                      <td className="px-4 py-3 text-muted">
                        {provider.origin === 'catalog'
                          ? t('organization.providers.originCatalog')
                          : provider.origin === 'custom'
                            ? t('organization.providers.originCustom')
                            : provider.origin}
                      </td>
                      <td className="px-4 py-3 font-mono text-xs text-ink">
                        {provider.default_model}
                      </td>
                      <td className="px-4 py-3">
                        <span
                          className={cn(
                            'inline-flex rounded-full px-2 py-0.5 text-xs font-medium',
                            provider.enabled
                              ? 'bg-emerald-50 text-emerald-700'
                              : 'bg-surface-muted text-muted',
                          )}
                        >
                          {provider.enabled
                            ? t('organization.providers.enabled')
                            : t('organization.providers.disabled')}
                        </span>
                      </td>
                      <td className="px-4 py-3">
                        {provider.last_test_status === 'ok' ? (
                          <span className="inline-flex items-center gap-1 text-xs text-emerald-700">
                            <Check className="size-3.5" aria-hidden="true" />
                            {t('organization.providers.testOk')}
                          </span>
                        ) : provider.last_test_status === 'error' ? (
                          <span className="inline-flex items-center gap-1 text-xs text-danger">
                            <CircleAlert className="size-3.5" aria-hidden="true" />
                            {t('organization.providers.testFailed')}
                          </span>
                        ) : (
                          <span className="text-xs text-muted-subtle">
                            {t('organization.providers.notTested')}
                          </span>
                        )}
                      </td>
                      {canWrite ? (
                        <td className="px-4 py-3">
                          <div className="flex flex-wrap gap-1.5">
                            <button
                              type="button"
                              onClick={() => void handleTest(provider.id)}
                              disabled={testingId === provider.id}
                              data-testid={`provider-test-${provider.id}`}
                              className="inline-flex items-center gap-1 rounded-md border border-line px-2 py-1 text-xs text-ink hover:bg-surface-muted"
                            >
                              {testingId === provider.id ? (
                                <LoaderCircle className="size-3 animate-spin" aria-hidden="true" />
                              ) : (
                                <TestTube2 className="size-3" aria-hidden="true" />
                              )}
                              {t('organization.providers.test')}
                            </button>
                            <button
                              type="button"
                              onClick={() => setSetDefaultOpen(provider.id)}
                              className="rounded-md border border-line px-2 py-1 text-xs text-ink hover:bg-surface-muted"
                            >
                              {t('organization.providers.setDefault')}
                            </button>
                            <button
                              type="button"
                              onClick={() => void handleToggleEnabled(provider)}
                              className="rounded-md border border-line px-2 py-1 text-xs text-ink hover:bg-surface-muted"
                            >
                              {provider.enabled
                                ? t('organization.providers.disable')
                                : t('organization.providers.enable')}
                            </button>
                            <button
                              type="button"
                              onClick={() => void handleDelete(provider.id)}
                              className="inline-flex items-center gap-1 rounded-md border border-danger/30 px-2 py-1 text-xs text-danger hover:bg-danger-soft"
                            >
                              <Trash2 className="size-3" aria-hidden="true" />
                              {t('organization.providers.delete')}
                            </button>
                            <button
                              type="button"
                              onClick={() => void toggleExpandProvider(provider)}
                              className={cn(
                                'rounded-md border px-2 py-1 text-xs',
                                expandedProviderId === provider.id
                                  ? 'border-brand/30 bg-brand-soft text-brand'
                                  : 'border-line text-ink hover:bg-surface-muted',
                              )}
                            >
                              {t('organization.models.capabilities')}
                            </button>
                          </div>
                        </td>
                      ) : null}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>

        {expandedProviderId !== null
          ? (() => {
              const expanded = providers.find((p) => p.id === expandedProviderId);
              if (!expanded) return null;
              return (
                <AllowlistPanel
                  provider={expanded}
                  catalogModels={providerCatalogModels[expandedProviderId] ?? []}
                  orgId={orgId}
                  canWrite={canWrite}
                  onUpdated={() => void loadAll()}
                />
              );
            })()
          : null}

        <div className="grid gap-6">
          <HubSettingsPanel
            title={t('organization.systemHub.title')}
            subtitle={t('organization.systemHub.subtitle')}
            providerId={systemHubProviderId}
            model={systemHubModel}
            providers={enabledProviders}
            canEdit={canWrite}
            saving={hubSaving}
            error={hubError}
            onProviderChange={setSystemHubProviderId}
            onModelChange={setSystemHubModel}
          />
          <HubSettingsPanel
            title={t('organization.cerebellum.title')}
            subtitle={t('organization.cerebellum.subtitle')}
            providerId={cerebellumProviderId}
            model={cerebellumModel}
            providers={enabledProviders}
            canEdit={canWrite}
            saving={cerebellumSaving}
            error={cerebellumError}
            onProviderChange={setCerebellumProviderId}
            onModelChange={setCerebellumModel}
          />
        </div>

        {catalogOpen && canWrite ? (
          <EnableCatalogModal
            existing={providers}
            orgId={orgId}
            onClose={() => setCatalogOpen(false)}
            onCreated={() => {
              setCatalogOpen(false);
              void loadAll();
            }}
          />
        ) : null}

        {customOpen && canWrite ? (
          <CustomProviderModal
            orgId={orgId}
            onClose={() => setCustomOpen(false)}
            onCreated={() => {
              setCustomOpen(false);
              void loadAll();
            }}
          />
        ) : null}

        {setDefaultOpen !== null && canWrite ? (
          <SetDefaultModal
            provider={providers.find((p) => p.id === setDefaultOpen) ?? null}
            baseClasses={baseClasses}
            orgId={orgId}
            systemHubProviderId={systemHubProviderId}
            systemHubModel={systemHubModel}
            cerebellumProviderId={cerebellumProviderId}
            cerebellumModel={cerebellumModel}
            onClose={() => setSetDefaultOpen(null)}
            onSaved={() => {
              setSetDefaultOpen(null);
              void loadAll();
            }}
          />
        ) : null}
      </div>

      {dirty && canWrite ? (
        <button
          type="button"
          disabled={hubSaving || cerebellumSaving}
          onClick={() => void saveAll()}
          className="fixed bottom-4 right-4 z-[70] inline-flex items-center gap-2 rounded-lg bg-brand px-4 py-2.5 text-sm font-semibold text-brand-fg shadow-lg hover:bg-brand-hover disabled:opacity-60"
        >
          {hubSaving || cerebellumSaving ? (
            <LoaderCircle className="size-4 animate-spin" aria-hidden="true" />
          ) : null}
          {t('organization.providers.saveChanges')}
        </button>
      ) : null}

      {saveToast !== null ? (
        <div
          role={saveToast === 'error' ? 'alert' : 'status'}
          className={cn(
            'fixed bottom-4 left-1/2 z-[80] -translate-x-1/2 rounded-lg border px-4 py-2.5 text-sm font-medium shadow-lg',
            saveToast === 'success'
              ? 'border-emerald-200 bg-emerald-50 text-emerald-800'
              : 'border-danger/30 bg-danger-soft text-red-800',
          )}
        >
          {saveToast === 'success'
            ? t('organization.providers.saveSuccess')
            : t('organization.providers.saveFailed')}
        </div>
      ) : null}
    </>
  );
}

function HubSettingsPanel({
  title,
  subtitle,
  providerId,
  model,
  providers,
  canEdit,
  saving,
  error,
  onProviderChange,
  onModelChange,
}: {
  readonly title: string;
  readonly subtitle: string;
  readonly providerId: string;
  readonly model: string;
  readonly providers: readonly OrganizationProvider[];
  readonly canEdit: boolean;
  readonly saving: boolean;
  readonly error: string | null;
  readonly onProviderChange: (value: string) => void;
  readonly onModelChange: (value: string) => void;
}) {
  const { t } = useTranslation();
  const [models, setModels] = useState<readonly CatalogModel[]>([]);

  useEffect(() => {
    if (providerId.length === 0) {
      setModels([]);
      return;
    }
    const selected = providers.find((p) => p.id === providerId);
    if (selected?.models_allowlist && selected.models_allowlist.length > 0) {
      setModels(
        selected.models_allowlist.map((id) => ({
          id,
          name: id,
          provider: selected.slug,
          context_length: null,
          description: null,
          reasoning: null,
          tool_call: null,
          attachment: null,
          modalities: null,
          limit_output: null,
          cost: null,
          web_search: null,
          model_type: null,
        })),
      );
      return;
    }
    setModels([]);
  }, [providerId, providers]);

  return (
    <section className="rounded-xl border border-line bg-surface p-5 shadow-sm">
      <h2 className="text-base font-semibold text-ink">{title}</h2>
      <p className="mt-1 text-xs text-muted">{subtitle}</p>
      <div className="mt-4 space-y-3">
        <label className="block text-xs font-semibold uppercase tracking-wide text-muted">
          {t('organization.fields.provider')}
          <select
            value={providerId}
            disabled={!canEdit}
            onChange={(e) => {
              onProviderChange(e.target.value);
              onModelChange('');
            }}
            className="mt-1.5 w-full rounded-lg border border-line-strong bg-surface px-3 py-2 text-sm disabled:bg-surface-muted"
          >
            <option value="">{t('organization.fields.none')}</option>
            {providers.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </select>
        </label>
        <div className="block text-xs font-semibold uppercase tracking-wide text-muted">
          {t('organization.fields.model')}
          <ModelInputCombobox
            aria-label={t('organization.fields.model')}
            value={model}
            onChange={onModelChange}
            options={models}
            disabled={!canEdit || providerId.length === 0}
            placeholder={t('organization.fields.selectModel')}
          />
        </div>
        {error !== null ? (
          <p role="alert" className="text-xs text-danger">
            {error}
          </p>
        ) : null}
        {saving ? (
          <div className="flex items-center gap-2 text-xs text-muted">
            <LoaderCircle className="size-3 animate-spin" aria-hidden="true" />
            {t('organization.saving')}
          </div>
        ) : null}
      </div>
    </section>
  );
}

function EnableCatalogModal({
  existing,
  orgId,
  onClose,
  onCreated,
}: {
  readonly existing: readonly OrganizationProvider[];
  readonly orgId?: string;
  readonly onClose: () => void;
  readonly onCreated: () => void;
}) {
  const { t } = useTranslation();
  const [entries, setEntries] = useState<readonly ProviderCatalogEntry[]>([]);
  const [selectedId, setSelectedId] = useState('');
  const [apiKey, setApiKey] = useState('');
  const [baseUrl, setBaseUrl] = useState('');
  const [verifySsl, setVerifySsl] = useState(true);
  const [defaultModel, setDefaultModel] = useState('');
  const [models, setModels] = useState<readonly CatalogModel[]>([]);
  const [degraded, setDegraded] = useState(false);
  const [loading, setLoading] = useState(true);
  const [fetchingModels, setFetchingModels] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const enabledCatalogIds = useMemo(
    () =>
      new Set(
        existing
          .filter((p) => p.origin === 'catalog' && p.catalog_provider_id)
          .map((p) => p.catalog_provider_id as string),
      ),
    [existing],
  );

  const selectedEntry = entries.find((e) => e.id === selectedId) ?? null;

  useEffect(() => {
    fetchProviderCatalog()
      .then((page) => {
        setEntries(page.items);
        setDegraded(page.degraded);
      })
      .catch((err) => setError(resolveError(t, err)))
      .finally(() => setLoading(false));
  }, [t]);

  useEffect(() => {
    if (!selectedEntry) return;
    setBaseUrl(selectedEntry.api ?? '');
    setModels([]);
    setDefaultModel('');
  }, [selectedEntry]);

  async function handleFetchModels() {
    if (!selectedId || !apiKey.trim()) return;
    setFetchingModels(true);
    setError(null);
    try {
      const page = await previewProviderModels(
        {
          catalog_provider_id: selectedId,
          api_key_ref: apiKey.trim(),
          base_url: baseUrl.trim() || null,
          request_format: selectedEntry?.inferred_request_format ?? 'completion',
          verify_ssl: verifySsl,
        },
        orgId,
      );
      setModels(page.items);
      if (page.error) setError(page.error);
      if (!defaultModel && page.items[0]) setDefaultModel(page.items[0].id);
    } catch (err) {
      setError(resolveError(t, err));
    } finally {
      setFetchingModels(false);
    }
  }

  async function handleSubmit() {
    if (!selectedId || !apiKey.trim() || !defaultModel.trim()) return;
    setSubmitting(true);
    setError(null);
    try {
      await createOrganizationProvider(
        {
          origin: 'catalog',
          catalog_provider_id: selectedId,
          api_key_ref: apiKey.trim(),
          base_url: baseUrl.trim() || null,
          default_model: defaultModel.trim(),
          verify_ssl: verifySsl,
          models_allowlist: models.length > 0 ? models.map((m) => m.id) : null,
        },
        orgId,
      );
      onCreated();
    } catch (err) {
      setError(resolveError(t, err));
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <ModalShell
      title={t('organization.catalogModal.title')}
      onClose={onClose}
      testId="enable-catalog-modal"
    >
      {loading ? (
        <LoaderCircle className="size-5 animate-spin text-muted-subtle" aria-hidden="true" />
      ) : (
        <div className="space-y-3">
          {degraded ? (
            <p className="rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">
              {t('organization.catalogModal.degraded')}
            </p>
          ) : null}
          <label className="block text-xs font-semibold uppercase tracking-wide text-muted">
            {t('organization.catalogModal.catalogProvider')}
            <select
              value={selectedId}
              onChange={(e) => setSelectedId(e.target.value)}
              className="mt-1.5 w-full rounded-lg border border-line-strong px-3 py-2 text-sm"
            >
              <option value="">{t('organization.catalogModal.select')}</option>
              {entries.map((entry) => (
                <option key={entry.id} value={entry.id} disabled={enabledCatalogIds.has(entry.id)}>
                  {entry.name}
                  {enabledCatalogIds.has(entry.id)
                    ? ` (${t('organization.catalogModal.alreadyEnabled')})`
                    : ''}
                </option>
              ))}
            </select>
          </label>
          <Field label={t('organization.fields.baseUrl')} value={baseUrl} onChange={setBaseUrl} />
          <label className="block text-xs font-semibold uppercase tracking-wide text-muted">
            {t('organization.fields.apiKey')}
            <input
              type="password"
              value={apiKey}
              onChange={(e) => setApiKey(e.target.value)}
              placeholder="sk-..."
              autoComplete="off"
              className="mt-1.5 w-full rounded-lg border border-line-strong px-3 py-2 font-mono text-sm"
            />
          </label>
          <label className="flex items-center gap-2 text-sm text-ink">
            <input
              type="checkbox"
              checked={verifySsl}
              onChange={(e) => setVerifySsl(e.target.checked)}
              className="size-4 accent-brand"
            />
            {t('organization.fields.verifySsl')}
          </label>
          <div className="block text-xs font-semibold uppercase tracking-wide text-muted">
            <div className="flex items-center justify-between gap-2">
              <span>{t('organization.fields.model')}</span>
              <button
                type="button"
                disabled={!selectedId || !apiKey.trim() || fetchingModels}
                onClick={() => void handleFetchModels()}
                className="inline-flex items-center gap-1 rounded-md border border-line px-2 py-1 text-[11px] font-medium normal-case tracking-normal text-ink hover:bg-surface-muted disabled:opacity-50"
              >
                {fetchingModels ? (
                  <LoaderCircle className="size-3 animate-spin" aria-hidden="true" />
                ) : null}
                {t('organization.fields.fetchModels')}
              </button>
            </div>
            <ModelInputCombobox
              aria-label={t('organization.fields.model')}
              value={defaultModel}
              onChange={setDefaultModel}
              options={models}
              placeholder={t('organization.fields.modelPlaceholder')}
            />
          </div>
          {error !== null ? (
            <div className="flex items-start gap-2">
              <p role="alert" className="flex-1 text-xs text-danger">
                {error}
              </p>
              <button
                type="button"
                disabled={!selectedId || !apiKey.trim() || fetchingModels}
                onClick={() => void handleFetchModels()}
                className="inline shrink-0 items-center gap-1 rounded-md border border-danger/30 px-2 py-1 text-[11px] font-medium text-danger hover:bg-danger-soft disabled:opacity-50"
              >
                <RefreshCw className="size-3" aria-hidden="true" />
                {t('organization.models.retry')}
              </button>
            </div>
          ) : null}
          <div className="flex justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={onClose}
              className="rounded-lg border border-line px-3 py-1.5 text-sm text-ink"
            >
              {t('organization.cancel')}
            </button>
            <button
              type="button"
              disabled={submitting || !selectedId || !apiKey.trim() || !defaultModel.trim()}
              onClick={() => void handleSubmit()}
              className="rounded-lg bg-brand px-3 py-1.5 text-sm font-semibold text-brand-fg disabled:opacity-60"
            >
              {submitting ? t('organization.saving') : t('organization.catalogModal.enable')}
            </button>
          </div>
        </div>
      )}
    </ModalShell>
  );
}

function CustomProviderModal({
  orgId,
  onClose,
  onCreated,
}: {
  readonly orgId?: string;
  readonly onClose: () => void;
  readonly onCreated: () => void;
}) {
  const { t } = useTranslation();
  const [name, setName] = useState('');
  const [baseUrl, setBaseUrl] = useState('');
  const [requestFormat, setRequestFormat] = useState('completion');
  const [defaultModel, setDefaultModel] = useState('');
  const [apiKey, setApiKey] = useState('');
  const [verifySsl, setVerifySsl] = useState(true);
  const [models, setModels] = useState<readonly CatalogModel[]>([]);
  const [fetchingModels, setFetchingModels] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleFetchModels() {
    if (!baseUrl.trim() || !apiKey.trim()) return;
    setFetchingModels(true);
    setError(null);
    try {
      const page = await previewProviderModels(
        {
          api_key_ref: apiKey.trim(),
          base_url: baseUrl.trim(),
          request_format: requestFormat,
          verify_ssl: verifySsl,
        },
        orgId,
      );
      setModels(page.items);
      if (page.error) setError(page.error);
      if (!defaultModel && page.items[0]) setDefaultModel(page.items[0].id);
    } catch (err) {
      setError(resolveError(t, err));
    } finally {
      setFetchingModels(false);
    }
  }

  async function handleSubmit() {
    setSubmitting(true);
    setError(null);
    try {
      await createOrganizationProvider(
        {
          origin: 'custom',
          name: name.trim(),
          base_url: baseUrl.trim(),
          request_format: requestFormat,
          default_model: defaultModel.trim(),
          api_key_ref: apiKey.trim(),
          verify_ssl: verifySsl,
          models_allowlist: models.length > 0 ? models.map((m) => m.id) : null,
        },
        orgId,
      );
      onCreated();
    } catch (err) {
      setError(resolveError(t, err));
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <ModalShell
      title={t('organization.customModal.title')}
      onClose={onClose}
      testId="custom-provider-modal"
    >
      <div className="grid gap-3 sm:grid-cols-2">
        <Field
          label={t('organization.customModal.name')}
          value={name}
          onChange={setName}
          className="sm:col-span-2"
        />
        <Field
          label={t('organization.fields.baseUrl')}
          value={baseUrl}
          onChange={setBaseUrl}
          className="sm:col-span-2"
        />
        <label className="block text-xs font-semibold uppercase tracking-wide text-muted sm:col-span-2">
          {t('organization.customModal.requestFormat')}
          <select
            value={requestFormat}
            onChange={(e) => setRequestFormat(e.target.value)}
            className="mt-1.5 w-full rounded-lg border border-line-strong px-3 py-2 text-sm"
          >
            <option value="completion">OpenAI / compatible</option>
            <option value="response">OpenAI Responses</option>
            <option value="anthropic">Anthropic</option>
            <option value="gemini">Gemini</option>
          </select>
        </label>
        <label className="block text-xs font-semibold uppercase tracking-wide text-muted sm:col-span-2">
          {t('organization.fields.apiKey')}
          <input
            type="password"
            value={apiKey}
            onChange={(e) => setApiKey(e.target.value)}
            placeholder="sk-..."
            autoComplete="off"
            className="mt-1.5 w-full rounded-lg border border-line-strong px-3 py-2 font-mono text-sm"
          />
        </label>
        <label className="flex items-center gap-2 text-sm text-ink sm:col-span-2">
          <input
            type="checkbox"
            checked={verifySsl}
            onChange={(e) => setVerifySsl(e.target.checked)}
            className="size-4 accent-brand"
          />
          {t('organization.fields.verifySsl')}
        </label>
        <div className="block text-xs font-semibold uppercase tracking-wide text-muted sm:col-span-2">
          <div className="flex items-center justify-between gap-2">
            <span>{t('organization.fields.model')}</span>
            <button
              type="button"
              disabled={!baseUrl.trim() || !apiKey.trim() || fetchingModels}
              onClick={() => void handleFetchModels()}
              className="inline-flex items-center gap-1 rounded-md border border-line px-2 py-1 text-[11px] font-medium normal-case tracking-normal text-ink hover:bg-surface-muted disabled:opacity-50"
            >
              {fetchingModels ? (
                <LoaderCircle className="size-3 animate-spin" aria-hidden="true" />
              ) : null}
              {t('organization.fields.fetchModels')}
            </button>
          </div>
          <ModelInputCombobox
            aria-label={t('organization.fields.model')}
            value={defaultModel}
            onChange={setDefaultModel}
            options={models}
            placeholder={t('organization.fields.modelPlaceholder')}
          />
        </div>
      </div>
      {error !== null ? (
        <div className="mt-3 flex items-start gap-2">
          <p role="alert" className="flex-1 text-xs text-danger">
            {error}
          </p>
          <button
            type="button"
            disabled={!baseUrl.trim() || !apiKey.trim() || fetchingModels}
            onClick={() => void handleFetchModels()}
            className="inline shrink-0 items-center gap-1 rounded-md border border-danger/30 px-2 py-1 text-[11px] font-medium text-danger hover:bg-danger-soft disabled:opacity-50"
          >
            <RefreshCw className="size-3" aria-hidden="true" />
            {t('organization.models.retry')}
          </button>
        </div>
      ) : null}
      <div className="mt-4 flex justify-end gap-2">
        <button
          type="button"
          onClick={onClose}
          className="rounded-lg border border-line px-3 py-1.5 text-sm text-ink"
        >
          {t('organization.cancel')}
        </button>
        <button
          type="button"
          disabled={
            submitting || !name.trim() || !baseUrl.trim() || !defaultModel.trim() || !apiKey.trim()
          }
          onClick={() => void handleSubmit()}
          className="rounded-lg bg-brand px-3 py-1.5 text-sm font-semibold text-brand-fg disabled:opacity-60"
        >
          {submitting ? t('organization.saving') : t('organization.customModal.create')}
        </button>
      </div>
    </ModalShell>
  );
}

function SetDefaultModal({
  provider,
  baseClasses,
  orgId,
  systemHubProviderId,
  systemHubModel,
  cerebellumProviderId,
  cerebellumModel,
  onClose,
  onSaved,
}: {
  readonly provider: OrganizationProvider | null;
  readonly baseClasses: readonly BaseClass[];
  readonly orgId?: string;
  readonly systemHubProviderId: string;
  readonly systemHubModel: string;
  readonly cerebellumProviderId: string;
  readonly cerebellumModel: string;
  readonly onClose: () => void;
  readonly onSaved: () => void;
}) {
  const { t } = useTranslation();
  const [target, setTarget] = useState<SetDefaultTarget>('system_hub');

  const computeModelForTarget = useCallback(
    (next: SetDefaultTarget): string => {
      if (provider === null) return '';
      if (next === 'system_hub') {
        return systemHubProviderId === provider.id
          ? systemHubModel
          : (provider.default_model ?? '');
      }
      if (next === 'cerebellum') {
        return cerebellumProviderId === provider.id
          ? cerebellumModel
          : (provider.default_model ?? '');
      }
      return provider.default_model ?? '';
    },
    [provider, systemHubProviderId, systemHubModel, cerebellumProviderId, cerebellumModel],
  );

  const [model, setModel] = useState(() => computeModelForTarget('system_hub'));
  const [selectedBaseClassIds, setSelectedBaseClassIds] = useState<ReadonlySet<string>>(new Set());
  const [models, setModels] = useState<readonly CatalogModel[]>([]);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (provider === null) return;
    setModel(computeModelForTarget('system_hub'));
    setTarget('system_hub');
    if (provider.models_allowlist && provider.models_allowlist.length > 0) {
      setModels(
        provider.models_allowlist.map((id) => ({
          id,
          name: id,
          provider: provider.slug,
          context_length: null,
          description: null,
          reasoning: null,
          tool_call: null,
          attachment: null,
          modalities: null,
          limit_output: null,
          cost: null,
          web_search: null,
          model_type: null,
        })),
      );
      return;
    }
    setModels([]);
  }, [provider, computeModelForTarget]);

  function toggleBaseClass(id: string) {
    setSelectedBaseClassIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  async function handleSubmit() {
    if (provider === null || !model.trim()) return;
    if (target === 'base_class' && selectedBaseClassIds.size === 0) return;
    setSubmitting(true);
    setError(null);
    try {
      await setProviderDefault(
        provider.id,
        {
          target,
          model: model.trim(),
          base_class_ids: target === 'base_class' ? Array.from(selectedBaseClassIds) : undefined,
        },
        orgId,
      );
      onSaved();
    } catch (err) {
      setError(resolveError(t, err));
    } finally {
      setSubmitting(false);
    }
  }

  if (provider === null) return null;

  return (
    <ModalShell
      title={t('organization.setDefaultModal.title', { name: provider.name })}
      onClose={onClose}
      testId="set-default-modal"
    >
      <fieldset className="space-y-2">
        <legend className="text-xs font-semibold uppercase tracking-wide text-muted">
          {t('organization.setDefaultModal.target')}
        </legend>
        {(['base_class', 'system_hub', 'cerebellum'] as const).map((value) => (
          <label key={value} className="flex items-center gap-2 text-sm">
            <input
              type="radio"
              name="set-default-target"
              value={value}
              checked={target === value}
              onChange={() => {
                setTarget(value);
                setModel(computeModelForTarget(value));
              }}
              className="size-4 accent-brand"
            />
            {t(`organization.setDefaultModal.targets.${value}`)}
          </label>
        ))}
      </fieldset>

      {target === 'base_class' ? (
        <div className="mt-3 max-h-40 space-y-1 overflow-y-auto rounded-lg border border-line p-2">
          {baseClasses.map((bc) => (
            <label key={bc.id} className="flex items-center gap-2 text-sm">
              <input
                type="checkbox"
                checked={selectedBaseClassIds.has(bc.id)}
                onChange={() => toggleBaseClass(bc.id)}
                className="size-4 accent-brand"
              />
              {t(bc.display_name ?? bc.name, { defaultValue: bc.name })}
            </label>
          ))}
        </div>
      ) : null}

      <div className="mt-3 block text-xs font-semibold uppercase tracking-wide text-muted">
        <span>{t('organization.fields.model')}</span>
        <ModelInputCombobox
          aria-label={t('organization.fields.model')}
          value={model}
          onChange={setModel}
          options={models}
          placeholder={t('organization.fields.selectModel')}
        />
      </div>

      {error !== null ? (
        <p role="alert" className="mt-3 text-xs text-danger">
          {error}
        </p>
      ) : null}

      <div className="mt-4 flex justify-end gap-2">
        <button
          type="button"
          onClick={onClose}
          className="rounded-lg border border-line px-3 py-1.5 text-sm text-ink"
        >
          {t('organization.cancel')}
        </button>
        <button
          type="button"
          disabled={
            submitting ||
            !model.trim() ||
            (target === 'base_class' && selectedBaseClassIds.size === 0)
          }
          onClick={() => void handleSubmit()}
          className="rounded-lg bg-brand px-3 py-1.5 text-sm font-semibold text-brand-fg disabled:opacity-60"
        >
          {submitting ? t('organization.saving') : t('organization.setDefaultModal.confirm')}
        </button>
      </div>
    </ModalShell>
  );
}

function ModalShell({
  title,
  onClose,
  testId,
  children,
}: {
  readonly title: string;
  readonly onClose: () => void;
  readonly testId: string;
  readonly children: React.ReactNode;
}) {
  const { t } = useTranslation();
  return (
    <div
      role="dialog"
      aria-modal="true"
      data-testid={testId}
      className="fixed inset-0 z-50 flex items-end justify-center bg-overlay p-0 sm:items-center sm:p-4"
    >
      <div className="w-full max-w-lg max-h-[90vh] overflow-y-auto rounded-t-xl border border-line bg-surface p-5 shadow-2xl sm:rounded-xl">
        <div className="mb-4 flex items-start justify-between gap-3">
          <h2 className="text-base font-semibold text-ink">{title}</h2>
          <button
            type="button"
            onClick={onClose}
            aria-label={t('organization.cancel')}
            className="grid size-8 place-items-center rounded-md text-muted hover:bg-surface-muted"
          >
            <X className="size-4" aria-hidden="true" />
          </button>
        </div>
        {children}
      </div>
    </div>
  );
}

function Field({
  label,
  value,
  onChange,
  mono = false,
  className,
}: {
  readonly label: string;
  readonly value: string;
  readonly onChange: (value: string) => void;
  readonly mono?: boolean;
  readonly className?: string;
}) {
  return (
    <label
      className={cn('block text-xs font-semibold uppercase tracking-wide text-muted', className)}
    >
      {label}
      <input
        type="text"
        value={value}
        onChange={(e) => onChange(e.target.value)}
        className={cn(
          'mt-1.5 w-full rounded-lg border border-line-strong px-3 py-2 text-sm',
          mono && 'font-mono',
        )}
      />
    </label>
  );
}

const MODEL_TYPES = [
  'chat',
  'embedding',
  'tts',
  'asr',
  'image',
  'video',
  'text2music',
  'realtime',
] as const;

function ToggleField({
  label,
  checked,
  onChange,
  disabled = false,
}: {
  readonly label: string;
  readonly checked: boolean;
  readonly onChange: (v: boolean) => void;
  readonly disabled?: boolean;
}) {
  return (
    <label className="flex items-center gap-2 text-sm text-ink">
      <input
        type="checkbox"
        checked={checked}
        onChange={(e) => onChange(e.target.checked)}
        disabled={disabled}
        className="size-4 accent-brand"
      />
      {label}
    </label>
  );
}

function inferVision(m: CatalogModel | undefined): boolean {
  if (!m) return false;
  return m.attachment === true || (m.modalities?.input ?? []).some((s) => s === 'image');
}

function inferImageGen(m: CatalogModel | undefined): boolean {
  if (!m) return false;
  return (m.modalities?.output ?? []).some((s) => s === 'image');
}

function inferVideoRecognition(m: CatalogModel | undefined): boolean {
  if (!m) return false;
  return (m.modalities?.input ?? []).some((s) => s === 'video');
}

function ModelCapabilityModal({
  modelId,
  initial,
  catalogModel,
  onClose,
  onSaved,
}: {
  readonly modelId: string;
  readonly initial: ModelOverride | undefined;
  readonly catalogModel: CatalogModel | undefined;
  readonly onClose: () => void;
  readonly onSaved: (modelId: string, override: ModelOverride) => void;
}) {
  const { t } = useTranslation();
  const [displayName, setDisplayName] = useState(
    initial?.display_name ?? catalogModel?.name ?? modelId,
  );
  const [maxContext, setMaxContext] = useState(
    String(initial?.max_context ?? catalogModel?.context_length ?? ''),
  );
  const [extendedParams, setExtendedParams] = useState(initial?.extended_params ?? '');
  const [toolUse, setToolUse] = useState(initial?.tool_use ?? catalogModel?.tool_call ?? false);
  const [vision, setVision] = useState(initial?.vision ?? inferVision(catalogModel));
  const [reasoning, setReasoning] = useState(
    initial?.reasoning ?? catalogModel?.reasoning ?? false,
  );
  const [webSearch, setWebSearch] = useState(initial?.web_search ?? false);
  const [imageGeneration, setImageGeneration] = useState(
    initial?.image_generation ?? inferImageGen(catalogModel),
  );
  const [videoRecognition, setVideoRecognition] = useState(
    initial?.video_recognition ?? inferVideoRecognition(catalogModel),
  );
  const [modelType, setModelType] = useState(initial?.model_type ?? 'chat');

  function handleSave() {
    const override: ModelOverride = {
      display_name: displayName || undefined,
      max_context: maxContext ? Number(maxContext) : undefined,
      extended_params: extendedParams || undefined,
      tool_use: toolUse || undefined,
      vision: vision || undefined,
      reasoning: reasoning || undefined,
      web_search: webSearch || undefined,
      image_generation: imageGeneration || undefined,
      video_recognition: videoRecognition || undefined,
      model_type: modelType || undefined,
    };
    onSaved(modelId, override);
  }

  return (
    <ModalShell
      title={t('organization.models.editModelTitle')}
      onClose={onClose}
      testId="model-capability-modal"
    >
      <div className="space-y-3">
        <div>
          <label
            htmlFor="model-capability-id"
            className="block text-xs font-semibold uppercase tracking-wide text-muted"
          >
            {t('organization.models.modelId')}
          </label>
          <input
            id="model-capability-id"
            type="text"
            value={modelId}
            disabled
            className="mt-1.5 w-full rounded-lg border border-line bg-surface-muted px-3 py-2 font-mono text-sm text-muted"
          />
          <p className="mt-1 text-xs text-muted-subtle">
            {t('organization.models.modelIdReadonly')}
          </p>
        </div>
        <Field
          label={t('organization.models.displayName')}
          value={displayName}
          onChange={setDisplayName}
        />
        <Field
          label={t('organization.models.maxContext')}
          value={maxContext}
          onChange={setMaxContext}
          mono
        />
        <Field
          label={t('organization.models.extendedParams')}
          value={extendedParams}
          onChange={setExtendedParams}
          mono
        />
        <label className="block text-xs font-semibold uppercase tracking-wide text-muted">
          {t('organization.models.modelType')}
          <select
            value={modelType}
            onChange={(e) => setModelType(e.target.value)}
            className="mt-1.5 w-full rounded-lg border border-line-strong px-3 py-2 text-sm"
          >
            {MODEL_TYPES.map((mt) => (
              <option key={mt} value={mt}>
                {t(`organization.models.modelTypes.${mt}`)}
              </option>
            ))}
          </select>
        </label>
        <div className="space-y-2 rounded-lg border border-line p-3">
          <ToggleField
            label={t('organization.models.toolUse')}
            checked={toolUse}
            onChange={setToolUse}
          />
          <ToggleField
            label={t('organization.models.vision')}
            checked={vision}
            onChange={setVision}
          />
          <ToggleField
            label={t('organization.models.reasoning')}
            checked={reasoning}
            onChange={setReasoning}
          />
          <ToggleField
            label={t('organization.models.webSearch')}
            checked={webSearch}
            onChange={setWebSearch}
          />
          <ToggleField
            label={t('organization.models.imageGeneration')}
            checked={imageGeneration}
            onChange={setImageGeneration}
          />
          <ToggleField
            label={t('organization.models.videoRecognition')}
            checked={videoRecognition}
            onChange={setVideoRecognition}
          />
        </div>
      </div>
      <div className="mt-4 flex justify-end gap-2">
        <button
          type="button"
          onClick={onClose}
          className="rounded-lg border border-line px-3 py-1.5 text-sm text-ink"
        >
          {t('organization.models.cancel')}
        </button>
        <button
          type="button"
          onClick={handleSave}
          className="rounded-lg bg-brand px-3 py-1.5 text-sm font-semibold text-brand-fg hover:bg-brand-hover"
        >
          {t('organization.models.saveCapabilities')}
        </button>
      </div>
    </ModalShell>
  );
}

function AllowlistPanel({
  provider,
  catalogModels,
  orgId,
  canWrite,
  onUpdated,
}: {
  readonly provider: OrganizationProvider;
  readonly catalogModels: readonly CatalogModel[];
  readonly orgId?: string;
  readonly canWrite: boolean;
  readonly onUpdated: () => void;
}) {
  const { t } = useTranslation();
  const [overrides, setOverrides] = useState<Record<string, ModelOverride>>(
    () => (provider.model_overrides as Record<string, ModelOverride>) ?? {},
  );
  const [editingModelId, setEditingModelId] = useState<string | null>(null);
  const [addingCustom, setAddingCustom] = useState(false);
  const [customModelId, setCustomModelId] = useState('');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const allowlist = provider.models_allowlist ?? [];
  const modelsWithOverrides = allowlist.map((id) => {
    const catalog = catalogModels.find((m) => m.id === id);
    const override = overrides[id];
    return { id, catalog, override };
  });

  function handleRemoveModel(modelId: string) {
    void handleSaveAllowlist(allowlist.filter((id) => id !== modelId));
  }

  async function handleSaveAllowlist(newAllowlist: readonly string[]) {
    setSaving(true);
    setError(null);
    try {
      await updateOrganizationProvider(
        provider.id,
        { models_allowlist: newAllowlist, model_overrides: overrides },
        orgId,
      );
      onUpdated();
    } catch (err) {
      setError(resolveError(t, err));
    } finally {
      setSaving(false);
    }
  }

  function handleAddCustomModel() {
    if (!customModelId.trim()) return;
    const id = customModelId.trim();
    if (allowlist.includes(id)) {
      setCustomModelId('');
      setAddingCustom(false);
      return;
    }
    void handleSaveAllowlist([...allowlist, id]);
    setCustomModelId('');
    setAddingCustom(false);
  }

  function handleCapabilitySaved(modelId: string, override: ModelOverride) {
    const next = { ...overrides, [modelId]: override };
    setOverrides(next);
    setEditingModelId(null);
    void updateOrganizationProvider(provider.id, { model_overrides: next }, orgId).then(() =>
      onUpdated(),
    );
  }

  return (
    <div className="mt-3 rounded-lg border border-line p-3">
      <div className="mb-2 flex items-center justify-between">
        <h4 className="text-xs font-semibold uppercase tracking-wide text-muted">
          {t('organization.models.capabilities')}
          <span className="ml-1 font-normal normal-case tracking-normal text-muted-subtle">
            ({allowlist.length})
          </span>
        </h4>
        {canWrite ? (
          <button
            type="button"
            disabled={saving}
            onClick={() => setAddingCustom(true)}
            className="inline-flex items-center gap-1 rounded-md border border-line px-2 py-1 text-[11px] font-medium text-ink hover:bg-surface-muted"
          >
            <Plus className="size-3" aria-hidden="true" />
            {t('organization.models.addCustomModel')}
          </button>
        ) : null}
      </div>

      {allowlist.length === 0 ? (
        <p className="text-xs text-muted">{t('organization.models.allowlistEmpty')}</p>
      ) : (
        <div className="space-y-1">
          {modelsWithOverrides.map(({ id, catalog, override }) => (
            <div
              key={id}
              className="flex items-center justify-between gap-2 rounded-md px-2 py-1.5 hover:bg-surface-muted"
            >
              <div className="min-w-0 flex-1">
                <p className="truncate font-mono text-xs text-ink">{id}</p>
                {(override?.display_name ?? catalog?.name) &&
                (override?.display_name ?? catalog?.name) !== id ? (
                  <p className="truncate text-xs text-muted">
                    {override?.display_name ?? catalog?.name}
                  </p>
                ) : null}
              </div>
              {canWrite ? (
                <div className="flex shrink-0 gap-1">
                  <button
                    type="button"
                    onClick={() => setEditingModelId(id)}
                    className="rounded p-1 text-muted-subtle hover:bg-surface-muted hover:text-muted"
                    aria-label={t('organization.models.editModel')}
                  >
                    <Edit className="size-3" aria-hidden="true" />
                  </button>
                  <button
                    type="button"
                    onClick={() => handleRemoveModel(id)}
                    className="rounded p-1 text-muted-subtle hover:bg-danger-soft hover:text-danger"
                    aria-label={t('organization.models.removeModel')}
                  >
                    <Trash2 className="size-3" aria-hidden="true" />
                  </button>
                </div>
              ) : null}
            </div>
          ))}
        </div>
      )}

      {addingCustom ? (
        <div className="mt-2 flex items-center gap-2">
          <input
            type="text"
            value={customModelId}
            onChange={(e) => setCustomModelId(e.target.value)}
            placeholder="model-id"
            className="flex-1 rounded-md border border-line-strong px-2 py-1 font-mono text-xs"
            onKeyDown={(e) => {
              if (e.key === 'Enter') handleAddCustomModel();
              if (e.key === 'Escape') setAddingCustom(false);
            }}
          />
          <button
            type="button"
            onClick={handleAddCustomModel}
            className="rounded-md bg-brand px-2 py-1 text-xs font-medium text-brand-fg hover:bg-brand-hover"
          >
            {t('organization.models.saveCapabilities')}
          </button>
          <button
            type="button"
            onClick={() => setAddingCustom(false)}
            className="rounded-md border border-line px-2 py-1 text-xs text-ink"
          >
            {t('organization.models.cancel')}
          </button>
        </div>
      ) : null}

      {error !== null ? (
        <p role="alert" className="mt-2 text-xs text-danger">
          {error}
        </p>
      ) : null}

      {editingModelId !== null ? (
        <ModelCapabilityModal
          modelId={editingModelId}
          initial={overrides[editingModelId]}
          catalogModel={catalogModels.find((m) => m.id === editingModelId)}
          onClose={() => setEditingModelId(null)}
          onSaved={handleCapabilitySaved}
        />
      ) : null}
    </div>
  );
}
