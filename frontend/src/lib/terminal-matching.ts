// Terminal input matching + history cycling (v3.6 sections 10.0 / 10.1 / 10.5).
//
// The terminal panel is a front-end over the server-allowlisted command flow,
// not a shell: typed text resolves to at most ONE WorkspaceCommandSpec, and
// anything that resolves to nothing is reported honestly as "command not
// found" instead of being simulated. Resolution is deterministic and
// ambiguity-free: exact identifiers win outright, and a template PREFIX is
// accepted only when it narrows to EXACTLY ONE command; a prefix shared by
// several commands is reported back as ambiguous so the operator can type
// more characters (or pick from the dropdown) instead of the panel silently
// guessing which command to run. The helpers here are pure so tests drive
// them directly, exactly like workspace-sync/command-job.ts.

import type { WorkspaceCommandSpec } from './workspace-api'
import { commandKeyOf, commandLabelOf, commandPreviewOf } from './workspace-api'

/** Cap on remembered commands; classic terminals keep a bounded history. */
export const TERMINAL_HISTORY_LIMIT = 50

/** Normalize typed input: trim, collapse inner runs of spaces. */
function normalizeInput(raw: string): string {
  return raw.trim().replace(/\s+/g, ' ')
}

/**
 * The outcome of resolving typed text against the allowlist.
 *
 *   kind 'exact'    - exactly one command: the caller may dispatch it.
 *   kind 'ambiguous'- the text is a prefix of SEVERAL command templates; the
 *                     caller must print the candidates, never guess one.
 *   null            - nothing matched: the caller prints the honest
 *                     "command not found" line.
 * The ambiguous candidate list is de-duplicated by command key, order
 * preserved, so the operator sees each runnable command exactly once.
 */
export type MatchCommandResult =
  | { kind: 'exact'; spec: WorkspaceCommandSpec }
  | { kind: 'ambiguous'; candidates: WorkspaceCommandSpec[] }

/**
 * Resolve typed text against the allowlist. Precedence (first hit wins):
 *   1. exact command_key ("npm-test")
 *   2. exact display name / legacy label ("Run full test suite")
 *   3. exact command_template ("npm test" - "npm test " with a trailing
 *      space normalizes to this too)
 *   4. command_template PREFIX match: ALL commands whose template starts
 *      with the typed text are collected. Exactly one unique match is
 *      accepted; more than one is returned as {kind:'ambiguous'} so the
 *      caller can name the candidates. No ordering tie-break exists because
 *      no arbitrary choice is ever made.
 * The prefix pass requires a non-empty normalized input. Returns null when
 * nothing matches: the caller must print an honest error line, never fake
 * output.
 */
export function matchCommand(
  input: string,
  commands: readonly WorkspaceCommandSpec[] | null | undefined,
): MatchCommandResult | null {
  const typed = normalizeInput(input)
  if (!typed || !commands || commands.length === 0) return null

  for (const command of commands) {
    if (commandKeyOf(command) === typed) return { kind: 'exact', spec: command }
  }
  for (const command of commands) {
    const label = commandLabelOf(command)
    if (label && label === typed) return { kind: 'exact', spec: command }
  }
  for (const command of commands) {
    const preview = commandPreviewOf(command)
    if (preview && preview === typed) return { kind: 'exact', spec: command }
  }

  // Prefix pass: every command whose template starts with the typed text.
  // Unique by command key so the same command listed twice is not reported
  // as two candidates; a single unique command resolves exactly.
  const seen = new Set<string>()
  const matches: WorkspaceCommandSpec[] = []
  for (const command of commands) {
    const preview = commandPreviewOf(command)
    if (!preview || !preview.startsWith(typed)) continue
    const key = commandKeyOf(command)
    if (seen.has(key)) continue
    seen.add(key)
    matches.push(command)
  }
  if (matches.length === 1) return { kind: 'exact', spec: matches[0] as WorkspaceCommandSpec }
  if (matches.length > 1) return { kind: 'ambiguous', candidates: matches }
  return null
}

/**
 * The single honest line printed for ambiguous input, e.g.
 *   ambiguous input "npm run": matches "npm run lint", "npm run test"
 *     (type more characters or pick from the dropdown)
 * The wording names the constraint instead of silently picking a command;
 * the list is the allowlist's own preview strings, quoted, comma-separated.
 */
export function ambiguousMatchLine(input: string, candidates: readonly WorkspaceCommandSpec[]): string {
  const typed = input.trim()
  const names = candidates.map((c) => `"${commandPreviewOf(c)}"`).join(', ')
  return `ambiguous input "${typed}": matches ${names} (type more characters or pick from the dropdown)`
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
    // The cursor may sit one past the newest entry right after a submission;
    // clamp so the first ArrowUp always recalls the command just run.
    const next = Math.max(0, Math.min(index, history.length) - 1)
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
