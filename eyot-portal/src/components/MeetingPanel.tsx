import {
  AlertCircle,
  CalendarDays,
  LoaderCircle,
  Play,
  Square,
  Users,
  XCircle,
} from 'lucide-react';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { api } from '@/lib/api';
import {
  cancelMeeting,
  createMeeting,
  endMeeting,
  fetchMeetings,
  reviewMeeting,
  startMeeting,
} from '@/lib/api/meetings';
import { resolveError } from '@/lib/apiError';
import type { Meeting, MeetingStatus, Membership } from '@/lib/types';
import { CollaborationRunDetails } from './CollaborationRunDetails';

const MEETING_STATUS_BADGE: Readonly<Record<MeetingStatus, string>> = {
  scheduled: 'border-brand/30 bg-brand-soft text-brand',
  active: 'border-emerald-200 bg-emerald-50 text-emerald-700',
  ended: 'border-line bg-surface-muted text-muted',
  cancelled: 'border-danger/30 bg-danger-soft text-danger',
};

const ACTIONABLE_STATUSES: Readonly<Record<MeetingStatus, 'start' | 'end' | 'cancel' | null>> = {
  scheduled: 'start',
  active: 'end',
  ended: null,
  cancelled: null,
};

function toDatetimeLocalValue(date: Date): string {
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

function membershipLabel(m: Membership): string {
  return (
    m.nickname?.trim() ||
    m.username?.trim() ||
    m.entity_name?.trim() ||
    m.entity_slug?.trim() ||
    m.id
  );
}

export default function MeetingPanel({ workspaceId }: { readonly workspaceId: string }) {
  const { t } = useTranslation();
  const [meetings, setMeetings] = useState<readonly Meeting[]>([]);
  const [memberships, setMemberships] = useState<readonly Membership[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [createOpen, setCreateOpen] = useState(false);
  const [title, setTitle] = useState('');
  const [agenda, setAgenda] = useState('');
  const [scheduledAt, setScheduledAt] = useState(() =>
    toDatetimeLocalValue(new Date(Date.now() + 60 * 60 * 1000)),
  );
  const [participantIds, setParticipantIds] = useState<ReadonlySet<string>>(new Set());
  const [creating, setCreating] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const generation = useRef(0);

  const load = useCallback(
    async (quiet = false) => {
      const current = ++generation.current;
      if (!quiet) setLoading(true);
      setError(null);
      try {
        const [meetingPage, membershipPage] = await Promise.all([
          fetchMeetings(workspaceId),
          api<{ readonly items: readonly Membership[]; readonly total: number }>(
            `/messaging/memberships?workspace_id=${encodeURIComponent(workspaceId)}`,
          ),
        ]);
        if (current !== generation.current) return;
        setMeetings(meetingPage.items);
        setTotal(meetingPage.total);
        setMemberships(membershipPage.items);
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
    const timer = window.setInterval(() => void load(true), 2000);
    return () => {
      generation.current++;
      window.clearInterval(timer);
    };
  }, [load]);

  const membershipById = useMemo(() => {
    const map = new Map<string, Membership>();
    for (const m of memberships) map.set(m.id, m);
    return map;
  }, [memberships]);

  const applyMeeting = useCallback((next: Meeting) => {
    setMeetings((prev) => {
      const exists = prev.some((m) => m.id === next.id);
      if (exists) return prev.map((m) => (m.id === next.id ? next : m));
      return [next, ...prev];
    });
  }, []);

  const handleCreate = useCallback(async () => {
    const trimmedTitle = title.trim();
    if (trimmedTitle.length === 0) {
      setFormError(t('meetings.titleRequired'));
      return;
    }
    if (scheduledAt.length === 0) {
      setFormError(t('meetings.scheduledAtRequired'));
      return;
    }
    setCreating(true);
    setFormError(null);
    try {
      const meeting = await createMeeting({
        workspace_id: workspaceId,
        title: trimmedTitle,
        agenda: agenda.trim().length > 0 ? agenda.trim() : null,
        scheduled_at: new Date(scheduledAt).toISOString(),
        participant_membership_ids: [...participantIds],
      });
      applyMeeting(meeting);
      setCreateOpen(false);
      setTitle('');
      setAgenda('');
      setParticipantIds(new Set());
      setScheduledAt(toDatetimeLocalValue(new Date(Date.now() + 60 * 60 * 1000)));
    } catch (err) {
      setFormError(resolveError(t, err, 'meetings.failed'));
    } finally {
      setCreating(false);
    }
  }, [agenda, applyMeeting, participantIds, scheduledAt, t, title, workspaceId]);

  const runAction = useCallback(
    async (meeting: Meeting, action: 'start' | 'end' | 'cancel') => {
      const confirmKey =
        action === 'start'
          ? t('meetings.startConfirm', { title: meeting.title })
          : action === 'end'
            ? t('meetings.endConfirm', { title: meeting.title })
            : t('meetings.cancelConfirm', { title: meeting.title });
      if (!window.confirm(confirmKey)) return;
      setBusyId(meeting.id);
      setError(null);
      try {
        const runner =
          action === 'start' ? startMeeting : action === 'end' ? endMeeting : cancelMeeting;
        const next = await runner(meeting.id);
        applyMeeting(next);
        await load();
      } catch (err) {
        setError(resolveError(t, err, 'meetings.failed'));
      } finally {
        setBusyId(null);
      }
    },
    [applyMeeting, load, t],
  );

  const toggleParticipant = useCallback((membershipId: string) => {
    setParticipantIds((prev) => {
      const next = new Set(prev);
      if (next.has(membershipId)) {
        next.delete(membershipId);
      } else {
        next.add(membershipId);
      }
      return next;
    });
  }, []);

  return (
    <div className="h-full space-y-4 overflow-y-auto p-6">
      <article className="rounded-lg border border-line bg-surface p-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-sm font-semibold text-ink">{t('meetings.title')}</h2>
          {!createOpen ? (
            <button
              type="button"
              onClick={() => setCreateOpen(true)}
              className="inline-flex items-center gap-1.5 rounded-lg bg-brand px-2.5 py-1.5 text-xs font-semibold text-brand-fg hover:bg-brand-hover"
            >
              <CalendarDays className="size-3.5" aria-hidden="true" />
              {t('meetings.createTitle')}
            </button>
          ) : null}
        </div>
        <p className="mt-2 text-xs text-muted">{t('collaboration.meetingPolicy')}</p>

        {createOpen ? (
          <form
            className="mt-4 space-y-3"
            onSubmit={(event) => {
              event.preventDefault();
              void handleCreate();
            }}
          >
            <div className="grid gap-3 sm:grid-cols-2">
              <label className="block text-xs font-semibold uppercase tracking-wide text-muted">
                {t('meetings.fieldTitle')}
                <input
                  value={title}
                  onChange={(event) => setTitle(event.target.value)}
                  placeholder={t('meetings.titlePlaceholder')}
                  disabled={creating}
                  className="mt-1.5 w-full rounded-lg border border-line-strong px-3 py-2 text-sm"
                />
              </label>
              <label className="block text-xs font-semibold uppercase tracking-wide text-muted">
                {t('meetings.fieldScheduledAt')}
                <input
                  type="datetime-local"
                  value={scheduledAt}
                  onChange={(event) => setScheduledAt(event.target.value)}
                  disabled={creating}
                  className="mt-1.5 w-full rounded-lg border border-line-strong px-3 py-2 text-sm"
                />
              </label>
            </div>
            <label className="block text-xs font-semibold uppercase tracking-wide text-muted">
              {t('meetings.fieldAgenda')}
              <textarea
                value={agenda}
                onChange={(event) => setAgenda(event.target.value)}
                placeholder={t('meetings.agendaPlaceholder')}
                disabled={creating}
                rows={3}
                className="mt-1.5 w-full rounded-lg border border-line-strong px-3 py-2 text-sm"
              />
            </label>
            <fieldset className="block text-xs font-semibold uppercase tracking-wide text-muted">
              <legend>
                {t('meetings.fieldParticipants')}
                <span className="ml-2 font-normal normal-case text-muted">
                  {t('meetings.participantsSelected', { count: participantIds.size })}
                </span>
              </legend>
              <div className="mt-1.5 max-h-40 space-y-1 overflow-y-auto rounded-lg border border-line px-3 py-2">
                {memberships.length === 0 ? (
                  <p className="py-1 text-xs font-normal normal-case text-muted">
                    {t('meetings.noParticipants')}
                  </p>
                ) : (
                  memberships.map((m) => (
                    <label
                      key={m.id}
                      className="flex items-center gap-2 py-0.5 text-xs font-normal normal-case text-ink"
                    >
                      <input
                        type="checkbox"
                        checked={participantIds.has(m.id)}
                        onChange={() => toggleParticipant(m.id)}
                        disabled={creating}
                        className="size-3.5 rounded border-line-strong text-brand"
                      />
                      <span className="min-w-0 truncate">{membershipLabel(m)}</span>
                    </label>
                  ))
                )}
              </div>
            </fieldset>
            {formError !== null ? (
              <p role="alert" className="rounded-md bg-danger-soft px-3 py-2 text-xs text-danger">
                {formError}
              </p>
            ) : null}
            <div className="flex gap-2">
              <button
                type="submit"
                disabled={creating}
                className="inline-flex items-center gap-1.5 rounded-lg bg-brand px-3 py-1.5 text-xs font-semibold text-brand-fg hover:bg-brand-hover disabled:opacity-60"
              >
                {creating ? (
                  <LoaderCircle className="size-3.5 animate-spin" aria-hidden="true" />
                ) : null}
                {t('meetings.create')}
              </button>
              <button
                type="button"
                onClick={() => {
                  setCreateOpen(false);
                  setFormError(null);
                }}
                disabled={creating}
                className="inline-flex items-center gap-1.5 rounded-lg border border-line-strong bg-surface px-3 py-1.5 text-xs font-semibold text-ink hover:bg-surface-muted disabled:opacity-60"
              >
                {t('common.cancel')}
              </button>
            </div>
          </form>
        ) : null}
      </article>

      {error !== null ? (
        <p
          role="alert"
          className="flex items-center gap-2 rounded-md bg-danger-soft px-3 py-2 text-xs text-danger"
        >
          <AlertCircle className="size-3.5 shrink-0" aria-hidden="true" />
          {error}
        </p>
      ) : null}

      {loading ? (
        <p className="flex items-center gap-2 text-sm text-muted">
          <LoaderCircle className="size-4 animate-spin" aria-hidden="true" />
          {t('common.loading')}
        </p>
      ) : meetings.length === 0 ? (
        <div className="rounded-lg border border-dashed border-line bg-surface p-6 text-center">
          <CalendarDays className="mx-auto size-8 text-muted-subtle" aria-hidden="true" />
          <h3 className="mt-3 text-sm font-semibold text-ink">{t('meetings.empty')}</h3>
          <p className="mt-1 text-sm text-muted">{t('meetings.emptyDetail')}</p>
        </div>
      ) : (
        <article className="rounded-lg border border-line bg-surface p-4">
          <ul className="space-y-3">
            {meetings.map((meeting) => {
              const primaryAction = ACTIONABLE_STATUSES[meeting.status];
              return (
                <li
                  key={meeting.id}
                  className="rounded-lg border border-line-subtle bg-surface-muted px-3 py-3"
                >
                  <div className="flex flex-wrap items-start gap-2">
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <p className="truncate text-sm font-semibold text-ink">{meeting.title}</p>
                        <span
                          className={`inline-flex shrink-0 items-center rounded-full border px-2 py-0.5 text-xs font-medium ${MEETING_STATUS_BADGE[meeting.status]}`}
                        >
                          {t(`meetings.statuses.${meeting.status}`)}
                        </span>
                      </div>
                      <p className="mt-1 text-xs text-muted">
                        {t('meetings.scheduledAtLabel')}:{' '}
                        {new Date(meeting.scheduled_at).toLocaleString()}
                        {meeting.ended_at !== null
                          ? ` · ${t('meetings.endedAtLabel')}: ${new Date(meeting.ended_at).toLocaleString()}`
                          : ''}
                      </p>
                      {meeting.agenda !== null && meeting.agenda.length > 0 ? (
                        <p className="mt-1 whitespace-pre-wrap text-xs text-muted">
                          {meeting.agenda}
                        </p>
                      ) : null}
                      <p className="mt-1 flex items-center gap-1 text-xs text-muted">
                        <Users className="size-3.5 shrink-0" aria-hidden="true" />
                        {(meeting.participants ?? []).length > 0
                          ? t('meetings.participantsCount', {
                              count: (meeting.participants ?? []).length,
                            })
                          : t('meetings.noParticipants')}
                        {(meeting.participants ?? []).length > 0 ? (
                          <span className="truncate">
                            :{' '}
                            {(meeting.participants ?? [])
                              .map((p) => {
                                const member = membershipById.get(p.membership_id);
                                return member !== undefined
                                  ? membershipLabel(member)
                                  : t('meetings.unknownParticipant');
                              })
                              .join(', ')}
                          </span>
                        ) : null}
                      </p>
                      <p className="mt-2 text-xs font-medium text-ink">
                        {t('collaboration.meetingExecution', {
                          status: t(
                            `collaboration.status.${meeting.execution_status ?? 'not_started'}`,
                          ),
                        })}
                        {' · '}
                        {t(`collaboration.review.${meeting.review_status ?? 'unreviewed'}`)}
                      </p>
                    </div>
                    <div className="flex shrink-0 gap-1.5">
                      {primaryAction !== null ? (
                        <button
                          type="button"
                          onClick={() => void runAction(meeting, primaryAction)}
                          disabled={busyId !== null}
                          className={`inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-xs font-semibold disabled:opacity-60 ${
                            primaryAction === 'start'
                              ? 'bg-emerald-600 text-white hover:bg-success'
                              : 'bg-brand text-brand-fg hover:bg-brand-hover'
                          }`}
                        >
                          {busyId === meeting.id ? (
                            <LoaderCircle className="size-3.5 animate-spin" aria-hidden="true" />
                          ) : primaryAction === 'start' ? (
                            <Play className="size-3.5" aria-hidden="true" />
                          ) : (
                            <Square className="size-3.5" aria-hidden="true" />
                          )}
                          {t(primaryAction === 'start' ? 'meetings.start' : 'meetings.end')}
                        </button>
                      ) : null}
                      {meeting.status === 'scheduled' || meeting.status === 'active' ? (
                        <button
                          type="button"
                          onClick={() => void runAction(meeting, 'cancel')}
                          disabled={busyId !== null}
                          className="inline-flex items-center gap-1.5 rounded-lg border border-danger/30 bg-surface px-2.5 py-1.5 text-xs font-medium text-danger hover:bg-danger-soft disabled:opacity-60"
                        >
                          <XCircle className="size-3.5" aria-hidden="true" />
                          {t('meetings.cancel')}
                        </button>
                      ) : null}
                      {meeting.status === 'ended' ? (
                        <div className="flex gap-1.5">
                          {(['accepted', 'rejected'] as const).map((status) => (
                            <button
                              key={status}
                              type="button"
                              disabled={
                                busyId !== null ||
                                meeting.review_status === status ||
                                (status === 'accepted' && meeting.execution_status !== 'completed')
                              }
                              onClick={() => {
                                setBusyId(meeting.id);
                                void reviewMeeting(meeting.id, status)
                                  .then(applyMeeting)
                                  .catch((err) => setError(resolveError(t, err, 'meetings.failed')))
                                  .finally(() => setBusyId(null));
                              }}
                              className="rounded border border-line-strong px-2 py-1 text-xs text-ink disabled:opacity-50"
                            >
                              {t(
                                status === 'accepted'
                                  ? 'collaboration.accept'
                                  : 'collaboration.reject',
                              )}
                            </button>
                          ))}
                        </div>
                      ) : null}
                    </div>
                  </div>
                  {(meeting.participants ?? []).map((participant) =>
                    participant.run ? (
                      <div key={participant.id} className="mt-3">
                        <p className="text-xs font-medium text-muted">
                          {membershipById.has(participant.membership_id)
                            ? membershipLabel(
                                membershipById.get(participant.membership_id) as Membership,
                              )
                            : t('meetings.unknownParticipant')}
                        </p>
                        <CollaborationRunDetails
                          run={participant.run}
                          onChanged={() => {
                            void load(true);
                          }}
                        />
                      </div>
                    ) : null,
                  )}
                </li>
              );
            })}
          </ul>
          <p className="mt-3 text-xs text-muted-subtle">{t('meetings.count', { total })}</p>
        </article>
      )}
    </div>
  );
}
