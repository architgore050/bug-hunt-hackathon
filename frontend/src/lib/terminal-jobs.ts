// Multi-job terminal console (v3.6 sections 10.0, 10.1, 10.4, 10.5).
//
// The terminal panel's STATE MODEL lives here so it can be owned by the PAGE
// (LevelWorkspace), not by the bottom "Build and run" tab: the tab body
// unmounts on every tab switch, and a job dispatched from the build tab must
// keep polling and keep accumulating output while the operator reads the
// artifacts or outbox tabs. The panel component itself is presentational over
// this console; nothing here depends on the panel being mounted.
//
// The module splits in two, both testable through the Vite SSR pipeline:
//   1. PURE transitions (no React): the console state {lines, jobs} plus
//      appendLine / appendPollError / upsertJob / activeJobIds /
//      cancelTarget. Boundaries are enforced HERE, not by the render tree:
//      the transcript caps at TRANSCRIPT_MAX_LINES with one trim marker, poll
//      errors dedupe when consecutive, and the tracked-job list caps at
//      JOBS_MAX while NEVER dropping a non-terminal job. A job's OUTPUT is
//      stored per job (the server poller is the source of truth), never
//      copied into the transcript lines.
//   2. useTerminalConsole: the hook that binds the pure model to the shipped
//      execution API (workspace-api.ts, UNCHANGED helpers): allowlist load
//      with loading/ready/error/empty states, the session -> lease ->
//      dispatch flow, ONE 2 s interval that polls ALL non-terminal jobs, and
//      the classic terminal transcript (echo, status transitions, exit
//      lines). Output is NEVER fabricated: every line either echoes operator
//      input, reports a state change, or reports a failure the way the
//      panel's honesty doctrine states it.
//
// TerminalPanel.tsx consumes the console object this hook returns; the
// panel adds only the input line, the keybindings and the Run/Cancel
// affordances.

import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  admitExecutionSession,
  cancelPracticeJob,
  commandPreviewOf,
  dispatchPracticeCommand,
  fetchPracticeJob,
  fetchWorkspaceCommands,
  issueSessionLease,
  mapParticipantJobStatus,
} from './workspace-api'
import type { PracticeJobStatus, WorkspaceCommandSpec } from './workspace-api'
import {
  applyJobPoll,
  initialJobView,
  isCommandJobStatus,
  shouldPollJob,
} from './workspace-sync/command-job'
import type { CommandJobView } from './workspace-sync/command-job'
import { ambiguousMatchLine, commandNotFoundLine, matchCommand, pushHistory } from './terminal-matching'

/** Poll cadence for every non-terminal job, matching the shipped flow. */
const POLL_ACTIVE_MS = 2000

/** Transcript cap; the oldest lines are dropped past this bound. */
export const TRANSCRIPT_MAX_LINES = 400

/** Tracked-job cap; the OLDEST terminal job is dropped past this bound. */
export const JOBS_MAX = 12

/** One rendered terminal line; text only, never HTML. */
export interface TerminalLine {
  id: number
  text: string
  /** Display variant: echoed commands, runner output, status and error lines. */
  kind: 'echo' | 'output' | 'status' | 'error'
}

/** Trim marker kept at the transcript head once the cap has been hit. */
const TRIM_MARKER = '(older output trimmed)'

/** The console state the pure transitions below operate on. */
export interface TerminalConsoleState {
  lines: TerminalLine[]
  jobs: CommandJobView[]
}

/** Fresh line ids start at 1 and grow monotonically per console. */
let lineSeq = 0

/**
 * Append one line to the transcript, BOUNDED to TRANSCRIPT_MAX_LINES: past
 * the cap the OLDEST line is dropped and a single trim marker sits at the
 * head. The marker is never duplicated and never counted twice: it replaces
 * whatever sits at the head when the cap is exceeded, so the transcript is
 * always at most TRANSCRIPT_MAX_LINES long including the marker.
 */
export function appendLine(
  state: TerminalConsoleState,
  text: string,
  kind: TerminalLine['kind'] = 'output',
): TerminalConsoleState {
  lineSeq += 1
  const line: TerminalLine = { id: lineSeq, text, kind }
  if (state.lines.length < TRANSCRIPT_MAX_LINES) {
    return { ...state, lines: [...state.lines, line] }
  }
  // Cap hit: the marker takes the head slot (replacing itself when it is
  // already there, so it never duplicates) and the oldest real line drops.
  const hasMarker = state.lines[0]?.text === TRIM_MARKER
  const body = hasMarker ? state.lines.slice(1) : state.lines
  const kept = body.slice(Math.max(0, body.length - (TRANSCRIPT_MAX_LINES - 2)))
  return {
    ...state,
    lines: [{ id: hasMarker ? state.lines[0].id : line.id, text: TRIM_MARKER, kind: 'status' } as TerminalLine, ...kept, line],
  }
}

/**
 * Append a poll error line ONLY when the previous line is not the identical
 * text: a dead backend polled every 2 s must not grow the transcript with
 * the same complaint; a DIFFERENT error text always appends.
 */
export function appendPollError(state: TerminalConsoleState, text: string): TerminalConsoleState {
  const previous = state.lines[state.lines.length - 1]
  if (previous !== undefined && previous.text === text) return state
  return appendLine(state, text, 'error')
}

/**
 * Insert or update a tracked job by job_id (a poll result updates the SAME
 * job; a dispatch adds a new one). The list is bounded to JOBS_MAX: past the
 * cap the OLDEST TERMINAL job is dropped; a non-terminal job is NEVER
 * dropped, so a burst of concurrent dispatches keeps every live job
 * cancellable even past the bound.
 */
export function upsertJob(state: TerminalConsoleState, view: CommandJobView): TerminalConsoleState {
  const exists = state.jobs.some((job) => job.job_id === view.job_id)
  const jobs = exists
    ? state.jobs.map((job) => {
        const merged = job.job_id === view.job_id ? applyJobPoll(job, view) : job
        return merged ?? job
      })
    : [...state.jobs, view]
  if (jobs.length <= JOBS_MAX) return { ...state, jobs }
  // The bound applies to TERMINAL jobs: past the cap the OLDEST terminal job
  // is dropped. A non-terminal job is NEVER dropped and never forces a
  // terminal eviction, so a burst of concurrent dispatches keeps every live
  // job cancellable even past the bound (the list may exceed JOBS_MAX while
  // any job is live; the cap re-asserts itself as those jobs go terminal).
  const terminalCount = jobs.filter((job) => !shouldPollJob(job.status)).length
  if (terminalCount <= JOBS_MAX) return { ...state, jobs }
  const dropOldest = terminalCount - JOBS_MAX
  let seenTerminal = 0
  const bounded: CommandJobView[] = []
  for (const job of jobs) {
    if (shouldPollJob(job.status)) {
      bounded.push(job)
      continue
    }
    seenTerminal += 1
    if (seenTerminal > dropOldest) bounded.push(job)
  }
  return { ...state, jobs: bounded }
}

/** Ids of jobs still queued or running (the poller's target set). */
export function activeJobIds(jobs: readonly CommandJobView[]): string[] {
  return jobs.filter((job) => shouldPollJob(job.status)).map((job) => job.job_id)
}

/** The NEWEST non-terminal job; Ctrl+C / Cancel act on this one. */
export function cancelTarget(jobs: readonly CommandJobView[]): CommandJobView | null {
  for (let i = jobs.length - 1; i >= 0; i -= 1) {
    const job = jobs[i] as CommandJobView
    if (shouldPollJob(job.status)) return job
  }
  return null
}

/** Job status -> the classic terminal exit line. */
export function jobExitLine(job: CommandJobView): string {
  if (job.status === 'completed') return job.exit_code === null ? 'exit code 0' : `exit code ${job.exit_code}`
  if (job.status === 'cancelled') return '^C'
  return `exit code ${job.exit_code ?? 1}`
}

/** Narrow a practice status payload into the console view (five statuses only). */
function toJobView(next: PracticeJobStatus): CommandJobView | null {
  if (!isCommandJobStatus(next.status)) return null
  return {
    job_id: next.job_id,
    status: next.status,
    queue_position: null,
    output: next.output,
    truncated: next.output_truncated,
    exit_code: next.exit_code,
    error: null,
  }
}

/** Allowlist fetch states: a failed load is an ERROR, never "empty". */
export type CommandsState =
  | { state: 'loading' }
  | { state: 'ready'; commands: WorkspaceCommandSpec[] }
  | { state: 'error' }

/** The console object the panel renders; produced by useTerminalConsole. */
export interface TerminalConsole {
  /** Bounded transcript lines (echo, status, error; never job output). */
  lines: TerminalLine[]
  /** Tracked jobs, newest last; output renders per job from here. */
  jobs: CommandJobView[]
  /** Typed-command history (bounded, classic terminal semantics). */
  history: string[]
  /** Allowlist fetch state (gate-off mode only; free-form mode has none). */
  commandsState: CommandsState
  /** True when the event accepts typed command lines (execution.free_form). */
  freeForm: boolean
  /** True while a dispatch handshake (session/lease/practice) is in flight. */
  dispatching: boolean
  /** The newest non-terminal job, or null; Ctrl+C / Cancel act on it. */
  cancelTarget: CommandJobView | null
  /** Submit typed input: free-form text, or an allowlist-resolved command. */
  submit: (typed: string) => void
  /** Cancel the newest non-terminal job through the shipped endpoint. */
  cancelActive: () => void
  /** Re-fetch the allowlist after an error state (gate-off mode only). */
  retryCommands: () => void
}

/** Options for useTerminalConsole, all owned by the PAGE (LevelWorkspace). */
export interface UseTerminalConsoleOptions {
  workspaceId: string | null
  levelNo: number
  challengeVersionId: string | null
  /** Commands disabled entirely (Level 1: disabled in UI and API). */
  disabled: boolean
  /** Execution availability from /v1/config; false stops all fetching. */
  executionEnabled: boolean | null
  /** Free-form terminal input from /v1/config (execution.free_form). */
  freeForm?: boolean
  /** Lowest level the event lets use the runner (Level 1 never qualifies). */
  minLevel?: number
  /** Server-published allowlist; null = fetch from the execution endpoint. */
  allowedCommands: WorkspaceCommandSpec[] | null
}

/**
 * The multi-job terminal console hook. Owns the allowlist load, the dispatch
 * flow (admit session -> lease -> dispatch -> upsert job), ONE 2 s interval
 * polling EVERY non-terminal job, the bounded transcript and the typed-input
 * history. Because the page instantiates it outside any tab conditional, the
 * jobs keep polling and their output keeps accumulating across tab switches.
 */
export function useTerminalConsole(options: UseTerminalConsoleOptions): TerminalConsole {
  const {
    workspaceId,
    levelNo,
    challengeVersionId,
    disabled,
    executionEnabled,
    freeForm = false,
    minLevel = 3,
    allowedCommands,
  } = options

  const [state, setState] = useState<TerminalConsoleState>({ lines: [], jobs: [] })
  const [history, setHistory] = useState<string[]>([])
  const [commandsState, setCommandsState] = useState<CommandsState>(
    allowedCommands !== null ? { state: 'ready', commands: allowedCommands } : { state: 'loading' },
  )
  const [dispatching, setDispatching] = useState(false)

  const stateRef = useRef(state)
  stateRef.current = state

  /** Append a transcript line through the pure bounded transition. */
  const append = useCallback((text: string, kind: TerminalLine['kind'] = 'output'): void => {
    setState((current) => appendLine(current, text, kind))
  }, [])

  /** Append a poll error through the pure dedupe transition. */
  const appendError = useCallback((text: string): void => {
    setState((current) => appendPollError(current, text))
  }, [])

  /** Insert/update a job through the pure bounded transition. */
  const upsert = useCallback((view: CommandJobView): void => {
    setState((current) => upsertJob(current, view))
  }, [])

  const canUseRunner = workspaceId !== null && challengeVersionId !== null && levelNo >= minLevel && levelNo >= 2 && !disabled && executionEnabled === true

  /* ---------- allowlist load (loading / ready / error / empty) ---------- */

  const commandsTickRef = useRef(0)
  const loadCommands = useCallback(
    (challengeId: string): void => {
      const tick = (commandsTickRef.current += 1)
      setCommandsState({ state: 'loading' })
      void fetchWorkspaceCommands(challengeId)
        .then((res) => {
          if (tick !== commandsTickRef.current) return
          setCommandsState({ state: 'ready', commands: res.commands })
        })
        .catch(() => {
          if (tick !== commandsTickRef.current) return
          setCommandsState({ state: 'error' })
        })
    },
    [],
  )

  // Adopt a server-provided allowlist; otherwise fetch it once per challenge
  // version (retryCommands bumps the guard so a retry re-fetches). Free-form
  // mode never loads the allowlist: the terminal accepts typed input.
  useEffect(() => {
    if (freeForm) return
    if (allowedCommands !== null) {
      setCommandsState({ state: 'ready', commands: allowedCommands })
      return
    }
    if (!canUseRunner || !challengeVersionId) return
    loadCommands(challengeVersionId)
    return () => {
      commandsTickRef.current += 1
    }
  }, [freeForm, allowedCommands, canUseRunner, challengeVersionId, loadCommands])

  const retryCommands = useCallback((): void => {
    if (!canUseRunner || !challengeVersionId) return
    if (commandsState.state !== 'error') return
    loadCommands(challengeVersionId)
  }, [canUseRunner, challengeVersionId, commandsState.state, loadCommands])

  /* ---------- transcript banners ---------- */

  // Runner availability: the FIRST line of the transcript while the config
  // query has not resolved yet, restating the BuildPanel notice the disabled
  // path renders. The line prints once per resolution, not per render.
  const announcedRef = useRef<string | null>(null)
  useEffect(() => {
    if (!canUseRunner || freeForm) return
    if (executionEnabled === true) {
      if (announcedRef.current !== 'enabled') {
        announcedRef.current = 'enabled'
      }
      return
    }
    if (executionEnabled === null) {
      if (announcedRef.current !== 'checking') {
        announcedRef.current = 'checking'
        append('Checking command runner availability...', 'status')
      }
    }
  }, [executionEnabled, canUseRunner, freeForm, append])

  // The allowlist arriving is itself terminal state worth a banner line; the
  // ERROR state names the real problem so an unreachable runner is never
  // reported as "no approved commands".
  const commandsAnnouncedRef = useRef<string | null>(null)
  useEffect(() => {
    if (!canUseRunner || freeForm) return
    if (commandsState.state === 'error') {
      if (commandsAnnouncedRef.current !== 'error') {
        commandsAnnouncedRef.current = 'error'
        append('Could not load the approved command list; the runner was unreachable.', 'error')
      }
      return
    }
    if (commandsState.state !== 'ready') return
    const commands = commandsState.commands
    if (commands.length === 0) {
      if (commandsAnnouncedRef.current !== 'empty') {
        commandsAnnouncedRef.current = 'empty'
        append('This challenge has no approved practice commands yet.', 'status')
      }
      return
    }
    const names = commands.map((c) => commandPreviewOf(c)).filter(Boolean).join(' | ')
    if (commandsAnnouncedRef.current !== names) {
      commandsAnnouncedRef.current = names
      append(`Approved commands: ${names}`, 'status')
    }
  }, [commandsState, canUseRunner, freeForm, append])

  /* ---------- ONE interval polling every non-terminal job ---------- */

  const activeIds = activeJobIds(state.jobs)
  const activeKey = activeIds.join(',')
  useEffect(() => {
    if (activeKey === '' || !canUseRunner) return
    const ids = activeKey.split(',')
    const tick = (): void => {
      for (const id of ids) {
        void fetchPracticeJob(id)
          .then((next) => {
            const status = mapParticipantJobStatus(next.status)
            const view = toJobView({ ...next, status })
            if (view) upsert(view)
          })
          .catch(() => {
            appendError('Could not refresh job status; the runner will be asked again on the next tick.')
          })
      }
    }
    const timer = window.setInterval(tick, POLL_ACTIVE_MS)
    return () => window.clearInterval(timer)
    // activeKey is the serialized target set; the effect re-arms exactly when
    // the set of polled jobs changes.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeKey, canUseRunner, upsert, appendError])

  /* ---------- status transition + exit lines, once per change ---------- */

  // Each tracked job's status text prints once per change; the exit line
  // rides the panel render (per job, keyed by job_id) so it never duplicates.
  const announcedStatusesRef = useRef<Record<string, string>>({})
  useEffect(() => {
    const announcements: Array<{ text: string; kind: TerminalLine['kind'] }> = []
    for (const job of state.jobs) {
      const text = `${job.status} (job ${job.job_id.slice(0, 8)})`
      if (announcedStatusesRef.current[job.job_id] === text) continue
      announcedStatusesRef.current[job.job_id] = text
      announcements.push({ text, kind: 'status' })
    }
    if (announcements.length === 0) return
    setState((current) => {
      let next = current
      for (const item of announcements) next = appendLine(next, item.text, item.kind)
      return next
    })
  }, [state.jobs])

  /* ---------- dispatch flow ---------- */

  const submit = useCallback(
    (typedInput: string): void => {
      const typed = typedInput.trim()
      if (!typed) return
      const nextHistory = pushHistory(history, typed)
      setHistory(nextHistory)
      if (!workspaceId || !challengeVersionId || disabled || dispatching || !canUseRunner) return

      if (freeForm) {
        // Typed terminal input: echo the command, then the same shipped
        // session -> lease -> dispatch handshake (command_text instead of an
        // allowlist key). The server validates the argv; nothing is faked.
        append(`$ ${typed}`, 'echo')
        setDispatching(true)
        void admitExecutionSession(workspaceId, levelNo)
          .then((session) => {
            if (!session?.session_id) throw new Error('The runner did not admit a command context.')
            return issueSessionLease(session.session_id).then((lease) => ({
              session_id: session.session_id,
              lease_token: lease.lease_token,
            }))
          })
          .then(({ session_id, lease_token }) =>
            dispatchPracticeCommand({
              session_id,
              challenge_version_id: challengeVersionId,
              command_text: typed,
              lease_token,
            }),
          )
          .then((dispatched) => {
            const status = mapParticipantJobStatus(dispatched.status)
            upsert(initialJobView({ job_id: dispatched.job_id, status, queue_position: null }))
            setDispatching(false)
          })
          .catch((err: unknown) => {
            append(err instanceof Error ? err.message : 'The runner rejected this command.', 'error')
            setDispatching(false)
          })
        return
      }

      const commands = commandsState.state === 'ready' ? commandsState.commands : []
      const match = matchCommand(typed, commands)
      if (match === null) {
        append(commandNotFoundLine(typed), 'error')
        return
      }
      if (match.kind === 'ambiguous') {
        append(ambiguousMatchLine(typed, match.candidates), 'error')
        return
      }
      const spec = match.spec
      const key = spec.command_key ?? spec.id ?? ''
      if (!key) return
      setDispatching(true)
      void admitExecutionSession(workspaceId, levelNo)
        .then((session) => {
          if (!session?.session_id) throw new Error('The runner did not admit a command context.')
          return issueSessionLease(session.session_id).then((lease) => ({
            session_id: session.session_id,
            lease_token: lease.lease_token,
          }))
        })
        .then(({ session_id, lease_token }) =>
          dispatchPracticeCommand({
            session_id,
            challenge_version_id: challengeVersionId,
            command_key: key,
            lease_token,
          }),
        )
        .then((dispatched) => {
          const status = mapParticipantJobStatus(dispatched.status)
          upsert(initialJobView({ job_id: dispatched.job_id, status, queue_position: null }))
          setDispatching(false)
        })
        .catch((err: unknown) => {
          append(err instanceof Error ? err.message : 'The runner rejected this command.', 'error')
          setDispatching(false)
        })
      append(`$ ${commandPreviewOf(spec)}`, 'echo')
    },
    [
      workspaceId,
      challengeVersionId,
      levelNo,
      disabled,
      dispatching,
      canUseRunner,
      freeForm,
      commandsState,
      history,
      append,
      upsert,
    ],
  )

  /* ---------- cancellation of the newest non-terminal job ---------- */

  const target = cancelTarget(state.jobs)
  const cancelActive = useCallback((): void => {
    const job = cancelTarget(stateRef.current.jobs)
    if (!job || dispatching) return
    void cancelPracticeJob(job.job_id)
      .then((res) => {
        if (!res.cancelled) {
          append(res.reason ? `Could not cancel: ${res.reason}` : 'Could not cancel the job.', 'error')
        }
      })
      .catch(() => {
        append('Could not cancel the job.', 'error')
      })
  }, [dispatching, append])

  return useMemo(
    () => ({
      lines: state.lines,
      jobs: state.jobs,
      history,
      commandsState,
      freeForm,
      dispatching,
      cancelTarget: target,
      submit,
      cancelActive,
      retryCommands,
    }),
    [state.lines, state.jobs, history, commandsState, freeForm, dispatching, target, submit, cancelActive, retryCommands],
  )
}
