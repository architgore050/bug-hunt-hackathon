// Unit + client-render tests for the multi-job terminal console
// (src/lib/terminal-jobs.ts) and its presentational panel
// (src/components/workspace/editor/TerminalPanel.tsx). The PURE console
// transitions (appendLine bound, appendPollError dedupe, upsertJob multi-job
// tracking + JOBS_MAX, activeJobIds, cancelTarget) are driven directly
// through the Vite SSR pipeline exactly like workspace_command_job.test.mjs;
// the panel + hook contracts (second dispatch keeps BOTH jobs, cancel acts
// on the newest non-terminal job, ambiguous input prints the honest line,
// allowlist error vs empty states) run through the client render harness.

import assert from 'node:assert/strict'
import { test } from 'node:test'
import { createElement } from 'react'
import { createServer } from 'vite'

/* ---------- fixtures ---------- */

/** The shipped Option A allowlist shape (store.ts challengeCommands for cvA). */
function optionACommands() {
  return [
    {
      command_id: 'e5968707-6dc5-476e-8144-d887b4acf792',
      command_key: 'tc-l1',
      display_name: 'Run Level 1 checks',
      command_template: 'npm run tc:l1',
      toolchain_profile_id: 'node20',
      cwd: '/',
      enabled: true,
    },
    {
      command_id: 'c0dc001b-d370-4ddb-b546-7fbda8c7ff13',
      command_key: 'npm-test',
      display_name: 'Run full test suite',
      command_template: 'npm test',
      toolchain_profile_id: 'node20',
      cwd: '/',
      enabled: true,
    },
  ]
}

function jobView(jobId, status, output = '') {
  return {
    job_id: jobId,
    status,
    queue_position: null,
    output,
    truncated: false,
    exit_code: status === 'completed' ? 0 : null,
    error: null,
  }
}

function emptyState() {
  return { lines: [], jobs: [] }
}

/* ---------- pure console transitions (SSR tier) ---------- */

async function withTerminalJobsModule(run) {
  const server = await createServer({
    configFile: './vite.config.ts',
    server: { middlewareMode: true, ws: false },
    appType: 'custom',
    logLevel: 'error',
  })
  try {
    const mod = await server.ssrLoadModule('/src/lib/terminal-jobs.ts')
    return await run(mod)
  } finally {
    await server.close()
  }
}

test('appendLine keeps the transcript at TRANSCRIPT_MAX_LINES with ONE trim marker', async () => {
  await withTerminalJobsModule((mod) => {
    assert.equal(mod.TRANSCRIPT_MAX_LINES, 400)
    let state = emptyState()
    for (let i = 1; i <= 405; i++) state = mod.appendLine(state, `line-${i}`, 'output')
    assert.equal(state.lines.length, 400, 'the cap holds at 400 including the marker')
    assert.equal(state.lines[0].text, '(older output trimmed)', 'the single marker sits at the head')
    assert.equal(state.lines[1].text, 'line-7', 'the oldest lines dropped off the head')
    assert.equal(state.lines[399].text, 'line-405', 'the newest line stays')
    const markers = state.lines.filter((l) => l.text === '(older output trimmed)')
    assert.equal(markers.length, 1, 'the marker never duplicates')
    // One MORE append past the cap: the marker replaces itself, not stacks.
    state = mod.appendLine(state, 'line-406', 'output')
    assert.equal(state.lines.length, 400)
    assert.equal(state.lines.filter((l) => l.text === '(older output trimmed)').length, 1)
    assert.equal(state.lines[399].text, 'line-406')
  })
})

test('appendLine under the cap appends without any marker', async () => {
  await withTerminalJobsModule((mod) => {
    let state = emptyState()
    state = mod.appendLine(state, 'first', 'status')
    state = mod.appendLine(state, 'second', 'output')
    assert.deepEqual(
      state.lines.map((l) => l.text),
      ['first', 'second'],
    )
    assert.ok(state.lines.every((l) => l.text !== '(older output trimmed)'))
  })
})

test('appendPollError collapses consecutive identical errors and appends different ones', async () => {
  await withTerminalJobsModule((mod) => {
    let state = emptyState()
    const text = 'Could not refresh job status; the runner will be asked again on the next tick.'
    state = mod.appendPollError(state, text)
    state = mod.appendPollError(state, text)
    state = mod.appendPollError(state, text)
    assert.equal(
      state.lines.filter((l) => l.text === text).length,
      1,
      'a dead backend polled every 2 s does not grow the transcript',
    )
    const other = 'Could not refresh job status; the runner was unreachable.'
    state = mod.appendPollError(state, other)
    assert.equal(state.lines.length, 2, 'a DIFFERENT error text appends')
    // The identical text again AFTER a different line appends again.
    state = mod.appendPollError(state, text)
    assert.equal(state.lines.length, 3)
    assert.equal(state.lines[2].text, text)
  })
})

test('upsertJob tracks a SECOND job while the first stays non-terminal', async () => {
  await withTerminalJobsModule((mod) => {
    let state = emptyState()
    state = mod.upsertJob(state, jobView('job-1', 'queued'))
    state = mod.upsertJob(state, jobView('job-2', 'queued'))
    assert.deepEqual(
      state.jobs.map((j) => j.job_id),
      ['job-1', 'job-2'],
      'both dispatched jobs are tracked',
    )
    // The FIRST job's poll result still updates its own entry.
    state = mod.upsertJob(state, jobView('job-1', 'running', 'partial output 1'))
    assert.equal(state.jobs[0].status, 'running')
    assert.equal(state.jobs[0].output, 'partial output 1')
    assert.equal(state.jobs[1].status, 'queued', 'the second job is untouched')
    state = mod.upsertJob(state, jobView('job-1', 'completed', 'partial output 1\nfull output 1'))
    assert.equal(state.jobs[0].status, 'completed')
    assert.ok(state.jobs[0].output.includes('full output 1'))
    assert.equal(state.jobs[1].status, 'queued')
  })
})

test('upsertJob bounds the list to JOBS_MAX dropping only terminal jobs', async () => {
  await withTerminalJobsModule((mod) => {
    assert.equal(mod.JOBS_MAX, 12)
    let state = emptyState()
    for (let i = 1; i <= 12; i++) state = mod.upsertJob(state, jobView(`job-${i}`, 'completed'))
    state = mod.upsertJob(state, jobView('job-13', 'completed'))
    assert.equal(state.jobs.length, 12, 'the oldest terminal job dropped past the cap')
    assert.equal(state.jobs[0].job_id, 'job-2')
    assert.equal(state.jobs[11].job_id, 'job-13')
    // A non-terminal job is NEVER dropped, even past the bound.
    state = mod.upsertJob(state, jobView('job-14', 'running'))
    assert.equal(state.jobs.length, 13, 'the live job is kept past the bound')
    assert.ok(state.jobs.some((j) => j.job_id === 'job-14'))
    assert.equal(mod.activeJobIds(state.jobs).includes('job-14'), true)
  })
})

test('activeJobIds returns the non-terminal set and cancelTarget the newest one', async () => {
  await withTerminalJobsModule((mod) => {
    let state = emptyState()
    state = mod.upsertJob(state, jobView('job-1', 'completed'))
    state = mod.upsertJob(state, jobView('job-2', 'queued'))
    state = mod.upsertJob(state, jobView('job-3', 'running'))
    state = mod.upsertJob(state, jobView('job-4', 'completed'))
    state = mod.upsertJob(state, jobView('job-5', 'queued'))
    assert.deepEqual(mod.activeJobIds(state.jobs), ['job-2', 'job-3', 'job-5'])
    assert.equal(mod.cancelTarget(state.jobs).job_id, 'job-5', 'Ctrl+C acts on the newest live job')
    // Older live jobs stay tracked after the newest is cancelled.
    state = mod.upsertJob(state, jobView('job-5', 'cancelled'))
    assert.equal(mod.cancelTarget(state.jobs).job_id, 'job-3')
    assert.deepEqual(mod.activeJobIds(state.jobs), ['job-2', 'job-3'])
  })
})

test('jobExitLine maps every terminal status to the classic exit line', async () => {
  await withTerminalJobsModule((mod) => {
    assert.equal(mod.jobExitLine(jobView('j', 'completed')), 'exit code 0')
    assert.equal(mod.jobExitLine({ ...jobView('j', 'completed'), exit_code: 3 }), 'exit code 3')
    assert.equal(mod.jobExitLine(jobView('j', 'cancelled')), '^C')
    assert.equal(mod.jobExitLine(jobView('j', 'failed')), 'exit code 1')
    assert.equal(mod.jobExitLine({ ...jobView('j', 'failed'), exit_code: 2 }), 'exit code 2')
  })
})

/* ---------- component + hook contracts (client render tier) ---------- */

async function pressEnter(el) {
  const { act, win } = await import('./render/client/setup.mjs')
  await act(async () => {
    el.dispatchEvent(new win.KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true }))
  })
}

/** Advance real time past the 2 s poll interval inside the act scope. */
async function pumpPollTick() {
  const { act } = await import('./render/client/setup.mjs')
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 2150))
  })
}

/** Mount the console OWNER + panel the way LevelWorkspace does. The stub is
 * installed HERE (once, from the routes array) and uninstalled by the
 * caller's finally block; never install a second stub around this call, the
 * second installFetchStub would override the first and serve only 500s. */
async function mountConsoleHarness(server, routes, props) {
  const { useTerminalConsole } = await server.ssrLoadModule('/src/lib/terminal-jobs.ts')
  const { TerminalPanel } = await server.ssrLoadModule('/src/components/workspace/editor/TerminalPanel.tsx')
  const { installFetchStub, uninstallFetchStub } = await server.ssrLoadModule('/tests/render/client/setup.mjs')
  const calls = installFetchStub(routes)
  const { createElement } = await import('react')
  const { mountPage } = await import('./render/client/setup.mjs')
  function Owner() {
    const consoleApi = useTerminalConsole(props)
    return createElement(TerminalPanel, { console: consoleApi, disabled: props.disabled })
  }
  const page = await mountPage(createElement(Owner))
  return { page, calls, uninstall: uninstallFetchStub }
}

function terminalRoutes(jobs) {
  const routes = [
    { url: '/v1/execution/sessions', method: 'POST', status: 200, body: { session_id: 'sess-1', admitted: true, level_no: 3 } },
    { url: '/v1/execution/sessions/lease', method: 'POST', status: 200, body: { lease_token: 'lease-1', ttl_s: 300 } },
  ]
  for (const job of jobs) {
    routes.push({ url: `/v1/execution/practice/${job.job_id}`, method: 'GET', status: 200, body: job })
  }
  return routes
}

test('TerminalPanel prints the honest command-not-found line and never dispatches unmatched input', async () => {
  const server = await createServer({
    configFile: './vite.config.ts',
    server: { middlewareMode: true, ws: false },
    appType: 'custom',
    logLevel: 'error',
  })
  let harness = null
  try {
    harness = await mountConsoleHarness(
      server,
      [
        { url: '/v1/execution/challenges/cv-a/commands', status: 200, body: { commands: optionACommands() } },
      ],
      {
        workspaceId: 'ws-1',
        levelNo: 3,
        challengeVersionId: 'cv-a',
        disabled: false,
        executionEnabled: true,
        allowedCommands: null,
      },
    )
    const { page, calls } = harness
      const input = page.$('#terminal-input')
      assert.ok(input, 'the terminal input line renders with a real <input>')
      assert.ok(page.$('.terminal-log'), 'the scrolling terminal log renders')
      await pumpPollTickOnce()
      const { type } = await import('./render/client/setup.mjs')
      await type(input, 'ls')
      await pressEnter(input)
      const text = page.text()
      assert.ok(
        text.includes('command not found: ls (only server-approved commands can run)'),
        'unmatched input prints the honest error line',
      )
      assert.equal(
        calls.filter((c) => c.url.includes('/v1/execution/')).length,
        1,
        'only the allowlist GET fired; no execution endpoint is hit for unmatched input',
      )
      await page.unmount()
  } finally {
    if (harness) harness.uninstall()
    await server.close()
  }
})

async function pumpPollTickOnce() {
  const { act } = await import('./render/client/setup.mjs')
  await act(async () => {
    for (let i = 0; i < 6; i++) await new Promise((resolve) => setImmediate(resolve))
  })
}

test('ambiguous input prints the candidates line and dispatches nothing', async () => {
  const server = await createServer({
    configFile: './vite.config.ts',
    server: { middlewareMode: true, ws: false },
    appType: 'custom',
    logLevel: 'error',
  })
  let harness = null
  try {
    const npmRun = [
      { command_key: 'npm-lint', display_name: 'Lint the workspace', command_template: 'npm run lint', enabled: true },
      { command_key: 'npm-test', display_name: 'Test the workspace', command_template: 'npm run test', enabled: true },
    ]
    harness = await mountConsoleHarness(
      server,
      [{ url: '/v1/execution/challenges/cv-a/commands', status: 200, body: { commands: npmRun } }],
      {
        workspaceId: 'ws-1',
        levelNo: 3,
        challengeVersionId: 'cv-a',
        disabled: false,
        executionEnabled: true,
        allowedCommands: null,
      },
    )
    const { page, calls } = harness
      const input = page.$('#terminal-input')
      await pumpPollTickOnce()
      const { type } = await import('./render/client/setup.mjs')
      await type(input, 'npm run')
      await pressEnter(input)
      const text = page.text()
      assert.ok(
        text.includes('ambiguous input "npm run": matches "npm run lint", "npm run test"'),
        'the ambiguous line names both candidates',
      )
      assert.ok(
        text.includes('(type more characters or pick from the dropdown)'),
        'the line tells the operator how to disambiguate',
      )
      assert.equal(
        calls.filter((c) => c.url.includes('/v1/execution/')).length,
        1,
        'no session/lease/practice call fired for ambiguous input',
      )
      await page.unmount()
  } finally {
    if (harness) harness.uninstall()
    await server.close()
  }
})

test('a second dispatch while the first job is non-terminal keeps BOTH jobs updating', async () => {
  const server = await createServer({
    configFile: './vite.config.ts',
    server: { middlewareMode: true, ws: false },
    appType: 'custom',
    logLevel: 'error',
  })
  let harness = null
  try {
    // Two dispatches answer job-1 then job-2 (the practice POST route
    // matches most-recently-added first, so the SECOND call gets job-2).
    let practiceCall = 0
    harness = await mountConsoleHarness(
      server,
      [
        { url: '/v1/execution/challenges/cv-a/commands', status: 200, body: { commands: optionACommands() } },
        { url: '/v1/execution/sessions', method: 'POST', status: 200, body: { session_id: 'sess-1', admitted: true, level_no: 3 } },
        { url: '/v1/execution/sessions/lease', method: 'POST', status: 200, body: { lease_token: 'lease-1', ttl_s: 300 } },
        {
          url: '/v1/execution/practice',
          method: 'POST',
          status: 202,
          body: () => {
            practiceCall += 1
            return { job_id: practiceCall === 1 ? 'job-1' : 'job-2', status: 'queued', command_key: 'npm-test' }
          },
        },
        { url: /\/v1\/execution\/practice\/job-1$/, method: 'GET', status: 200, body: { job_id: 'job-1', status: 'completed', exit_code: 0, output: 'output for job 1\n3 passed', output_truncated: false } },
        { url: /\/v1\/execution\/practice\/job-2$/, method: 'GET', status: 200, body: { job_id: 'job-2', status: 'running', exit_code: null, output: 'partial output for job 2', output_truncated: false } },
      ],
      {
        workspaceId: 'ws-2',
        levelNo: 3,
        challengeVersionId: 'cv-a',
        disabled: false,
        executionEnabled: true,
        allowedCommands: null,
      },
    )
    const { page, calls } = harness
      const input = page.$('#terminal-input')
      await pumpPollTickOnce()
      const { type } = await import('./render/client/setup.mjs')
      // First dispatch.
      await type(input, 'npm test')
      await pressEnter(input)
      // Second dispatch while job-1 is still queued/running.
      await type(input, 'npm run tc:l1')
      await pressEnter(input)
      await pumpPollTick()
      const text = page.text()
      assert.ok(text.includes('$ npm test'), 'the first echoed command renders')
      assert.ok(text.includes('$ npm run tc:l1'), 'the second echoed command renders')
      assert.ok(text.includes('output for job 1'), "the FIRST job's output still renders after the second dispatch")
      assert.ok(text.includes('3 passed'), 'the first job completed with its output visible')
      assert.ok(text.includes('partial output for job 2'), 'the SECOND job renders its own output block')
      assert.ok(text.includes('exit code 0'), 'the first job exit line renders')
      // The second job stays non-terminal: the cancel target.
      assert.ok(page.$('button') && text.includes('Cancel'), 'the Cancel control renders while job-2 runs')
      const jobPolls = calls.filter((c) => c.method === 'GET' && c.url.includes('/practice/job-'))
      assert.ok(
        jobPolls.some((c) => c.url.includes('job-1')) && jobPolls.some((c) => c.url.includes('job-2')),
        'the poller polls BOTH jobs',
      )
      await page.unmount()
  } finally {
    if (harness) harness.uninstall()
    await server.close()
  }
})

test('the cancel target after multiple dispatches is the newest non-terminal job', async () => {
  const server = await createServer({
    configFile: './vite.config.ts',
    server: { middlewareMode: true, ws: false },
    appType: 'custom',
    logLevel: 'error',
  })
  let harness = null
  try {
    let practiceCall = 0
    harness = await mountConsoleHarness(
      server,
      [
        { url: '/v1/execution/challenges/cv-a/commands', status: 200, body: { commands: optionACommands() } },
        { url: '/v1/execution/sessions', method: 'POST', status: 200, body: { session_id: 'sess-1', admitted: true, level_no: 3 } },
        { url: '/v1/execution/sessions/lease', method: 'POST', status: 200, body: { lease_token: 'lease-1', ttl_s: 300 } },
        {
          url: '/v1/execution/practice',
          method: 'POST',
          status: 202,
          body: () => {
            practiceCall += 1
            return { job_id: `job-${practiceCall}`, status: 'queued', command_key: 'npm-test' }
          },
        },
        { url: /\/v1\/execution\/practice\/job-1$/, method: 'GET', status: 200, body: { job_id: 'job-1', status: 'queued', exit_code: null, output: '', output_truncated: false } },
        { url: /\/v1\/execution\/practice\/job-2$/, method: 'GET', status: 200, body: { job_id: 'job-2', status: 'queued', exit_code: null, output: '', output_truncated: false } },
        { url: /\/v1\/execution\/practice\/job-2\/cancel/, method: 'POST', status: 200, body: { job_id: 'job-2', cancelled: true } },
      ],
      {
        workspaceId: 'ws-3',
        levelNo: 3,
        challengeVersionId: 'cv-a',
        disabled: false,
        executionEnabled: true,
        allowedCommands: null,
      },
    )
    const { page, calls } = harness
      const input = page.$('#terminal-input')
      await pumpPollTickOnce()
      const { type, click } = await import('./render/client/setup.mjs')
      await type(input, 'npm test')
      await pressEnter(input)
      await pumpPollTickOnce()
      await type(input, 'npm run tc:l1')
      await pressEnter(input)
      await pumpPollTickOnce()
      // Click the Cancel button: it must act on job-2 (the newest), not job-1.
      const buttons = page.$$('button')
      const cancel = buttons.find((b) => b.textContent === 'Cancel')
      assert.ok(cancel, 'the Cancel button renders while jobs are non-terminal')
      await click(cancel)
      const cancels = calls.filter((c) => c.method === 'POST' && c.url.endsWith('/cancel'))
      assert.equal(cancels.length, 1, 'exactly one cancel fired')
      assert.ok(cancels[0].url.includes('job-2'), 'the cancel targets the NEWEST non-terminal job')
      await page.unmount()
  } finally {
    if (harness) harness.uninstall()
    await server.close()
  }
})

test('free-form terminal: one prompt dispatches command_text and renders output plus exit code', async () => {
  const server = await createServer({
    configFile: './vite.config.ts',
    server: { middlewareMode: true, ws: false },
    appType: 'custom',
    logLevel: 'error',
  })
  let harness = null
  try {
    harness = await mountConsoleHarness(
      server,
      [
        { url: '/v1/execution/sessions', method: 'POST', status: 200, body: { session_id: 'sess-1', admitted: true, level_no: 2 } },
        { url: '/v1/execution/sessions/lease', method: 'POST', status: 200, body: { lease_token: 'lease-1', ttl_s: 300 } },
        {
          url: '/v1/execution/practice',
          method: 'POST',
          status: 202,
          body: { job_id: 'job-1', status: 'queued', command_key: null },
        },
        {
          url: /\/v1\/execution\/practice\/job-1$/,
          method: 'GET',
          status: 200,
          body: { job_id: 'job-1', status: 'completed', exit_code: 0, output: '42\n', output_truncated: false },
        },
      ],
      {
        workspaceId: 'ws-free',
        levelNo: 2,
        challengeVersionId: 'cv-a',
        disabled: false,
        executionEnabled: true,
        freeForm: true,
        minLevel: 2,
        allowedCommands: null,
      },
    )
    const { page, calls } = harness
    const input = page.$('#terminal-input')
    assert.ok(input, 'the terminal prompt renders')
    assert.equal(page.$('select'), null, 'no allowlist selector in the plain terminal')
    assert.equal(page.$$('button').length, 0, 'no Run button in the plain terminal')
    const { type, act, win } = await import('./render/client/setup.mjs')
    await type(input, 'python3 -c "print(6*7)"')
    await pressEnter(input)
    await pumpPollTick()
    const dispatches = calls.filter((c) => c.method === 'POST' && c.url === '/v1/execution/practice')
    assert.equal(dispatches.length, 1, 'Enter dispatched exactly one command')
    const body = JSON.parse(dispatches[0].body)
    assert.equal(body.command_text, 'python3 -c "print(6*7)"', 'the typed line is sent as command_text')
    assert.equal(body.command_key, undefined, 'free-form input sends no allowlist key')
    assert.equal(
      calls.filter((c) => c.url.includes('/commands')).length,
      0,
      'free-form mode never fetches the allowlist',
    )
    const text = page.text()
    assert.ok(text.includes('$ python3 -c "print(6*7)"'), 'the command echoes behind the prompt')
    assert.ok(!text.includes('Approved commands'), 'no permission banner in the plain terminal')
    assert.ok(text.includes('42'), 'the command output renders')
    assert.ok(text.includes('exit code 0'), 'the exit code renders')
    // Up recalls the last command client-side.
    await act(async () => {
      input.dispatchEvent(new win.KeyboardEvent('keydown', { key: 'ArrowUp', bubbles: true, cancelable: true }))
    })
    assert.equal(input.value, 'python3 -c "print(6*7)"', 'ArrowUp recalls the last command')
    await page.unmount()
  } finally {
    if (harness) harness.uninstall()
    await server.close()
  }
})

test('the allowlist ERROR state prints the unreachable-runner line (never "empty")', async () => {
  const server = await createServer({
    configFile: './vite.config.ts',
    server: { middlewareMode: true, ws: false },
    appType: 'custom',
    logLevel: 'error',
  })
  let harness = null
  try {
    harness = await mountConsoleHarness(
      server,
      [
        {
          url: '/v1/execution/challenges/cv-a/commands',
          status: 500,
          body: { error: { code: 'RUNNER_UNAVAILABLE', message: 'runner down', request_id: 'r1', details: {} } },
        },
      ],
      {
        workspaceId: 'ws-4',
        levelNo: 3,
        challengeVersionId: 'cv-a',
        disabled: false,
        executionEnabled: true,
        allowedCommands: null,
      },
    )
    const { page } = harness
    await pumpPollTickOnce()
    const text = page.text()
    assert.ok(
      text.includes('Could not load the approved command list; the runner was unreachable.'),
      'the error state prints the connectivity line',
    )
    assert.ok(!text.includes('This challenge has no approved practice commands yet.'), 'an error is never reported as empty')
    assert.equal(page.$$('button').length, 0, 'the plain terminal has no Run or Retry buttons')
    await page.unmount()
  } finally {
    if (harness) harness.uninstall()
    await server.close()
  }
})

test('the allowlist EMPTY state keeps the no-approved-commands line (honest empty, not error)', async () => {
  const server = await createServer({
    configFile: './vite.config.ts',
    server: { middlewareMode: true, ws: false },
    appType: 'custom',
    logLevel: 'error',
  })
  let harness = null
  try {
    harness = await mountConsoleHarness(
      server,
      [{ url: '/v1/execution/challenges/cv-a/commands', status: 200, body: { commands: [] } }],
      {
        workspaceId: 'ws-5',
        levelNo: 3,
        challengeVersionId: 'cv-a',
        disabled: false,
        executionEnabled: true,
        allowedCommands: null,
      },
    )
    const { page, calls } = harness
    await pumpPollTickOnce()
    const text = page.text()
    assert.ok(
      text.includes('This challenge has no approved practice commands yet.'),
      'the genuine empty state keeps its honest line',
    )
    assert.ok(!text.includes('Could not load the approved command list'), 'an empty allowlist is not an error')
    await page.unmount()
  } finally {
    if (harness) harness.uninstall()
    await server.close()
  }
})
