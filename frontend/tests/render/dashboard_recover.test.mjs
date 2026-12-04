// Render tests for the participant Dashboard's missed-level recovery control
// (F-B-02), the surface that links POST /v1/levels/{n}/recover into the
// participant panel. The backend shipped the endpoint (levels.py
// recover_missed_level) but the panel never offered it, leaving a participant
// whose level was auto-submitted as "missed" with no self-service reopen.
//
// The states pinned here:
//   - A level row reporting participant_status "missed" renders the Recover
//     action next to its status chip (server errors like ROUND_ENDED surface
//     verbatim when the window has closed - the backend re-checks on every
//     call, so the button stays offered while the row says missed);
//   - No missed level renders no Recover action;
//   - The query-contract pins keep the recover wiring in the page source.
//
// SSR tier: prefetch is test-owned; the recover POST is covered by the pinned
// source contract below plus the backend suite (tests/test_flow_gates.py,
// test_flow_recover.py-grade coverage lives server-side).

import { test } from 'node:test'
import { readFile } from 'node:fs/promises'
import { fileURLToPath } from 'node:url'
import { createElement } from 'react'
import { renderToString } from 'react-dom/server'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter, Routes, Route } from 'react-router-dom'
import { startHarness, mockFetch, unmockFetch, plainText, assertQueryContract, assert } from './harness.mjs'

const DASHBOARD_SRC = fileURLToPath(new URL('../../src/pages/participant/Dashboard.tsx', import.meta.url))

function levelSummary(levelNo, participantStatus, stageStatus = 'active') {
  return {
    level_no: levelNo,
    name: `Level ${levelNo}`,
    stage_id: `st-${levelNo}`,
    status: stageStatus,
    starts_at: null,
    ends_at: null,
    ends_at_effective: null,
    grace_seconds: 3,
    max_points: 100,
    gate_allowed: levelNo <= 3,
    gate_reason: '',
    participant_status: participantStatus,
  }
}

function levelsPayload(missedLevelNo) {
  const statuses = { 1: 'submitted', 2: 'submitted', 3: 'in_progress', 4: 'locked' }
  if (missedLevelNo !== null) statuses[missedLevelNo] = 'missed'
  return {
    levels: [
      levelSummary(1, statuses[1], 'ended'),
      levelSummary(2, statuses[2], 'ended'),
      levelSummary(3, statuses[3]),
      levelSummary(4, statuses[4], 'draft'),
    ],
    pointer: { level_no: 4, node: 'explain' },
  }
}

function progressPayload() {
  const gate = (allowed) => ({ allowed, reason: '', waiting_on: [], stage_status: 'active' })
  return {
    pointer: { level_no: 4, node: 'explain' },
    levels: [
      { level_no: 1, status: 'submitted', gate: gate(true) },
      { level_no: 2, status: 'submitted', gate: gate(true) },
      { level_no: 3, status: 'in_progress', gate: gate(true) },
      { level_no: 4, status: 'locked', gate: gate(false) },
    ],
    teammates: [{ name: 'Asha', levels: { 1: 'submitted', 2: 'submitted', 3: 'in_progress', 4: 'locked' } }],
    repo_option: { option_key: 'A', title: 'Marina' },
  }
}

function sessionRoutes(missedLevelNo) {
  return [
    { match: '/v1/levels', body: levelsPayload(missedLevelNo) },
    { match: '/v1/progress', body: progressPayload() },
    {
      match: '/v1/team',
      body: { team_id: '22222222-3333-4444-8555-666666666666', team_name: 'Team Asha', event_id: 'e-1', is_lead: true, repo_option: null, members: [] },
    },
    {
      match: '/v1/team/score',
      body: { team_id: '22222222-3333-4444-8555-666666666666', levels: [], total: null, points: null, released: false, released_total: null },
    },
    {
      match: '/v1/state',
      body: { round: { status: 'active' }, server_time: '2026-12-05T10:00:00Z', leaderboard_version: 0 },
    },
    { match: '/v1/announcements', body: { announcements: [] } },
    { match: /^\/v1\/leaderboard\/st-\d$/, body: { visible: false, message: 'The leaderboard is hidden for this level.', version: 0, snapshot: null } },
  ]
}

async function renderDashboard(harness, { missedLevelNo }) {
  const { AuthProvider } = await harness.load('/src/lib/auth.tsx')
  const Dashboard = (await harness.load('/src/pages/participant/Dashboard.tsx')).default
  const { api } = await harness.load('/src/lib/api.ts')
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: Infinity, staleTime: Infinity, retryOnMount: false } },
  })
  for (const q of [
    { key: ['levels'], path: '/v1/levels' },
    { key: ['progress'], path: '/v1/progress' },
    { key: ['team'], path: '/v1/team' },
    { key: ['team-points'], path: '/v1/team/score' },
    { key: ['state'], path: '/v1/state' },
    { key: ['announcements'], path: '/v1/announcements' },
  ]) {
    await qc.prefetchQuery({ queryKey: q.key, queryFn: () => api(q.path) })
  }
  const html = renderToString(
    createElement(
      QueryClientProvider,
      { client: qc },
      createElement(
        MemoryRouter,
        { initialEntries: ['/dashboard'] },
        createElement(
          AuthProvider,
          null,
          createElement(Routes, null, createElement(Route, { path: '/dashboard', element: createElement(Dashboard) })),
        ),
      ),
    ),
  )
  return html
}

test('Dashboard offers the Recover action on a level row the server records as missed', async () => {
  const harness = await startHarness()
  try {
    mockFetch(sessionRoutes(3))
    const html = await renderDashboard(harness, { missedLevelNo: 3 })
    // The missed row itself: status chip plus the recovery control.
    assert.ok(html.includes('missed'), 'the missed status chip renders for the level row')
    assert.ok(html.includes('Recover'), 'the F-B-02 recovery control renders on the missed row')
    assert.ok(!html.includes('Recovering...'), 'no in-flight label renders before the action')
    assert.ok(
      html.includes('Reopen this missed level and continue it while its window is still open'),
      'the control states the server-side window condition',
    )
    // Non-missed rows carry no recovery control (counted from the single
    // occurrence of the button label in the serialized markup).
    assert.equal(html.split('Recover').length - 1, 1, 'exactly one recovery control renders (the missed level only)')
    assert.ok(html.includes('Level status'), 'the level status panel renders')
  } finally {
    unmockFetch()
    await harness.stop()
  }
})

test('Dashboard renders no Recover control when no level is missed', async () => {
  const harness = await startHarness()
  try {
    mockFetch(sessionRoutes(null))
    const html = await renderDashboard(harness, { missedLevelNo: null })
    assert.ok(html.includes('Level status'), 'the level status panel renders')
    assert.ok(!html.includes('>Recover<'), 'no recovery control renders without a missed level')
    assert.ok(!plainText(html).includes('missed'), 'no missed status renders either')
  } finally {
    unmockFetch()
    await harness.stop()
  }
})

test('query contract: the recover wiring stays in the Dashboard source (PDF-MAJ-4)', async () => {
  const src = await readFile(DASHBOARD_SRC, 'utf8')
  assertQueryContract(
    src,
    [
      { key: 'recoverLevel' },
      { key: "queryKey: ['levels']" },
      { key: "queryKey: ['progress']" },
      { key: "queryKey: ['team']" },
    ],
    'src/pages/participant/Dashboard.tsx',
  )
})
