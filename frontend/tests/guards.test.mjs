// Route guard redirect matrix tests (pure logic, SSR-loaded like the other tests).

import { test } from 'node:test'
import assert from 'node:assert/strict'
import { createServer } from 'vite'

let viteServer

test.before(async () => {
  viteServer = await createServer({
    configFile: './vite.config.ts',
    server: { middlewareMode: true, appType: 'custom', hmr: false, ws: false },
    logLevel: 'error',
    optimizeDeps: { noDiscovery: true },
  })
})

test.after(async () => {
  if (viteServer) await viteServer.close()
})

async function loadGuards() {
  return viteServer.ssrLoadModule('/src/lib/guards.ts')
}

test('guard keeps the dashboard reachable and redirects a done pointer', async () => {
  const { guardRedirect } = await loadGuards()
  assert.equal(guardRedirect({ level_no: 4, node: 'done' }, 4, 'explain'), '/dashboard')
  assert.equal(guardRedirect({ level_no: 4, node: 'done' }, 1, 'run'), '/dashboard')
  assert.equal(guardRedirect(null, 1, 'explain'), null)
})

test('guard redirects submitted (older) levels forward to the current node', async () => {
  const { guardRedirect } = await loadGuards()
  // pointer L2 explain, someone pastes /level/1/explain or /level/1/run
  assert.equal(guardRedirect({ level_no: 2, node: 'explain' }, 1, 'explain'), '/level/2/explain')
  assert.equal(guardRedirect({ level_no: 2, node: 'exec' }, 1, 'run'), '/level/2/run')
})

test('guard redirects future or locked levels back to the current node', async () => {
  const { guardRedirect } = await loadGuards()
  // pointer L1 exec, someone pastes /level/3/explain
  assert.equal(guardRedirect({ level_no: 1, node: 'exec' }, 3, 'explain'), '/level/1/run')
  assert.equal(guardRedirect({ level_no: 1, node: 'explain' }, 4, 'run'), '/level/1/explain')
})

test('walk-in revisit keeps an earlier revisitable level reachable', async () => {
  const { guardRedirect, revisitLevelNumbers } = await loadGuards()
  assert.deepEqual(
    revisitLevelNumbers([
      { level_no: 1, revisitable: true },
      { level_no: 2, revisitable: false },
    ]),
    [1],
  )
  assert.deepEqual(revisitLevelNumbers(undefined), [])
  // pointer at Level 2, walk-in member pastes /level/1/explain or /run
  assert.equal(guardRedirect({ level_no: 2, node: 'explain' }, 1, 'explain', [1]), null)
  assert.equal(guardRedirect({ level_no: 2, node: 'exec' }, 1, 'run', [1]), null)
  // without the server flag the earlier level still redirects forward
  assert.equal(guardRedirect({ level_no: 2, node: 'explain' }, 1, 'explain', [2]), '/level/2/explain')
})

test('run route is reachable within the current level; the server gates entry', async () => {
  const { guardRedirect } = await loadGuards()
  // pointer L2 explain, /level/2/run is allowed: workspace entry performs the
  // explain -> exec pointer advance server-side and re-checks the gate.
  assert.equal(guardRedirect({ level_no: 2, node: 'explain' }, 2, 'run'), null)
  // pointer L2 exec, /level/2/run is allowed
  assert.equal(guardRedirect({ level_no: 2, node: 'exec' }, 2, 'run'), null)
  // pointer L2 exec, /level/2/explain stays readable (no redirect)
  assert.equal(guardRedirect({ level_no: 2, node: 'exec' }, 2, 'explain'), null)
})

test('a closed level is locked out: guards send the participant to the leaderboard', async () => {
  const { guardRedirect, levelWindowClosed, closedLevelNumbers } = await loadGuards()
  const ended = { level_no: 1, status: 'ended', ends_at_effective: null, grace_seconds: 3 }
  const active = { level_no: 2, status: 'active', ends_at_effective: '2026-12-06T10:00:00Z', grace_seconds: 3 }
  assert.equal(levelWindowClosed(ended), true, 'a terminal stage status is closed')
  assert.equal(levelWindowClosed(active), false)
  assert.equal(
    levelWindowClosed(active, Date.parse('2026-12-06T10:00:10Z')),
    true,
    'the effective end plus grace closes the window',
  )
  assert.deepEqual(closedLevelNumbers({ levels: [ended, active] }, Date.parse('2026-12-06T09:00:00Z')), [1])
  // Even the pointer's own level is not re-enterable once it is closed.
  assert.equal(guardRedirect({ level_no: 1, node: 'explain' }, 1, 'explain', [], [1]), '/app/leaderboard')
  assert.equal(guardRedirect({ level_no: 2, node: 'explain' }, 1, 'explain', [1], [1]), '/app/leaderboard')
})

test('deriveNextStep advances past a closed pointer level without waiting for results', async () => {
  const { deriveNextStep } = await loadGuards()
  const levels = {
    levels: [
      { level_no: 1, status: 'ended', ends_at_effective: null, grace_seconds: 3, gate_allowed: true, gate_reason: '' },
      { level_no: 2, status: 'armed', starts_at: '2026-12-06T11:00:00Z', ends_at_effective: '2026-12-06T11:40:00Z', grace_seconds: 3, gate_allowed: false, gate_reason: 'Waiting for 2 teammate(s) to finish level 1.' },
    ],
  }
  // The pointer still sits on the closed level while the server sweep runs.
  const next = deriveNextStep({ pointer: { level_no: 1, node: 'explain' } }, levels)
  assert.equal(next.target, '/level/2/explain')
  assert.equal(next.label, 'Open Level 2 explanation')
  assert.ok(next.note.includes('Waiting for'), 'the team gate note is shown, but the explanation stays reachable')
  // A live exec node resumes the workspace instead.
  const resume = deriveNextStep({ pointer: { level_no: 2, node: 'exec' } }, levels)
  assert.equal(resume.target, '/level/2/run')
  // No pointer or a done pointer has no next step.
  assert.equal(deriveNextStep({ pointer: { level_no: 4, node: 'done' } }, levels), null)
  assert.equal(deriveNextStep(null, levels), null)
})
