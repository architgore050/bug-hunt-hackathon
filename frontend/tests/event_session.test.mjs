// Event-session derivation tests: the resume action follows the same
// server-derived next step as the leaderboard, so a closed level is never
// offered as a navigation target.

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

async function loadSession() {
  return viteServer.ssrLoadModule('/src/lib/event-session.ts')
}

function level(levelNo, overrides = {}) {
  return {
    level_no: levelNo,
    name: `Level ${levelNo}`,
    stage_id: `st-${levelNo}`,
    status: 'armed',
    starts_at: null,
    ends_at: null,
    ends_at_effective: null,
    grace_seconds: 3,
    max_points: 100,
    gate_allowed: false,
    gate_reason: '',
    participant_status: 'locked',
    revisitable: false,
    ...overrides,
  }
}

const PROGRESS = {
  pointer: { level_no: 1, node: 'explain' },
  levels: [],
  teammates: [],
  repo_option: null,
}

test('deriveResume advances past a closed pointer level to the next explanation', async () => {
  const { deriveResume } = await loadSession()
  const levels = {
    levels: [level(1, { status: 'ended', closed: true }), level(2, { gate_reason: 'The level opens at 11:00.' })],
    pointer: { level_no: 1, node: 'explain' },
  }
  const resume = deriveResume(PROGRESS, levels)
  assert.equal(resume.target, '/level/2/explain')
  assert.equal(resume.label, 'Open Level 2 explanation')
  assert.equal(resume.note, 'The level opens at 11:00.')
})

test('deriveResume keeps the normal resume target while the level is open', async () => {
  const { deriveResume } = await loadSession()
  const levels = {
    levels: [level(1, { status: 'active', closed: false, participant_status: 'available', gate_allowed: true })],
    pointer: { level_no: 1, node: 'explain' },
  }
  const resume = deriveResume(PROGRESS, levels)
  assert.equal(resume.target, '/level/1/explain')
  assert.equal(resume.label, 'Continue to Level 1')
})

test('deriveResume reports completion when every remaining level is closed', async () => {
  const { deriveResume } = await loadSession()
  const levels = {
    levels: [level(1, { status: 'ended', closed: true })],
    pointer: { level_no: 1, node: 'explain' },
  }
  const resume = deriveResume(PROGRESS, levels)
  assert.equal(resume.kind, 'completed')
  assert.equal(resume.target, null)
})
