// Full-screen venue projector (staff artifact, no console chrome).
//
// The server decides what the projector shows: before the podium window the
// live team standings, from the podium time ONLY the giant top-three podium.
// The browser never compares its own clock; it polls GET /v1/projector, whose
// mode is resolved server-side from the event schedule (with a staff
// override). Readable across a room: the podium reuses the shared Podium
// component inside a projector-scale wrapper.

import { useQuery } from '@tanstack/react-query'
import { api } from '../../lib/api'
import { fmtPoints } from '../../lib/format'
import { EmptyState, Podium } from '../../ui/components'

export interface ProjectorTeam {
  rank: number
  team_id: string
  team_name: string
  score: number
}

export interface ProjectorPayload {
  event_id: string
  event_name: string
  server_time: string
  mode: 'podium' | 'leaderboard'
  source: 'schedule' | 'override'
  override: string | null
  podium_at: string | null
  podium_ends_at: string | null
  teams: ProjectorTeam[]
  podium: ProjectorTeam[]
}

export default function Projector() {
  const projectorQ = useQuery({
    queryKey: ['projector'],
    queryFn: () => api<ProjectorPayload>('/v1/projector'),
    refetchInterval: 5000,
    refetchIntervalInBackground: false,
  })
  const data = projectorQ.data ?? null

  return (
    <div className="projector">
      <header className="projector__head">
        <span className="projector__event">{data?.event_name ?? 'Fall Back'}</span>
        {data && (
          <span className="projector__mode">
            {data.mode === 'podium' ? 'FINAL PODIUM' : 'LIVE STANDINGS'}
            {data.source === 'override' ? ' · STAFF OVERRIDE' : ''}
          </span>
        )}
      </header>

      {projectorQ.isError && <EmptyState title="Projector link unavailable" note="Check the staff API connection." />}

      {data?.mode === 'podium' && (
        <main className="projector__stage" aria-label="Final podium">
          {data.podium.length === 0 ? (
            <EmptyState title="No teams yet" />
          ) : (
            <div className="projector__podium">
              <Podium rows={data.podium} />
            </div>
          )}
        </main>
      )}

      {data?.mode === 'leaderboard' && (
        <main className="projector__stage" aria-label="Live standings">
          {data.teams.length === 0 ? (
            <EmptyState title="No teams yet" />
          ) : (
            <ol className="projector__board">
              {data.teams.map((team) => (
                <li key={team.team_id} className={`projector__row ${team.rank <= 3 ? 'is-podium-place' : ''}`}>
                  <span className="projector__rank">{String(team.rank).padStart(2, '0')}</span>
                  <span className="projector__team">{team.team_name}</span>
                  <span className="projector__points">
                    {fmtPoints(team.score)}
                    <small>pts</small>
                  </span>
                </li>
              ))}
            </ol>
          )}
        </main>
      )}
    </div>
  )
}
