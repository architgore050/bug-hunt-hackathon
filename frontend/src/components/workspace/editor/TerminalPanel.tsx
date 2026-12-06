// Plain terminal panel for the bottom "Build and run" tab (v3.6 sections
// 10.0, 10.1, 10.4, 10.5).
//
// PRESENTATIONAL component over the multi-job console hook
// (lib/terminal-jobs.ts useTerminalConsole): the page (LevelWorkspace)
// instantiates the console OUTSIDE the bottom-tab conditional so tab
// switches never unmount the poller, and the jobs keep running with their
// output accumulating. This component adds only the scrollback, the prompt
// input line and the classic terminal keybindings.
//
// Shipped execution-plane flow, reused UNCHANGED from workspace-api.ts
// (routers/execution.py + execution/practice.py):
//   1. POST /v1/execution/sessions {workspace_id, level_no}
//   2. POST /v1/execution/sessions/lease {session_id}
//   3. POST /v1/execution/practice {session_id, challenge_version_id,
//                                   command_text | command_key, lease_token}
//   4. GET  /v1/execution/practice/{job_id} every 2 s until terminal
//   5. POST /v1/execution/practice/{job_id}/cancel (Ctrl+C / Cancel)
//
// There is ONE prompt input and no Run button: Enter submits, Up/Down recall
// history (client-side), Ctrl+C cancels the newest running job. In free-form
// mode (execution.free_form) the typed line is the command; otherwise typed
// text resolves against the server allowlist (lib/terminal-matching.ts) and
// unmatched input prints the honest "command not found" line.
//
// Output renders as PLAIN TEXT nodes inside a <pre>, never as HTML or
// markdown. This is a terminal over the capped poller, not an interactive
// shell: one bounded argv per command, no shell, server-owned limits.

import { useCallback, useEffect, useRef, useState } from 'react'
import type { JSX, KeyboardEvent } from 'react'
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
  const { lines, jobs, history, dispatching, submit, cancelActive, cancelTarget } = consoleApi

  const [input, setInput] = useState('')
  const [historyIndex, setHistoryIndex] = useState(0)
  const [offline, setOffline] = useState(typeof navigator !== 'undefined' ? navigator.onLine === false : false)

  const inputRef = useRef<HTMLInputElement | null>(null)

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
    if (inputRef.current) inputRef.current.focus()
  }, [])

  const submitInput = useCallback((): void => {
    const typed = input
    if (!typed.trim()) return
    setInput('')
    // One past the newest entry; cycleHistory clamps so the first ArrowUp
    // recalls the command that was just submitted.
    setHistoryIndex(history.length + 1)
    submit(typed)
  }, [input, history.length, submit])

  const onKeyDown = useCallback(
    (event: KeyboardEvent<HTMLInputElement>): void => {
      if (event.key === 'Enter') {
        event.preventDefault()
        submitInput()
        return
      }
      if (event.ctrlKey && !event.altKey && !event.metaKey && (event.key === 'c' || event.key === 'C')) {
        event.preventDefault()
        setInput('')
        if (cancelTarget) cancelActive()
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
    [history, historyIndex, cancelTarget, cancelActive, submitInput],
  )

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
          onKeyDown={onKeyDown}
          autoComplete="off"
          autoCapitalize="off"
          spellCheck={false}
          aria-label="Terminal command input"
          placeholder={dispatching ? 'Running...' : 'Type a command and press Enter'}
          disabled={offline || disabled}
        />
        <span className="terminal-caret" aria-hidden="true" />
      </form>
      {(cancelTarget || offline) && (
        <div className="terminal-meta">
          {cancelTarget && (
            <Button size="sm" onClick={cancelActive}>
              Cancel
            </Button>
          )}
          {offline && (
            <Chip tone="warn" title="No network connection; commands resume when the connection returns.">
              offline
            </Chip>
          )}
        </div>
      )}
      <span className="sr-only" aria-live="polite">
        {cancelTarget ? cancelTarget.status : ''}
      </span>
    </div>
  )
}
