// Client-render tests for the manual scoring backup console
// (pages/admin/ManualScoring.tsx, mounted at /admin/manual-scoring).
//
// Two contracts:
//   - rendering states: the page's REAL queries (scoring mode, submission
//     browser, audit trail) drive the automated/manual panels, the
//     populated tables and the empty states from the stub at the HTTP seam;
//   - core interactions: the operator's real handlers switch the scoring
//     mode, append a ledger entry and reverse one, after stepping up through
//     the component's own StepUpPanel. Assertions are the recorded wire log
//     (method, URL, body) plus the rendered notice/error banners.
//
// The selected event comes from the real SelectedEventContext with a
// controlled value (harness exposeSelectedEventContext): the provider's own
// effects do not run in this tier, and the page only needs the selection.

import { test } from 'node:test'
import { startHarness, exposedSelectedEventContext, clearExposedSelectedEventContext, assert } from '../harness.mjs'
import { installFetchStub, uninstallFetchStub, makeQueryClient, mountPage, click, submit, type, flush, React } from './setup.mjs'

const EVENT_ID = '11111111-1111-4111-8111-111111111111'
const STAGE_ID = '33333333-3333-4333-8333-333333333333'
const TEAM_ID = '22222222-2222-4222-8222-222222222222'
const AUTHOR_ID = '44444444-4444-4444-8444-444444444444'
const SUBMISSION_ID = '99999999-9999-4999-8999-999999999999'
const ENTRY_ID = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa'
const REVERSAL_ID = 'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb'
const REASON = 'The matcher missed the unbounded read'
const PASSWORD = 'Dev-only!Passw0rd!'

function scoringMode(over = {}) {
  return {
    event_id: EVENT_ID,
    scoring_mode: 'automated',
    modes: ['automated', 'manual'],
    manual_entry_count: 0,
    last_changed_at: null,
    last_changed_by: null,
    last_reason: null,
    ...over,
  }
}

function submission(over = {}) {
  return {
    id: SUBMISSION_ID,
    stage_id: STAGE_ID,
    stage_name: 'Main round',
    kind: 'bug_report',
    title: 'Unbounded read in the upload handler',
    status: 'needs_review',
    team_id: TEAM_ID,
    team_name: 'Team Marina',
    author_id: AUTHOR_ID,
    author_email: 'participant@example.com',
    received_at: '2026-12-06T10:00:00Z',
    matched_bug_code: 'BUG-07',
    points_visible: 0,
    evaluation_state: 'needs_review',
    payload: { summary: 'Uploads crash the worker' },
    file_path: 'src/app.py',
    line_start: 10,
    line_end: 20,
    category: 'logic',
    ...over,
  }
}

function ledgerEntry(over = {}) {
  return {
    id: ENTRY_ID,
    award_unit_id: 'repair-ticket-1',
    component: 'functional_test',
    kind: 'award',
    points: 5,
    reason_code: 'MANUAL_AWARD',
    actor_id: AUTHOR_ID,
    reverses_entry_id: null,
    note: REASON,
    created_at: '2026-12-06T10:05:00Z',
    ...over,
  }
}

function detail(over = {}) {
  return {
    submission: submission(),
    ledger_entries: [ledgerEntry()],
    award_units: [{ award_unit_id: 'repair-ticket-1', base_points: 10 }],
    ...over,
  }
}

function auditEntry(over = {}) {
  return {
    seq: 42,
    ts: '2026-12-06T10:05:00Z',
    action: 'scoring.manual_award',
    actor_id: AUTHOR_ID,
    actor_email: 'organizer@example.com',
    entity_type: 'score_ledger_entry',
    entity_id: ENTRY_ID,
    details: { reason: REASON, points: 5 },
    ...over,
  }
}

function entryResponse() {
  return {
    ok: true,
    replayed: false,
    override_applied: false,
    entry: {
      ...ledgerEntry(),
      stage_id: STAGE_ID,
      team_id: TEAM_ID,
      submission_id: SUBMISSION_ID,
    },
  }
}

function reversalResponse() {
  return {
    ok: true,
    replayed: false,
    already_reversed: false,
    snapshot_refresh_queued: false,
    reversal_entry: ledgerEntry({
      id: REVERSAL_ID,
      kind: 'reversal',
      points: -5,
      reverses_entry_id: ENTRY_ID,
    }),
  }
}

function baseRoutes({ mode = 'automated', submissions = [submission()], audit = [auditEntry()], submissionsStatus = 200, detailBody = detail() } = {}) {
  const submissionsBody =
    submissionsStatus === 200
      ? { submissions, total: submissions.length }
      : { error: { code: 'SUBMISSIONS_DOWN', message: 'The submission browser is unavailable.', request_id: 'req-ms-500', details: {} } }
  return [
    { url: `/v1/admin/events/${EVENT_ID}/scoring-mode`, method: 'GET', body: scoringMode({ scoring_mode: mode }) },
    {
      url: `/v1/admin/events/${EVENT_ID}/scoring-mode`,
      method: 'POST',
      body: { ok: true, scoring_mode: 'automated', changed: true },
    },
    {
      url: `/v1/admin/events/${EVENT_ID}/manual-scoring/submissions?limit=50`,
      method: 'GET',
      body: submissionsBody,
      status: submissionsStatus,
    },
    { url: `/v1/admin/events/${EVENT_ID}/manual-scoring/submissions/${SUBMISSION_ID}`, method: 'GET', body: detailBody },
    { url: `/v1/admin/events/${EVENT_ID}/manual-scoring/entries`, method: 'POST', body: entryResponse() },
    {
      url: `/v1/admin/events/${EVENT_ID}/manual-scoring/entries/${ENTRY_ID}/reverse`,
      method: 'POST',
      body: reversalResponse(),
    },
    {
      url: `/v1/admin/events/${EVENT_ID}/manual-scoring/audit?limit=50`,
      method: 'GET',
      body: { entries: audit, total: audit.length },
    },
    {
      url: '/v1/auth/step-up',
      method: 'POST',
      body: { ok: true, valid_until: new Date(Date.now() + 5 * 60_000).toISOString() },
    },
  ]
}

async function mountConsole(load, options = {}) {
  const ManualScoring = (await load('/src/pages/admin/ManualScoring.tsx')).default
  const SelectedEventContext = exposedSelectedEventContext()
  const event = {
    id: EVENT_ID,
    name: 'Fall Back 2026',
    slug: 'fall-back',
    status: 'live',
    config_version: 1,
    timezone: 'Asia/Kolkata',
  }
  const calls = installFetchStub(baseRoutes(options))
  const page = await mountPage(
    React.createElement(
      SelectedEventContext.Provider,
      {
        value: {
          events: [event],
          event,
          eventId: EVENT_ID,
          setEventId: () => {},
          selectCreatedEvent: () => {},
          isLoading: false,
          isError: false,
          error: null,
          refetch: async () => {},
        },
      },
      React.createElement(ManualScoring),
    ),
    { queryClient: makeQueryClient(), path: '/admin/manual-scoring' },
  )
  return { page, calls }
}

/** Flush until the selector matches (the page's own queries settle async). */
async function waitFor(page, selector) {
  for (let i = 0; i < 80 && page.$(selector) === null; i++) await flush()
  assert.ok(page.$(selector), `expected ${selector} to render`)
}

/** The last matching element: EntrySection's step-up panel renders after ModeSection's. */
function last(page, selector) {
  const all = page.$$(selector)
  assert.ok(all.length > 0, `expected at least one ${selector}`)
  return all[all.length - 1]
}

test('the console renders the automated mode, the submission browser and the audit trail from the real queries', async () => {
  const { load, stop } = await startHarness({ exposeSelectedEventContext: true })
  try {
    const { page, calls } = await mountConsole(load)
    try {
      await waitFor(page, 'table')
      const text = page.text()
      assert.ok(text.includes('Manual scoring'), 'the page heading renders')
      assert.ok(text.includes('automated'), 'the automated mode chip renders')
      assert.ok(text.includes('The automated pipeline scores reports.'), 'the automated-mode copy renders')
      assert.ok(!text.includes('MANUAL SCORING ACTIVE'), 'no manual banner in automated mode')
      assert.ok(text.includes('Unbounded read in the upload handler'), 'the submission row title renders')
      assert.ok(text.includes('Team Marina'), 'the submission row team renders')
      assert.ok(text.includes('BUG-07'), 'the matched bug code renders as plain data')
      assert.ok(text.includes('scoring.manual_award'), 'the audit action renders')
      assert.ok(text.includes(REASON), 'the audit reason renders')
      assert.ok(text.includes('organizer@example.com'), 'the audit actor renders')
      assert.deepEqual(
        calls.filter((c) => c.method === 'GET').map((c) => c.url).sort(),
        [
          `/v1/admin/events/${EVENT_ID}/manual-scoring/audit?limit=50`,
          `/v1/admin/events/${EVENT_ID}/manual-scoring/submissions?limit=50`,
          `/v1/admin/events/${EVENT_ID}/scoring-mode`,
        ].sort(),
        'the page queries exactly the mode, submission and audit endpoints',
      )
    } finally {
      await page.unmount()
    }
  } finally {
    uninstallFetchStub()
    clearExposedSelectedEventContext()
    await stop()
  }
})

test('manual mode renders the suspension banner while empty submissions and audit render their empty states', async () => {
  const { load, stop } = await startHarness({ exposeSelectedEventContext: true })
  try {
    const { page } = await mountConsole(load, { mode: 'manual', submissions: [], audit: [] })
    try {
      // LoadingShell also carries role="status", so wait for the mode form,
      // which only renders once the scoring-mode query has data.
      await waitFor(page, '#scoring-mode')
      const text = page.text()
      assert.ok(text.includes('MANUAL SCORING ACTIVE'), 'the manual mode chip renders')
      assert.ok(text.includes('Automated report scoring is suspended'), 'the suspension banner renders')
      assert.ok(text.includes('No submissions'), 'the submission empty state renders')
      assert.ok(text.includes('No manual scoring activity'), 'the audit empty state renders')
      assert.ok(!page.$('table'), 'no tables render without rows')
    } finally {
      await page.unmount()
    }
  } finally {
    uninstallFetchStub()
    clearExposedSelectedEventContext()
    await stop()
  }
})

test('the mode switch steps up first and POSTs the documented mode and reason', async () => {
  const { load, stop } = await startHarness({ exposeSelectedEventContext: true })
  try {
    const { page, calls } = await mountConsole(load, { mode: 'manual' })
    try {
      await waitFor(page, '#scoring-mode')
      await type(page.$('#scoring-mode'), 'automated')
      await type(page.$('#scoring-mode-reason'), 'Pipeline trusted again after the fix')

      await type(page.$('#stepup-pw'), PASSWORD)
      await submit(page.$('form[aria-label="Step-up confirmation"]'))
      assert.ok(page.text().includes('Identity confirmed'), 'the elevation banner renders after the step-up POST')
      assert.deepEqual(JSON.parse(calls.find((c) => c.url === '/v1/auth/step-up').body), { password: PASSWORD })

      await click(page.$$('button').find((b) => b.textContent === 'Apply mode'))
      await click(page.$$('button').find((b) => b.textContent === 'Confirm mode change'))

      const posts = calls.filter((c) => c.url === `/v1/admin/events/${EVENT_ID}/scoring-mode` && c.method === 'POST')
      assert.equal(posts.length, 1, 'exactly one mode-switch POST left the browser')
      assert.deepEqual(JSON.parse(posts[0].body), { mode: 'automated', reason: 'Pipeline trusted again after the fix' })
      assert.ok(page.text().includes('Scoring mode is now automated.'), 'the response outcome renders as a notice')
    } finally {
      await page.unmount()
    }
  } finally {
    uninstallFetchStub()
    clearExposedSelectedEventContext()
    await stop()
  }
})

test('the append and reversal flows step up once and POST the documented ledger bodies', async () => {
  const { load, stop } = await startHarness({ exposeSelectedEventContext: true })
  try {
    const { page, calls } = await mountConsole(load, { mode: 'manual' })
    try {
      await waitFor(page, 'table')
      await click(page.$$('button').find((b) => b.textContent === 'Inspect and score'))
      await waitFor(page, '#manual-points')

      // EntrySection owns the second step-up panel on the page.
      await type(last(page, '#stepup-pw'), PASSWORD)
      await submit(last(page, 'form[aria-label="Step-up confirmation"]'))
      assert.ok(page.text().includes('Identity confirmed'), 'the entry section elevation banner renders')

      await type(page.$('#manual-points'), '5')
      await type(page.$('#manual-reason'), REASON)
      await click(page.$$('button').find((b) => b.textContent === 'Append entry'))
      await click(page.$$('button').find((b) => b.textContent === 'Confirm ledger entry'))

      const entryPosts = calls.filter((c) => c.url === `/v1/admin/events/${EVENT_ID}/manual-scoring/entries`)
      assert.equal(entryPosts.length, 1, 'exactly one ledger POST left the browser')
      assert.deepEqual(JSON.parse(entryPosts[0].body), {
        submission_id: SUBMISSION_ID,
        award_unit_id: 'repair-ticket-1',
        component: 'functional_test',
        kind: 'award',
        points: 5,
        reason: REASON,
        override: false,
      })
      const entryNotice = page.$$('[role="status"]').find((el) => el.textContent.includes('appended'))
      assert.ok(entryNotice, 'the append notice renders')
      assert.match(entryNotice.textContent, /award 5 points/)

      await type(page.$('#manual-reversal-reason'), 'Wrong repair ticket recorded')
      await click(page.$$('button').find((b) => b.textContent === 'Reverse'))
      await click(page.$$('button').find((b) => b.textContent === 'Confirm reversal'))

      const reversalPosts = calls.filter(
        (c) => c.url === `/v1/admin/events/${EVENT_ID}/manual-scoring/entries/${ENTRY_ID}/reverse`,
      )
      assert.equal(reversalPosts.length, 1, 'exactly one reversal POST left the browser')
      assert.deepEqual(JSON.parse(reversalPosts[0].body), { reason: 'Wrong repair ticket recorded' })
      const reversalNotice = page.$$('[role="status"]').find((el) => el.textContent.includes('Reversal'))
      assert.ok(reversalNotice, 'the reversal notice renders')
    } finally {
      await page.unmount()
    }
  } finally {
    uninstallFetchStub()
    clearExposedSelectedEventContext()
    await stop()
  }
})

test('the append flow carries the typed unit when the stage exposes no frozen award units', async () => {
  const { load, stop } = await startHarness({ exposeSelectedEventContext: true })
  try {
    const { page, calls } = await mountConsole(load, { mode: 'manual', detailBody: detail({ award_units: [] }) })
    try {
      await waitFor(page, 'table')
      await click(page.$$('button').find((b) => b.textContent === 'Inspect and score'))
      await waitFor(page, '#manual-unit')

      // No frozen units: the field is free text, so the operator types the unit.
      assert.equal(page.$('#manual-unit').tagName, 'INPUT', 'the free-unit field renders as an input')
      await type(page.$('#manual-unit'), 'free-unit-7')

      // EntrySection owns the second step-up panel on the page.
      await type(last(page, '#stepup-pw'), PASSWORD)
      await submit(last(page, 'form[aria-label="Step-up confirmation"]'))
      assert.ok(page.text().includes('Identity confirmed'), 'the entry section elevation banner renders')

      await type(page.$('#manual-points'), '5')
      await type(page.$('#manual-reason'), REASON)
      await click(page.$$('button').find((b) => b.textContent === 'Append entry'))
      await click(page.$$('button').find((b) => b.textContent === 'Confirm ledger entry'))

      const entryPosts = calls.filter((c) => c.url === `/v1/admin/events/${EVENT_ID}/manual-scoring/entries`)
      assert.equal(entryPosts.length, 1, 'exactly one ledger POST left the browser')
      assert.deepEqual(JSON.parse(entryPosts[0].body), {
        submission_id: SUBMISSION_ID,
        award_unit_id: 'free-unit-7',
        component: 'functional_test',
        kind: 'award',
        points: 5,
        reason: REASON,
        override: false,
      })
    } finally {
      await page.unmount()
    }
  } finally {
    uninstallFetchStub()
    clearExposedSelectedEventContext()
    await stop()
  }
})

test('a failing submission fetch renders the server envelope with a retry control', async () => {
  const { load, stop } = await startHarness({ exposeSelectedEventContext: true })
  try {
    const { page } = await mountConsole(load, { submissionsStatus: 500 })
    try {
      await waitFor(page, '[role="alert"]')
      const alert = page.$('[role="alert"]')
      assert.match(alert.textContent, /The submission browser is unavailable\./)
      assert.match(alert.textContent, /SUBMISSIONS_DOWN/)
      assert.ok(page.$$('button').some((b) => b.textContent === 'Retry'), 'the retry control renders')
      assert.ok(!page.text().includes('Unbounded read in the upload handler'), 'no rows render on a failed load')
    } finally {
      await page.unmount()
    }
  } finally {
    uninstallFetchStub()
    clearExposedSelectedEventContext()
    await stop()
  }
})
