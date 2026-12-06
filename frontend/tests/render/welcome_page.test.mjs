// First-login welcome page: password confirmation and the leader-only,
// one-time confirmation of a provisional team name. Rendered with a
// controlled auth context so each server-provided flag combination is pinned.

import { test } from 'node:test'
import { createElement } from 'react'
import { renderToString } from 'react-dom/server'
import { MemoryRouter } from 'react-router-dom'
import { startHarness, authValue, exposedAuthContext, clearExposedAuthContext, assert } from './harness.mjs'

const TEAM = {
  id: '55555555-5555-4555-8555-555555555555',
  name: 'Team 01 - Leader',
  join_code: 'ABCD1234',
  event_id: '22222222-2222-4222-8222-222222222222',
  slug: 'fall-back-2026',
  event_status: 'configured',
}

function participant(overrides = {}) {
  return {
    id: '44444444-4444-4444-8444-444444444444',
    email: 'leader@example.com',
    name: 'Team Leader',
    role: 'participant',
    team: { ...TEAM, name_provisional: true, is_lead: true },
    rules_accepted: true,
    rules_version: 1,
    ...overrides,
  }
}

async function renderWelcome(load, user, { firstLogin = false } = {}) {
  const Welcome = (await load('/src/pages/participant/Welcome.tsx')).default
  const entry = firstLogin ? { pathname: '/welcome', state: { firstLogin: true } } : '/welcome'
  return renderToString(
    createElement(
      MemoryRouter,
      { initialEntries: [entry] },
      createElement(exposedAuthContext().Provider, { value: authValue(user) }, createElement(Welcome)),
    ),
  )
}

test('leader sees the provisional-name form prefilled with the server name', async () => {
  const { load, stop } = await startHarness({ exposeAuthContext: true })
  try {
    const html = await renderWelcome(load, participant())
    assert.ok(html.includes('Confirm team name'))
    assert.ok(html.includes('value="Team 01 - Leader"'))
  } finally {
    clearExposedAuthContext()
    await stop()
  }
})

test('non-leader is told the leader confirms the name and gets no form', async () => {
  const { load, stop } = await startHarness({ exposeAuthContext: true })
  try {
    const html = await renderWelcome(
      load,
      participant({ team: { ...TEAM, name_provisional: true, is_lead: false } }),
    )
    assert.ok(html.includes('name pending team-leader confirmation'))
    assert.ok(html.includes('Your team leader confirms the name'))
    assert.ok(!html.includes('Confirm team name'))
  } finally {
    clearExposedAuthContext()
    await stop()
  }
})

test('confirmed team name renders as final and first login confirms the password', async () => {
  const { load, stop } = await startHarness({ exposeAuthContext: true })
  try {
    const html = await renderWelcome(
      load,
      participant({ team: { ...TEAM, name_provisional: false, is_lead: true } }),
      { firstLogin: true },
    )
    assert.ok(html.includes('Password set'))
    assert.ok(html.includes('name confirmed'))
  } finally {
    clearExposedAuthContext()
    await stop()
  }
})
