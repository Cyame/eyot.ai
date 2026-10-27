import { Check, LoaderCircle, RotateCcw, X } from 'lucide-react';
import { useCallback, useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { fetchRuns, retryRun, reviewRun } from '@/lib/api/collaboration';
import { resolveError } from '@/lib/apiError';
import type { CollaborationRun } from '@/lib/types';

const ACTIVE = new Set(['due', 'dispatched', 'applied']);

export function CollaborationRunDetails({
  run,
  onChanged,
}: {
  readonly run: CollaborationRun;
  readonly onChanged: () => void;
}) {
  const { t } = useTranslation();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const retryKey = useRef<string | null>(null);
  const report = run.result?.report;

  async function action(kind: 'retry' | 'accepted' | 'rejected') {
    setBusy(true);
    setError(null);
    try {
      if (kind === 'retry') {
        retryKey.current ??= crypto.randomUUID();
        await retryRun(run.id, retryKey.current);
        retryKey.current = null;
      } else await reviewRun(run.id, kind);
      onChanged();
    } catch (err) {
      setError(resolveError(t, err, 'collaboration.failed'));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="mt-2 space-y-2 rounded-md border border-line bg-surface p-3 text-xs">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span
          className={
            ['failed', 'blocked'].includes(run.status)
              ? 'font-semibold text-danger'
              : 'font-semibold text-ink'
          }
        >
          {t(`collaboration.status.${run.status}`)}
        </span>
        <span className="text-muted">{t(`collaboration.review.${run.review_status}`)}</span>
      </div>
      <p className="text-muted">{new Date(run.due_at).toLocaleString()}</p>
      {run.error_code ? (
        <p className="text-danger">
          {t(`collaboration.errors.${run.error_code}`, { defaultValue: t('collaboration.failed') })}
        </p>
      ) : null}
      {run.status === 'recorded' ? (
        <p className="text-muted">{t('collaboration.notificationOnly')}</p>
      ) : null}
      {run.result?.shared_execution ? (
        <p className="text-muted">{t('collaboration.sharedExecution')}</p>
      ) : null}
      {report?.tldr ? <p className="whitespace-pre-wrap text-ink">{report.tldr}</p> : null}
      {(['changes', 'validation', 'blockers'] as const).map((field) =>
        report?.[field]?.length ? (
          <div key={field}>
            <p className="font-medium text-muted">{t(`collaboration.${field}`)}</p>
            <ul className="list-inside list-disc text-ink">
              {report[field]?.map((text) => (
                <li key={text}>{text}</li>
              ))}
            </ul>
          </div>
        ) : null,
      )}
      {report?.content_refs?.map((ref) => (
        <p key={`${ref.scope}:${ref.path}`} className="break-all font-mono text-muted">
          {ref.path}
        </p>
      ))}
      {run.execution_id ? (
        <p className="break-all text-muted">
          {t('collaboration.execution', { id: run.execution_id })}
        </p>
      ) : null}
      {run.configuration_hash ? (
        <p className="font-mono text-muted">
          {t('collaboration.configuration', { hash: run.configuration_hash.slice(0, 8) })}
        </p>
      ) : null}
      {run.skipped_count > 0 ? (
        <p className="text-muted">
          {t(run.skipped_count_capped ? 'collaboration.skippedAtLeast' : 'collaboration.skipped', {
            count: run.skipped_count,
          })}
        </p>
      ) : null}
      {!ACTIVE.has(run.status) ? (
        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            onClick={() => void action('retry')}
            disabled={busy}
            className="inline-flex items-center gap-1 rounded border border-line-strong px-2 py-1 text-ink disabled:opacity-50"
          >
            {busy ? (
              <LoaderCircle className="size-3 animate-spin" />
            ) : (
              <RotateCcw className="size-3" />
            )}
            {t('collaboration.rerun')}
          </button>
          {run.status === 'completed' ? (
            <>
              <button
                type="button"
                onClick={() => void action('accepted')}
                disabled={busy || run.review_status === 'accepted'}
                className="inline-flex items-center gap-1 rounded border border-line-strong px-2 py-1 text-ink disabled:opacity-50"
              >
                <Check className="size-3" />
                {t('collaboration.accept')}
              </button>
              <button
                type="button"
                onClick={() => void action('rejected')}
                disabled={busy || run.review_status === 'rejected'}
                className="inline-flex items-center gap-1 rounded border border-line-strong px-2 py-1 text-ink disabled:opacity-50"
              >
                <X className="size-3" />
                {t('collaboration.reject')}
              </button>
            </>
          ) : null}
        </div>
      ) : null}
      {error ? (
        <p role="alert" className="text-danger">
          {error}
        </p>
      ) : null}
    </div>
  );
}

export function CollaborationRunHistory({
  workspaceId,
  scheduleId,
}: {
  readonly workspaceId: string;
  readonly scheduleId: string;
}) {
  const { t } = useTranslation();
  const [rows, setRows] = useState<readonly CollaborationRun[]>([]);
  const [offset, setOffset] = useState(0);
  const [total, setTotal] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const generation = useRef(0);
  const load = useCallback(async () => {
    const current = ++generation.current;
    try {
      const page = await fetchRuns(workspaceId, { schedule_id: scheduleId }, offset);
      if (current !== generation.current) return;
      setRows(page.items);
      setTotal(page.total);
      setError(null);
    } catch (err) {
      if (current === generation.current) setError(resolveError(t, err, 'collaboration.failed'));
    } finally {
      if (current === generation.current) setLoading(false);
    }
  }, [workspaceId, scheduleId, offset, t]);
  useEffect(() => {
    void load();
    const interval = window.setInterval(() => void load(), 2000);
    return () => {
      generation.current++;
      window.clearInterval(interval);
    };
  }, [load]);
  return (
    <div className="mt-3">
      {error ? (
        <p role="alert" className="text-xs text-danger">
          {error}
        </p>
      ) : null}
      {loading ? (
        <p className="text-xs text-muted">{t('common.loading')}</p>
      ) : rows.length === 0 && !error ? (
        <p className="text-xs text-muted">{t('collaboration.noRuns')}</p>
      ) : null}
      {rows.map((run) => (
        <CollaborationRunDetails
          key={run.id}
          run={run}
          onChanged={() => {
            setOffset(0);
            void load();
          }}
        />
      ))}
      {total > 20 ? (
        <div className="mt-2 flex gap-3 text-xs text-muted">
          <button
            type="button"
            disabled={offset === 0}
            onClick={() => setOffset(Math.max(0, offset - 20))}
          >
            {t('collaboration.previous')}
          </button>
          <span>{t('collaboration.runCount', { total })}</span>
          <button
            type="button"
            disabled={offset + rows.length >= total}
            onClick={() => setOffset(offset + 20)}
          >
            {t('collaboration.next')}
          </button>
        </div>
      ) : null}
    </div>
  );
}
