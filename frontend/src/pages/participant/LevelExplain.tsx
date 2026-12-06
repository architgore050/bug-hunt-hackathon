// Level explanation page (levels 1-4).
//
// Shows the server-provided level brief, the current countdown, the shared
// progress bar and warnings, and for Level 1 the repository lock section.
// The gate Start button polls GET /v1/levels/{n}/gate and navigates to the
// execution workspace; the server re-checks on entry.

import { useMemo } from 'react'
import { Navigate, useNavigate, useParams } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { fetchLevelContent } from '../../lib/api-levels'
import type { LevelContentResponse } from '../../lib/api-levels'
import { guardRedirect, closedLevelNumbers, revisitLevelNumbers } from '../../lib/guards'
import { useLevelsQuery, useProgressQuery, useServerNow, useTeamQuery } from '../../lib/event-session'
import { EventProgressBar } from '../../components/event/ProgressBar'
import { EventWarnings } from '../../components/event/Warnings'
import { GateButton } from '../../components/lock/GateButton'
import { RepoLockSection } from '../../components/lock/RepoLockSection'
import { ApiRequestError } from '../../lib/api'
import { fmtDateTime } from '../../lib/format'
import { Button, Chip, ErrorBanner, LoadingShell, PageHeader, Panel, SectionHeading, StatusChip } from '../../ui/components'
import { PlainMarkdown } from '../../ui/components'
import { useQueryClient } from '@tanstack/react-query'

export default function LevelExplain() {
  const { levelNo } = useParams()
  const n = Number(levelNo)
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const nowMs = useServerNow()
  const levelsQ = useLevelsQuery()
  const progressQ = useProgressQuery()
  const teamQ = useTeamQuery()

  const contentQ = useQuery({
    queryKey: ['level-content', n],
    queryFn: (): Promise<LevelContentResponse> => fetchLevelContent(n),
    enabled: Number.isInteger(n) && n >= 1 && n <= 4,
    staleTime: 30_000,
  })

  const pointer = progressQ.data?.pointer ?? null

  // Guard: submitted, future, locked or closed levels redirect to the current
  // node; a closed level redirects to the leaderboard, which offers the next
  // level button.
  const revisitLevels = useMemo(() => revisitLevelNumbers(progressQ.data?.levels), [progressQ.data])
  const closedLevels = useMemo(() => closedLevelNumbers(levelsQ.data, nowMs), [levelsQ.data, nowMs])
  const redirect = useMemo(
    () => guardRedirect(pointer, n, 'explain', revisitLevels, closedLevels),
    [pointer, n, revisitLevels, closedLevels],
  )

  if (!Number.isInteger(n) || n < 1 || n > 4) {
    return <NotFoundish />
  }
  if (redirect) return <Navigate to={redirect} replace />
  if (contentQ.isPending && !contentQ.data) return <LoadingShell label="Loading level explanation" />
  if (contentQ.isError) {
    const code = contentQ.error instanceof ApiRequestError ? contentQ.error.code : 'UNKNOWN'
    if (code === 'ROUND_ENDED') return <Navigate to="/app/leaderboard" replace />
    return <ContentError error={contentQ.error} onRetry={() => void contentQ.refetch()} />
  }

  const content = contentQ.data!
  const summary = levelsQ.data?.levels.find((l) => l.level_no === n) ?? null
  const startsAtMs = content.starts_at ? new Date(content.starts_at).getTime() : null
  const opensAtMs = content.explanation_opens_at ? new Date(content.explanation_opens_at).getTime() : null
  const startsInMs = startsAtMs !== null && nowMs !== null ? startsAtMs - nowMs : null
  const opensInMs = opensAtMs !== null && nowMs !== null ? opensAtMs - nowMs : null
  const explainMinutes = content.explain_minutes ?? 15
  const periodChip =
    startsInMs === null
      ? null
      : startsInMs <= 0
        ? 'execution window open'
        : opensInMs !== null && opensInMs > 0
          ? `explanation opens in ${Math.max(1, Math.ceil(opensInMs / 60000))}m`
          : `execution opens in ${Math.max(1, Math.ceil(startsInMs / 60000))}m`

  return (
    <div>
      <EventProgressBar levels={levelsQ.data} progress={progressQ.data} nowMs={nowMs} />
      <div className="console-page stack-lg">
        <EventWarnings levels={levelsQ.data} progress={progressQ.data} nowMs={nowMs} deadlineModal={false} />

        {summary?.revisitable && (
          <div className="banner banner-tone-info" role="status">
            <span className="banner-title">Walk-in head start</span>
            <div className="small">
              Your team joined during Level 1, so you start at Level 2. Level 1 stays open here until you finish it
              or its window ends; submitting it never moves you backwards.
            </div>
          </div>
        )}

        <PageHeader
          eyebrow={`Participant console / Level flow / EX-${n}`}
          title={content.title}
          lede="Read the brief, check the window, then start the execution workspace. The server re-checks the gate on every entry."
          chips={
            <>
              <StatusChip value={content.stage_status} size="lg" />
              <Chip tone="muted">
                {content.ends_at_effective ? `closes ${fmtDateTime(content.ends_at_effective)}` : 'no deadline published'}
              </Chip>
              {summary && <Chip tone="info">{`grace ${summary.grace_seconds}s`}</Chip>}
              <Chip tone="info">{`explanation ${explainMinutes}m`}</Chip>
              {periodChip && <Chip tone="muted">{periodChip}</Chip>}
            </>
          }
        />

        <Panel exhibit={`EX-${n}.0`} title="Explanation period">
          <p className="small" style={{ marginTop: 0 }}>
            Every round opens its explanation {explainMinutes} minutes before execution starts, so you can read
            the brief without losing working time.
          </p>
          {content.explanation_opens_at ? (
            <p className="small muted">
              Explanation opens {fmtDateTime(content.explanation_opens_at)}. Execution starts{' '}
              {content.starts_at ? fmtDateTime(content.starts_at) : 'when the organizers start the level'}.
            </p>
          ) : (
            <p className="small muted">The schedule for this level is not published yet.</p>
          )}
          <p className="small muted" style={{ marginBottom: 0 }}>
            Advancement is navigation. After you submit you land on the leaderboard, and the next level button is
            always available. You never wait for evaluation or results to move on.
          </p>
        </Panel>

        <Panel exhibit={`EX-${n}.1`} title="What you are doing">
          <PlainMarkdown text={content.explain_markdown} />
        </Panel>

        {n === 1 && (
          <>
            <SectionHeading num={`EX-${n}.2`} title="Repository choice" note="lead only, once, for the whole event" />
            {teamQ.isPending && <LoadingShell label="Loading team" />}
            {teamQ.data && (
              <RepoLockSection
                levelContent={content}
                team={teamQ.data}
                onServerChange={() => {
                  void queryClient.invalidateQueries({ queryKey: ['team'] })
                  void queryClient.invalidateQueries({ queryKey: ['level-content', n] })
                  void queryClient.invalidateQueries({ queryKey: ['levels'] })
                  void queryClient.invalidateQueries({ queryKey: ['progress'] })
                }}
              />
            )}
            {teamQ.isError && <ErrorBanner error={teamQ.error} />}
          </>
        )}

        <SectionHeading num={`EX-${n}.3`} title="Enter execution" note="checked against the server every 5 seconds" />
        <Panel>
          {content.instructions_markdown && (
            <details style={{ marginBottom: 12 }}>
              <summary className="overline" style={{ cursor: 'pointer' }}>Repository brief (locked option)</summary>
              <div style={{ marginTop: 10 }}>
                <PlainMarkdown text={content.instructions_markdown} />
              </div>
            </details>
          )}
          <GateButton levelNo={n} label={`Start ${content.title.split(':')[0] ?? `Level ${n}`}`} onEnter={() => navigate(`/level/${n}/run`)} />
          {pointer?.level_no === n && pointer.node === 'exec' && (
            <div className="small muted" style={{ marginTop: 10 }}>
              You are already in the execution node for this level.
            </div>
          )}
        </Panel>

        <p className="small muted">
          Other stops for this level: <Button size="sm" onClick={() => navigate(`/level/${n}/rules`)}>Rules</Button>{' '}
          <Button size="sm" onClick={() => navigate(`/level/${n}/guide`)}>Guide</Button>{' '}
          <Button size="sm" onClick={() => navigate('/dashboard')}>Dashboard</Button>
        </p>
      </div>
    </div>
  )
}

function NotFoundish() {
  return (
    <div className="wrap page">
      <Panel title="No such level" exhibit="EX-404">
        <p>Levels are numbered 1 to 4.</p>
      </Panel>
    </div>
  )
}

function ContentError({ error, onRetry }: { error: unknown; onRetry: () => void }) {
  const code = error instanceof ApiRequestError ? error.code : 'UNKNOWN'
  if (code === 'LEVEL_NOT_OPEN') {
    return (
      <div className="wrap page">
        <div className="banner banner-tone-info" role="status">
          <span className="banner-title">The event is not running yet</span>
          <div className="small">Level content appears once the event is live.</div>
        </div>
      </div>
    )
  }
  if (code === 'RULES_NOT_ACCEPTED') {
    return (
      <div className="wrap page">
        <div className="banner banner-tone-warn" role="alert">
          <span className="banner-title">Accept the rules first</span>
          <div className="small">Open the dashboard to accept the competition rules.</div>
        </div>
      </div>
    )
  }
  return (
    <div className="wrap page">
      <ErrorBanner error={error} title="Could not load level content" onRetry={onRetry} />
    </div>
  )
}
