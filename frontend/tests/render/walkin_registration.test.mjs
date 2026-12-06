// Render tests for the registration-desk walk-in surface (DEC-6
// participant.register): every staff role reaches /walkin and a participant is
// denied. The page's staff-API calls and the reviewer navigation entry are
// pinned on the source so URL/link drift fails this suite (the same PDF-MAJ-4
// discipline as the admin route guard).
//
// SSR tier: no effects run under renderToString, so the page renders its
// event-picker empty state (no requests leave the render). Real fetching is
// covered by the client tier in tests/render/client/.

import { test } from 'node:test'
import { readFile } from 'node:fs/promises'
import { fileURLToPath } from 'node:url'
import { createElement } from 'react'
import { renderToString } from 'react-dom/server'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import {
  assert,
  authValue,
  clearExposedAuthContext,
  exposedAuthContext,
  mockFetch,
  plainText,
  startHarness,
  unmockFetch,
} from './harness.mjs'

const WALKIN_SRC = fileURLToPath(new URL('../../src/pages/admin/WalkInRegistration.tsx', import.meta.url))
const STAFF_CHROME_SRC = fileURLToPath(new URL('../../src/staff/chrome.tsx', import.meta.url))

const PARTICIPANT = {
  id: '44444444-4444-4444-8444-444444444444',
  email: 'p1.team1@example.com',
  name: 'Asha',
  role: 'participant',
  team: null,
  rules_accepted: true,
  rules_version: 1,
}

const ORGANIZER = {
  id: '55555555-5555-4555-8555-555555555555',
  email: 'organizer@example.com',
  name: 'Kalpesh',
  role: 'organizer',
  team: null,
  rules_accepted: true,
  rules_version: 1,
}

const REVIEWER = {
  id: '66666666-6666-4666-8666-666666666666',
  email: 'reviewer1@example.com',
  name: 'Meera',
  role: 'reviewer',
  team: null,
  rules_accepted: true,
  rules_version: 1,
}

/** Render the whole real STAFF App at /walkin inside the given auth context value. */
async function renderWalkin(harness, value) {
  const App = (await harness.load('/src/StaffApp.tsx')).default
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: Infinity, staleTime: Infinity } },
  })
  return renderToString(
    createElement(
      QueryClientProvider,
      { client: qc },
      createElement(
        MemoryRouter,
        { initialEntries: ['/walkin'] },
        createElement(exposedAuthContext().Provider, { value }, createElement(App)),
      ),
    ),
  )
}

test('every staff role reaches the walk-in registration desk', async () => {
  const harness = await startHarness({ exposeAuthContext: true })
  try {
    mockFetch([])
    for (const user of [ORGANIZER, REVIEWER]) {
      const html = await renderWalkin(harness, authValue(user))
      assert.ok(
        plainText(html).includes('Walk-in registration'),
        `${user.role} must see the walk-in registration heading`,
      )
      assert.ok(!html.includes('Access denied'), `${user.role} must not see the deny panel`)
    }
  } finally {
    clearExposedAuthContext()
    unmockFetch()
    await harness.stop()
  }
})

test('a participant is denied the walk-in registration desk', async () => {
  const harness = await startHarness({ exposeAuthContext: true })
  try {
    mockFetch([])
    const html = await renderWalkin(harness, authValue(PARTICIPANT))
    assert.ok(html.includes('Access denied'), 'the access-denied panel renders for a participant')
    assert.ok(html.includes('EX-403'), 'the exhibit number of the deny panel renders')
    assert.ok(
      plainText(html).includes('This console area is for reviewer and organizer and admin accounts'),
      'the panel names the staff roles the desk is for',
    )
  } finally {
    clearExposedAuthContext()
    unmockFetch()
    await harness.stop()
  }
})

test('the walk-in page and reviewer navigation pin the staff API contracts', async () => {
  const page = await readFile(WALKIN_SRC, 'utf8')
  // The two step-up-gated walk-in endpoints (server-side authorization is
  // covered by the backend suite; this pin keeps the UI on the same URLs).
  assert.ok(
    page.includes('/v1/admin/events/${eventId}/teams'),
    'the walk-in page must keep listing/creating teams through the event teams endpoint',
  )
  assert.ok(
    page.includes('/v1/admin/events/${eventId}/participants'),
    'the walk-in page must keep registering participants through the event participants endpoint',
  )
  const chrome = await readFile(STAFF_CHROME_SRC, 'utf8')
  assert.ok(
    chrome.includes("to: '/walkin'"),
    'the reviewer console navigation must link the walk-in registration desk',
  )
})
