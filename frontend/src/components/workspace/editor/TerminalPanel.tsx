// Terminal-style panel for the bottom "Build and run" tab (v3.6 sections
// 10.0, 10.1, 10.4, 10.5).
//
// PRESENTATIONAL component over the multi-job console hook
// (lib/terminal-jobs.ts useTerminalConsole): the page (LevelWorkspace)
// instantiates the console OUTSIDE the bottom-tab conditional so tab
// switches never unmount the poller, and the jobs keep running with their
// output accumulating. This component adds only the input line, the classic
// terminal keybindings and the Run/Cancel affordances; every transcript line
// and job view comes from the console object.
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
//     key/label/template or an UNAMBIGUOUS template prefix, see
//     lib/terminal-matching.ts). A prefix shared by several commands prints
//     the candidates instead of silently picking one. Anything else prints
//     "command not found: <text> (only server-approved commands can run)".
//     Output is NEVER fabricated.
//   - Output renders as PLAIN TEXT nodes inside a <pre>, never as HTML or
//     markdown. This is a terminal-style UI over the capped poller, not a
//     shell: the input line only picks an allowlisted command to dispatch.
//   - Offline degradation applies only while the network is genuinely absent
//     (navigator.onLine === false); a backend rejection is surfaced, never
//     faked.
//   - Terminals allow CONCURRENT commands: the Run button stays enabled
//     while jobs run, and every dispatched job renders its own output block
//     (keyed by job_id) plus its exit line. Ctrl+C / the Cancel button act
//     on the NEWEST non-terminal job (the console's cancel target).
// History: up/down arrows cycle the last 50 typed commands.

import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import type { JSX, KeyboardEvent } from 'react'
import { commandKeyOf, commandLabelOf, commandPreviewOf } from '../../../lib/workspace-api'
import type { WorkspaceCommandSpec } from '../../../lib/workspace-api'
import { isTerminalJobStatus } from '../../../lib/workspace-sync/command-job'
import { cycleHistory } from '../../../lib/terminal-matching'
import { jobExitLine } from '../../../lib/terminal-jobs'
import type { TerminalConsole } from '../../../lib/terminal-jobs'
import { Button, Chip } from '../../../ui/components'
import './editor.css'

export function TerminalPanel(props: {
  /** The page-owned multi-job console (lib/terminal-jobs useTerminalConsole). */
  console: TerminalConsole
  /** Commands disabled entirely (read-only levels: disabled in UI and API). */
  disabled: boolean
}): JSX.Element {
  const { console: consoleApi, disabled } = props
  const { lines, jobs, history, commandsState, dispatching, submit, cancelActive, retryCommands } = consoleApi

  const [selectedKey, setSelectedKey] = useState<string>('')
  const [input, setInput] = useState('')
  const [historyIndex, setHistoryIndex] = useState(0)
  const [offline, setOffline] = useState(typeof navigator !== 'undefined' ? navigator.onLine === false : false)

  const inputRef = useRef<HTMLInputElement | null>(null)

  const commands = commandsState.state === 'ready' ? commandsState.commands : []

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

  useEffect(() => {
    if (commands.length > 0 && !selectedKey) setSelectedKey(commandKeyOf(commands[0] as WorkspaceCommandSpec))
  }, [commands, selectedKey])

  useEffect(() => {
    if (inputRef.current) inputRef.current.focus()
  }, [])

  const submitInput = useCallback((): void => {
    const typed = input
    if (!typed.trim()) {
      // The Run button with an empty input line dispatches the selected
      // dropdown command, mirroring the selector affordance it sits next to.
      const selected = commands.find((c) => commandKeyOf(c) === selectedKey)
      if (selected) submit(commandPreviewOf(selected))
      return
    }
    setInput('')
    setHistoryIndex(history.length)
    submit(typed)
  }, [input, history.length, commands, selectedKey, submit])

  const cancelTargetJob = consoleApi.cancelTarget
  const cancelKeyDown = useCallback(
    (event: KeyboardEvent<HTMLInputElement>): void => {
      if (event.key === 'Enter') {
        event.preventDefault()
        submitInput()
        return
      }
      if (event.ctrlKey && !event.altKey && !event.metaKey && (event.key === 'c' || event.key === 'C')) {
        event.preventDefault()
        setInput('')
        if (cancelTargetJob) cancelActive()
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
    [history, historyIndex, cancelTargetJob, cancelActive, submitInput],
  )

  const historyHint = useMemo(() => {
    if (history.length === 0) return ''
    const newest = history[history.length - 1]
    return `last command: ${newest}`
  }, [history])

  const busy = dispatching
  const runDisabled = offline || busy || commands.length === 0 || !selectedKey

  return (
    <div className="terminal" aria-label="Workspace terminal">
      <pre className="terminal-log" aria-live="polite" aria-label="Terminal output">
        {lines.map((line) => (
          <span key={line.id} className={`terminal-line terminal-line-${line.kind}`}>
            {line.text}
          </span>
        ))}
        {jobs.map((job) => {
          if (isTerminalJobStatus(job.status)) {
            return (
              <span key={job.job_id} className="terminal-job">
                {job.output.length > 0 && (
                  <span className="terminal-line terminal-line-output">{job.output}</span>
                )}
                {job.truncated && (
                  <span className="terminal-line terminal-line-status">output truncated under the runner cap</span>
                )}
                {job.output.length === 0 && (
                  <span className="terminal-line terminal-line-status">(no output)</span>
                )}
                <span className="terminal-line terminal-line-status">{jobExitLine(job)}</span>
              </span>
            )
          }
          return (
            <span key={job.job_id} className="terminal-job">
              {job.output.length > 0 && (
                <span className="terminal-line terminal-line-output">{job.output}</span>
              )}
              {job.truncated && (
                <span className="terminal-line terminal-line-status">output truncated under the runner cap</span>
              )}
            </span>
          )
        })}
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
          onKeyDown={cancelKeyDown}
          autoComplete="off"
          autoCapitalize="off"
          spellCheck={false}
          aria-label="Terminal command input"
          placeholder={
            commands.length > 0 ? commandPreviewOf(commands[0] as WorkspaceCommandSpec) : 'no approved commands'
          }
          disabled={offline || disabled}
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
            const spec = commands.find((c) => commandKeyOf(c) === e.target.value)
            if (spec) setInput(commandPreviewOf(spec))
          }}
          disabled={commands.length === 0}
        >
          {commandsState.state === 'loading' && <option value="">Loading allowlist...</option>}
          {commandsState.state === 'error' && <option value="">Could not load approved commands</option>}
          {commandsState.state === 'ready' && commands.length === 0 && (
            <option value="">No approved commands published</option>
          )}
          {commands.map((command) => (
            <option key={commandKeyOf(command)} value={commandKeyOf(command)}>
              {commandLabelOf(command)}
            </option>
          ))}
        </select>
        <Button
          size="sm"
          variant="primary"
          onClick={() => submitInput()}
          disabled={runDisabled}
        >
          {busy ? 'Dispatching...' : 'Run'}
        </Button>
        {cancelTargetJob && (
          <Button size="sm" onClick={cancelActive}>
            Cancel
          </Button>
        )}
        {commandsState.state === 'error' && (
          <Button size="sm" onClick={retryCommands}>
            Retry
          </Button>
        )}
        {offline && (
          <Chip tone="warn" title="No network connection; commands resume when the connection returns.">
            offline
          </Chip>
        )}
        {historyHint && <span className="small muted terminal-history-hint">{historyHint}</span>}
      </div>
      <span className="sr-only" aria-live="polite">
        {cancelTargetJob ? cancelTargetJob.status : ''}
      </span>
    </div>
  )
}

