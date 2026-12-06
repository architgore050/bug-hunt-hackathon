// Render tests for the restyled records pages (looksWant round): Results,
// Leaderboard, Account, and SubmissionDetail. The arena composition
// assertions (page head, stat grid, podium, dense tables) run over the same
// server queries, with fixtures mirroring the real /v1 payload shapes.

import { test } from 'node:test'
import { createElement } from 'react'
import { MemoryRouter, Routes, Route } from 'react-router-dom'
import { startHarness, mockFetch, unmockFetch, renderWithQueries, authValue, exposedAuthContext, clearExposedAuthContext, hasText, plainText, assert } from './harness.mjs'

const USER = {
  id: '44444444-4444-4444-8444-444444444444',
  email: 'p1.team1@example.com',
  name: 'Asha Verma',
  role: 'participant',
  team: { id: 'team-1', name: 'Team Lambda', join_code: 'JOIN-1', event_id: 'event-1', slug: 'team-lambda', event_status: 'active' },
  rules_accepted: true,
  rules_version: 1,
}

const STAGE_ID = 'st-222222'
const STATE = {
  server_time: '2026-12-06T09:00:00Z',
  round: {
    id: STAGE_ID,
    name: 'Patch',
    kind: 'level',
    status: 'active',
    event_status: 'active',
    starts_at: '2026-12-06T08:50:00Z',
    ends_at_effective: '2026-12-06T09:30:00Z',
    grace_seconds: 60,
    paused: false,
  },
  announcements_version: 1,
  leaderboard_version: 0,
  leaderboard_visibility: 'visible',
}

const TEAM = {
  team_id: 'team-1',
  team_name: 'Team Lambda',
  event_id: 'event-1',
  is_lead: false,
  repo_option: null,
  members: [],
}

// Classic-only event: no level catalog, so the records pages keep /v1/state's
// round as their stage.
const NO_LEVELS = { levels: [], pointer: null }

// Mixed event: the Fall Back event ships the classic main stage AND the four
// level stages, so /v1/state's round is the main stage. Records must follow
// the LEVEL stages or published level results stay hidden.
const MAIN_ROUND_STATE = {
  ...STATE,
  round: { ...STATE.round, id: 'st-main', name: 'Fall Back Main Challenge', kind: 'main', status: 'draft' },
}

const LEVELS = {
  levels: [
    {
      level_no: 1,
      name: 'Level 1: Find the Bugs',
      stage_id: 'st-level-1',
      status: 'released',
      starts_at: null,
      ends_at: null,
      ends_at_effective: null,
      grace_seconds: 0,
      max_points: 200,
      gate_allowed: false,
      gate_reason: 'The level window has closed.',
      participant_status: 'submitted',
      revisitable: false,
    },
    {
      level_no: 2,
      name: 'Level 2: Trace the Cross-File Defect',
      stage_id: 'st-level-2',
      status: 'active',
      starts_at: null,
      ends_at: null,
      ends_at_effective: null,
      grace_seconds: 0,
      max_points: 425,
      gate_allowed: true,
      gate_reason: 'ok',
      participant_status: 'in_progress',
      revisitable: false,
    },
  ],
  pointer: { level_no: 2, node: 'exec' },
}

const SESSIONS = [
  { id: 'sess-1', created_at: '2026-12-05T09:00:00Z', last_seen_at: '2026-12-06T08:50:00Z', device: 'Club PC 3, Chrome' },
  { id: 'sess-2', created_at: '2026-12-05T07:00:00Z', last_seen_at: '2026-12-06T07:10:00Z', device: 'Phone, Firefox' },
]

test('Results renders the released stat grid and the ledger table from the server payload', async () => {
  const { load, stop } = await startHarness()
  try {
    const Results = (await load('/src/pages/participant/Results.tsx')).default
    mockFetch([
      { match: '/v1/state', body: STATE },
      { match: '/v1/levels', body: NO_LEVELS },
      {
        match: `/v1/results/${STAGE_ID}`,
        body: {
          released: true,
          rank: 2,
          total: 83.5,
          penalties: -5,
          by_component: { functional_test: 55, code_review: 28.5, ctf_bonus: 10 },
          entries: [
            {
              component: 'functional_test',
              kind: 'report',
              points: 55,
              reason_code: 'matched_core_bug',
              title: 'Crash on upload',
              receipt_code: 'RC-RES-01',
              matched_bug_code: 'B-01',
              received_at: '2026-12-06T09:00:00Z',
            },
          ],
        },
      },
      { match: '/v1/team/score', body: { points: 83.5, total: 83.5, released: true } },
      {
        match: '/v1/submissions',
        body: { submissions: [{ id: 'sub-1', kind: 'bug_report', title: 'Crash on upload', receipt_code: 'RC-RES-01', status: 'received', received_at: '2026-12-06T09:00:00Z' }] },
      },
    ])
    const { html } = await renderWithQueries({
      load,
      element: createElement(Results),
      queries: [
        { key: ['state'], path: '/v1/state' },
        { key: ['levels'], path: '/v1/levels' },
        { key: ['results', STAGE_ID], path: `/v1/results/${STAGE_ID}` },
        { key: ['team-points'], path: '/v1/team/score' },
        { key: ['submissions'], path: '/v1/submissions' },
      ],
      routerPath: '/results',
    })
    const text = plainText(html)
    assert.ok(html.includes('page-head'), 'the arena page head renders')
    assert.ok(html.includes('stat-grid'), 'the points summary renders as a stat grid')
    assert.ok(hasText(html, '83.5'), 'the released total renders as the stat value')
    assert.ok(text.includes('#2'), 'the placement stat renders the server rank')
    assert.ok(text.includes('Penalties'), 'the penalties stat renders when nonzero')
    assert.ok(text.includes('Functional tests'), 'component labels humanize the keys')
    assert.ok(html.includes('RC-RES-01'), 'ledger receipt codes render')
    assert.ok(html.includes('Dispute'), 'released entries expose the dispute affordance')
  } finally {
    unmockFetch()
    await stop()
  }
})

test('Leaderboard renders the podium with own-team marking and the dense ranking table', async () => {
  const { load, stop } = await startHarness({ exposeAuthContext: true })
  try {
    const Leaderboard = (await load('/src/pages/participant/Leaderboard.tsx')).default
    // Loading the page module pulls auth.tsx through the harness transform,
    // which is what publishes the real AuthContext for the controlled value.
    await load('/src/lib/auth.tsx')
    const ctx = exposedAuthContext()
    mockFetch([
      { match: '/v1/state', body: STATE },
      { match: '/v1/levels', body: NO_LEVELS },
      { match: '/v1/team', body: TEAM },
      {
        match: `/v1/leaderboard/${STAGE_ID}`,
        body: {
          visible: true,
          version: 0,
          snapshot: {
            stage_id: STAGE_ID,
            event_id: 'event-1',
            generated_at: '2026-12-06T09:00:00Z',
            rows: [
              { rank: 1, team_id: 'team-9', team_name: 'Team Delta', score: 120, invalid_reports: 0, last_accepted_at: null },
              { rank: 2, team_id: 'team-1', team_name: 'Team Lambda', score: 83.5, invalid_reports: 1, last_accepted_at: null },
            ],
          },
        },
      },
    ])
    const { html } = await renderWithQueries({
      load,
      element: createElement(ctx.Provider, { value: authValue(USER) }, createElement(Leaderboard)),
      queries: [
        { key: ['state'], path: '/v1/state' },
        { key: ['levels'], path: '/v1/levels' },
        { key: ['team'], path: '/v1/team' },
        { key: ['leaderboard', STAGE_ID, 0], path: `/v1/leaderboard/${STAGE_ID}` },
      ],
      routerPath: '/leaderboard',
    })
    const text = plainText(html)
    assert.ok(html.includes('podium'), 'the podium renders over the snapshot')
    assert.ok(hasText(text, 'RANK 1'), 'place cards carry readable rank text')
    assert.ok(html.includes('Team Delta'), 'the leading team renders from the snapshot')
    assert.ok(html.includes('is-own'), 'the signed-in team card is marked own')
    assert.ok(text.includes('Your team'), 'the own marker is text, not color alone')
    assert.ok(html.includes('table-dense'), 'the ranking table uses the dense console styling')
    assert.ok(hasText(text, 'Invalid reports'), 'the tie-break columns render')
  } finally {
    unmockFetch()
    clearExposedAuthContext()
    await stop()
  }
})

test('Leaderboard renders live standings when the event keeps the board always visible', async () => {
  const { load, stop } = await startHarness({ exposeAuthContext: true })
  try {
    const Leaderboard = (await load('/src/pages/participant/Leaderboard.tsx')).default
    await load('/src/lib/auth.tsx')
    const ctx = exposedAuthContext()
    mockFetch([
      { match: '/v1/state', body: STATE },
      { match: '/v1/levels', body: NO_LEVELS },
      { match: '/v1/team', body: TEAM },
      {
        match: `/v1/leaderboard/${STAGE_ID}`,
        body: {
          visible: true,
          live: true,
          message: 'Live standings from the score ledger.',
          generated_at: '2026-12-06T09:00:00Z',
          snapshot: {
            stage_id: STAGE_ID,
            event_id: 'event-1',
            generated_at: '2026-12-06T09:00:00Z',
            rows: [
              { rank: 1, team_id: 'team-9', team_name: 'Team Delta', score: 120 },
              { rank: 2, team_id: 'team-1', team_name: 'Team Lambda', score: 83.5 },
              { rank: 2, team_id: 'team-4', team_name: 'Team Sigma', score: 83.5 },
            ],
          },
        },
      },
    ])
    const { html } = await renderWithQueries({
      load,
      element: createElement(ctx.Provider, { value: authValue(USER) }, createElement(Leaderboard)),
      queries: [
        { key: ['state'], path: '/v1/state' },
        { key: ['levels'], path: '/v1/levels' },
        { key: ['team'], path: '/v1/team' },
        { key: ['leaderboard', STAGE_ID, 0], path: `/v1/leaderboard/${STAGE_ID}` },
      ],
      routerPath: '/leaderboard',
    })
    const text = plainText(html)
    assert.ok(html.includes('Team Delta'), 'the leading team renders from the live board')
    assert.ok(hasText(text, 'RANK 2'), 'tied teams keep the shared rank')
    assert.ok(text.includes('Live standings from the score ledger'), 'the live source is stated')
    assert.ok(!text.includes('Results pending release'), 'the always-visible board has no release dead-end')
    assert.ok(!text.includes('leaderboard is hidden'), 'the hidden branch never renders when the flag is on')
    assert.ok(!text.includes('Invalid reports'), 'live rows expose rank, team and total only')
  } finally {
    unmockFetch()
    clearExposedAuthContext()
    await stop()
  }
})

// Regression: a mixed event (classic main stage + level stages) used to bind
// the records pages to /v1/state's round, which is the MAIN stage. Published
// level results were then invisible: the main stage had no release marker, so
// Results showed "pending release" and Leaderboard showed "hidden" while the
// team already had published level scores.
test('Results follows the released level stage, not the classic main round', async () => {
  const { load, stop } = await startHarness()
  try {
    const Results = (await load('/src/pages/participant/Results.tsx')).default
    const calls = mockFetch([
      { match: '/v1/state', body: MAIN_ROUND_STATE },
      { match: '/v1/levels', body: LEVELS },
      {
        match: '/v1/results/st-level-1',
        body: {
          released: true,
          rank: 1,
          total: 42,
          penalties: 0,
          by_component: { evidence_report: 42 },
          entries: [
            {
              component: 'evidence_report',
              kind: 'award',
              points: 42,
              reason_code: 'MATCH_FULL',
              title: 'Cookie lifetime',
              receipt_code: 'RC-L1-01',
              matched_bug_code: 'BUG-01',
              received_at: '2026-12-06T09:00:00Z',
            },
          ],
        },
      },
      { match: '/v1/team/score', body: { points: 42, total: 42, released: false } },
      { match: '/v1/submissions', body: { submissions: [] } },
    ])
    const { html } = await renderWithQueries({
      load,
      element: createElement(Results),
      queries: [
        { key: ['state'], path: '/v1/state' },
        { key: ['levels'], path: '/v1/levels' },
        { key: ['results', 'st-level-1'], path: '/v1/results/st-level-1' },
        { key: ['team-points'], path: '/v1/team/score' },
        { key: ['submissions'], path: '/v1/submissions' },
      ],
      routerPath: '/results',
    })
    const text = plainText(html)
    assert.ok(hasText(text, '42'), 'the released level total renders')
    assert.ok(html.includes('RC-L1-01'), 'the level ledger entry renders')
    assert.ok(html.includes('records-level'), 'the level selector renders for a multi-level event')
    assert.ok(
      !calls.some((c) => c.path === '/v1/results/st-main'),
      'the classic main round is never queried for results',
    )
  } finally {
    unmockFetch()
    await stop()
  }
})

test('Leaderboard follows the released level stage, not the classic main round', async () => {
  const { load, stop } = await startHarness({ exposeAuthContext: true })
  try {
    const Leaderboard = (await load('/src/pages/participant/Leaderboard.tsx')).default
    await load('/src/lib/auth.tsx')
    const ctx = exposedAuthContext()
    const calls = mockFetch([
      { match: '/v1/state', body: MAIN_ROUND_STATE },
      { match: '/v1/levels', body: LEVELS },
      { match: '/v1/team', body: TEAM },
      {
        match: '/v1/leaderboard/st-level-1',
        body: {
          visible: true,
          version: 3,
          snapshot: {
            stage_id: 'st-level-1',
            event_id: 'event-1',
            generated_at: '2026-12-06T09:00:00Z',
            rows: [
              { rank: 1, team_id: 'team-1', team_name: 'Team Lambda', score: 42, invalid_reports: 0, last_accepted_at: null },
            ],
          },
        },
      },
    ])
    const { html } = await renderWithQueries({
      load,
      element: createElement(ctx.Provider, { value: authValue(USER) }, createElement(Leaderboard)),
      queries: [
        { key: ['state'], path: '/v1/state' },
        { key: ['levels'], path: '/v1/levels' },
        { key: ['team'], path: '/v1/team' },
        { key: ['leaderboard', 'st-level-1', 0], path: '/v1/leaderboard/st-level-1' },
      ],
      routerPath: '/leaderboard',
    })
    const text = plainText(html)
    assert.ok(html.includes('Team Lambda'), 'the published level board renders')
    assert.ok(hasText(text, '42'), 'the level score renders')
    assert.ok(html.includes('board-level'), 'the level selector renders for a multi-level event')
    assert.ok(
      !calls.some((c) => c.path === '/v1/leaderboard/st-main'),
      'the classic main round is never queried for the leaderboard',
    )
  } finally {
    unmockFetch()
    clearExposedAuthContext()
    await stop()
  }
})

test('Account renders the profile facts and the session table with revocation affordances', async () => {
  const { load, stop } = await startHarness({ exposeAuthContext: true })
  try {
    const Account = (await load('/src/pages/participant/Account.tsx')).default
    const ctx = exposedAuthContext()
    mockFetch([{ match: '/v1/me/sessions', body: SESSIONS }])
    const { html } = await renderWithQueries({
      load,
      element: createElement(ctx.Provider, { value: authValue(USER) }, createElement(Account)),
      queries: [{ key: ['me-sessions'], path: '/v1/me/sessions' }],
      routerPath: '/account',
    })
    const text = plainText(html)
    assert.ok(html.includes('page-head'), 'the arena page head renders')
    assert.ok(text.includes('p1.team1@example.com'), 'the profile email renders')
    assert.ok(text.includes('Team Lambda'), 'the team fact renders from the auth user')
    assert.ok(html.includes('Club PC 3, Chrome'), 'session devices render from /v1/me/sessions')
    assert.ok(html.includes('Revoke'), 'each session exposes its revoke control')
    assert.ok(html.includes('aria-label="Confirm revoke"') === false, 'the confirm step is client state, not pre-rendered')
  } finally {
    unmockFetch()
    clearExposedAuthContext()
    await stop()
  }
})

test('SubmissionDetail renders the filed report and keeps the verdict hidden pre-release', async () => {
  const { load, stop } = await startHarness()
  try {
    const SubmissionDetail = (await load('/src/pages/participant/SubmissionDetail.tsx')).default
    mockFetch([
      {
        match: '/v1/submissions/sub-9',
        body: {
          id: 'sub-9',
          kind: 'bug_report',
          title: 'Crash on upload',
          receipt_code: 'RC-DET-01',
          status: 'in_review',
          received_at: '2026-12-06T09:00:00Z',
          category: 'memory_safety',
          file_path: 'src/app.py',
          line_start: 10,
          line_end: 20,
          payload: { note: 'Upload crashes on empty file' },
          released: false,
          matched_bug_code: null,
          points: null,
        },
      },
    ])
    // The detail route reads :submissionId from the URL, so the test mounts
    // its own param route instead of the harness's flat routerPath wrapper.
    const { html } = await renderWithQueries({
      load,
      element: createElement(
        MemoryRouter,
        { initialEntries: ['/app/submissions/sub-9'] },
        createElement(
          Routes,
          null,
          createElement(Route, { path: '/app/submissions/:submissionId', element: createElement(SubmissionDetail) }),
        ),
      ),
      queries: [{ key: ['submission', 'sub-9'], path: '/v1/submissions/sub-9' }],
    })
    const text = plainText(html)
    assert.ok(html.includes('RC-DET-01'), 'the receipt code renders in the breadcrumb and receipt panel')
    assert.ok(text.includes('Crash on upload'), 'the filed title renders')
    assert.ok(text.includes('memory safety'), 'the category humanizes')
    assert.ok(html.includes('Verdict hidden'), 'pre-release verdicts stay hidden with an explicit chip')
    assert.ok(!text.includes('B-01'), 'no matched bug code leaks pre-release')
  } finally {
    unmockFetch()
    await stop()
  }
})
