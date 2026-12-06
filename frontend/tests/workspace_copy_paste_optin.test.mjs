// Per-level copy/paste opt-in modal + policy wiring (no platform-provided
// agent). Verifies: blocked by default; exactly two choices; penalty percent
// is server-owned (never hardcoded, unknown until known); accept is disabled
// until the server has told us the percent; per-level only (next level
// blocked again); decline keeps blocked. Rendered through the Vite SSR
// pipeline like the other workspace suites.

import assert from 'node:assert/strict'
import { test } from 'node:test'
import { createElement } from 'react'
import { renderToString } from 'react-dom/server'
import { createServer } from 'vite'

async function withModules(run) {
  const server = await createServer({
    configFile: './vite.config.ts',
    server: { middlewareMode: true, ws: false },
    appType: 'custom',
    logLevel: 'error',
  })
  try {
    const policy = await server.ssrLoadModule('/src/lib/workspace-sync/clipboard-policy.ts')
    return await run(policy, server)
  } finally {
    await server.close()
  }
}

test('copy/paste blocked by default; per-level server opt-in enables copy+paste only', async () => {
  await withModules((p) => {
    for (const level of [1, 2, 3, 4]) {
      const pol = p.resolveClipboardPolicy(level, { copyPastePenaltyPercent: 25 })
      assert.equal(pol.copy, false, `level ${level} copy blocked without opt-in`)
      assert.equal(pol.paste, false, `level ${level} paste blocked without opt-in`)
      assert.equal(pol.cut, false)
      assert.equal(pol.drop, false)
      // penalty percent is server-owned, not hardcoded
      assert.equal(pol.copyPastePenaltyPercent, 25)
    }
    const opted = p.resolveClipboardPolicy(4, { copyPasteOptedIn: true, copyPastePenaltyPercent: 25 })
    assert.equal(opted.copy, true)
    assert.equal(opted.paste, true)
    assert.equal(opted.copyPasteOptedIn, true)
    // penalty NOT hardcoded: whatever the server sends is used; unknown -> null
    assert.equal(p.resolveClipboardPolicy(4, { copyPasteOptedIn: true }).copyPastePenaltyPercent, null)
    assert.equal(p.resolveClipboardPolicy(4, { copyPasteOptedIn: true, copyPastePenaltyPercent: 37.5 }).copyPastePenaltyPercent, 37.5)
    assert.equal(p.resolveClipboardPolicy(4, { copyPasteOptedIn: true, copyPastePenaltyPercent: 999 }).copyPastePenaltyPercent, 100)
  })
})

test('opt-in does not carry over to the next level; restrictive default unknown penalty', async () => {
  await withModules((p) => {
    // opted in on level 3, then move to level 4 -> blocked again
    const l3 = p.resolveClipboardPolicy(3, { copyPasteOptedIn: true, copyPastePenaltyPercent: 25 })
    const l4 = p.recheckClipboardPolicy(l3, 4, { copyPasteOptedIn: false, copyPastePenaltyPercent: 25 }).policy
    assert.equal(l4.copy, false)
    assert.equal(l4.paste, false)
    assert.equal(l4.copyPasteOptedIn, false)
    const restrictive = p.restrictiveClipboardPolicy()
    assert.equal(restrictive.copyPasteOptedIn, false)
    assert.equal(restrictive.copyPastePenaltyPercent, null)
    for (const action of ['copy', 'cut', 'paste', 'drop']) assert.equal(restrictive[action], false)
  })
})

test('modal opens on attempted copy/paste only; exactly copy/paste triggers; not when already allowed', async () => {
  await withModules((p) => {
    const blocked = p.resolveClipboardPolicy(3, { copyPastePenaltyPercent: 25 })
    assert.equal(p.shouldOpenOptInModal(blocked, 'copy'), true)
    assert.equal(p.shouldOpenOptInModal(blocked, 'paste'), true)
    assert.equal(p.shouldOpenOptInModal(blocked, 'cut'), false)
    assert.equal(p.shouldOpenOptInModal(blocked, 'drop'), false)
    const opted = p.resolveClipboardPolicy(3, { copyPasteOptedIn: true, copyPastePenaltyPercent: 25 })
    assert.equal(p.shouldOpenOptInModal(opted, 'copy'), false)
    assert.equal(p.shouldOpenOptInModal(opted, 'paste'), false)
    // paste cannot insert on a read-only level -> no paste opt-in offered there
    const ro = p.resolveClipboardPolicy(1, { copyPastePenaltyPercent: 25 })
    assert.equal(p.shouldOpenOptInModal(ro, 'paste'), false)
    // Levels 1-2 are hard-blocked: no opt-in modal at all, not even for copy.
    assert.equal(p.shouldOpenOptInModal(ro, 'copy'), false)
    // triggers list is exactly copy + paste
    assert.deepEqual([...p.CLIPBOARD_OPT_IN_TRIGGERS].sort(), ['copy', 'paste'])
  })
})

test('opt-in disclosure is honest, mentions per-level + penalty + decline + no agent', async () => {
  await withModules((p) => {
    const pol = p.resolveClipboardPolicy(3, { copyPastePenaltyPercent: 25 })
    const text = p.copyPasteOptInDisclosure(pol)
    assert.match(text, /this level only/i)
    assert.match(text, /25%/)
    assert.match(text, /Declining keeps you working with copy.paste blocked/i)
    assert.match(text, /next level starts blocked again/i)
    assert.match(text, /no platform-provided coding agent/i)
    // unknown penalty never invents a number
    const unknown = p.copyPasteOptInDisclosure(p.resolveClipboardPolicy(3))
    assert.doesNotMatch(unknown, /\b25%/)
    assert.match(unknown, /server/i)
  })
})

test('modal renders exactly two choices; accept disabled until penalty known; not hardcoded', async () => {
  const server = await createServer({
    configFile: './vite.config.ts',
    server: { middlewareMode: true, ws: false },
    appType: 'custom',
    logLevel: 'error',
  })
  try {
    const modal = await server.ssrLoadModule('/src/components/workspace/editor/ClipboardOptInModal.tsx')
    assert.equal(typeof modal.ClipboardOptInModal, 'function')
    const html = (props) => renderToString(createElement(modal.ClipboardOptInModal, props))

    // Exactly two choices: accept (with the SERVER percent) or decline.
    const known = html({ open: true, level: 4, action: 'paste', penaltyPercent: 37.5, onAccept() {}, onDecline() {} })
    const buttons = known.match(/<button\b[^>]*>/g) ?? []
    assert.equal(buttons.length, 2, 'exactly two choices')
    assert.match(known, /Accept 37\.5% penalty and enable copy\/paste/)
    assert.match(known, /Decline and keep working blocked/)
    assert.match(known, /Level 4 only/)
    assert.match(known, /aria-disabled="false"/, 'accept is enabled once the server percent is known')

    // Penalty NOT hardcoded: with no server percent the accept is disabled
    // while the decline stays possible (the participant is never trapped).
    const unknown = html({ open: true, level: 4, action: 'copy', penaltyPercent: null, onAccept() {}, onDecline() {} })
    assert.match(unknown, /Accept penalty and enable copy\/paste[^<]*<\/button>/, 'accept exists')
    assert.match(unknown, /aria-disabled="true"/)
    const declineTag = unknown.match(/<button\b[^>]*>Decline and keep working blocked<\/button>/)?.[0] ?? ''
    assert.ok(declineTag.includes('class="btn"'), 'decline renders')
    assert.doesNotMatch(declineTag, /\bdisabled\b/, 'decline stays enabled')
    assert.doesNotMatch(unknown, /\b25%/, 'never invents the default')

    // Closed renders nothing.
    assert.equal(html({ open: false, level: 4, penaltyPercent: 25, onAccept() {}, onDecline() {} }), '')
  } finally {
    await server.close()
  }
})
