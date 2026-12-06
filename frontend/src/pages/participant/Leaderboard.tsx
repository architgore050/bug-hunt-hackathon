import { useQuery } from '@tanstack/react-query'
import { api, ApiRequestError } from '../../lib/api'
import type { LeaderboardResponse } from '../../lib/types'
import { fmtDateTime, fmtPoints } from '../../lib/format'
import { useRecordsStage, useTeamQuery } from '../../lib/event-session'
import { Chip, EmptyState, ErrorBanner, LoadingShell, PageHeader, Panel, Podium, StatusChip } from '../../ui/components'

const PENDING_RELEASE = 'Results pending release'

export default function Leaderboard() {
  // REM-055: the shared ['state'] subscription (10 s active, 60 s otherwise)
  // lives in event-session.useStateQuery; the shell and this page share one
  // cache entry. The records stage resolves from the level catalog first: in
  // a four-level event /v1/state's round is the classic main stage, whose
  // board is not the level board.
  const records = useRecordsStage()
  const { stateQ, levels, selected, chooseStage } = records
  // Own-team marking for the podium; shared ['team'] cache with the shell.
  const teamQ = useTeamQuery()
  const myTeamId = teamQ.data?.team_id
  const stageId = records.stageId
  // REM-055: the state payload carries a leaderboard_version marker; feeding
  // it into the snapshot query key means the board is only re-fetched when
  // the version moves, a fresh stage appears, or the tab becomes visible.
  const leaderboardVersion = stateQ.data?.leaderboard_version ?? 0
  // That marker describes the ROUND stage's snapshot only.
  const isRoundStage = selected === null || selected.stage_id === stateQ.data?.round?.id

  const lbQ = useQuery({
    queryKey: ['leaderboard', stageId, leaderboardVersion],
    queryFn: () => api<LeaderboardResponse>(`/v1/leaderboard/${stageId}`),
    enabled: !!stageId,
    // For the round stage the poll collapses to false once the snapshot's own
    // version matches the state marker. A level board has no marker of its
    // own, so it polls while its level is in play (and a live board always
    // polls); otherwise it refreshes on focus.
    refetchInterval: (query) => {
      const data = query.state.data as LeaderboardResponse | undefined
      if (data?.live) return 20_000
      if (!isRoundStage) return selected?.status === 'active' ? 20_000 : false
      const changed = data !== undefined && (data.version ?? 0) !== leaderboardVersion
      return changed ? 20_000 : false
    },
    refetchIntervalInBackground: false,
    staleTime: 5_000,
  })

  // The chip describes the stage actually shown: /v1/state reports the ROUND
  // stage's visibility, which is a different stage in a four-level event.
  const visibility = lbQ.data
    ? lbQ.data.visible
      ? 'visible'
      : 'hidden'
    : stateQ.data?.leaderboard_visibility ?? 'hidden'

  // REM-049: pre-release the results endpoint answers 409 RELEASE_BLOCKED;
  // the leaderboard surface shows the pending state, not an error crash.
  const blocked = lbQ.error instanceof ApiRequestError && lbQ.error.code === 'RELEASE_BLOCKED'

  if (stateQ.isLoading) return <LoadingShell label="Loading round state" />
  if (stateQ.isError) return <ErrorBanner error={stateQ.error} onRetry={() => void stateQ.refetch()} />
  if (!stageId) {
    return (
      <EmptyState
        title="No stage to rank"
        note="The leaderboard activates when the event has a configured stage. Check the dashboard for round status."
      />
    )
  }

  return (
    <div className="console-page stack-lg">
      <PageHeader
        eyebrow="Participant console / Records"
        title="Leaderboard"
        lede="Standings for the current stage. Tie-break order: total score, then fewer invalid reports, then the earlier last accepted finding."
        chips={
          <>
            <StatusChip value={visibility} />
            {lbQ.data?.live && <Chip tone="signal">live</Chip>}
            <Chip tone="muted">stage {stageId.slice(0, 8)}</Chip>
            {lbQ.data?.generated_at && <Chip tone="muted">snapshot {fmtDateTime(lbQ.data.generated_at)}</Chip>}
          </>
        }
      />

      {levels.length > 1 && (
        <div className="field" style={{ width: 320, maxWidth: '100%' }}>
          <label className="field-label" htmlFor="board-level">Level</label>
          <div className="select-wrap">
            <select
              id="board-level"
              className="select"
              value={selected?.stage_id ?? ''}
              onChange={(e) => chooseStage(e.target.value)}
            >
              {levels.map((l) => (
                <option key={l.stage_id} value={l.stage_id}>
                  L{l.level_no} - {l.name}
                </option>
              ))}
            </select>
          </div>
        </div>
      )}

      {lbQ.isLoading && <LoadingShell label="Loading leaderboard" />}
      {lbQ.isError && !blocked && <ErrorBanner error={lbQ.error} onRetry={() => void lbQ.refetch()} />}

      {blocked && (
        <Panel exhibit="EX-01" title="Release status">
          <EmptyState
            title={PENDING_RELEASE}
            note="Evaluation has not been released for this stage yet. The board fills in when the organizers publish results; this page polls while you wait."
          />
        </Panel>
      )}

      {lbQ.data && !lbQ.data.visible && (
        <Panel exhibit="EX-01" title="Visibility">
          <EmptyState
            title="The leaderboard is hidden for this round"
            note={lbQ.data.message ?? 'The stage configuration keeps team ranking hidden until the organizers change the visibility mode or release results.'}
          />
        </Panel>
      )}

      {lbQ.data?.visible && !lbQ.data.snapshot && (
        <Panel exhibit="EX-01" title="Snapshots">
          <EmptyState
            title="No results published yet"
            note={lbQ.data.message ?? 'Snapshots appear once evaluation produces team totals. This page polls while you wait.'}
          />
        </Panel>
      )}

      {lbQ.data?.snapshot && (
        <Panel exhibit="EX-02" title="Team ranking">
          {lbQ.data.live && (
            <p className="muted small" style={{ marginBottom: 10 }}>
              Live standings from the score ledger. Verdicts and per-submission feedback stay hidden until the
              organizers release results.
            </p>
          )}
          {!lbQ.data.live && visibility === 'frozen' && (
            <p className="muted small" style={{ marginBottom: 10 }}>
              Frozen mode: this snapshot is delayed by the configured interval, not live.
            </p>
          )}
          {lbQ.data.snapshot.rows.length > 0 && (
            <div style={{ marginBottom: 14 }}>
              <Podium rows={lbQ.data.snapshot.rows.slice(0, 3)} myTeamId={myTeamId} />
            </div>
          )}
          <div className="table-scroll table-dense">
            <table className="table">
              <caption className="sr-only">Team ranking by score</caption>
              <thead>
                <tr>
                  <th scope="col">Rank</th>
                  <th scope="col">Team</th>
                  <th scope="col" className="num">Score</th>
                  {!lbQ.data.live && (
                    <>
                      <th scope="col" className="num">Invalid reports</th>
                      <th scope="col">Last accepted</th>
                    </>
                  )}
                </tr>
              </thead>
              <tbody>
                {lbQ.data.snapshot.rows.map((r) => (
                  <tr key={r.team_id}>
                    <td className="mono">{r.rank}</td>
                    <td>{r.team_name}</td>
                    <td className="num">{fmtPoints(r.score)}</td>
                    {!lbQ.data?.live && (
                      <>
                        <td className="num">{r.invalid_reports ?? 0}</td>
                        <td className="mono small">{r.last_accepted_at ? fmtDateTime(r.last_accepted_at) : ''}</td>
                      </>
                    )}
                  </tr>
                ))}
                {lbQ.data?.snapshot.rows.length === 0 && (
                  <tr>
                    <td colSpan={lbQ.data?.live ? 3 : 5} className="muted">No teams recorded yet.</td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
          <p className="muted small" style={{ marginTop: 10 }}>
            {lbQ.data.live
              ? 'Ties share a rank; equal totals are ordered by team name.'
              : 'Tie-break order: total score, then fewer invalid reports, then the earlier last accepted finding.'}
          </p>
        </Panel>
      )}
    </div>
  )
}
