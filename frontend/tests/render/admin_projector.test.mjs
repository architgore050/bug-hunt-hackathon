// Render tests for the venue projector (pages/admin/Projector.tsx).
//
// The projector is a dumb screen: the SERVER decides podium vs live board
// (GET /v1/projector resolves the event schedule + staff override). These
// tests pin that the page renders exactly the server's mode, at projector
// scale, with team NAMES + POINTS and no console chrome.

import { test } from 'node:test'
import { createElement } from 'react'
import { startHarness, mockFetch, unmockFetch, renderWithQueries, assert } from './harness.mjs'

const TEAMS = [
  { rank: 1, team_id: 'team-1', team_name: 'Team Lambda', score: 187.5 },
  { rank: 2, team_id: 'team-2', team_name: 'Team Vector', score: 140 },
  { rank: 3, team_id: 'team-3', team_name: 'Team Harbor', score: 96 },
]

function payload(mode) {
  return {
    event_id: 'event-1',
    event_name: 'Fall Back',
    server_time: '2026-12-06T12:20:00+00:00',
    mode,
    source: 'schedule',
    override: null,
    podium_at: '2026-12-06T12:15:00+00:00',
    podium_ends_at: '2026-12-06T12:30:00+00:00',
    teams: TEAMS,
    podium: TEAMS,
  }
}

async function renderProjector(load, mode) {
  mockFetch([{ match: '/v1/projector', body: payload(mode) }])
  const Projector = (await load('/src/pages/admin/Projector.tsx')).default
  const { html } = await renderWithQueries({
    load,
    element: createElement(Projector),
    queries: [{ key: ['projector'], path: '/v1/projector' }],
  })
  return html
}

test('podium mode renders ONLY the giant podium with team names and points', async () => {
  const { load, stop } = await startHarness()
  try {
    const html = await renderProjector(load, 'podium')
    assert.ok(html.includes('FINAL PODIUM'))
    assert.ok(!html.includes('LIVE STANDINGS'), 'the live board is not rendered in podium mode')
    assert.ok(html.includes('Team Lambda') && html.includes('Team Vector') && html.includes('Team Harbor'))
    assert.ok(html.includes('187.5'))
    assert.ok(html.includes('podium__card'), 'the shared Podium component is used')
    assert.ok(html.includes('projector__podium'), 'the podium is wrapped at projector scale')
    assert.ok(!html.includes('admin-sidebar'), 'no console chrome in the projector route')
  } finally {
    unmockFetch()
    await stop()
  }
})

test('leaderboard mode renders the live standings, still showing names and points', async () => {
  const { load, stop } = await startHarness()
  try {
    const html = await renderProjector(load, 'leaderboard')
    assert.ok(html.includes('LIVE STANDINGS'))
    assert.ok(!html.includes('FINAL PODIUM'))
    assert.ok(html.includes('Team Lambda'))
    assert.ok(html.includes('187.5'))
    assert.ok(html.includes('projector__row'))
  } finally {
    unmockFetch()
    await stop()
  }
})
