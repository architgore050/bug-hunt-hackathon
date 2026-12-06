// Unit tests for src/lib/terminal-matching.ts: allowlist matching with the
// AMBIGUOUS-prefix contract (10.0/10.1) plus the terminal history cycling
// (10.5). Matching and history are pure functions, so the suite drives them
// directly through the Vite SSR pipeline exactly like
// workspace_command_job.test.mjs. The matchCommand contract pinned here:
//   - exact command_key / display name / command_template resolve exactly;
//   - a template PREFIX resolves only when it narrows to EXACTLY ONE
//     command; a prefix shared by several commands returns
//     {kind:'ambiguous', candidates} so no silent shortest-template pick
//     ever dispatches the wrong command;
//   - nothing matching returns null (the honest command-not-found line).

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

/** Two commands sharing the "npm run" prefix (the ambiguous fixture). */
function npmRunCommands() {
  return [
    {
      command_id: '11111111-1111-4111-8111-111111111111',
      command_key: 'npm-lint',
      display_name: 'Lint the workspace',
      command_template: 'npm run lint',
      toolchain_profile_id: 'node20',
      cwd: '/',
      enabled: true,
    },
    {
      command_id: '22222222-2222-4222-8222-222222222222',
      command_key: 'npm-test',
      display_name: 'Test the workspace',
      command_template: 'npm run test',
      toolchain_profile_id: 'node20',
      cwd: '/',
      enabled: true,
    },
  ]
}

/* ---------- matchCommand: exact resolution ---------- */

test('exact command_key match resolves the spec', async () => {
  await withTerminalModule((mod) => {
    const result = mod.matchCommand('npm-test', optionACommands())
    assert.equal(result.kind, 'exact')
    assert.equal(result.spec.command_key, 'npm-test')
    assert.equal(result.spec.command_template, 'npm test')
  })
})

test('exact display_name match resolves the spec', async () => {
  await withTerminalModule((mod) => {
    const result = mod.matchCommand('Run full test suite', optionACommands())
    assert.equal(result.kind, 'exact')
    assert.equal(result.spec.command_key, 'npm-test')
  })
})

test('exact command_template match resolves the spec', async () => {
  await withTerminalModule((mod) => {
    const result = mod.matchCommand('npm test', optionACommands())
    assert.equal(result.kind, 'exact')
    assert.equal(result.spec.command_key, 'npm-test')
    const l1 = mod.matchCommand('npm run tc:l1', optionACommands())
    assert.equal(l1.kind, 'exact')
    assert.equal(l1.spec.command_key, 'tc-l1')
  })
})

test('trailing and duplicated spaces normalize before matching', async () => {
  await withTerminalModule((mod) => {
    const result = mod.matchCommand('npm test ', optionACommands())
    assert.equal(result.kind, 'exact')
    assert.equal(result.spec.command_key, 'npm-test')
    const doubled = mod.matchCommand('  npm   test  ', optionACommands())
    assert.equal(doubled.kind, 'exact')
    assert.equal(doubled.spec.command_key, 'npm-test')
  })
})

/* ---------- matchCommand: the prefix passes ---------- */

test('a prefix that narrows to exactly ONE command resolves exactly', async () => {
  await withTerminalModule((mod) => {
    // "npm run li" is a prefix of "npm run lint" only.
    const result = mod.matchCommand('npm run li', npmRunCommands())
    assert.equal(result.kind, 'exact')
    assert.equal(result.spec.command_key, 'npm-lint')
    // "npm t" is a prefix of "npm test" only, not of "npm run tc:l1".
    const short = mod.matchCommand('npm t', optionACommands())
    assert.equal(short.kind, 'exact')
    assert.equal(short.spec.command_key, 'npm-test')
  })
})

test('a prefix shared by several commands is AMBIGUOUS with every candidate', async () => {
  await withTerminalModule((mod) => {
    // "npm run" prefixes both "npm run lint" and "npm run test": no silent
    // shortest-template pick, both candidates come back.
    const result = mod.matchCommand('npm run', npmRunCommands())
    assert.equal(result.kind, 'ambiguous')
    assert.deepEqual(
      result.candidates.map((c) => c.command_key),
      ['npm-lint', 'npm-test'],
    )
    assert.deepEqual(
      result.candidates.map((c) => c.command_template),
      ['npm run lint', 'npm run test'],
    )
  })
})

test('the ambiguous candidates stay unique when the allowlist repeats a key', async () => {
  await withTerminalModule((mod) => {
    const doubled = [...npmRunCommands(), { ...npmRunCommands()[0] }]
    const result = mod.matchCommand('npm run', doubled)
    assert.equal(result.kind, 'ambiguous')
    assert.equal(result.candidates.length, 2, 'the repeated command is reported once')
  })
})

test('exact identifiers win over an ambiguous prefix of the same text', async () => {
  await withTerminalModule((mod) => {
    // "npm test" IS a template in the allowlist even though "npm t..." also
    // prefixes several commands: the exact template pass wins.
    const commands = [
      ...npmRunCommands(),
      { command_key: 'npm-test-exact', command_template: 'npm test', enabled: true },
    ]
    const exact = mod.matchCommand('npm test', commands)
    assert.equal(exact.kind, 'exact')
    assert.equal(exact.spec.command_key, 'npm-test-exact')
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
    // A prefix that matches nothing at all is also null, not ambiguous.
    assert.equal(mod.matchCommand('cargo', npmRunCommands()), null)
  })
})

/* ---------- the honest error lines ---------- */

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

test('the ambiguous line names the input, every candidate and the way out', async () => {
  await withTerminalModule((mod) => {
    const line = mod.ambiguousMatchLine(' npm run ', npmRunCommands())
    assert.equal(
      line,
      'ambiguous input "npm run": matches "npm run lint", "npm run test" (type more characters or pick from the dropdown)',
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

test('a cursor one past the newest entry still recalls the newest command', async () => {
  await withTerminalModule((mod) => {
    const history = ['npm test', 'npm run tc:l1']
    // The panel parks the cursor at history.length + 1 right after a submit.
    assert.deepEqual(mod.cycleHistory(history, history.length + 1, 'up'), {
      index: 1,
      value: 'npm run tc:l1',
    })
  })
})

test('cycling an empty history is a stable no-op', async () => {
  await withTerminalModule((mod) => {
    assert.deepEqual(mod.cycleHistory([], 0, 'up'), { index: 0, value: '' })
    assert.deepEqual(mod.cycleHistory([], 0, 'down'), { index: 0, value: '' })
  })
})
