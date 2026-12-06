import { useRef, useState } from 'react'
import { api, ApiRequestError } from '../../lib/api'
import { Button, Chip, Field, LoadingShell, Panel } from '../../ui/components'
import { adminErrorText, needsStepUp, StepUpGateHint, StepUpPanel, useStepUpWindow } from '../../components/StepUp'
import { useSelectedEvent } from '../../admin/SelectedEvent'

/**
 * One-time staff-driven bulk registration import from a Google Forms
 * "Responses" .xlsx export. Upload, preview (no writes), then commit
 * (atomic + safe to re-run). Organizer/admin + step-up. Server-side
 * documented in docs/DEPLOYMENT_RUNBOOK.md; CLI equivalent
 * scripts/import_registrations.py.
 */

interface MemberPreview {
  name: string
  registration_id: string
  email: string
  is_lead: boolean
  has_email: boolean
  email_is_synthetic: boolean
  status: string
  notes: string[]
}

interface TeamPreview {
  row_number: number
  proposed_name: string
  team_status: string
  declared_team_size: number | null
  declared_team_size_raw: string
  errors: string[]
  anomalies: string[]
  members: MemberPreview[]
}

interface Anomaly {
  row_number?: number
  code: string
  message: string
  team_name?: string
  member_name?: string
}

interface ImportPreview {
  can_commit: boolean
  file_sha256: string
  summary: Record<string, unknown>
  errors: Array<{ code: string; message: string }>
  anomalies: Anomaly[]
  teams: TeamPreview[]
  total_rows_scanned: number
  blank_rows_skipped: number
}

interface ImportResult {
  ok: boolean
  teams_created: unknown[]
  teams_reused: unknown[]
  participants_created: unknown[]
  participants_reused: unknown[]
  anomalies: Anomaly[]
  summary: Record<string, unknown>
}

const ACCEPT = '.xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'

export default function AdminRegistrationImport() {
  const { events, eventId, setEventId, isLoading: eventsLoading } = useSelectedEvent()
  const [file, setFile] = useState<File | null>(null)
  const [teamNameTemplate, setTeamNameTemplate] = useState('Team {n:02d} - {leader}')
  const [requireAllEmails, setRequireAllEmails] = useState(false)
  const [preview, setPreview] = useState<ImportPreview | null>(null)
  const [result, setResult] = useState<ImportResult | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [stepUpUntil, setStepUpUntil] = useState<number | null>(null)
  const { nowMs, elevated } = useStepUpWindow(stepUpUntil)
  const fileRef = useRef<HTMLInputElement>(null)

  function formData(): FormData {
    const fd = new FormData()
    if (file) fd.append('file', file)
    fd.append('team_name_template', teamNameTemplate)
    fd.append('require_all_members_have_email', requireAllEmails ? 'true' : 'false')
    return fd
  }

  async function runPreview() {
    if (!eventId || !file) {
      setError('Choose an event and a .xlsx Responses file.')
      return
    }
    setBusy(true)
    setError(null)
    setNotice(null)
    setResult(null)
    try {
      const res = await api<ImportPreview>(`/v1/admin/events/${eventId}/registration-import/preview`, {
        method: 'POST',
        body: formData(),
      })
      setPreview(res)
    } catch (err) {
      if (needsStepUp(err)) setStepUpUntil(null)
      setError(adminErrorText(err))
      setPreview(null)
    } finally {
      setBusy(false)
    }
  }

  async function runCommit() {
    if (!eventId || !file || !preview) return
    setBusy(true)
    setError(null)
    setNotice(null)
    try {
      const fd = formData()
      fd.append('expected_sha256', preview.file_sha256)
      const res = await api<ImportResult>(`/v1/admin/events/${eventId}/registration-import/commit`, {
        method: 'POST',
        body: fd,
      })
      setResult(res)
      setPreview(null)
      setNotice(
        `Imported: ${res.teams_created.length} team(s) created, ${res.participants_created.length} participant(s) created, ` +
          `${res.participants_reused.length} reused.`,
      )
      setFile(null)
      if (fileRef.current) fileRef.current.value = ''
    } catch (err) {
      if (needsStepUp(err)) setStepUpUntil(null)
      setError(err instanceof ApiRequestError ? adminErrorText(err) : 'Import failed.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <section aria-label="Bulk registration import">
      <header style={{ marginBottom: 16 }}>
        <h1>Registration import</h1>
        <p className="muted">
          One-time bulk import of event registrations from the club's Google Form &quot;Responses&quot; .xlsx export.
          One row per team; member names and registration numbers across a Solo / Duo / Trio / Quadra grid. Creates
          event teams and passwordless participant accounts. Safe to re-run.
        </p>
      </header>

      {eventsLoading && <LoadingShell label="Loading events" />}
      {error && <div className="banner banner-tone-danger" role="alert">{error}</div>}
      {notice && <div className="banner banner-tone-ok" role="status">{notice}</div>}

      <StepUpPanel
        stepUpUntil={stepUpUntil}
        onStepUp={setStepUpUntil}
        nowMs={nowMs}
        note="Bulk registration import requires a fresh password confirmation, valid for five minutes."
      />

      <Panel exhibit="01" title="Upload registration export" actions={!elevated ? <StepUpGateHint /> : undefined}>
        <div className="stack">
          <Field label="Event" htmlFor="ri-event">
            <select
              id="ri-event"
              className="select"
              value={eventId ?? ''}
              onChange={(e) => setEventId(e.target.value)}
              disabled={eventsLoading}
            >
              {events.map((ev) => (
                <option key={ev.id} value={ev.id}>{ev.name}</option>
              ))}
            </select>
          </Field>

          <Field label="Google Forms Responses .xlsx" htmlFor="ri-file" hint="Max 4 MiB.">
            <input
              id="ri-file"
              ref={fileRef}
              className="input"
              type="file"
              accept={ACCEPT}
              onChange={(e) => {
                setFile(e.target.files?.[0] ?? null)
                setPreview(null)
                setResult(null)
              }}
            />
          </Field>

          <Field label="Team name template" htmlFor="ri-template" hint="Placeholders: {n}, {leader}, {reg_no}.">
            <input
              id="ri-template"
              className="input mono-input"
              value={teamNameTemplate}
              onChange={(e) => setTeamNameTemplate(e.target.value)}
            />
          </Field>

          <label className="small" style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
            <input type="checkbox" checked={requireAllEmails} onChange={(e) => setRequireAllEmails(e.target.checked)} />
            Require every member to have an email (otherwise assign a VIT Bhopal address from name + registration number)
          </label>

          <div style={{ display: 'flex', gap: 8 }}>
            <Button variant="primary" disabled={busy || !file || !eventId} onClick={runPreview}>
              {busy ? 'Working' : 'Preview (no changes)'}
            </Button>
          </div>
        </div>
      </Panel>

      {preview && (
        <div style={{ marginTop: 16 }}><Panel exhibit="02" title="Preview">
          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', marginBottom: 12 }}>
            <Chip tone={preview.can_commit ? 'ok' : 'danger'}>{preview.can_commit ? 'ready to import' : 'blocked'}</Chip>
            <Chip tone="info">{preview.total_rows_scanned} row(s)</Chip>
            <Chip tone="info">{(preview.summary.teams_to_create as number) ?? 0} team(s) to create</Chip>
            <Chip tone="info">{(preview.summary.participants_to_create as number) ?? 0} participant(s) to create</Chip>
            <Chip tone="warn">{preview.anomalies.length} anomaly(ies)</Chip>
          </div>

          {preview.errors.length > 0 && (
            <div className="banner banner-tone-danger" role="alert" style={{ marginBottom: 12 }}>
              <strong>Blocking errors</strong>
              <ul>{preview.errors.map((e, i) => <li key={i}>{e.code}: {e.message}</li>)}</ul>
            </div>
          )}

          {preview.anomalies.length > 0 && (
            <details style={{ marginBottom: 12 }}>
              <summary className="small">Anomalies ({preview.anomalies.length})</summary>
              <ul className="small">
                {preview.anomalies.map((a, i) => (
                  <li key={i}>{a.code}{a.row_number ? ` (row ${a.row_number})` : ''}: {a.message}</li>
                ))}
              </ul>
            </details>
          )}

          <div style={{ overflowX: 'auto' }}>
            <table className="table">
              <thead>
                <tr><th>Row</th><th>Team</th><th>Members</th><th>Status</th></tr>
              </thead>
              <tbody>
                {preview.teams.map((t) => (
                  <tr key={t.row_number}>
                    <td>{t.row_number}</td>
                    <td>{t.proposed_name}</td>
                    <td className="small">
                      {t.members.map((m) => (
                        <div key={m.name + m.registration_id}>
                          {m.is_lead ? '(lead) ' : ''}{m.name} {m.registration_id ? `(${m.registration_id})` : ''}
                          {m.email_is_synthetic ? <Chip tone="warn">synthetic email</Chip> : null}
                        </div>
                      ))}
                    </td>
                    <td>{t.team_status}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div style={{ marginTop: 16 }}>
            <Button variant="primary" disabled={busy || !preview.can_commit} onClick={runCommit}>
              {busy ? 'Importing' : 'Import registrations'}
            </Button>
          </div>
        </Panel></div>
      )}

      {result && (
        <div style={{ marginTop: 16 }}><Panel exhibit="03" title="Import result">
          <p className="small">
            Teams created: {result.teams_created.length}, reused: {result.teams_reused.length}. Participants created:{' '}
            {result.participants_created.length}, reused: {result.participants_reused.length}. Anomalies:{' '}
            {result.anomalies.length}.
          </p>
        </Panel></div>
      )}
    </section>
  )
}
