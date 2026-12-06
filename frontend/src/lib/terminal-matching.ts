// Terminal input matching + history cycling (v3.6 sections 10.0 / 10.1 / 10.5).
//
// The terminal panel is a front-end over the server-allowlisted command flow,
// not a shell: typed text resolves to at most ONE WorkspaceCommandSpec (exact
// key / label / template first, then a template prefix), and anything that
// resolves to nothing is reported honestly as "command not found" instead of
// being simulated. The helpers here are pure so tests drive them directly,
// exactly like workspace-sync/command-job.ts.

import type { WorkspaceCommandSpec } from './workspace-api'
import { commandKeyOf, commandLabelOf, commandPreviewOf } from './workspace-api'

/** Cap on remembered commands; classic terminals keep a bounded history. */
export const TERMINAL_HISTORY_LIMIT = 50

/** Normalize typed input: trim, collapse inner runs of spaces. */
function normalizeInput(raw: string): string {
  return raw.trim().replace(/\s+/g, ' ')
}

/**
 * Resolve typed text against the allowlist. Precedence (first hit wins):
 *   1. exact command_key ("npm-test")
 *   2. exact display name / legacy label ("Run full test suite")
 *   3. exact command_template ("npm test" - "npm test " with a trailing
 *      space normalizes to this too)
 *   4. command_template PREFIX match (typing "npm t" resolves to the
 *      command whose template is "npm test")
 * The prefix pass requires a non-empty normalized input and picks the
 * shortest template among the matching ones (so "npm" prefers the tightest
 * command, never an arbitrary first entry). Returns null when nothing
 * matches: the caller must print an honest error line, never fake output.
 */
export function matchCommand(
  input: string,
  commands: readonly WorkspaceCommandSpec[] | null | undefined,
): WorkspaceCommandSpec | null {
  const typed = normalizeInput(input)
  if (!typed || !commands || commands.length === 0) return null

  for (const command of commands) {
    if (commandKeyOf(command) === typed) return command
  }
  for (const command of commands) {
    const label = commandLabelOf(command)
    if (label && label === typed) return command
  }
  for (const command of commands) {
    const preview = commandPreviewOf(command)
    if (preview && preview === typed) return command
  }

  let best: WorkspaceCommandSpec | null = null
  let bestLength = Number.POSITIVE_INFINITY
  for (const command of commands) {
    const preview = commandPreviewOf(command)
    if (preview && preview.startsWith(typed) && preview !== typed) {
      if (preview.length < bestLength) {
        best = command
        bestLength = preview.length
      }
    }
  }
  return best
}

/**
 * History discipline: a submitted command is appended ONLY when it differs
 * from the newest entry (classic de-duplication) and the list is capped to
 * the last TERMINAL_HISTORY_LIMIT entries.
 */
export function pushHistory(history: readonly string[], command: string): string[] {
  const entry = normalizeInput(command)
  if (!entry) return [...history]
  if (history.length > 0 && history[history.length - 1] === entry) return [...history]
  const next = [...history, entry]
  return next.length > TERMINAL_HISTORY_LIMIT ? next.slice(next.length - TERMINAL_HISTORY_LIMIT) : next
}

/**
 * Cycle the history the way a terminal does. index is the cursor into
 * history (history.length = "on the input line, below every entry"); up
 * moves to an OLDER entry (or stays at the oldest), down moves NEWER (or
 * back to the empty input line). Returns the SAME cursor when history is
 * empty so a caller can treat it as stable.
 */
export function cycleHistory(
  history: readonly string[],
  index: number,
  direction: 'up' | 'down',
): { index: number; value: string } {
  if (history.length === 0) return { index, value: '' }
  if (direction === 'up') {
    const next = Math.max(0, index - 1)
    return { index: next, value: history[next] }
  }
  const next = index + 1
  if (next >= history.length) return { index: history.length, value: '' }
  return { index: next, value: history[next] }
}

/**
 * The honest error line for unmatched input. Kept here so the panel and the
 * tests agree on the exact wording; the phrase names the constraint (only
 * server-approved commands can run) instead of pretending the command ran.
 */
export function commandNotFoundLine(input: string): string {
  const typed = input.trim()
  return `command not found: ${typed} (only server-approved commands can run)`
}
