import { useCallback, useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { api } from '@/lib/api';
import {
  applyUpgrade,
  type ConfigurationInstance,
  type ConfigurationUpgrade,
  configurationInstances,
  type GeneRelease,
  previewUpgrade,
  releases,
  saveUpgrade,
  type UpgradePlan,
  upgrades,
} from '@/lib/api/configuration';
import type { EntityDetail } from '@/lib/api/entities';
import { resolveError } from '@/lib/apiError';
import GeneReleaseForm from './GeneReleaseForm';

export default function ConfigurationPanel({
  entity,
  onRefresh,
}: {
  entity: EntityDetail;
  onRefresh: () => Promise<void>;
}) {
  const { t } = useTranslation();
  const [versions, setVersions] = useState<Record<string, GeneRelease[]>>({});
  const [selected, setSelected] = useState<Record<string, string>>({});
  const [plan, setPlan] = useState<UpgradePlan | null>(null);
  const [records, setRecords] = useState<ConfigurationUpgrade[]>([]);
  const [instances, setInstances] = useState<ConfigurationInstance[]>([]);
  const [requestKey, setRequestKey] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [mode, setMode] = useState(
    entity.has_knowledge == null ? 'inherit' : entity.has_knowledge.length ? 'select' : 'clear',
  );
  const [keys, setKeys] = useState((entity.has_knowledge ?? []).join('\n'));
  const refresh = useCallback(async () => {
    const [rows, bodies] = await Promise.all([
      upgrades(entity.id),
      configurationInstances(entity.id),
    ]);
    setRecords(rows.items);
    setInstances(bodies.items);
  }, [entity.id]);
  useEffect(() => {
    let alive = true;
    const load = async () => {
      try {
        const rows = await Promise.all(
          entity.ai_genes
            .filter((g) => g.id)
            .map(async (g) => [g.id as string, await releases(g.id as string)] as const),
        );
        if (alive) setVersions(Object.fromEntries(rows));
      } catch (e) {
        if (alive) setError(resolveError(t, e));
      }
    };
    void load();
    return () => {
      alive = false;
    };
  }, [entity.ai_genes, t]);
  useEffect(() => {
    const tick = () => {
      void refresh().catch((e) => setError(resolveError(t, e)));
    };
    tick();
    const timer = setInterval(tick, 3000);
    return () => clearInterval(timer);
  }, [refresh, t]);
  const run = async (fn: () => Promise<void>) => {
    setBusy(true);
    setError(null);
    try {
      await fn();
      await refresh();
    } catch (e) {
      setError(resolveError(t, e));
    } finally {
      setBusy(false);
    }
  };
  const button = 'rounded border border-line px-3 py-1.5 text-sm disabled:opacity-50';
  return (
    <section
      className="space-y-3 rounded-lg border border-line p-4"
      aria-label={t('configuration.title')}
    >
      <h3 className="text-sm font-semibold">{t('configuration.title')}</h3>
      <p className="text-xs text-muted">{t('configuration.restartHint')}</p>
      <GeneReleaseForm entity={entity} onPublished={onRefresh} />
      {entity.ai_genes.map((g) =>
        g.id ? (
          <label className="block text-sm" key={g.id}>
            {g.slug} · {g.version} · {g.content_hash?.slice(0, 8)}
            <select
              className="ml-2 rounded border border-line bg-surface p-1"
              aria-label={t('configuration.targetVersion', { name: g.slug })}
              value={selected[g.id] ?? g.version_id ?? ''}
              onChange={(e) => {
                setSelected({ ...selected, [g.id as string]: e.target.value });
                setPlan(null);
              }}
            >
              {(versions[g.id] ?? []).map((v) => (
                <option key={v.id} value={v.id}>
                  {v.version} · {v.content_hash.slice(0, 8)}
                </option>
              ))}
            </select>
          </label>
        ) : null,
      )}
      <button
        className={button}
        type="button"
        disabled={busy}
        onClick={() =>
          void run(async () => {
            setPlan(await previewUpgrade(entity.id, selected));
            setRequestKey(crypto.randomUUID());
          })
        }
      >
        {t('configuration.preview')}
      </button>
      {plan && (
        <div className="space-y-2 rounded bg-surface-muted p-3">
          <p>
            {t('configuration.impact', {
              consumers: plan.consumers.length,
              workspaces: plan.workspaces.length,
            })}
          </p>
          <p className="text-xs text-muted">{t('configuration.drainHint')}</p>
          <button
            className={button}
            type="button"
            disabled={busy}
            onClick={() =>
              void run(async () => {
                await saveUpgrade(entity.id, selected, plan, requestKey);
                setPlan(null);
              })
            }
          >
            {t('configuration.saveTarget')}
          </button>
        </div>
      )}
      <ul className="space-y-2">
        {records.map((row) => (
          <li className="rounded border border-line p-2 text-sm" key={row.id}>
            <span>
              {t(`configuration.status.${row.status}`, { defaultValue: row.status })} ·{' '}
              {t(`configuration.phase.${row.phase}`, { defaultValue: row.phase })}
            </span>
            {row.error_code && <p role="alert">{row.error_code}</p>}
            {['pending', 'blocked', 'failed'].includes(row.status) && (
              <button
                className={`${button} ml-3`}
                disabled={busy}
                type="button"
                onClick={() =>
                  void run(async () => {
                    await applyUpgrade(row.id, row.status !== 'pending');
                    await onRefresh();
                  })
                }
              >
                {t(row.status === 'pending' ? 'configuration.apply' : 'common.retry')}
              </button>
            )}
          </li>
        ))}
      </ul>
      <ul className="space-y-2 text-xs">
        {instances.map((inst) => {
          const upgrade = records.find((record) => record.plan.configuration_hashes?.[inst.id]);
          const target =
            upgrade?.plan.configuration_hashes?.[inst.id] ?? inst.runtime_config?.desired_hash;
          const status = upgrade?.status ?? inst.runtime_config?.configuration_status ?? 'pending';
          return (
            <li key={inst.id} className="rounded bg-surface-muted p-2">
              <p className="font-mono">{inst.id.slice(0, 8)}</p>
              <p>
                {t('configuration.hashes', {
                  current: inst.active_hash?.slice(0, 8) ?? t('configuration.unconfirmed'),
                  target: target?.slice(0, 8) ?? t('configuration.unconfirmed'),
                })}
              </p>
              <p>{t(`configuration.status.${status}`)}</p>
              {!!inst.runtime_config?.knowledge?.missing?.length && (
                <p>
                  {t('configuration.missing', {
                    keys: inst.runtime_config.knowledge.missing.join(', '),
                  })}
                </p>
              )}
            </li>
          );
        })}
      </ul>
      <label className="block text-sm">
        {t('configuration.knowledge')}
        <select
          className="ml-2 rounded border border-line bg-surface p-1"
          value={mode}
          onChange={(e) => setMode(e.target.value)}
        >
          {['inherit', 'clear', 'select'].map((value) => (
            <option key={value} value={value}>
              {t(`configuration.knowledgeMode.${value}`)}
            </option>
          ))}
        </select>
      </label>
      {mode === 'select' && (
        <textarea
          className="w-full rounded border border-line bg-surface p-2"
          aria-label={t('configuration.knowledgeKeys')}
          value={keys}
          onChange={(e) => setKeys(e.target.value)}
        />
      )}
      <button
        className={button}
        type="button"
        disabled={busy}
        onClick={() =>
          void run(async () => {
            await api(`/entities/${entity.id}`, {
              method: 'PATCH',
              body: JSON.stringify({
                has_knowledge:
                  mode === 'inherit'
                    ? null
                    : mode === 'clear'
                      ? []
                      : keys
                          .split(/[\n,]/)
                          .map((k) => k.trim())
                          .filter(Boolean),
              }),
            });
            setPlan(null);
            await onRefresh();
          })
        }
      >
        {t('configuration.saveKnowledge')}
      </button>
      {error && (
        <p role="alert" className="text-sm text-danger">
          {error}
        </p>
      )}
    </section>
  );
}
