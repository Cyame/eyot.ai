import { AlertCircle, CalendarClock, LoaderCircle, Pencil, Plus, Trash } from 'lucide-react';
import { useCallback, useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { api } from '@/lib/api';
import {
  createSchedule,
  deleteSchedule,
  fetchSchedules,
  updateSchedule,
} from '@/lib/api/schedules';
import { resolveError } from '@/lib/apiError';
import type { BrainstemSchedule, Entity, JsonObject, Workspace } from '@/lib/types';
import { CollaborationRunHistory } from './CollaborationRunDetails';

const CRON_FIELD_COUNT = 5;

function isFiveFieldCron(expr: string): boolean {
  return expr.trim().split(/\s+/).length === CRON_FIELD_COUNT;
}

type ScheduleFormProps = {
  readonly workspaceId: string;
  readonly editing: BrainstemSchedule | null;
  readonly onDone: (messageKey: string) => void;
  readonly onFailed: (message: string) => void;
};

function ScheduleForm({ workspaceId, editing, onDone, onFailed }: ScheduleFormProps) {
  const { t } = useTranslation();
  const [name, setName] = useState(editing?.name ?? '');
  const [cronExpr, setCronExpr] = useState(editing?.cron_expr ?? '');
  const [taskText, setTaskText] = useState(String(editing?.action_payload?.text ?? ''));
  const [zone, setZone] = useState(editing?.timezone ?? 'Asia/Shanghai');
  const [targetId, setTargetId] = useState(editing?.target_entity_id ?? '');
  const [mode, setMode] = useState(String(editing?.action_payload?.delivery_mode ?? 'wake'));
  const [entities, setEntities] = useState<readonly Entity[]>([]);
  const [enabled, setEnabled] = useState(editing?.enabled ?? true);
  const [formError, setFormError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    let active = true;
    async function targets() {
      try {
        const workspace = await api<Workspace>(`/workspaces/${encodeURIComponent(workspaceId)}`);
        const page = await api<{ items: readonly Entity[] }>(
          `/entities?namespace_id=${encodeURIComponent(workspace.namespace_id)}&limit=200`,
        );
        if (active) setEntities(page.items);
      } catch (error) {
        if (active) setFormError(resolveError(t, error, 'schedules.failed'));
      }
    }
    void targets();
    return () => {
      active = false;
    };
  }, [workspaceId, t]);

  async function handleSubmit() {
    const trimmedName = name.trim();
    const trimmedCron = cronExpr.trim();
    if (trimmedName.length === 0) {
      setFormError(t('schedules.nameRequired'));
      return;
    }
    if (!isFiveFieldCron(trimmedCron)) {
      setFormError(t('schedules.cronInvalid'));
      return;
    }
    if (!targetId || !taskText.trim()) {
      setFormError(t('collaboration.targetAndTextRequired'));
      return;
    }
    try {
      new Intl.DateTimeFormat('en', { timeZone: zone });
    } catch {
      setFormError(t('collaboration.timezoneInvalid'));
      return;
    }
    const actionPayload: JsonObject = {
      text: taskText.trim(),
      delivery_mode: mode,
      content_refs: editing?.action_payload?.content_refs ?? [],
    };
    setFormError(null);
    setSubmitting(true);
    try {
      if (editing !== null) {
        await updateSchedule(workspaceId, editing.id, {
          name: trimmedName,
          cron_expr: trimmedCron,
          timezone: zone,
          target_entity_id: targetId,
          action_payload: actionPayload,
          enabled,
        });
        onDone('schedules.saved');
      } else {
        await createSchedule(workspaceId, {
          name: trimmedName,
          cron_expr: trimmedCron,
          timezone: zone,
          target_entity_id: targetId,
          action_payload: actionPayload,
          enabled,
        });
        onDone('schedules.created');
      }
    } catch (error) {
      onFailed(resolveError(t, error, 'schedules.failed'));
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <form
      className="mt-4 space-y-3"
      onSubmit={(event) => {
        event.preventDefault();
        void handleSubmit();
      }}
    >
      <div className="grid gap-3 sm:grid-cols-2">
        <label className="block text-xs font-semibold uppercase tracking-wide text-muted">
          {t('schedules.fieldName')}
          <input
            value={name}
            onChange={(event) => setName(event.target.value)}
            placeholder={t('schedules.namePlaceholder')}
            disabled={submitting}
            className="mt-1.5 w-full rounded-lg border border-line-strong px-3 py-2 text-sm"
          />
        </label>
        <label className="block text-xs font-semibold uppercase tracking-wide text-muted">
          {t('schedules.fieldCron')}
          <input
            value={cronExpr}
            onChange={(event) => setCronExpr(event.target.value)}
            placeholder={t('schedules.cronPlaceholder')}
            disabled={submitting}
            className="mt-1.5 w-full rounded-lg border border-line-strong px-3 py-2 font-mono text-sm"
          />
        </label>
      </div>
      <div className="grid gap-3 sm:grid-cols-2">
        <label className="block text-xs font-semibold text-muted">
          {t('collaboration.target')}
          <select
            value={targetId}
            onChange={(event) => setTargetId(event.target.value)}
            disabled={submitting}
            className="mt-1.5 w-full rounded-lg border border-line-strong bg-surface px-3 py-2 text-sm"
          >
            <option value="">{t('collaboration.chooseTarget')}</option>
            {entities.map((entity) => (
              <option key={entity.id} value={entity.id}>
                {entity.name} (@{entity.slug})
              </option>
            ))}
          </select>
        </label>
        <label className="block text-xs font-semibold text-muted">
          {t('collaboration.timezone')}
          <input
            value={zone}
            onChange={(event) => setZone(event.target.value)}
            disabled={submitting}
            className="mt-1.5 w-full rounded-lg border border-line-strong px-3 py-2 text-sm"
          />
        </label>
      </div>
      <label className="block text-xs font-semibold text-muted">
        {t('collaboration.taskText')}
        <textarea
          value={taskText}
          onChange={(event) => setTaskText(event.target.value)}
          disabled={submitting}
          rows={3}
          className="mt-1.5 w-full rounded-lg border border-line-strong px-3 py-2 font-mono text-xs"
        />
      </label>
      <label className="block text-xs font-semibold text-muted">
        {t('collaboration.deliveryMode')}
        <select
          value={mode}
          onChange={(event) => setMode(event.target.value)}
          disabled={submitting}
          className="mt-1.5 w-full rounded-lg border border-line-strong bg-surface px-3 py-2 text-sm"
        >
          {['wake', 'notify', 'soft_inject'].map((value) => (
            <option key={value} value={value}>
              {t(`collaboration.modes.${value}`)}
            </option>
          ))}
        </select>
      </label>
      <p className="text-xs text-muted">{t('collaboration.schedulePolicy')}</p>
      <label className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wide text-muted">
        <input
          type="checkbox"
          checked={enabled}
          onChange={(event) => setEnabled(event.target.checked)}
          disabled={submitting}
          className="size-3.5 rounded border-line-strong text-brand"
        />
        {t('schedules.fieldEnabled')}
      </label>
      {formError !== null ? (
        <p role="alert" className="rounded-md bg-danger-soft px-3 py-2 text-xs text-danger">
          {formError}
        </p>
      ) : null}
      <div className="flex gap-2">
        <button
          type="submit"
          disabled={submitting}
          className="inline-flex items-center gap-1.5 rounded-lg bg-brand px-3 py-1.5 text-xs font-semibold text-brand-fg hover:bg-brand-hover disabled:opacity-60"
        >
          {submitting ? (
            <LoaderCircle className="size-3.5 animate-spin" aria-hidden="true" />
          ) : null}
          {editing !== null ? t('schedules.save') : t('schedules.create')}
        </button>
        <button
          type="button"
          onClick={() => {
            setName('');
            setCronExpr('');
            setTaskText('');
            setEnabled(true);
            setFormError(null);
            onDone('');
          }}
          disabled={submitting}
          className="inline-flex items-center gap-1.5 rounded-lg border border-line-strong bg-surface px-3 py-1.5 text-xs font-semibold text-ink hover:bg-surface-muted disabled:opacity-60"
        >
          {t('common.cancel')}
        </button>
      </div>
    </form>
  );
}

function formatRunAt(value: string | null, fallback: string): string {
  if (value === null) return fallback;
  return new Date(value).toLocaleString();
}

export default function SchedulesPanel({ workspaceId }: { readonly workspaceId: string }) {
  const { t } = useTranslation();
  const [items, setItems] = useState<readonly BrainstemSchedule[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [formOpen, setFormOpen] = useState(false);
  const [editing, setEditing] = useState<BrainstemSchedule | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<string | null>(null);
  const [historyId, setHistoryId] = useState<string | null>(null);
  const generation = useRef(0);

  const load = useCallback(
    async (quiet = false) => {
      const current = ++generation.current;
      if (!quiet) setLoading(true);
      setError(null);
      try {
        const page = await fetchSchedules(workspaceId);
        if (current !== generation.current) return;
        setItems(page.items);
        setTotal(page.total);
      } catch (err) {
        if (current === generation.current) setError(resolveError(t, err));
      } finally {
        if (current === generation.current) setLoading(false);
      }
    },
    [t, workspaceId],
  );

  useEffect(() => {
    void load();
    const timer = window.setInterval(() => void load(true), 5000);
    return () => {
      generation.current++;
      window.clearInterval(timer);
    };
  }, [load]);

  const handleFormDone = useCallback(
    (messageKey: string) => {
      setFormOpen(false);
      setEditing(null);
      setFeedback(messageKey.length > 0 ? t(messageKey) : null);
      void load();
    },
    [load, t],
  );

  const handleFormFailed = useCallback((message: string) => {
    setError(message);
  }, []);

  const handleDelete = useCallback(
    async (schedule: BrainstemSchedule) => {
      const ok = window.confirm(t('schedules.deleteConfirm', { name: schedule.name }));
      if (!ok) return;
      setBusyId(schedule.id);
      setError(null);
      try {
        await deleteSchedule(workspaceId, schedule.id);
        setEditing(null);
        setFormOpen(false);
        void load();
      } catch (err) {
        setError(resolveError(t, err, 'schedules.failed'));
      } finally {
        setBusyId(null);
      }
    },
    [load, t, workspaceId],
  );

  const handleToggleEnabled = useCallback(
    async (schedule: BrainstemSchedule) => {
      setBusyId(schedule.id);
      setError(null);
      try {
        await updateSchedule(workspaceId, schedule.id, { enabled: !schedule.enabled });
        void load();
      } catch (err) {
        setError(resolveError(t, err, 'schedules.failed'));
      } finally {
        setBusyId(null);
      }
    },
    [load, t, workspaceId],
  );

  return (
    <div className="space-y-4">
      <article className="rounded-lg border border-line bg-surface p-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-sm font-semibold text-ink">{t('schedules.title')}</h2>
          {!formOpen ? (
            <button
              type="button"
              onClick={() => {
                setEditing(null);
                setFormOpen(true);
              }}
              className="inline-flex items-center gap-1.5 rounded-lg bg-brand px-2.5 py-1.5 text-xs font-semibold text-brand-fg hover:bg-brand-hover"
            >
              <Plus className="size-3.5" aria-hidden="true" />
              {t('schedules.createTitle')}
            </button>
          ) : null}
        </div>

        {formOpen ? (
          <ScheduleForm
            key={editing?.id ?? 'new'}
            workspaceId={workspaceId}
            editing={editing}
            onDone={handleFormDone}
            onFailed={handleFormFailed}
          />
        ) : null}

        {feedback !== null ? (
          <p
            role="status"
            className="mt-3 rounded-md bg-emerald-50 px-3 py-2 text-xs text-emerald-700"
          >
            {feedback}
          </p>
        ) : null}

        {error !== null ? (
          <p
            role="alert"
            className="mt-3 flex items-center gap-2 rounded-md bg-danger-soft px-3 py-2 text-xs text-danger"
          >
            <AlertCircle className="size-3.5 shrink-0" aria-hidden="true" />
            {error}
          </p>
        ) : null}

        {loading ? (
          <p className="mt-3 flex items-center gap-2 text-sm text-muted">
            <LoaderCircle className="size-4 animate-spin" aria-hidden="true" />
            {t('common.loading')}
          </p>
        ) : items.length === 0 ? (
          <p className="mt-3 text-sm text-muted">{t('schedules.empty')}</p>
        ) : (
          <>
            <ul className="mt-3 space-y-2">
              {items.map((schedule) => (
                <li
                  key={schedule.id}
                  className="rounded-md border border-line-subtle bg-surface-muted px-3 py-2"
                >
                  <div className="flex flex-wrap items-center gap-3">
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <p className="truncate font-mono text-xs font-semibold text-ink">
                          {schedule.name}
                        </p>
                        <span className="inline-flex items-center gap-1 rounded-full border border-line bg-surface px-2 py-0.5 text-xs">
                          <span
                            aria-hidden="true"
                            className={`size-1.5 rounded-full ${schedule.enabled ? 'bg-success' : 'bg-muted-subtle'}`}
                          />
                          {schedule.enabled ? t('schedules.enabled') : t('schedules.disabled')}
                        </span>
                      </div>
                      <p className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-0.5 font-mono text-xs text-muted">
                        <span>{schedule.cron_expr}</span>
                        <span>{schedule.timezone ?? 'UTC'}</span>
                        <span className="flex items-center gap-1">
                          <CalendarClock className="size-3.5" aria-hidden="true" />
                          {t('schedules.lastRunAt')}:{' '}
                          {formatRunAt(schedule.last_run_at, t('schedules.never'))}
                        </span>
                        <span className="flex items-center gap-1">
                          {t('schedules.nextRunAt')}:{' '}
                          {formatRunAt(schedule.next_run_at, t('schedules.never'))}
                        </span>
                      </p>
                    </div>
                    <div className="flex shrink-0 items-center gap-1.5">
                      <button
                        type="button"
                        onClick={() => void handleToggleEnabled(schedule)}
                        disabled={busyId !== null}
                        aria-label={t('schedules.fieldEnabled')}
                        className="inline-flex items-center gap-1.5 rounded-md border border-line-strong bg-surface px-2 py-1 text-xs font-medium text-ink hover:bg-surface-muted disabled:opacity-60"
                      >
                        <span
                          aria-hidden="true"
                          className={`relative inline-flex h-4 w-7 items-center rounded-full transition-colors ${
                            schedule.enabled ? 'bg-success' : 'bg-surface-muted'
                          }`}
                        >
                          <span
                            aria-hidden="true"
                            className={`inline-block size-3 transform rounded-full bg-surface transition-transform ${
                              schedule.enabled ? 'translate-x-3.5' : 'translate-x-0.5'
                            }`}
                          />
                        </span>
                      </button>
                      <button
                        type="button"
                        onClick={() => {
                          setEditing(schedule);
                          setFormOpen(true);
                          setFeedback(null);
                        }}
                        disabled={busyId !== null}
                        aria-label={t('schedules.edit')}
                        className="inline-flex items-center gap-1 rounded-md px-2 py-1 text-xs font-medium text-muted hover:bg-surface-muted disabled:opacity-60"
                      >
                        <Pencil className="size-3.5" aria-hidden="true" />
                      </button>
                      <button
                        type="button"
                        onClick={() => void handleDelete(schedule)}
                        disabled={busyId !== null}
                        aria-label={t('schedules.delete')}
                        className="inline-flex items-center gap-1 rounded-md px-2 py-1 text-xs font-medium text-danger hover:bg-danger-soft disabled:opacity-60"
                      >
                        <Trash className="size-3.5" aria-hidden="true" />
                      </button>
                    </div>
                  </div>
                  {schedule.last_error_code ? (
                    <p className="mt-2 text-xs text-danger">
                      {t(`collaboration.errors.${schedule.last_error_code}`, {
                        defaultValue: t('collaboration.failed'),
                      })}
                    </p>
                  ) : null}
                  {(schedule.skipped_count ?? 0) > 0 ? (
                    <p className="mt-2 text-xs text-muted">
                      {t('collaboration.skipped', { count: schedule.skipped_count })}
                    </p>
                  ) : null}
                  <button
                    type="button"
                    onClick={() => setHistoryId(historyId === schedule.id ? null : schedule.id)}
                    className="mt-2 text-xs font-medium text-brand"
                  >
                    {t('collaboration.history')}
                  </button>
                  {historyId === schedule.id ? (
                    <CollaborationRunHistory workspaceId={workspaceId} scheduleId={schedule.id} />
                  ) : null}
                </li>
              ))}
            </ul>
            <p className="mt-3 text-xs text-muted-subtle">{t('schedules.count', { total })}</p>
          </>
        )}
      </article>
    </div>
  );
}
