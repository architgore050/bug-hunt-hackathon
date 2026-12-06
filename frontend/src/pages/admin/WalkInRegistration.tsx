import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { api, ApiRequestError } from '../../lib/api'
import { useAuth, homePathFor } from '../../lib/auth'
import { Wordmark } from '../../components/chrome'
import { Button, Chip, EmptyState, Field, LoadingShell, Panel } from '../../ui/components'
import { LogoutIcon } from '../../admin/icons'
import { adminErrorText, needsStepUp, StepUpGateHint, StepUpPanel, useStepUpWindow } from '../../components/StepUp'
import { useSelectedEvent } from '../../admin/SelectedEvent'

interface Team {
  id: string
  name: string
  member_count: number
}

const EMPTY_TEAMS: Team[] = []

/**
 * Registration-desk walk-in surface (DEC-6 participant.register).
 *
 * Any staff role (reviewer, organizer, admin) may add a last-minute
 * participant or team minutes before the event starts. Authorization is
 * server-side: the role matrix decides who may register and every call needs a
 * fresh step-up on the caller's own session. This page never decides
 * eligibility itself; it only collects input and surfaces the server's answer.
 */
export default function WalkInRegistration() {
  const { user, logout } = useAuth()
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const { events, eventId, setEventId, isLoading: eventsLoading, isError: eventsError } = useSelectedEvent()

  const [stepUpUntil, setStepUpUntil] = useState<number | null>(null)
  const { nowMs, elevated } = useStepUpWindow(stepUpUntil)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  const [participant, setParticipant] = useState({ email: '', name: '', team_id: '' })
  const [teamName, setTeamName] = useState('')

  const teamsQ = useQuery({
    queryKey: ['admin-teams', eventId],
    queryFn: () => api<{ teams: Team[] }>(`/v1/admin/events/${eventId}/teams`),
    enabled: !!eventId,
  })
  const teams = teamsQ.data?.teams ?? EMPTY_TEAMS

  function clearMessages() {
    setError(null)
    setNotice(null)
  }

  function showError(err: unknown) {
    if (needsStepUp(err)) setStepUpUntil(null)
    setError(err instanceof ApiRequestError ? adminErrorText(err) : 'The operation failed. Please retry.')
  }

  async function registerParticipant(e: React.FormEvent) {
    e.preventDefault()
    if (!elevated || !eventId || !participant.team_id) return
    setBusy(true)
    clearMessages()
    try {
      const result = await api<{ participant_id: string; password_setup_required: boolean }>(
        `/v1/admin/events/${eventId}/participants`,
        {
          method: 'POST',
          body: {
            email: participant.email.trim().toLowerCase(),
            name: participant.name.trim(),
            team_id: participant.team_id,
          },
        },
      )
      setNotice(
        result.password_setup_required
          ? 'Walk-in participant registered. They choose their initial password at first sign-in.'
          : 'Existing participant account assigned to this event team. Its existing password was preserved.',
      )
      setParticipant({ email: '', name: '', team_id: participant.team_id })
      await queryClient.invalidateQueries({ queryKey: ['admin-participants', eventId] })
      await queryClient.invalidateQueries({ queryKey: ['admin-teams', eventId] })
    } catch (err) {
      showError(err)
    } finally {
      setBusy(false)
    }
  }

  async function createTeam(e: React.FormEvent) {
    e.preventDefault()
    if (!elevated || !eventId) return
    setBusy(true)
    clearMessages()
    try {
      const result = await api<{ team_id: string; join_code: string }>(`/v1/admin/events/${eventId}/teams`, {
        method: 'POST',
        body: { name: teamName.trim() },
      })
      setNotice(`Team created. Share its join code privately: ${result.join_code}`)
      setTeamName('')
      await queryClient.invalidateQueries({ queryKey: ['admin-teams', eventId] })
    } catch (err) {
      showError(err)
    } finally {
      setBusy(false)
    }
  }

  async function signOut() {
    await logout()
    navigate('/admin/login', { replace: true })
  }

  return (
    <div className="stack-lg" style={{ minHeight: '100vh' }}>
      <header className="admin-topbar" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 12 }}>
        <span style={{ display: 'inline-flex', alignItems: 'center', gap: 10 }}>
          <Wordmark to={homePathFor(user?.role ?? 'participant')} />
          <span className="overline-strong">Walk-in registration</span>
        </span>
        <span style={{ display: 'inline-flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
          <Chip tone="muted">{user?.role ?? 'staff'}</Chip>
          <Button size="sm" onClick={() => void signOut()}>
            <LogoutIcon size={14} /> Sign out
          </Button>
        </span>
      </header>

      <div className="wrap page stack-lg">
        <div className="stack">
          <span className="exhibit-num">REGISTRATION DESK</span>
          <h1 className="display" style={{ margin: 0, fontSize: 'clamp(1.6rem, 4vw, 2.4rem)' }}>Walk-in registration</h1>
          <p className="muted small" style={{ maxWidth: '80ch' }}>
            Add a last-minute participant or team on the day. Any staff role may register after confirming identity.
            The server decides eligibility, capacity and team membership; this page only collects the details.
          </p>
          <div className="field" style={{ width: 440, maxWidth: '100%' }}>
            <label className="field-label" htmlFor="walkin-event">Event</label>
            <div className="select-wrap">
              <select id="walkin-event" className="select" value={eventId} onChange={(e) => setEventId(e.target.value)}>
                <option value="">Select event</option>
                {events.map((event) => (
                  <option key={event.id} value={event.id}>{event.name} ({event.status})</option>
                ))}
              </select>
            </div>
          </div>
        </div>

        {eventsLoading && <LoadingShell label="Loading events" />}
        {eventsError && (
          <div className="banner banner-tone-danger" role="alert">
            Events could not be loaded. Refresh the page to retry.
          </div>
        )}
        {error && <div className="banner banner-tone-danger" role="alert">{error}</div>}
        {notice && <div className="banner banner-tone-ok" role="status">{notice}</div>}

        <StepUpPanel
          stepUpUntil={stepUpUntil}
          onStepUp={setStepUpUntil}
          nowMs={nowMs}
          note="Walk-in registration requires a fresh password confirmation, valid for five minutes."
        />

        {!eventId && !eventsLoading && !eventsError && (
          <EmptyState title="Select an event" note="Choose the event this walk-in belongs to before registering." />
        )}

        {eventId && (
          <div className="grid-2">
            <Panel exhibit="01" title="Register walk-in participant" actions={!elevated ? <StepUpGateHint /> : undefined}>
              <form onSubmit={registerParticipant} className="stack" style={{ gap: 12 }}>
                <Field label="Email address" htmlFor="walkin-email" required>
                  <input
                    id="walkin-email"
                    className="input"
                    type="email"
                    autoComplete="email"
                    required
                    value={participant.email}
                    onChange={(e) => setParticipant({ ...participant, email: e.target.value })}
                  />
                </Field>
                <Field label="Participant name" htmlFor="walkin-name" required>
                  <input
                    id="walkin-name"
                    className="input"
                    minLength={2}
                    maxLength={160}
                    required
                    value={participant.name}
                    onChange={(e) => setParticipant({ ...participant, name: e.target.value })}
                  />
                </Field>
                <p className="muted small">
                  While Level 1 is running, the team is credited the average Level 1 points of the other teams and
                  starts at Level 2; Level 1 stays finishable for them. The server computes this, never the client.
                </p>
                <Field label="Team" htmlFor="walkin-team" required>
                  <select
                    id="walkin-team"
                    className="select"
                    value={participant.team_id}
                    onChange={(e) => setParticipant({ ...participant, team_id: e.target.value })}
                    required
                  >
                    <option value="">Select team</option>
                    {teams.map((team) => (
                      <option key={team.id} value={team.id}>{team.name}</option>
                    ))}
                  </select>
                </Field>
                {teamsQ.isLoading && <LoadingShell label="Loading teams" />}
                {teamsQ.data && teams.length === 0 && (
                  <p className="muted small">No teams exist yet. Create one in the panel on the right first.</p>
                )}
                <Button
                  type="submit"
                  variant="primary"
                  disabled={busy || !elevated || !participant.email || participant.name.trim().length < 2 || !participant.team_id}
                >
                  {busy ? 'Registering' : 'Register participant'}
                </Button>
              </form>
            </Panel>

            <Panel exhibit="02" title="Create walk-in team" actions={!elevated ? <StepUpGateHint /> : undefined}>
              <form onSubmit={createTeam} className="stack" style={{ gap: 12 }}>
                <Field label="Team name" htmlFor="walkin-team-name" required>
                  <input
                    id="walkin-team-name"
                    className="input"
                    minLength={2}
                    maxLength={120}
                    required
                    value={teamName}
                    onChange={(e) => setTeamName(e.target.value)}
                  />
                </Field>
                <Button type="submit" variant="primary" disabled={busy || !elevated || teamName.trim().length < 2}>
                  {busy ? 'Creating' : 'Create team'}
                </Button>
                <p className="muted small">
                  The server enforces the event team cap. Share the join code only when you are ready to hand it over privately.
                </p>
              </form>
            </Panel>
          </div>
        )}
      </div>
    </div>
  )
}