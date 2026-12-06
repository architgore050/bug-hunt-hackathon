// Terminal-style panel for the bottom "Build and run" tab (v3.6 sections
// 10.0, 10.1, 10.4, 10.5).
//
// Shipped execution-plane flow, reused UNCHANGED from workspace-api.ts
// (routers/execution.py + execution/practice.py):
//   1. GET  /v1/execution/challenges/{challenge_version_id}/commands  (allowlist)
//   2. POST /v1/execution/sessions {workspace_id, level_no}           (ONE context)
//   3. POST /v1/execution/sessions/lease {session_id}                 (300 s lease)
//   4. POST /v1/execution/practice {session_id, challenge_version_id,
//                                   command_key, lease_token}         (202 queued)
//   5. GET  /v1/execution/practice/{job_id}  every 2 s until terminal
//   6. POST /v1/execution/practice/{job_id}/cancel                   (10.4)
//
// Honesty rules, matching CommandPanel.tsx:
//   - Typed text must resolve against the server allowlist (exact
//     key/label/template or a template prefix, see lib/terminal-matching.ts).
//     Anything else prints "command not found: <text> (only server-approved
//     commands can run)". Output is NEVER fabricated.
//   - Output renders as PLAIN TEXT nodes inside a <pre>, never as HTML or
//     markdown. This is a terminal-style UI over the capped poller, not a
//     shell: the input line only picks an allowlisted command to dispatch.
//   - Offline degradation applies only while the network is genuinely absent
//     (navigator.onLine === false); a backend rejection is surfaced, never
//     faked.
// History: up/down arrows cycle the last 50 typed commands; Ctrl+C cancels
// the active job if one is queued or running.

import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import type { JSX, KeyboardEvent } from 'react'
import {
  admitExecutionSession,
  cancelPracticeJob,
  commandKeyOf,
  commandLabelOf,
  commandPreviewOf,
  dispatchPracticeCommand,
  fetchPracticeJob,
  fetchWorkspaceCommands,
  issueSessionLease,
  mapParticipantJobStatus,
} from '../../../lib/workspace-api'
import type { PracticeJobStatus, WorkspaceCommandSpec } from '../../../lib/workspace-api'
import {
  applyJobPoll,
  initialJobView,
  isCommandJobStatus,
  shouldPollJob,
} from '../../../lib/workspace-sync/command-job'
import type { CommandJobView } from '../../../lib/workspace-sync/command-job'
import { cycleHistory, commandNotFoundLine, matchCommand, pushHistory } from '../../../lib/terminal-matching'
import { Button, Chip, EmptyState } from '../../../ui/components'

const POLL_ACTIVE_MS = 2000

/** One rendered terminal line; text only, never HTML. */
interface TerminalLine {
  id: number
  text: string
  /** Display variant: echoed commands, runner output, error lines. */
  kind: 'echo' | 'output' | 'status' | 'error'
}

/** Job status -> the classic terminal exit line. */
function exitLine(job: CommandJobView): string {
  if (job.status === 'completed') return job.exit_code === null ? 'exit code 0' : `exit code ${job.exit_code}`
  if (job.status === 'cancelled') return '^C'
  return `exit code ${job.exit_code ?? 1}`
}

/** Narrow a practice status payload into the panel view (five statuses only). */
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

export function TerminalPanel(props: {
  workspaceId: string | null
  /** Editable level number (server-owned); command contexts run on 3-4. */
  levelNo: number
  /** The challenge version the allowlist + dispatch are keyed to. */
  challengeVersionId: string | null
  /** Server-published allowlist; null = not loaded yet, [] = none published. */
  allowedCommands: WorkspaceCommandSpec[] | null
  /** Commands disabled entirely (read-only levels: disabled in UI and API). */
  disabled: boolean
  /** Runner availability from /v1/config; false renders the disabled banner. */
  runnerEnabled?: boolean | null
}): JSX.Element {
  const { workspaceId, levelNo, challengeVersionId, allowedCommands, disabled, runnerEnabled = null } = props

  const [commands, setCommands] = useState<WorkspaceCommandSpec[] | null>(allowedCommands)
  const [selectedKey, setSelectedKey] = useState<string>('')
  const [input, setInput] = useState('')
  const [history, setHistory] = useState<string[]>([])
  const [historyIndex, setHistoryIndex] = useState(0)
  const [lines, setLines] = useState<TerminalLine[]>([])
  const [job, setJob] = useState<CommandJobView | null>(null)
  const [dispatching, setDispatching] = useState(false)
  const [offline, setOffline] = useState(typeof navigator !== 'undefined' ? navigator.onLine === false : false)

  const lineSeq = useRef(0)
  const inputRef = useRef<HTMLInputElement | null>(null)

  const append = useCallback((text: string, kind: TerminalLine['kind'] = 'output'): void => {
    lineSeq.current += 1
    setLines((current) => [...current, { id: lineSeq.current, text, kind }])
  }, [])

  // Degrade to local ONLY on genuine network absence; recovery is automatic.
  useEffect(() => {
    const up = (): void => setOffline(false)
    const down = (): void => setOffline(true)
    window.addEventListener('online', up)
    window.addEventListener('offline', down)
    return () => {
      window.removeEventListener('online', up)
      window.removeEventListener('offline', down)
    }
  }, [])

  const canUseRunner = workspaceId !== null && challengeVersionId !== null && levelNo >= 3

  // When the server allowlist arrives via props, adopt it; otherwise fetch it
  // from the shipped execution allowlist endpoint (keyed by challenge version).
  useEffect(() => {
    if (allowedCommands !== null) {
      setCommands(allowedCommands)
      return
    }
    if (!canUseRunner) return
    let cancelled = false
    void fetchWorkspaceCommands(challengeVersionId as string)
      .then((res) => {
        if (!cancelled) {
          setCommands(res.commands)
          if (res.commands.length > 0) setSelectedKey((current) => current || commandKeyOf(res.commands[0]))
        }
      })
      .catch(() => {
        if (!cancelled) setCommands([])
      })
    return () => {
      cancelled = true
    }
  }, [allowedCommands, canUseRunner, challengeVersionId])

  useEffect(() => {
    if (commands && commands.length > 0 && !selectedKey) setSelectedKey(commandKeyOf(commands[0]))
  }, [commands, selectedKey])

  // Runner availability banner: the FIRST lines of the terminal while the
  // config query has not resolved yet, or when the runner is disabled (the
  // BuildPanel notice, restated as terminal banner lines instead of a panel).
  useEffect(() => {
    if (disabled || !canUseRunner) return
    if (runnerEnabled === null) {
      append('Checking runner availability...', 'status')
      return
    }
    if (runnerEnabled === false) {
      append('Running code is unavailable right now.', 'status')
      append('The runner is disabled for this workspace; typed commands cannot be dispatched.', 'status')
    }
  }, [runnerEnabled, disabled, canUseRunner, append])

  // The command list arriving is itself terminal state worth a banner line
  // (the operator learns what can be typed without opening the dropdown).
  useEffect(() => {
    if (disabled || !canUseRunner || commands === null) return
    if (commands.length === 0) {
      append('This challenge has no approved practice commands yet.', 'status')
      return
    }
    const names = commands.map((c) => commandPreviewOf(c)).filter(Boolean).join(' | ')
    append(`Approved commands: ${names}`, 'status')
  }, [commands, disabled, canUseRunner, append])

  // Poll while a job is queued/running; the pure transition helpers decide
  // when a terminal status stops the poller.
  const jobStatus = job?.status
  const jobId = job?.job_id
  useEffect(() => {
    if (!jobId || jobStatus === undefined || !shouldPollJob(jobStatus)) return
    const target = jobId
    const tick = (): void => {
      void fetchPracticeJob(target)
        .then((next) => {
          const status = mapParticipantJobStatus(next.status)
          const view = toJobView({ ...next, status })
          if (view) setJob((current) => applyJobPoll(current, view))
        })
        .catch(() => {
          append('Could not refresh job status; the runner will be asked again on the next tick.', 'error')
        })
    }
    const timer = window.setInterval(tick, POLL_ACTIVE_MS)
    return () => window.clearInterval(timer)
  }, [jobId, jobStatus, append])

  // Status transitions render as terminal lines, once per status change.
  const lastAnnounced = useRef<string | null>(null)
  const jobStatusText = job ? `${job.status} (job ${job.job_id.slice(0, 8)})` : null
  useEffect(() => {
    if (!jobStatusText || lastAnnounced.current === jobStatusText) return
    lastAnnounced.current = jobStatusText
    append(jobStatusText, 'status')
  }, [jobStatusText, append])

  const cancelJob = useCallback((): void => {
    if (!jobId || dispatching) return
    void cancelPracticeJob(jobId)
      .then((res) => {
        if (!res.cancelled) {
          append(res.reason ? `Could not cancel: ${res.reason}` : 'Could not cancel the job.', 'error')
        }
      })
      .catch(() => {
        append('Could not cancel the job.', 'error')
      })
  }, [jobId, dispatching, append])

  // Shipped dispatch flow: admit the session context once, take a short-lived
  // session lease per dispatch, then queue the practice command. Output is
  // appended line by line as the poller returns it; nothing is fabricated.
  const runCommand = useCallback(
    (key: string, echo: string): void => {
      if (!workspaceId || !key || !challengeVersionId || disabled || dispatching) return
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
          setJob(initialJobView({ job_id: dispatched.job_id, status, queue_position: null }))
          setDispatching(false)
        })
        .catch((err: unknown) => {
          if (typeof navigator !== 'undefined' && navigator.onLine === false) setOffline(true)
          append(err instanceof Error ? err.message : 'The runner rejected this command.', 'error')
          setDispatching(false)
        })
      append(echo, 'echo')
    },
    [workspaceId, challengeVersionId, levelNo, disabled, dispatching, append],
  )

  const submitInput = useCallback((): void => {
    const typed = input
    if (!typed.trim()) {
      // The Run button with an empty input line dispatches the selected
      // dropdown command, mirroring the selector affordance it sits next to.
      const selected = commands?.find((c) => commandKeyOf(c) === selectedKey)
      if (selected) runCommand(commandKeyOf(selected), `$ ${commandPreviewOf(selected)}`)
      return
    }
    setInput('')
    const nextHistory = pushHistory(history, typed)
    setHistory(nextHistory)
    setHistoryIndex(nextHistory.length)

    const spec = matchCommand(typed, commands)
    if (!spec) {
      append(commandNotFoundLine(typed), 'error')
      return
    }
    const key = commandKeyOf(spec)
    setSelectedKey(key)
    runCommand(key, `$ ${commandPreviewOf(spec)}`)
  }, [input, history, commands, selectedKey, runCommand, append])

  // History cycling + Ctrl+C, the classic terminal keybindings. Enter rides
  // the form submit (the input lives in a <form>), so it is not re-handled
  // here; ArrowUp/ArrowDown cycle the history and Ctrl+C cancels the active
  // job.
  const onKeyDown = useCallback(
    (event: KeyboardEvent<HTMLInputElement>): void => {
      if (event.key === 'Enter') {
        event.preventDefault()
        submitInput()
        return
      }
      if (event.ctrlKey && !event.altKey && !event.metaKey && (event.key === 'c' || event.key === 'C')) {
        event.preventDefault()
        append('^C', 'echo')
        if (jobId && jobStatus !== undefined && shouldPollJob(jobStatus)) cancelJob()
        return
      }
      if (event.key === 'ArrowUp') {
        event.preventDefault()
        const next = cycleHistory(history, historyIndex, 'up')
        setHistoryIndex(next.index)
        setInput(next.value)
        return
      }
      if (event.key === 'ArrowDown') {
        event.preventDefault()
        const next = cycleHistory(history, historyIndex, 'down')
        setHistoryIndex(next.index)
        setInput(next.value)
      }
    },
    [history, historyIndex, jobId, jobStatus, cancelJob, append, submitInput],
  )

  // Output lines: every poll's accumulated output is re-rendered; the job
  // output block is keyed by job_id so a re-dispatch starts a fresh block.
  const outputText = job && job.output.length > 0 ? job.output : ''

  useEffect(() => {
    if (inputRef.current) inputRef.current.focus()
  }, [])

  const historyHint = useMemo(() => {
    if (history.length === 0) return ''
    const newest = history[history.length - 1]
    return `last command: ${newest}`
  }, [history])

  if (disabled || !canUseRunner) {
    return (
      <EmptyState
        title="Commands are unavailable here"
        note={
          workspaceId === null || levelNo < 3
            ? 'This level has no editable workspace; practice runs open with the editable levels.'
            : 'The challenge version is not linked yet, so the command allowlist cannot be loaded.'
        }
      />
    )
  }

  return (
    <div className="terminal" aria-label="Workspace terminal">
      <pre className="terminal-log" aria-live="polite" aria-label="Terminal output">
        {lines.map((line) => (
          <span key={line.id} className={`terminal-line terminal-line-${line.kind}`}>
            {line.text}
          </span>
        ))}
        {job && outputText && (
          <span className="terminal-line terminal-line-output">
            {outputText}
          </span>
        )}
        {job && job.truncated && (
          <span className="terminal-line terminal-line-status">output truncated under the runner cap</span>
        )}
        {job && (job.status === 'completed' || job.status === 'failed' || job.status === 'cancelled') && (
          <span className="terminal-line terminal-line-status">{exitLine(job)}</span>
        )}
        {job && outputText === '' && job.status !== 'queued' && job.status !== 'running' && (
          <span className="terminal-line terminal-line-status">(no output)</span>
        )}
      </pre>
      <form
        className="terminal-input-row"
        onSubmit={(e) => {
          e.preventDefault()
          submitInput()
        }}
      >
        <label className="terminal-prompt" htmlFor="terminal-input">
          $
        </label>
        <input
          id="terminal-input"
          ref={inputRef}
          className="terminal-input"
          type="text"
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={onKeyDown}
          autoComplete="off"
          autoCapitalize="off"
          spellCheck={false}
          aria-label="Terminal command input"
          placeholder={
            commands && commands.length > 0 ? commandPreviewOf(commands[0] as WorkspaceCommandSpec) : 'no approved commands'
          }
          disabled={offline || runnerEnabled === false}
        />
        <span className="terminal-caret" aria-hidden="true" />
      </form>
      <div className="terminal-meta">
        <label className="sr-only" htmlFor="terminal-command-select">
          Approved command
        </label>
        <select
          id="terminal-command-select"
          value={selectedKey}
          onChange={(e) => {
            setSelectedKey(e.target.value)
            const spec = commands?.find((c) => commandKeyOf(c) === e.target.value)
            if (spec) setInput(commandPreviewOf(spec))
          }}
          disabled={!commands || commands.length === 0}
        >
          {!commands && <option value="">Loading allowlist...</option>}
          {commands && commands.length === 0 && <option value="">No approved commands published</option>}
          {commands?.map((command) => (
            <option key={commandKeyOf(command)} value={commandKeyOf(command)}>
              {commandLabelOf(command)}
            </option>
          ))}
        </select>
        <Button size="sm" variant="primary" onClick={() => submitInput()} disabled={offline || dispatching || !selectedKey}>
          {dispatching ? 'Dispatching...' : 'Run'}
        </Button>
        {job && shouldPollJob(job.status) && (
          <Button size="sm" onClick={cancelJob}>
            Cancel
          </Button>
        )}
        {offline && (
          <Chip tone="warn" title="No network connection; commands resume when the connection returns.">
            offline
          </Chip>
        )}
        {runnerEnabled === false && <Chip tone="muted" title="Runner disabled for this workspace">disabled</Chip>}
        {job && job.exit_code !== null && <span className="small muted">{`exit code ${job.exit_code}`}</span>}
        {historyHint && <span className="small muted terminal-history-hint">{historyHint}</span>}
      </div>
      <span className="sr-only" aria-live="polite">
        {job ? job.status : ''}
      </span>
    </div>
  )
}
