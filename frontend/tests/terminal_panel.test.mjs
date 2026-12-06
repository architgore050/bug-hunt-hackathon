// Unit tests for the terminal panel's pure modules: src/lib/terminal-matching.ts
// (allowlist matching + history cycling) and the TerminalPanel component's
// honest "command not found" contract (10.0/10.1/10.5). Matching and history
// are pure functions, so the bulk of the suite drives them directly through
// the Vite SSR pipeline exactly like workspace_command_job.test.mjs; the
// component contract (unmatched input prints the honest error line and never
// dispatches) is covered through the client render harness.

import assert from 'node:assert/strict'
import { test } from 'node:test'
import { createServer } from 'vite'

async function withTerminalModule(run) {
  const server = await createServer({
    configFile: './vite.config.ts',
    server: { middlewareMode: true, ws: false },
    appType: 'custom',
    logLevel: 'error',
  })
  try {
    const mod = await server.ssrLoadModule('/src/lib/terminal-matching.ts')
    return await run(mod)
  } finally {
    await server.close()
  }
}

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

/* ---------- matchCommand ---------- */

test('exact command_key match resolves the spec', async () => {
  await withTerminalModule((mod) => {
    const spec = mod.matchCommand('npm-test', optionACommands())
    assert.equal(spec.command_key, 'npm-test')
    assert.equal(spec.command_template, 'npm test')
  })
})

test('exact display_name match resolves the spec', async () => {
  await withTerminalModule((mod) => {
    const spec = mod.matchCommand('Run full test suite', optionACommands())
    assert.equal(spec.command_key, 'npm-test')
  })
})

test('exact command_template match resolves the spec', async () => {
  await withTerminalModule((mod) => {
    const spec = mod.matchCommand('npm test', optionACommands())
    assert.equal(spec.command_key, 'npm-test')
    const l1 = mod.matchCommand('npm run tc:l1', optionACommands())
    assert.equal(l1.command_key, 'tc-l1')
  })
})

test('trailing and duplicated spaces normalize before matching', async () => {
  await withTerminalModule((mod) => {
    const spec = mod.matchCommand('npm test ', optionACommands())
    assert.equal(spec.command_key, 'npm-test')
    const doubled = mod.matchCommand('  npm   test  ', optionACommands())
    assert.equal(doubled.command_key, 'npm-test')
  })
})

test('template prefix match resolves to the tightest command', async () => {
  await withTerminalModule((mod) => {
    // "npm t" is a prefix of "npm test" only, not of "npm run tc:l1".
    const spec = mod.matchCommand('npm t', optionACommands())
    assert.equal(spec.command_key, 'npm-test')
    // "npm" prefixes both templates; the shortest template wins so the
    // resolution is deterministic, never an arbitrary first entry.
    const both = mod.matchCommand('npm', optionACommands())
    assert.equal(both.command_key, 'npm-test')
  })
})

test('unknown command text returns null', async () => {
  await withTerminalModule((mod) => {
    assert.equal(mod.matchCommand('ls', optionACommands()), null)
    assert.equal(mod.matchCommand('rm -rf /', optionACommands()), null)
    assert.equal(mod.matchCommand('npm run tc:l2', optionACommands()), null)
    assert.equal(mod.matchCommand('', optionACommands()), null)
    assert.equal(mod.matchCommand('npm test', null), null)
    assert.equal(mod.matchCommand('npm test', []), null)
  })
})

test('the honest error line names the input and the constraint', async () => {
  await withTerminalModule((mod) => {
    assert.equal(
      mod.commandNotFoundLine('ls'),
      'command not found: ls (only server-approved commands can run)',
    )
    assert.equal(
      mod.commandNotFoundLine('  cat  '),
      'command not found: cat (only server-approved commands can run)',
    )
  })
})

/* ---------- history ---------- */

test('history appends every distinct command and dedupes consecutive repeats', async () => {
  await withTerminalModule((mod) => {
    let history = []
    history = mod.pushHistory(history, 'npm test')
    history = mod.pushHistory(history, 'npm run tc:l1')
    assert.deepEqual(history, ['npm test', 'npm run tc:l1'])
    // Classic terminal behaviour: re-running the newest entry does not duplicate it.
    history = mod.pushHistory(history, 'npm run tc:l1')
    assert.deepEqual(history, ['npm test', 'npm run tc:l1'])
    // The same command AGAIN after a different one is a new entry.
    history = mod.pushHistory(history, 'npm test')
    assert.deepEqual(history, ['npm test', 'npm run tc:l1', 'npm test'])
  })
})

test('history caps itself to the last 50 entries', async () => {
  await withTerminalModule((mod) => {
    let history = []
    for (let i = 1; i <= 60; i++) history = mod.pushHistory(history, `cmd-${i}`)
    assert.equal(history.length, 50)
    assert.equal(history[0], 'cmd-11', 'the oldest entries dropped off')
    assert.equal(history[49], 'cmd-60')
    assert.equal(mod.TERMINAL_HISTORY_LIMIT, 50)
  })
})

test('empty submissions never enter history', async () => {
  await withTerminalModule((mod) => {
    let history = []
    history = mod.pushHistory(history, '   ')
    assert.deepEqual(history, [])
    history = mod.pushHistory(history, 'npm test')
    history = mod.pushHistory(history, '')
    assert.deepEqual(history, ['npm test'])
  })
})

/* ---------- history cycling ---------- */

test('ArrowUp walks older entries and clamps at the oldest', async () => {
  await withTerminalModule((mod) => {
    const history = ['npm test', 'npm run tc:l1', 'ls -la']
    // Cursor starts below every entry (index = length = the input line).
    let cursor = { index: history.length, value: '' }
    cursor = mod.cycleHistory(history, cursor.index, 'up')
    assert.deepEqual(cursor, { index: 2, value: 'ls -la' })
    cursor = mod.cycleHistory(history, cursor.index, 'up')
    assert.deepEqual(cursor, { index: 1, value: 'npm run tc:l1' })
    cursor = mod.cycleHistory(history, cursor.index, 'up')
    assert.deepEqual(cursor, { index: 0, value: 'npm test' })
    cursor = mod.cycleHistory(history, cursor.index, 'up')
    assert.deepEqual(cursor, { index: 0, value: 'npm test' }, 'up clamps at the oldest entry')
  })
})

test('ArrowDown walks newer entries and ends back on the empty input line', async () => {
  await withTerminalModule((mod) => {
    const history = ['npm test', 'npm run tc:l1', 'ls -la']
    let cursor = { index: 0, value: 'npm test' }
    cursor = mod.cycleHistory(history, cursor.index, 'down')
    assert.deepEqual(cursor, { index: 1, value: 'npm run tc:l1' })
    cursor = mod.cycleHistory(history, cursor.index, 'down')
    assert.deepEqual(cursor, { index: 2, value: 'ls -la' })
    cursor = mod.cycleHistory(history, cursor.index, 'down')
    assert.deepEqual(cursor, { index: 3, value: '' }, 'down returns to the fresh input line')
    cursor = mod.cycleHistory(history, cursor.index, 'down')
    assert.deepEqual(cursor, { index: 3, value: '' }, 'down clamps at the input line')
  })
})

test('cycling an empty history is a stable no-op', async () => {
  await withTerminalModule((mod) => {
    assert.deepEqual(mod.cycleHistory([], 0, 'up'), { index: 0, value: '' })
    assert.deepEqual(mod.cycleHistory([], 0, 'down'), { index: 0, value: '' })
  })
})

/* ---------- component contract (client render tier) ---------- */

/** Press Enter inside the terminal input through the real onKeyDown path. */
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

test('TerminalPanel prints the honest command-not-found line and never dispatches unmatched input', async () => {
  const server = await createServer({
    configFile: './vite.config.ts',
    server: { middlewareMode: true, ws: false },
    appType: 'custom',
    logLevel: 'error',
  })
  try {
    const { TerminalPanel } = await server.ssrLoadModule('/src/components/workspace/editor/TerminalPanel.tsx')
    const { installFetchStub, uninstallFetchStub } = await server.ssrLoadModule(
      '/tests/render/client/setup.mjs',
    )
    const calls = installFetchStub([
      { url: '/v1/execution/sessions', method: 'POST', status: 200, body: { session_id: 'sess-1', admitted: true, level_no: 3 } },
    ])
    try {
      const { createElement } = await import('react')
      const { type, mountPage } = await import('./render/client/setup.mjs')
      const page = await mountPage(
        createElement(TerminalPanel, {
          workspaceId: 'ws-1',
          levelNo: 3,
          challengeVersionId: 'cv-a',
          allowedCommands: optionACommands(),
          disabled: false,
          runnerEnabled: true,
        }),
      )
      const input = page.$('#terminal-input')
      assert.ok(input, 'the terminal input line renders with a real <input>')
      assert.ok(page.$('.terminal-log'), 'the scrolling terminal log renders')
      await type(input, 'ls')
      await pressEnter(input)
      const text = page.text()
      assert.ok(
        text.includes('command not found: ls (only server-approved commands can run)'),
        'unmatched input prints the honest error line',
      )
      assert.equal(
        calls.filter((c) => c.url.includes('/v1/execution/')).length,
        0,
        'no execution endpoint is hit for unmatched input',
      )
      await page.unmount()
    } finally {
      uninstallFetchStub()
    }
  } finally {
    await server.close()
  }
})

test('TerminalPanel dispatches a matched typed command through the shipped flow and renders output', async () => {
  const server = await createServer({
    configFile: './vite.config.ts',
    server: { middlewareMode: true, ws: false },
    appType: 'custom',
    logLevel: 'error',
  })
  try {
    const { TerminalPanel } = await server.ssrLoadModule('/src/components/workspace/editor/TerminalPanel.tsx')
    const { installFetchStub, uninstallFetchStub } = await server.ssrLoadModule(
      '/tests/render/client/setup.mjs',
    )
    const calls = installFetchStub([
      { url: '/v1/execution/sessions', method: 'POST', status: 200, body: { session_id: 'sess-2', admitted: true, level_no: 3 } },
      { url: '/v1/execution/sessions/lease', method: 'POST', status: 200, body: { lease_token: 'lease-2', ttl_s: 300 } },
      { url: '/v1/execution/practice', method: 'POST', status: 202, body: { job_id: 'job-2', status: 'queued', command_key: 'npm-test' } },
      {
        url: /\/v1\/execution\/practice\/job-2$/,
        method: 'GET',
        status: 200,
        body: {
          job_id: 'job-2',
          status: 'completed',
          exit_code: 0,
          output: '$ npm test\n> marina@workspace test\n3 passed\n0 failed\nexit 0\n',
          output_truncated: false,
        },
      },
    ])
    try {
      const { createElement } = await import('react')
      const { type, mountPage } = await import('./render/client/setup.mjs')
      const page = await mountPage(
        createElement(TerminalPanel, {
          workspaceId: 'ws-2',
          levelNo: 3,
          challengeVersionId: 'cv-a',
          allowedCommands: optionACommands(),
          disabled: false,
          runnerEnabled: true,
        }),
      )
      const input = page.$('#terminal-input')
      await type(input, 'npm test')
      await pressEnter(input)
      await pumpPollTick()
      assert.ok(
        calls.some((c) => c.url.endsWith('/v1/execution/sessions') && c.method === 'POST'),
        'the session admit call fired',
      )
      assert.ok(
        calls.some((c) => c.url.endsWith('/v1/execution/sessions/lease') && c.method === 'POST'),
        'the session lease call fired',
      )
      assert.ok(
        calls.some((c) => c.url.endsWith('/v1/execution/practice') && c.method === 'POST'),
        'the practice dispatch fired with 202 handling',
      )
      const text = page.text()
      assert.ok(text.includes('$ npm test'), 'the echoed command line renders')
      assert.ok(text.includes('3 passed'), 'the runner output renders as terminal lines')
      await page.unmount()
    } finally {
      uninstallFetchStub()
    }
  } finally {
    await server.close()
  }
})
