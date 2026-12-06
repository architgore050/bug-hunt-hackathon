// First-login welcome: confirms the password the student just chose and lets
// the team LEADER confirm or replace the provisional team name created by the
// registration import. Everything shown here comes from the server (/v1/me and
// PATCH /v1/team); the page never decides who leads or whether a rename is
// allowed, it only renders the server's flags.

import { useState } from 'react'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import { api, ApiRequestError } from '../../lib/api'
import { useAuth } from '../../lib/auth'
import { Button, Chip, ErrorBanner, Field, PageHeader, Panel } from '../../ui/components'

export default function Welcome() {
  const { user, refreshMe } = useAuth()
  const navigate = useNavigate()
  const location = useLocation()
  const state = location.state as { firstLogin?: boolean; from?: string } | null
  const firstLogin = Boolean(state?.firstLogin)
  const from = state?.from
  const team = user?.team ?? null
  const provisional = Boolean(team?.name_provisional)
  const isLead = Boolean(team?.is_lead)
  const [name, setName] = useState(team?.name ?? '')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<ApiRequestError | null>(null)
  const [notice, setNotice] = useState<string | null>(null)

  async function confirmName(e: React.FormEvent) {
    e.preventDefault()
    setBusy(true)
    setError(null)
    setNotice(null)
    try {
      const res = await api<{ team_name: string }>('/v1/team', { method: 'PATCH', body: { name } })
      await refreshMe()
      setNotice(`Team name confirmed: ${res.team_name}`)
    } catch (err) {
      setError(err instanceof ApiRequestError ? err : new ApiRequestError({ code: 'UNKNOWN', serverMessage: 'Could not save the team name.' }))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="console-page">
      <PageHeader
        eyebrow="Participant console / Fall Back"
        title={firstLogin ? 'Welcome to Fall Back' : 'Welcome'}
        lede="Your account is ready. Check the details below, then head to the dashboard."
      />

      <div className="stack" style={{ gap: 16 }}>
        {firstLogin && (
          <Panel exhibit="01" title="Password set">
            <p className="small">
              Your password is now set and stored only as a hash. Use it the next time you sign in.
              Nobody on the organizing team can read it; an organizer can reset it if you lose it.
            </p>
            <Chip tone="ok">first sign-in complete</Chip>
          </Panel>
        )}

        <Panel exhibit={firstLogin ? '02' : '01'} title="Team name">
          {team === null ? (
            <p className="small muted">You are not on a team yet. Ask the organizers to add you.</p>
          ) : provisional && isLead ? (
            <form onSubmit={confirmName} className="stack" style={{ gap: 12 }}>
              <p className="small">
                Your team was registered from a form, so the current name is a placeholder. As the team
                leader (the person who submitted the form) you can keep it or choose your own. This can be
                done once; teammates cannot change it.
              </p>
              <Field
                label="Team name"
                htmlFor="welcome-team-name"
                hint="Edit the field to rename the team, or leave it as is to keep the placeholder."
                required
              >
                <input
                  id="welcome-team-name"
                  className="input"
                  minLength={2}
                  maxLength={120}
                  required
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                />
              </Field>
              {error && <ErrorBanner error={error} title="Could not confirm the team name" />}
              <Button type="submit" variant="primary" disabled={busy || name.trim().length < 2}>
                {busy ? 'Saving' : 'Confirm team name'}
              </Button>
            </form>
          ) : (
            <p className="small">
              Team: <strong>{team.name}</strong>{' '}
              {provisional ? (
                <Chip tone="warn">name pending team-leader confirmation</Chip>
              ) : (
                <Chip tone="ok">name confirmed</Chip>
              )}
              {provisional && !isLead && (
                <span className="muted"> Your team leader confirms the name on their first sign-in.</span>
              )}
            </p>
          )}
        </Panel>

        {notice && <p className="small" role="status">{notice}</p>}

        <div style={{ display: 'flex', gap: 8 }}>
          <Button variant="primary" onClick={() => navigate(from ?? '/dashboard', { replace: true })}>
            Continue
          </Button>
          <Link className="btn" to="/rules">Read the rules</Link>
        </div>
      </div>
    </div>
  )
}
