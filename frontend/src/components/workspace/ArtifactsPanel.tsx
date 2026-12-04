// Participant artifact management surface (Levels 3-4, REM-045).
//
// Links the backend artifact-lifecycle endpoints the workspace previously
// never called: GET /v1/uploads (own list + team quota), GET /v1/uploads/{id}
// (per-artifact status) and DELETE /v1/uploads/{id} (free quota by deleting a
// staged artifact). The panel is deliberately on-demand: it issues no request
// until the participant opens it, so the workspace's default network contract
// stays unchanged. Selecting a staged artifact restores it as the submission
// target, which also covers the reload case where the staged chip was lost.

import { useEffect, useState } from 'react'
import type { JSX } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { ApiRequestError } from '../../lib/api'
import { deleteArtifact, fetchArtifactStatus, fetchArtifacts } from '../../lib/api-levels'
import type { ArtifactSummary } from '../../lib/api-levels'
import { fmtBytes, fmtDateTime } from '../../lib/format'
import { Button, Chip, EmptyState, ErrorBanner, LoadingShell, Panel } from '../../ui/components'
import { ConfirmModal } from '../event/ConfirmModal'
import type { StagedArtifact } from './UploadDialog'

/** Statuses the backend lifecycle exposes; only staged rows are mutable. */
const ARTIFACT_STATUSES = ['staged', 'submitted', 'used', 'abandoned'] as const

type ArtifactStatus = (typeof ARTIFACT_STATUSES)[number]

function isArtifactStatus(value: string): value is ArtifactStatus {
  return (ARTIFACT_STATUSES as readonly string[]).includes(value)
}

function statusTone(status: string): 'ok' | 'info' | 'muted' | 'warn' {
  switch (status) {
    case 'staged':
      return 'ok'
    case 'submitted':
    case 'used':
      return 'info'
    case 'abandoned':
      return 'warn'
    default:
      return 'muted'
  }
}

export function ArtifactsPanel(props: {
  /** Level the workspace is on (rows show their own level_no too). */
  levelNo: number
  /** The artifact currently chosen as the submission target, if any. */
  selectedArtifactId: string | null
  /** Sets the submission target from a staged row (restores the submit radio). */
  onSelect: (artifact: StagedArtifact) => void
  /** Clears the submission target (the selected artifact was deleted). */
  onClearSelection: () => void
  /** Bumped by the page after a fresh upload so an open panel refetches. */
  refreshTick: number
  /** True while the workspace is frozen: destructive actions are fenced. */
  disabled?: boolean
  /** Open on mount; the workspace embeds the panel closed by default. */
  initialOpen?: boolean
}): JSX.Element {
  const { levelNo, selectedArtifactId, onSelect, onClearSelection, refreshTick, disabled = false, initialOpen = false } = props

  const queryClient = useQueryClient()
  const [open, setOpen] = useState(initialOpen)
  const [deleting, setDeleting] = useState<ArtifactSummary | null>(null)
  const [deleteBusy, setDeleteBusy] = useState(false)
  const [deleteError, setDeleteError] = useState<ApiRequestError | null>(null)
  const [rowStatus, setRowStatus] = useState<Record<string, string>>({})
  const [statusBusy, setStatusBusy] = useState<string | null>(null)
  const [statusError, setStatusError] = useState<ApiRequestError | null>(null)

  const artifactsQ = useQuery({
    queryKey: ['artifacts'],
    queryFn: () => fetchArtifacts(),
    // On-demand only: no request leaves the page until the panel is opened.
    enabled: open,
    staleTime: 30_000,
    retry: false,
  })

  // Opening the panel (or a fresh upload bumping refreshTick while open)
  // re-reads the server truth; there is no polling between explicit actions.
  useEffect(() => {
    if (open) void artifactsQ.refetch()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, refreshTick])

  function effectiveStatus(a: ArtifactSummary): string {
    return rowStatus[a.artifact_id] ?? a.status
  }

  async function onConfirmDelete() {
    if (!deleting || deleteBusy) return
    setDeleteBusy(true)
    setDeleteError(null)
    try {
      await deleteArtifact(deleting.artifact_id)
      if (deleting.artifact_id === selectedArtifactId) onClearSelection()
      setDeleting(null)
      await queryClient.invalidateQueries({ queryKey: ['artifacts'] })
    } catch (err) {
      if (err instanceof ApiRequestError) setDeleteError(err)
    } finally {
      setDeleteBusy(false)
    }
  }

  async function onRefreshStatus(artifact: ArtifactSummary) {
    if (statusBusy) return
    setStatusBusy(artifact.artifact_id)
    setStatusError(null)
    try {
      const status = await fetchArtifactStatus(artifact.artifact_id)
      setRowStatus((prev) => ({ ...prev, [artifact.artifact_id]: status.status }))
    } catch (err) {
      if (err instanceof ApiRequestError) setStatusError(err)
    } finally {
      setStatusBusy(null)
    }
  }

  function selectArtifact(a: ArtifactSummary): void {
    onSelect({
      artifact_id: a.artifact_id,
      kind: a.kind,
      filename: a.filename,
      size_bytes: a.size_bytes,
      entry_count: null,
    })
  }

  const data = artifactsQ.data ?? null

  return (
    <Panel
      ariaLabel="Artifacts"
      title="My artifacts"
      actions={
        <>
          {open && data && (
            <span className="small muted" aria-label="Team artifact quota">
              {`Quota ${fmtBytes(data.used_bytes)} of ${fmtBytes(data.quota_bytes)} used`}
            </span>
          )}
          <Button
            size="sm"
            variant={open ? 'primary' : 'ghost'}
            ariaPressed={open}
            onClick={() => {
              setOpen((o) => !o)
            }}
            title="List your staged and submitted artifacts with the team quota"
          >
            {open ? 'Artifacts ▲' : 'Artifacts ▼'}
          </Button>
        </>
      }
    >
      {!open && (
        <span className="small muted">
          {`Open to list your level ${levelNo} artifacts, check the team quota or delete a staged artifact.`}
        </span>
      )}
      {open && artifactsQ.isPending && <LoadingShell label="Loading artifacts" />}
      {open && artifactsQ.isError && (
        <ErrorBanner error={artifactsQ.error} title="Could not load artifacts" onRetry={() => void artifactsQ.refetch()} />
      )}
      {open && data && data.artifacts.length === 0 && (
        <EmptyState title="No artifacts yet" note="Artifacts you upload for levels 3 and 4 appear here with their status." />
      )}
      {open &&
        data &&
        data.artifacts.map((a) => {
          const status = effectiveStatus(a)
          const staged = status === 'staged'
          return (
            <div key={a.artifact_id} className="kv-row" style={{ alignItems: 'center' }}>
              <span style={{ display: 'grid', minWidth: 0 }}>
                <span className="mono small">{a.filename}</span>
                <span className="small muted">
                  {`L${a.level_no} · ${a.kind} · ${fmtBytes(a.size_bytes)} · uploaded ${fmtDateTime(a.created_at)}`}
                </span>
              </span>
              <span style={{ display: 'flex', gap: 6, alignItems: 'center', flexWrap: 'wrap' }}>
                <Chip tone={isArtifactStatus(status) ? statusTone(status) : 'muted'}>{status}</Chip>
                <Button
                  size="sm"
                  onClick={() => void onRefreshStatus(a)}
                  disabled={statusBusy === a.artifact_id}
                  title="Refresh this artifact's lifecycle status from the server"
                  ariaLabel={`Refresh status of ${a.filename}`}
                >
                  {statusBusy === a.artifact_id ? 'Checking...' : 'Refresh status'}
                </Button>
                {staged && (
                  <>
                    <Button
                      size="sm"
                      variant={selectedArtifactId === a.artifact_id ? 'primary' : 'ghost'}
                      disabled={disabled}
                      onClick={() => selectArtifact(a)}
                      title="Use this staged artifact as the level submission target"
                    >
                      {selectedArtifactId === a.artifact_id ? 'Selected for submission' : 'Use for submission'}
                    </Button>
                    <Button
                      size="sm"
                      variant="danger"
                      disabled={disabled}
                      onClick={() => {
                        setDeleting(a)
                        setDeleteError(null)
                      }}
                      title="Delete this staged artifact to free team quota"
                      ariaLabel={`Delete staged artifact ${a.filename}`}
                    >
                      Delete
                    </Button>
                  </>
                )}
              </span>
            </div>
          )
        })}
      {open && statusError && <ErrorBanner error={statusError} title="Could not refresh artifact status" />}
      <ConfirmModal
        open={deleting !== null}
        title="Delete this staged artifact?"
        confirmLabel={deleteBusy ? 'Deleting...' : 'Delete artifact'}
        onConfirm={() => void onConfirmDelete()}
        onCancel={() => {
          if (!deleteBusy) {
            setDeleting(null)
            setDeleteError(null)
          }
        }}
        confirmVariant="danger"
        busy={deleteBusy}
      >
        {deleting && (
          <div style={{ display: 'grid', gap: 8 }}>
            <p style={{ margin: 0 }}>
              {`${deleting.filename} (${fmtBytes(deleting.size_bytes)}) will be removed and the team quota is freed.`}
            </p>
            <p style={{ margin: 0 }} className="small muted">
              This only affects staged artifacts: an artifact already bound to a submission is immutable and cannot be
              deleted here.
            </p>
          </div>
        )}
        {deleteError && <ErrorBanner error={deleteError} title="Could not delete the artifact" />}
      </ConfirmModal>
    </Panel>
  )
}
