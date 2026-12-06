// Podium control (staff/admin): preview the projector and override its mode.
//
// "Auto" follows the event schedule server-side (live board until the podium
// time, giant podium after it). The manual override is audited and stored in
// the event config ceremony block; the projector itself only ever renders the
// server's decision.

import { useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { api, ApiRequestError } from '../../lib/api'
import { useSelectedEvent } from '../../admin/SelectedEvent'
import { fmtDateTime } from '../../lib/format'
import { Button, Chip, ErrorBanner, Field, LoadingShell, PageHeader, Panel, Podium } from '../../ui/components'
import type { ProjectorPayload } from './Projector'

const MODES = [
  { value: 'auto', label: 'Auto (follow the schedule)' },
  { value: 'leaderboard', label: 'Force live leaderboard' },
  { value: 'podium', label: 'Force podium' },
] as const

export default function PodiumControl() {
  const queryClient = useQueryClient()
  const { eventId } = useSelectedEvent()
  const [mode, setMode] = useState<(typeof MODES)[number]['value']>('auto')
  const [reason, setReason] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)

  const projectorQ = useQuery({
    queryKey: ['projector'],
    queryFn: () => api<ProjectorPayload>('/v1/projector'),
    refetchInterval: 10000,
  })

  async function applyOverride() {
    if (!eventId || reason.trim().length < 3) return
    setBusy(true)
    setError(null)
    setNotice(null)
    try {
      await api(`/v1/admin/events/${eventId}/projector-override`, {
        method: 'POST',
        body: { mode, reason: reason.trim() },
      })
      setNotice(mode === 'auto' ? 'Projector returned to the schedule.' : `Projector forced to ${mode}.`)
      await queryClient.invalidateQueries({ queryKey: ['projector'] })
    } catch (err) {
      setError(err instanceof ApiRequestError ? err.serverMessage : err instanceof Error ? err.message : 'The override failed.')
    } finally {
      setBusy(false)
    }
  }

  const data = projectorQ.data

  return (
    <div className="stack-lg">
      <PageHeader
        eyebrow="Staff console / Ceremony"
        title="Podium and projector"
        lede="The venue projector follows the server schedule: live standings until the podium time, then only the final top three. Override it here when the room needs it."
        chips={
          data ? (
            <>
              <Chip tone={data.mode === 'podium' ? 'ok' : 'info'}>{data.mode}</Chip>
              <Chip tone="muted">{data.source}</Chip>
            </>
          ) : undefined
        }
      />

      {error && <div className="banner banner-tone-danger" role="alert">{error}</div>}
      {notice && <div className="banner banner-tone-ok" role="status">{notice}</div>}

      <Panel exhibit="PO-01" title="Projector now">
        {projectorQ.isLoading && <LoadingShell label="Reading the projector state" />}
        {projectorQ.isError && <ErrorBanner error={projectorQ.error} onRetry={() => void projectorQ.refetch()} />}
        {data && (
          <div className="stack">
            <div className="kv-row">
              <span className="kv-key">Mode</span>
              <span className="kv-val">{data.mode === 'podium' ? 'Final podium' : 'Live standings'}</span>
            </div>
            <div className="kv-row">
              <span className="kv-key">Podium window</span>
              <span className="kv-val">
                {data.podium_at ? `${fmtDateTime(data.podium_at)} to ${data.podium_ends_at ? fmtDateTime(data.podium_ends_at) : 'open'}` : 'no level schedule'}
              </span>
            </div>
            <div className="kv-row">
              <span className="kv-key">Server time</span>
              <span className="kv-val mono">{fmtDateTime(data.server_time)}</span>
            </div>
            {data.podium.length > 0 && <Podium rows={data.podium} />}
          </div>
        )}
      </Panel>

      <Panel exhibit="PO-02" title="Manual override">
        <div className="stack" style={{ gap: 12 }}>
          <Field label="Mode" htmlFor="projector-mode">
            <select id="projector-mode" className="select" value={mode} onChange={(e) => setMode(e.target.value as typeof mode)}>
              {MODES.map((m) => <option key={m.value} value={m.value}>{m.label}</option>)}
            </select>
          </Field>
          <Field label="Reason (audited)" htmlFor="projector-reason" required>
            <input id="projector-reason" className="input" minLength={3} maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} />
          </Field>
          <Button variant="primary" disabled={busy || !eventId || reason.trim().length < 3} onClick={() => void applyOverride()}>
            Apply override
          </Button>
          <p className="muted small" style={{ margin: 0 }}>
            Open the projector itself at <span className="mono">/projector</span> on this staff origin (full screen, no console chrome).
          </p>
        </div>
      </Panel>
    </div>
  )
}
