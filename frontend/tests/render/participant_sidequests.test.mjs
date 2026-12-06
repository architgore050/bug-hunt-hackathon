// Render tests for the Side Quests page (/app/sidequests).
//
// Pins the two gating states and the quest surface:
//   - LOCKED: the server pointer is below Level 3, so the page shows the
//     locked empty state and renders no quest submission forms.
//   - UNLOCKED: the pointer has reached Level 3, so all eight quests render
//     with their first hint and a code form, and no answer material leaks.
//
// The copy is participant-safe (lib/sidequests.ts); the test also asserts the
// rendered page never contains a restricted token.

import { test } from 'node:test'
import { createElement } from 'react'
import { startHarness, mockFetch, unmockFetch, renderWithQueries, plainText, assert } from './harness.mjs'

function progressPayload(pointerLevel) {
  const gate = (allowed) => ({ allowed, reason: '', waiting_on: [], stage_status: 'active' })
  return {
    pointer: { level_no: pointerLevel, node: pointerLevel >= 3 ? 'exec' : 'explain' },
    levels: [
      { level_no: 1, status: 'submitted', gate: gate(true) },
      { level_no: 2, status: 'submitted', gate: gate(true) },
      { level_no: 3, status: pointerLevel >= 3 ? 'in_progress' : 'locked', gate: gate(pointerLevel >= 3) },
      { level_no: 4, status: 'locked', gate: gate(false) },
    ],
    teammates: [],
    repo_option: { option_key: 'A', title: 'Marina' },
  }
}

test('SideQuests shows the locked state before Level 3', async () => {
  const { load, stop } = await startHarness()
  try {
    const SideQuests = (await load('/src/pages/participant/SideQuests.tsx')).default
    mockFetch([{ match: '/v1/progress', body: progressPayload(2) }])
    const { html } = await renderWithQueries({
      load,
      element: createElement(SideQuests),
      queries: [{ key: ['progress'], path: '/v1/progress' }],
      routerPath: '/app/sidequests',
    })
    const text = plainText(html)
    assert.ok(html.includes('page-head'), 'the page head renders')
    assert.ok(text.includes('Side Quests unlock in Level 3'), 'the locked empty state renders')
    assert.ok(!text.includes('Submit code'), 'no submission forms render while locked')
    assert.ok(!text.includes('SQ-1'), 'quest rows are not rendered while locked')
  } finally {
    unmockFetch()
    await stop()
  }
})

test('SideQuests lists all eight quests with first hints and code forms once Level 3 is reached', async () => {
  const { load, stop } = await startHarness()
  try {
    const SideQuests = (await load('/src/pages/participant/SideQuests.tsx')).default
    mockFetch([{ match: '/v1/progress', body: progressPayload(3) }])
    const { html } = await renderWithQueries({
      load,
      element: createElement(SideQuests),
      queries: [{ key: ['progress'], path: '/v1/progress' }],
      routerPath: '/app/sidequests',
    })
    const text = plainText(html)
    assert.ok(html.includes('unlocked'), 'the unlocked chip renders')
    for (let i = 1; i <= 8; i += 1) {
      assert.ok(text.includes(`SQ-${i}`), `quest SQ-${i} renders`)
    }
    assert.ok(text.includes('Hint 1'), 'the first hint is shown by default')
    assert.ok(html.includes('Submit code'), 'each quest exposes a code form')
    assert.ok(html.includes('Reveal hint 2'), 'further hints are revealable')
    // No restricted token may appear in the participant render.
    for (const token of ['FLAG{', 'SIDEQUESTS_ROUND3.md', 'answer-key.md', 'gt-manifest.json', 'sidequest-plaintext.json']) {
      assert.ok(!html.includes(token), `restricted token ${token} must not render`)
    }
  } finally {
    unmockFetch()
    await stop()
  }
})