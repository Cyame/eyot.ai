import { LoaderCircle, RefreshCw } from 'lucide-react';
import { useCallback, useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import {
  listRuntimeCleanups,
  listRuntimeOrphans,
  type RuntimeCleanup,
  type RuntimeOrphan,
  retryRuntimeCleanup,
  scanRuntimeOrphans,
} from '@/lib/api/lifecycle';
import { resolveError } from '@/lib/apiError';

export default function RuntimeCleanupPanel({ isAdmin }: { readonly isAdmin: boolean }) {
  const { t } = useTranslation();
  const [items, setItems] = useState<RuntimeCleanup[] | null>(null);
  const [orphans, setOrphans] = useState<RuntimeOrphan[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    setError(null);
    try {
      const result = await listRuntimeCleanups();
      setItems(result.items);
      if (isAdmin) setOrphans((await listRuntimeOrphans()).items);
    } catch (err) {
      setError(resolveError(t, err));
    }
  }, [isAdmin, t]);

  useEffect(() => {
    void load();
  }, [load]);
  const hasActive = items?.some((row) => row.status === 'pending' || row.status === 'running');
  useEffect(() => {
    if (!hasActive) return;
    const timer = setInterval(() => void load(), 5000);
    return () => clearInterval(timer);
  }, [hasActive, load]);

  async function perform(effect?: () => Promise<unknown>) {
    setBusy(true);
    setError(null);
    try {
      if (effect) await effect();
      await load();
    } catch (err) {
      setError(resolveError(t, err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section
      className="mt-6 space-y-4 rounded-lg border border-line bg-surface p-5"
      aria-labelledby="cleanup-title"
    >
      <div className="flex items-center justify-between gap-3">
        <h2 id="cleanup-title" className="text-lg font-semibold text-ink">
          {t('lifecycle.title')}
        </h2>
        <button
          type="button"
          disabled={busy}
          onClick={() => void perform()}
          className="inline-flex items-center gap-2 text-sm text-brand"
        >
          {busy ? (
            <LoaderCircle className="size-4 animate-spin" />
          ) : (
            <RefreshCw className="size-4" />
          )}
          {t('common.refresh')}
        </button>
      </div>
      <p className="text-sm text-muted">{t('lifecycle.policy')}</p>
      {error ? (
        <p role="alert" className="text-sm text-danger">
          {error}
        </p>
      ) : null}
      {items === null && error === null ? <p role="status">{t('common.loading')}</p> : null}
      {items?.length === 0 && error === null ? (
        <p className="text-sm text-muted">{t('lifecycle.empty')}</p>
      ) : null}
      {items?.map((row) => (
        <article key={row.id} className="space-y-2 rounded-md border border-line p-3 text-sm">
          <p className="break-all font-mono text-xs text-muted">{row.instance_id}</p>
          <p>
            {t(`lifecycle.status.${row.status}`)} · {t('lifecycle.attempt', { count: row.attempt })}
          </p>
          <p>{t(row.stopped_confirmed ? 'lifecycle.stopped' : 'lifecycle.unconfirmed')}</p>
          {row.error_code ? (
            <p className="text-danger">
              {t(`errors.${row.error_code}`, { defaultValue: row.error_code })}
            </p>
          ) : null}
          {row.status === 'failed' || row.status === 'blocked' ? (
            <button
              type="button"
              disabled={busy}
              className="text-brand"
              onClick={() => void perform(() => retryRuntimeCleanup(row.id))}
            >
              {t('lifecycle.retry')}
            </button>
          ) : null}
          <details>
            <summary className="cursor-pointer text-muted">{t('lifecycle.resources')}</summary>
            <p className="mt-2 text-xs text-muted">{t('lifecycle.retained')}</p>
            {row.resources === null ? (
              <p>{t('lifecycle.awaitingInventory')}</p>
            ) : (
              <ul className="mt-2 space-y-1 break-all font-mono text-xs">
                {row.resources.map((resource) => (
                  <li key={`${resource.kind}/${resource.uid}`}>
                    {resource.kind}/{resource.name} · {resource.uid}
                    {resource.retained ? ` · ${t('lifecycle.keep')}` : ''}
                  </li>
                ))}
              </ul>
            )}
          </details>
        </article>
      ))}
      {isAdmin ? (
        <div className="space-y-3 border-t border-line pt-4">
          <h3 className="font-semibold">{t('lifecycle.orphans')}</h3>
          <p className="text-sm text-muted">{t('lifecycle.orphanPolicy')}</p>
          <button
            type="button"
            disabled={busy}
            onClick={() => void perform(scanRuntimeOrphans)}
            className="text-sm text-brand"
          >
            {t('lifecycle.scan')}
          </button>
          {orphans?.length === 0 && error === null ? (
            <p className="text-sm text-muted">{t('lifecycle.noFindings')}</p>
          ) : null}
          {orphans?.map((row) => (
            <p key={row.id} className="break-all text-xs text-muted">
              {row.namespace_name} · {row.namespace_uid} ·{' '}
              {t(`lifecycle.classification.${row.classification}`, {
                defaultValue: row.classification,
              })}{' '}
              · {row.observed_at}
            </p>
          ))}
        </div>
      ) : null}
    </section>
  );
}
