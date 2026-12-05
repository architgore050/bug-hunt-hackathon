import { useRef, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { api, ApiRequestError } from '../../lib/api'
import { Button, Chip, Field, Panel } from '../../ui/components'
import { StepUpGateHint } from '../../components/StepUp'

interface ImportPreview {
  ok: boolean
  fatal_error: string | null
  fatal_detail: string | null
  total_rows: number
  valid_rows: number
  invalid_rows: number
  duplicate_emails_in_file: number
  existing_accounts: number
  new_accounts: number
  current_participants: number
  projected_participants: number
  max_participants: number
  current_teams: number
  teams_to_create: number
  unknown_teams: string[]
  projected_teams: number
  max_teams: number
  per_team: Array<{ team_name: string; projected_members: number; within_cap: boolean; exists: boolean }>
  errors: Array<{ row: number; error_code: string }>
}

interface CommitResult {
  idempotent: boolean
  batch_id: string
  result: {
    total_rows: number
    accepted_rows: number
    skipped_rows: number
    created_teams: number
    rows: Array<{ row: number; status: string; error_code: string | null }>
  }
}

/**
 * ADM-GAP-03 bulk participant import: upload a normalized CSV, preview the
 * impact (non-mutating), then commit (admin + fresh step-up, all-or-nothing,
 * idempotent by file hash). The roster page invalidates its queries after a
 * successful commit via onImported.
 */
export default function BulkImportPanel({
  eventId,
  isAdmin,
  elevated,
  onImported,
}: {
  eventId: string
  isAdmin: boolean
  elevated: boolean
  onImported: () => void
}) {
  const queryClient = useQueryClient()
  const fileRef = useRef<HTMLInputElement | null>(null)
  const [file, setFile] = useState<File | null>(null)
  const [createTeams, setCreateTeams] = useState(false)
  const [preview, setPreview] = useState<ImportPreview | null>(null)
  const [commit, setCommit] = useState<CommitResult | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  function reset() {
    setFile(null)
    setPreview(null)
    setCommit(null)
    setError(null)
    if (fileRef.current) fileRef.current.value = ''
  }

  async function runPreview() {
    if (!file) return
    setBusy(true)
    setError(null)
    setCommit(null)
    try {
      const fd = new FormData()
      fd.append('file', file)
      const data = await api<ImportPreview>(
        `/v1/admin/events/${eventId}/participants/import/preview?create_teams=${createTeams}`,
        { method: 'POST', body: fd },
      )
      setPreview(data)
    } catch (e) {
      setError(e instanceof ApiRequestError ? e.describe() : 'Preview failed.')
      setPreview(null)
    } finally {
      setBusy(false)
    }
  }

  async function runCommit() {
    if (!file) return
    setBusy(true)
    setError(null)
    try {
      const fd = new FormData()
      fd.append('file', file)
      const data = await api<CommitResult>(
        `/v1/admin/events/${eventId}/participants/import/commit?create_teams=${createTeams}`,
        { method: 'POST', body: fd },
      )
      setCommit(data)
      setPreview(null)
      onImported()
      queryClient.invalidateQueries({ queryKey: ['admin-participants'] })
      queryClient.invalidateQueries({ queryKey: ['admin-teams'] })
    } catch (e) {
      setError(e instanceof ApiRequestError ? e.describe() : 'Import failed.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <Panel
      exhibit="05"
      title="Bulk import participants"
      actions={isAdmin && !elevated ? <StepUpGateHint /> : undefined}
    >
      {isAdmin ? (
        <div className="stack" style={{ gap: 12 }}>
          <p className="muted small">
            Upload a CSV with the columns <code>email,name,team_name</code> (an optional
            <code>team_size</code> column is ignored). Preview first: nothing is created until you
            confirm. Re-uploading the same file is idempotent. New accounts stay passwordless and set
            their first password at sign-in.
          </p>
          <Field label="CSV file" htmlFor="import-file">
            <input
              id="import-file"
              ref={fileRef}
              className="input"
              type="file"
              accept=".csv,text/csv"
              onChange={(e) => {
                setFile(e.target.files?.[0] ?? null)
                setPreview(null)
                setCommit(null)
              }}
            />
          </Field>
          <label className="small" style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
            <input type="checkbox" checked={createTeams} onChange={(e) => setCreateTeams(e.target.checked)} />
            <span>Create teams that do not exist yet (otherwise unknown teams block the import)</span>
          </label>
          <div className="row" style={{ gap: 8 }}>
            <Button onClick={() => void runPreview()} disabled={busy || !file || !elevated}>
              {busy ? 'Working' : 'Preview'}
            </Button>
            <Button
              variant="primary"
              onClick={() => void runCommit()}
              disabled={busy || !file || !elevated || !preview?.ok}
            >
              Commit import
            </Button>
            {(file || preview || commit) && <Button variant="ghost" onClick={reset} disabled={busy}>Clear</Button>}
          </div>

          {error && <div className="banner banner-tone-danger" role="alert">{error}</div>}

          {preview && (
            <div className="stack" style={{ gap: 8 }}>
              <div className="row" style={{ gap: 8, flexWrap: 'wrap' }}>
                <Chip tone={preview.ok ? 'ok' : 'warn'}>rows: {preview.total_rows}</Chip>
                <Chip tone="muted">valid: {preview.valid_rows}</Chip>
                <Chip tone={preview.invalid_rows ? 'warn' : 'muted'}>invalid: {preview.invalid_rows}</Chip>
                <Chip tone="muted">new accounts: {preview.new_accounts}</Chip>
                <Chip tone="muted">existing: {preview.existing_accounts}</Chip>
                <Chip tone={preview.projected_participants > preview.max_participants ? 'warn' : 'muted'}>
                  participants {preview.projected_participants}/{preview.max_participants}
                </Chip>
                <Chip tone={preview.projected_teams > preview.max_teams ? 'warn' : 'muted'}>
                  teams {preview.projected_teams}/{preview.max_teams}
                </Chip>
              </div>
              {preview.fatal_error && (
                <p className="small">
                  {preview.fatal_error}: {preview.fatal_detail}
                </p>
              )}
              {preview.unknown_teams.length > 0 && (
                <p className="small">
                  Unknown teams: {preview.unknown_teams.join(', ')}
                  {createTeams ? ' (will be created).' : ' (enable "Create teams" or add them in Setup).'}
                </p>
              )}
              {preview.errors.length > 0 && (
                <div className="table-scroll">
                  <table className="table">
                    <thead>
                      <tr>
                        <th>Row</th>
                        <th>Error</th>
                      </tr>
                    </thead>
                    <tbody>
                      {preview.errors.map((e) => (
                        <tr key={e.row}>
                          <td>{e.row}</td>
                          <td className="mono-input small">{e.error_code}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
              {preview.per_team.some((t) => !t.within_cap) && (
                <p className="small">One or more teams exceed the per-team member cap.</p>
              )}
              {!preview.ok && preview.fatal_error === null && preview.errors.length === 0 && (
                <p className="small">Resolve the capacity or unknown-team issues above, then preview again.</p>
              )}
            </div>
          )}

          {commit && (
            <div className="stack" style={{ gap: 6 }}>
              <Chip tone="ok">
                {commit.idempotent ? 'Already imported (idempotent)' : 'Import committed'}
              </Chip>
              <p className="small">
                accepted {commit.result.accepted_rows} of {commit.result.total_rows} rows, teams created:{' '}
                {commit.result.created_teams}.
              </p>
            </div>
          )}
        </div>
      ) : (
        <p className="muted small">Bulk import is restricted to administrators.</p>
      )}
    </Panel>
  )
}