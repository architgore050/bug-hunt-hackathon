// Manual scoring backup console.
//
// Event-day fallback: if the automated scoring pipeline goes badly wrong, an
// organizer switches the event to manual scoring and scores submissions by
// hand. Every write is an append-only ledger entry with a reason; corrections
// are reversals that reference the original. Backend contract:
//
//   GET/POST /v1/admin/events/{id}/scoring-mode            organizer read,
//                                                         organizer/admin + step-up write
//   GET      /v1/admin/events/{id}/manual-scoring/submissions
//   GET      /v1/admin/events/{id}/manual-scoring/submissions/{submission_id}
//   POST     /v1/admin/events/{id}/manual-scoring/entries (+ Idempotency-Key)
//   POST     /v1/admin/events/{id}/manual-scoring/entries/{entry_id}/reverse
//   GET      /v1/admin/events/{id}/manual-scoring/audit
//
// Participant content is rendered as text nodes only (never HTML).

import { useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { api, ApiRequestError } from '../../lib/api'
import type {
  ManualScoringAuditEntry,
  ManualScoringEntryResponse,
  ManualScoringReversalResponse,
  ManualScoringSubmission,
  ManualScoringSubmissionDetail,
  ScoringMode,
  ScoringModeState,
} from '../../lib/types'
import { fmtDateTime, fmtPoints } from '../../lib/format'
import {
  Chip,
  ConfirmButton,
  EmptyState,
  ErrorBanner,
  Field,
  LoadingShell,
  Panel,
  StatusChip,
} from '../../ui/components'
import { adminErrorText, needsStepUp, StepUpPanel, useStepUpWindow } from '../../components/StepUp'
import { pointsInputValid } from '../../admin/helpers'
import { useSelectedEvent } from '../../admin/SelectedEvent'

function requestError(err: unknown): string {
  return err instanceof ApiRequestError ? adminErrorText(err) : 'The request failed.'
}

function newIdempotencyKey(prefix: string): string {
  const random = globalThis.crypto?.randomUUID?.() ?? `${Date.now()}-${Math.random().toString(16).slice(2)}`
  return `${prefix}-${random}`.slice(0, 80)
}

export default function AdminManualScoring() {
  const { events, eventId, setEventId, isLoading, isError, error } = useSelectedEvent()

  return (
    <div className="stack-lg">
      <div className="admin-page-head">
        <div>
          <span className="exhibit-num">SCORING</span>
          <h1 className="display admin-page-title">Manual scoring</h1>
          <p className="muted small" style={{ marginTop: 6, maxWidth: '72ch' }}>
            Event-day backup. Switch the event to manual scoring to route report submissions to human review, then
            append awards, penalties or adjustments by hand. Every entry is immutable, attributed and reversible.
          </p>
        </div>
      </div>

      <div className="field" style={{ width: 360, maxWidth: '100%' }}>
        <label className="field-label" htmlFor="manual-scoring-event">Event</label>
        <div className="select-wrap">
          <select id="manual-scoring-event" className="select" value={eventId} onChange={(e) => setEventId(e.target.value)}>
            <option value="">Select event</option>
            {events.map((e) => (
              <option key={e.id} value={e.id}>{e.name} ({e.status})</option>
            ))}
          </select>
        </div>
      </div>
      {isLoading && <LoadingShell label="Loading events" />}
      {isError && <ErrorBanner error={error} />}
      {!isLoading && !isError && events.length === 0 && (
        <EmptyState title="No events yet" note="Create an event under live operations before scoring." />
      )}

      {eventId && (
        <>
          <ModeSection eventId={eventId} />
          <SubmissionsSection eventId={eventId} />
          <AuditSection eventId={eventId} />
        </>
      )}
    </div>
  )
}

/* ---------- scoring mode ---------- */

function ModeSection({ eventId }: { eventId: string }) {
  const queryClient = useQueryClient()
  const [stepUpUntil, setStepUpUntil] = useState<number | null>(null)
  const { nowMs, elevated } = useStepUpWindow(stepUpUntil)
  const [mode, setMode] = useState<ScoringMode | null>(null)
  const [reason, setReason] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)

  const modeQ = useQuery({
    queryKey: ['event-scoring-mode', eventId],
    queryFn: () => api<ScoringModeState>(`/v1/admin/events/${eventId}/scoring-mode`),
    refetchInterval: 15_000,
  })

  const current = modeQ.data?.scoring_mode ?? 'automated'
  const isManual = current === 'manual'
  const effectiveMode: ScoringMode = mode ?? current
  const reasonOk = reason.trim().length >= 5 && reason.trim().length <= 500

  async function apply() {
    if (!elevated) {
      setError('Confirm your password in the step-up panel before changing the scoring mode.')
      return
    }
    setBusy(true)
    setError(null)
    setNotice(null)
    try {
      const res = await api<{ ok: boolean; scoring_mode: ScoringMode; changed: boolean }>(
        `/v1/admin/events/${eventId}/scoring-mode`,
        { method: 'POST', body: { mode: effectiveMode, reason: reason.trim() } },
      )
      setNotice(
        res.changed
          ? `Scoring mode is now ${res.scoring_mode}.`
          : `Scoring mode was already ${res.scoring_mode}; nothing changed.`,
      )
      setReason('')
      await queryClient.invalidateQueries({ queryKey: ['event-scoring-mode', eventId] })
      await queryClient.invalidateQueries({ queryKey: ['admin-live', eventId] })
    } catch (err) {
      if (needsStepUp(err)) setStepUpUntil(null)
      setError(requestError(err))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Panel
      title="Scoring mode"
      actions={isManual ? <Chip tone="warn" size="lg">MANUAL SCORING ACTIVE</Chip> : <Chip tone="ok">automated</Chip>}
    >
      {modeQ.isLoading && <LoadingShell label="Loading scoring mode" />}
      {modeQ.isError && <ErrorBanner error={modeQ.error} onRetry={() => void modeQ.refetch()} />}
      {modeQ.data && (
        <>
          {isManual ? (
            <div className="banner banner-tone-warn" role="status">
              <span className="banner-title">Automated report scoring is suspended</span>
              <div className="small">
                New report submissions are parked for human review. CTF flag verification stays automated. Score
                submissions below, then switch back to automated when the pipeline is trusted again.
              </div>
            </div>
          ) : (
            <p className="muted small" style={{ marginTop: 0 }}>
              The automated pipeline scores reports. Switch to manual only when it cannot be trusted, and switch back
              once it is.
            </p>
          )}
          <p className="muted small" style={{ marginTop: 0 }}>
            {modeQ.data.manual_entry_count} manual ledger entries for this event.
            {modeQ.data.last_changed_at
              ? ` Last switch ${fmtDateTime(modeQ.data.last_changed_at)}${modeQ.data.last_reason ? `: ${modeQ.data.last_reason}` : ''}`
              : ' No manual switch recorded yet.'}
          </p>
          <StepUpPanel
            stepUpUntil={stepUpUntil}
            onStepUp={setStepUpUntil}
            nowMs={nowMs}
            note="Changing the scoring mode is a privileged operation and requires a fresh password confirmation."
          />
          {error && <div className="banner banner-tone-danger" role="alert">{error}</div>}
          {notice && <div className="banner banner-tone-ok" role="status">{notice}</div>}
          <form
            onSubmit={(e) => { e.preventDefault(); void apply() }}
            className="stack panel-2"
            style={{ gap: 12, padding: 14 }}
            aria-label="Change scoring mode"
          >
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(200px, 1fr))', gap: 12 }}>
              <Field label="Mode" htmlFor="scoring-mode" required>
                <div className="select-wrap">
                  <select
                    id="scoring-mode"
                    className="select"
                    value={effectiveMode}
                    onChange={(e) => setMode(e.target.value as ScoringMode)}
                  >
                    <option value="manual">manual - route reports to human review</option>
                    <option value="automated">automated - run the evaluator</option>
                  </select>
                </div>
              </Field>
              <Field label="Reason" htmlFor="scoring-mode-reason" required hint="Recorded permanently in the audit trail.">
                <input
                  id="scoring-mode-reason"
                  className="input"
                  minLength={5}
                  maxLength={500}
                  required
                  value={reason}
                  onChange={(e) => setReason(e.target.value)}
                />
              </Field>
            </div>
            <ConfirmButton
              label={busy ? 'Working' : 'Apply mode'}
              confirmLabel="Confirm mode change"
              variant="primary"
              disabled={busy || !elevated || !reasonOk}
              onConfirm={() => void apply()}
              title={!elevated ? 'Requires identity confirmation above' : 'Audited, event-scoped mode switch'}
            />
          </form>
        </>
      )}
    </Panel>
  )
}

/* ---------- submissions and manual entries ---------- */

const STATUS_FILTERS = ['', 'received', 'needs_review', 'in_review', 'decided', 'ledgered', 'matched_auto', 'duplicate', 'rejected_auto', 'disputed']

function SubmissionsSection({ eventId }: { eventId: string }) {
  const [status, setStatus] = useState('')
  const [selected, setSelected] = useState<string | null>(null)

  const submissionsQ = useQuery({
    queryKey: ['manual-scoring-submissions', eventId, status],
    queryFn: () => {
      const params = new URLSearchParams({ limit: '50' })
      if (status) params.set('status', status)
      return api<{ submissions: ManualScoringSubmission[]; total: number }>(
        `/v1/admin/events/${eventId}/manual-scoring/submissions?${params.toString()}`,
      )
    },
    refetchInterval: 15_000,
  })

  const rows = submissionsQ.data?.submissions ?? []

  return (
    <Panel
      title="Submissions"
      actions={
        <div className="select-wrap">
          <select className="select" aria-label="Filter submissions by status" value={status} onChange={(e) => setStatus(e.target.value)}>
            {STATUS_FILTERS.map((value) => (
              <option key={value || 'all'} value={value}>{value ? value.replaceAll('_', ' ') : 'All statuses'}</option>
            ))}
          </select>
        </div>
      }
    >
      {submissionsQ.isLoading && <LoadingShell label="Loading submissions" />}
      {submissionsQ.isError && <ErrorBanner error={submissionsQ.error} onRetry={() => void submissionsQ.refetch()} />}
      {submissionsQ.data && rows.length === 0 && (
        <EmptyState title="No submissions" note="No submission matches this event and status filter." />
      )}
      {rows.length > 0 && (
        <div className="table-scroll">
          <table className="table">
            <caption className="sr-only">Submissions available for manual scoring</caption>
            <thead>
              <tr>
                <th scope="col">Submission</th>
                <th scope="col">Team</th>
                <th scope="col">Status</th>
                <th scope="col">Matched</th>
                <th scope="col">Received</th>
                <th scope="col">Action</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row.id}>
                  <td>
                    <div style={{ fontWeight: 600 }}>{row.title}</div>
                    <div className="muted small mono" style={{ wordBreak: 'break-all' }}>{row.id}</div>
                    <div className="muted small">{row.kind.replaceAll('_', ' ')} · {row.stage_name}</div>
                  </td>
                  <td className="small">{row.team_name ?? '-'}</td>
                  <td><StatusChip value={row.status} /><div className="muted small">{row.evaluation_state}</div></td>
                  <td className="mono small">{row.matched_bug_code ?? '-'}</td>
                  <td className="mono small">{fmtDateTime(row.received_at)}</td>
                  <td>
                    <button type="button" className="btn btn-sm" onClick={() => setSelected(row.id === selected ? null : row.id)}>
                      {row.id === selected ? 'Close' : 'Inspect and score'}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {selected && <EntrySection eventId={eventId} submissionId={selected} />}
    </Panel>
  )
}

const AWARD_COMPONENTS = ['functional_test', 'code_review', 'evidence_report']

function EntrySection({ eventId, submissionId }: { eventId: string; submissionId: string }) {
  const queryClient = useQueryClient()
  const [stepUpUntil, setStepUpUntil] = useState<number | null>(null)
  const { nowMs, elevated } = useStepUpWindow(stepUpUntil)
  const [kind, setKind] = useState<'award' | 'penalty' | 'adjustment'>('award')
  const [component, setComponent] = useState('functional_test')
  const [awardUnit, setAwardUnit] = useState('')
  const [points, setPoints] = useState('')
  const [reason, setReason] = useState('')
  const [override, setOverride] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [reversalReason, setReversalReason] = useState('')

  const detailQ = useQuery({
    queryKey: ['manual-scoring-detail', eventId, submissionId],
    queryFn: () => api<ManualScoringSubmissionDetail>(
      `/v1/admin/events/${eventId}/manual-scoring/submissions/${submissionId}`,
    ),
  })

  const detail = detailQ.data
  const units = detail?.award_units ?? []
  // Frozen stage units drive the select; a stage without them takes the
  // operator's typed unit id.
  const frozenUnit = units.some((u) => u.award_unit_id === awardUnit) ? awardUnit : units[0]?.award_unit_id
  const effectiveUnit = frozenUnit ?? awardUnit
  const pointsOk = pointsInputValid(points, { min: -10000, max: 10000, requireNonZero: true })
  const reasonOk = reason.trim().length >= 5 && reason.trim().length <= 500
  const reversalReasonOk = reversalReason.trim().length >= 5 && reversalReason.trim().length <= 500

  function changeKind(next: 'award' | 'penalty' | 'adjustment') {
    setKind(next)
    setComponent(next === 'award' ? 'functional_test' : next)
    if (next !== 'award') setAwardUnit('')
  }

  async function append() {
    if (!elevated) {
      setError('Confirm your password in the step-up panel before appending a manual score.')
      return
    }
    if (!pointsOk || !reasonOk) return
    setBusy(true)
    setError(null)
    setNotice(null)
    try {
      const res = await api<ManualScoringEntryResponse>(
        `/v1/admin/events/${eventId}/manual-scoring/entries`,
        {
          method: 'POST',
          idempotencyKey: newIdempotencyKey('manual-score'),
          body: {
            submission_id: submissionId,
            award_unit_id: kind === 'award' ? effectiveUnit || null : null,
            component,
            kind,
            points: Number(points),
            reason: reason.trim(),
            override,
          },
        },
      )
      setNotice(
        `Ledger entry ${res.entry.id.slice(0, 8)} appended: ${res.entry.kind} ${fmtPoints(res.entry.points)} points` +
          (res.override_applied ? ' (cap override recorded).' : '.'),
      )
      setPoints('')
      setReason('')
      setOverride(false)
      await queryClient.invalidateQueries({ queryKey: ['manual-scoring-detail', eventId, submissionId] })
      await queryClient.invalidateQueries({ queryKey: ['manual-scoring-submissions', eventId] })
      await queryClient.invalidateQueries({ queryKey: ['event-scoring-mode', eventId] })
    } catch (err) {
      if (needsStepUp(err)) setStepUpUntil(null)
      setError(requestError(err))
    } finally {
      setBusy(false)
    }
  }

  async function reverse(entryId: string) {
    if (!elevated) {
      setError('Confirm your password in the step-up panel before reversing a score.')
      return
    }
    if (!reversalReasonOk) {
      setError('A reversal reason of 5 to 500 characters is required.')
      return
    }
    setBusy(true)
    setError(null)
    setNotice(null)
    try {
      const res = await api<ManualScoringReversalResponse>(
        `/v1/admin/events/${eventId}/manual-scoring/entries/${entryId}/reverse`,
        {
          method: 'POST',
          idempotencyKey: newIdempotencyKey('manual-reverse'),
          body: { reason: reversalReason.trim() },
        },
      )
      setNotice(
        res.already_reversed
          ? 'This entry was already reversed; the existing reversal is shown.'
          : `Reversal ${res.reversal_entry.id.slice(0, 8)} appended.` +
              (res.snapshot_refresh_queued ? ' A public snapshot refresh was queued.' : ''),
      )
      await queryClient.invalidateQueries({ queryKey: ['manual-scoring-detail', eventId, submissionId] })
      await queryClient.invalidateQueries({ queryKey: ['event-scoring-mode', eventId] })
    } catch (err) {
      if (needsStepUp(err)) setStepUpUntil(null)
      setError(requestError(err))
    } finally {
      setBusy(false)
    }
  }

  if (detailQ.isLoading) return <LoadingShell label="Loading submission" />
  if (detailQ.isError) return <ErrorBanner error={detailQ.error} onRetry={() => void detailQ.refetch()} />
  if (!detail) return null

  return (
    <div className="stack" style={{ marginTop: 14 }}>
      <div className="panel-2" style={{ padding: 14 }}>
        <span className="overline" style={{ display: 'block' }}>Participant report</span>
        <div className="small" style={{ fontWeight: 600 }}>{detail.submission.title}</div>
        <div className="muted small">
          {detail.submission.author_email ?? detail.submission.author_id} · {fmtDateTime(detail.submission.received_at)} ·
          {' '}matched bug {detail.submission.matched_bug_code ?? 'none'} · visible points {fmtPoints(detail.submission.points_visible)}
        </div>
        <pre className="mono small" style={{ whiteSpace: 'pre-wrap', marginTop: 8 }}>
          {JSON.stringify(detail.submission.payload, null, 2)}
        </pre>
      </div>

      <StepUpPanel
        stepUpUntil={stepUpUntil}
        onStepUp={setStepUpUntil}
        nowMs={nowMs}
        note="Manual scoring writes are append-only ledger entries and require a fresh password confirmation."
      />
      {error && <div className="banner banner-tone-danger" role="alert">{error}</div>}
      {notice && <div className="banner banner-tone-ok" role="status">{notice}</div>}

      <form
        onSubmit={(e) => { e.preventDefault(); void append() }}
        className="stack panel-2"
        style={{ gap: 12, padding: 14 }}
        aria-label="Append a manual score"
      >
        <span className="overline-strong">Append a manual entry</span>
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(180px, 1fr))', gap: 12 }}>
          <Field label="Kind" htmlFor="manual-kind" required hint="Awards add, penalties subtract, adjustments are signed totals.">
            <div className="select-wrap">
              <select id="manual-kind" className="select" value={kind} onChange={(e) => changeKind(e.target.value as 'award' | 'penalty' | 'adjustment')}>
                <option value="award">award</option>
                <option value="penalty">penalty</option>
                <option value="adjustment">adjustment</option>
              </select>
            </div>
          </Field>
          <Field label="Component" htmlFor="manual-component" required>
            <div className="select-wrap">
              <select
                id="manual-component"
                className="select"
                value={component}
                onChange={(e) => setComponent(e.target.value)}
              >
                {(kind === 'award' ? AWARD_COMPONENTS : [kind]).map((value) => (
                  <option key={value} value={value}>{value.replaceAll('_', ' ')}</option>
                ))}
              </select>
            </div>
          </Field>
          {kind === 'award' && (
            <Field
              label="Award unit"
              htmlFor="manual-unit"
              required
              hint={units.length ? 'Frozen stage unit mapping.' : 'Free unit id; the stage ceiling still applies.'}
            >
              {units.length ? (
                <div className="select-wrap">
                  <select id="manual-unit" className="select" value={effectiveUnit} onChange={(e) => setAwardUnit(e.target.value)}>
                    {units.map((u) => (
                      <option key={u.award_unit_id} value={u.award_unit_id}>
                        {u.award_unit_id} ({fmtPoints(u.base_points)} base)
                      </option>
                    ))}
                  </select>
                </div>
              ) : (
                <input id="manual-unit" className="input mono-input" required maxLength={80} value={awardUnit} onChange={(e) => setAwardUnit(e.target.value)} placeholder="award unit id" />
              )}
            </Field>
          )}
          <Field label="Points" htmlFor="manual-points" required hint="Award positive, penalty negative, adjustment signed.">
            <input id="manual-points" className="input mono-input" type="number" step={0.01} min={-10000} max={10000} required value={points} onChange={(e) => setPoints(e.target.value)} />
          </Field>
          <Field label="Reason" htmlFor="manual-reason" required hint="Permanent audit record; 5 to 500 characters.">
            <input id="manual-reason" className="input" minLength={5} maxLength={500} required value={reason} onChange={(e) => setReason(e.target.value)} />
          </Field>
        </div>
        <label className="small" style={{ display: 'inline-flex', gap: 8, alignItems: 'center' }}>
          <input type="checkbox" checked={override} onChange={(e) => setOverride(e.target.checked)} />
          Override the stage or unit cap (the reason must explain why)
        </label>
        <ConfirmButton
          label={busy ? 'Working' : 'Append entry'}
          confirmLabel="Confirm ledger entry"
          variant="primary"
          disabled={busy || !elevated || !pointsOk || !reasonOk || (kind === 'award' && !effectiveUnit && !awardUnit)}
          onConfirm={() => void append()}
          title={!elevated ? 'Requires identity confirmation above' : 'Appends an immutable ledger entry'}
        />
      </form>

      <div className="panel-2" style={{ padding: 14 }}>
        <span className="overline-strong" style={{ display: 'block', marginBottom: 8 }}>Ledger history</span>
        <Field label="Reversal reason" htmlFor="manual-reversal-reason" hint="Required before reversing an entry.">
          <input id="manual-reversal-reason" className="input" minLength={5} maxLength={500} value={reversalReason} onChange={(e) => setReversalReason(e.target.value)} />
        </Field>
        {detail.ledger_entries.length === 0 ? (
          <p className="muted small">No ledger entries for this submission yet.</p>
        ) : (
          <div className="table-scroll">
            <table className="table">
              <caption className="sr-only">Ledger history for this submission</caption>
              <thead>
                <tr>
                  <th scope="col">Entry</th>
                  <th scope="col">Kind</th>
                  <th scope="col">Component</th>
                  <th scope="col" className="num">Points</th>
                  <th scope="col">Reason</th>
                  <th scope="col">Created</th>
                  <th scope="col">Action</th>
                </tr>
              </thead>
              <tbody>
                {detail.ledger_entries.map((entry) => (
                  <tr key={entry.id}>
                    <td className="mono small" style={{ wordBreak: 'break-all' }}>
                      {entry.id}
                      {entry.reverses_entry_id && <div className="muted">reverses {entry.reverses_entry_id}</div>}
                    </td>
                    <td className="small">{entry.kind}</td>
                    <td className="small">{entry.component.replaceAll('_', ' ')}</td>
                    <td className="num mono">{fmtPoints(entry.points)}</td>
                    <td className="small">{entry.reason_code}{entry.note ? <div className="muted">{entry.note}</div> : null}</td>
                    <td className="mono small">{fmtDateTime(entry.created_at)}</td>
                    <td>
                      {entry.kind !== 'reversal' && !entry.reverses_entry_id && (
                        <ConfirmButton
                          label="Reverse"
                          confirmLabel="Confirm reversal"
                          disabled={busy || !elevated || !reversalReasonOk}
                          onConfirm={() => void reverse(entry.id)}
                          title={!reversalReasonOk ? 'Enter a reversal reason first' : 'Appends a linked reversal entry'}
                        />
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  )
}

/* ---------- audit trail ---------- */

function AuditSection({ eventId }: { eventId: string }) {
  const auditQ = useQuery({
    queryKey: ['manual-scoring-audit', eventId],
    queryFn: () => api<{ entries: ManualScoringAuditEntry[]; total: number }>(
      `/v1/admin/events/${eventId}/manual-scoring/audit?limit=50`,
    ),
    refetchInterval: 30_000,
  })

  const entries = auditQ.data?.entries ?? []

  return (
    <Panel title="Manual scoring audit trail">
      <p className="muted small" style={{ marginTop: 0 }}>
        Who scored what, when and why, read from the append-only audit chain. Reversals are separate rows that point at
        the entry they correct.
      </p>
      {auditQ.isLoading && <LoadingShell label="Loading audit trail" />}
      {auditQ.isError && <ErrorBanner error={auditQ.error} onRetry={() => void auditQ.refetch()} />}
      {auditQ.data && entries.length === 0 && (
        <EmptyState title="No manual scoring activity" note="Mode switches, entries and reversals appear here." />
      )}
      {entries.length > 0 && (
        <div className="table-scroll">
          <table className="table">
            <caption className="sr-only">Manual scoring audit entries</caption>
            <thead>
              <tr>
                <th scope="col" className="num">Seq</th>
                <th scope="col">When</th>
                <th scope="col">Action</th>
                <th scope="col">Actor</th>
                <th scope="col">Details</th>
              </tr>
            </thead>
            <tbody>
              {entries.map((entry) => (
                <tr key={entry.seq}>
                  <td className="num mono">{entry.seq}</td>
                  <td className="mono small">{fmtDateTime(entry.ts)}</td>
                  <td className="small">{entry.action}</td>
                  <td className="small">{entry.actor_email ?? entry.actor_id ?? '-'}</td>
                  <td className="small">
                    {typeof entry.details.reason === 'string' ? entry.details.reason : '-'}
                    {typeof entry.details.points === 'number' && <span className="mono"> ({fmtPoints(entry.details.points)})</span>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Panel>
  )
}
