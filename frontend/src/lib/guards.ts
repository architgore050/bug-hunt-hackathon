// Route guard logic for the four-level participant routes.
//
// Guards are UX only: every backend endpoint repeats the authorization and
// pointer checks. The frontend redirects stale, future, locked, closed and
// submitted URLs to the server's current permitted node so navigation always
// follows GET /v1/progress and GET /v1/levels.

import type {
  LevelSummary,
  LevelsResponse,
  NodePointer,
  ProgressResponse,
} from './api-levels'

export type LevelRouteNode = 'explain' | 'run'

/** Stage statuses that mean the level is over for good (mirrors the server). */
const CLOSED_STAGE_STATUSES = new Set(['ended', 'evaluating', 'released', 'final'])

/**
 * Level numbers the server marks revisitable. A walk-in team's members start
 * at Level 2 but may still finish Level 1; the server flag is the only source
 * of that allowance (the guard never decides it). The server clears the flag
 * once Level 1 closes, so an ended level is never revisitable here.
 */
export function revisitLevelNumbers(
  levels: { level_no: number; revisitable?: boolean }[] | undefined,
): number[] {
  return (levels ?? []).filter((level) => level.revisitable).map((level) => level.level_no)
}

/**
 * Whether a level's window is closed. The server sends the authoritative
 * `closed` flag; the status/effective-end mirror below covers older payloads
 * and keeps the guard honest while a poll is in flight. `nowMs` is the
 * server-anchored clock (display only, the server still decides).
 */
export function levelWindowClosed(level: LevelSummary, nowMs: number | null = null): boolean {
  if (level.closed === true) return true
  if (CLOSED_STAGE_STATUSES.has(level.status)) return true
  if (level.status === 'paused') return false
  if (!level.ends_at_effective || nowMs === null) return false
  const endsAt = Date.parse(level.ends_at_effective)
  if (Number.isNaN(endsAt)) return false
  return nowMs > endsAt + (level.grace_seconds ?? 0) * 1000
}

/** Level numbers that are closed and can no longer be entered. */
export function closedLevelNumbers(levels: LevelsResponse | undefined, nowMs: number | null = null): number[] {
  return (levels?.levels ?? []).filter((level) => levelWindowClosed(level, nowMs)).map((level) => level.level_no)
}

/**
 * Returns the path the participant should be sent to instead, or null when
 * the requested route is permitted.
 *
 * Rules:
 * - pointer done -> dashboard.
 * - requested level closed -> leaderboard (a level that ended is locked out;
 *   the leaderboard offers the next level button).
 * - pointer on a later level than the requested one -> current node, unless
 *   the server marked the requested level revisitable (walk-in Level 1).
 * - pointer on an earlier level (requested level submitted or not yet open)
 *   -> current node.
 * - within the current level both nodes are reachable: entering the run page
 *   performs the server-side explain -> exec transition (GET
 *   /v1/levels/{n}/workspace), and the gate is re-checked there by the
 *   backend. Explain stays readable while working in the exec node.
 */
export function guardRedirect(
  pointer: NodePointer | null | undefined,
  targetLevel: number,
  /** Kept for call-site clarity: both nodes of the current level are reachable. */
  _targetNode: LevelRouteNode,
  revisitLevels: readonly number[] = [],
  closedLevels: readonly number[] = [],
): string | null {
  if (!pointer) return null
  if (pointer.node === 'done') return '/dashboard'
  if (closedLevels.includes(targetLevel)) return '/app/leaderboard'
  if (pointer.level_no > targetLevel) {
    return revisitLevels.includes(targetLevel) ? null : nodePath(pointer.level_no, pointer.node)
  }
  if (pointer.level_no < targetLevel) return nodePath(pointer.level_no, pointer.node)
  return null
}

/** Path for the server's current node. */
export function nodePath(levelNo: number, node: NodePointer['node']): string {
  if (node === 'done') return '/dashboard'
  if (node === 'exec') return `/level/${levelNo}/run`
  return `/level/${levelNo}/explain`
}

/** The single next step the leaderboard offers after a submission or deadline. */
export interface NextStep {
  level_no: number
  node: 'explain' | 'exec'
  target: string
  label: string
  note: string | null
}

/**
 * Derives the next navigation step from server state only.
 *
 * Advancement is navigation: when the pointer's level has ended, the next
 * step skips it instead of waiting for the server's auto-submit sweep or for
 * any evaluation. A closed level is never offered. The button opens the NEXT
 * level's explanation page, which is ungated: the team gate only guards the
 * execution workspace.
 */
export function deriveNextStep(
  progress: ProgressResponse | null | undefined,
  levels: LevelsResponse | null | undefined,
  nowMs: number | null = null,
): NextStep | null {
  const pointer = progress?.pointer
  if (!pointer || pointer.node === 'done' || !levels) return null
  const byLevel = new Map(levels.levels.map((level) => [level.level_no, level]))
  // Only the levels this event runs are in the server list; never step into
  // a hidden level just because the pointer's level is closed.
  const maxLevel = Math.max(pointer.level_no, ...levels.levels.map((level) => level.level_no))
  let levelNo = pointer.level_no
  let node: 'explain' | 'exec' = pointer.node === 'exec' ? 'exec' : 'explain'
  while (levelNo <= maxLevel) {
    const current = byLevel.get(levelNo)
    if (current === undefined || !levelWindowClosed(current, nowMs)) break
    node = 'explain'
    levelNo += 1
  }
  const summary = byLevel.get(levelNo)
  if (summary === undefined) return null
  if (node === 'exec') {
    return {
      level_no: levelNo,
      node,
      target: `/level/${levelNo}/run`,
      label: `Resume Level ${levelNo} workspace`,
      note: summary.gate_allowed ? null : summary.gate_reason,
    }
  }
  return {
    level_no: levelNo,
    node,
    target: `/level/${levelNo}/explain`,
    label: `Open Level ${levelNo} explanation`,
    note: summary.gate_allowed ? null : summary.gate_reason,
  }
}
