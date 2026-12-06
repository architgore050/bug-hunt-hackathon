// Unit tests for src/lib/workspace-sync/clipboard-policy.ts (v3.6 10.1.1),
// loaded through the Vite SSR pipeline like the other suites. Covers all
// four levels, the exact-two-choices boundary the dialog relies on, the
// stale-lease re-check (policy can never widen from client state), and the
// honest deterrent disclosure text.

import assert from 'node:assert/strict'
import { test } from 'node:test'
import { createServer } from 'vite'

async function withPolicyModule(run) {
  const server = await createServer({
    configFile: './vite.config.ts',
    server: { middlewareMode: true, ws: false },
    appType: 'custom',
    logLevel: 'error',
  })
  try {
    const policy = await server.ssrLoadModule('/src/lib/workspace-sync/clipboard-policy.ts')
    return await run(policy)
  } finally {
    await server.close()
  }
}

test('copy/paste blocked by default; only a server-recorded per-level opt-in enables copy/paste', async () => {
  await withPolicyModule((p) => {
    // No platform-provided agent; nothing is allowed without a server opt-in.
    const blocked = p.resolveClipboardPolicy(3)
    assert.equal(blocked.level, 3)
    assert.equal(blocked.readOnly, false)
    assert.equal(blocked.copy, false)
    assert.equal(blocked.cut, false)
    assert.equal(blocked.paste, false)
    assert.equal(blocked.drop, false)
    assert.equal(blocked.copyPasteOptedIn, false)
    assert.equal(blocked.suppressContextMenu, true)
    assert.equal(blocked.copyPastePenaltyPercent, null, 'penalty is server-owned, never hardcoded')
    // Accepting the per-level opt-in (server-owned) enables copy + paste only.
    const opted = p.resolveClipboardPolicy(3, { copyPasteOptedIn: true, copyPastePenaltyPercent: 25 })
    assert.equal(opted.copyPasteOptedIn, true)
    assert.equal(opted.copy, true)
    assert.equal(opted.paste, true)
    assert.equal(opted.cut, false, 'cut stays blocked')
    assert.equal(opted.drop, false, 'drop stays blocked')
    assert.equal(opted.copyPastePenaltyPercent, 25, 'penalty percent comes from the server')
    assert.equal(opted.suppressContextMenu, false)
    assert.equal(p.policyDecision(opted, 'copy'), 'allowed')
    assert.equal(p.policyDecision(opted, 'paste'), 'allowed')
    assert.equal(p.policyDecision(opted, 'cut'), 'blocked-level-policy')
    assert.equal(p.policyDecision(opted, 'drop'), 'blocked-level-policy')
  })
})

test('levels 1 and 2 are read-only and still suppress clipboard; selection stays', async () => {
  await withPolicyModule((p) => {
    for (const level of [1, 2]) {
      const policy = p.resolveClipboardPolicy(level)
      assert.equal(policy.readOnly, true, `level ${level} must be read-only`)
      assert.equal(policy.copy, false)
      assert.equal(policy.cut, false)
      assert.equal(policy.paste, false)
      assert.equal(policy.drop, false)
      assert.equal(policy.suppressContextMenu, true)
      assert.equal(p.policyDecision(policy, 'copy'), 'blocked-readonly-level')
      assert.equal(p.policyDecision(policy, 'paste'), 'blocked-readonly-level')
    }
  })
})

test('level 4 stays editable but suppresses copy/cut/paste/drop', async () => {
  await withPolicyModule((p) => {
    const policy = p.resolveClipboardPolicy(4)
    assert.equal(policy.level, 4)
    assert.equal(policy.readOnly, false, 'level 4 remains editable')
    assert.equal(policy.copy, false)
    assert.equal(policy.cut, false)
    assert.equal(policy.paste, false)
    assert.equal(policy.drop, false)
    assert.equal(policy.suppressContextMenu, true)
    assert.equal(p.policyDecision(policy, 'cut'), 'blocked-level-policy')
  })
})

test('the re-check always recomputes from server state; local state cannot widen it', async () => {
  await withPolicyModule((p) => {
    // A stale client claiming level 3 locally is corrected to the server's 4.
    const current = p.resolveClipboardPolicy(3)
    const recheck = p.recheckClipboardPolicy(current, 4)
    assert.equal(recheck.changed, true)
    assert.equal(recheck.policy.level, 4)
    assert.equal(recheck.policy.copy, false)
    assert.equal(recheck.policy.readOnly, false)
    // Same server level: no change, no widening.
    const same = p.recheckClipboardPolicy(recheck.policy, 4)
    assert.equal(same.changed, false)
    assert.equal(same.policy.level, 4)
  })
})

test('lease checks distinguish valid, expired and unknown leases', async () => {
  await withPolicyModule((p) => {
    const now = Date.parse('2026-12-06T10:00:00.000Z')
    const valid = { write_epoch: 7, auth_version: 2, expires_at: '2026-12-06T11:00:00.000Z' }
    const expired = { write_epoch: 7, auth_version: 2, expires_at: '2026-12-06T09:00:00.000Z' }
    assert.equal(p.leaseRecheckOutcome(valid, now), 'lease-valid')
    assert.equal(p.leaseRecheckOutcome(expired, now), 'lease-expired')
    assert.equal(p.leaseRecheckOutcome(null, now), 'lease-unknown')
    assert.equal(p.leaseRecheckOutcome({ write_epoch: 7 }, now), 'lease-unknown')
    assert.equal(p.isLeaseUsable(valid, now), true)
    assert.equal(p.isLeaseUsable(expired, now), false)
    assert.equal(p.isLeaseUsable({ write_epoch: 0, expires_at: valid.expires_at }, now), false)
  })
})

test('the policy names exactly the DOM events and shortcuts section 10.1.1 lists', async () => {
  await withPolicyModule((p) => {
    assert.deepEqual([...p.CLIPBOARD_DOM_EVENTS].sort(), ['copy', 'cut', 'dragenter', 'dragover', 'drop', 'paste'])
    assert.deepEqual([...p.CLIPBOARD_KEYMAP_BINDINGS], ['Mod-c', 'Mod-x', 'Mod-v'])
  })
})

test('the disclosure states the deterrent honestly (OS clipboard, screenshots, OCR, devtools)', async () => {
  await withPolicyModule((p) => {
    const text = p.CLIPBOARD_DISCLOSURE
    assert.match(text, /deterrence policy, not a security boundary/)
    assert.match(text, /OS clipboard/)
    assert.match(text, /screenshots/)
    assert.match(text, /OCR/)
    assert.match(text, /developer tools/)
    assert.match(text, /manual retyping/)
  })
})

test('blocked actions get participant-facing explanations per level kind', async () => {
  await withPolicyModule((p) => {
    const l1 = p.resolveClipboardPolicy(1)
    assert.match(p.blockedActionLabel('copy', l1), /read-only level 1/)
    assert.match(p.blockedActionLabel('copy', l1), /line selection stays available/)
    const l4 = p.resolveClipboardPolicy(4)
    const label = p.blockedActionLabel('paste', l4)
    assert.match(label, /disabled by the level 4 policy/)
    assert.match(label, /deterrence policy, not a security boundary/)
  })
})

test('MAJOR 5: the restrictive pre-server policy blocks everything and never widens', async () => {
  await withPolicyModule((p) => {
    const restrictive = p.restrictiveClipboardPolicy()
    for (const action of ['copy', 'cut', 'paste', 'drop']) {
      assert.equal(restrictive[action], false, `${action} is blocked before the server level arrives`)
    }
    assert.equal(restrictive.readOnly, true)
    assert.equal(restrictive.suppressContextMenu, true)
    assert.equal(p.policyDecision(restrictive, 'copy'), 'blocked-readonly-level')
    // The route level is never a policy input: resolveClipboardPolicy is only
    // called with server-owned state once the workspace response lands, and a
    // client cannot widen copy/paste without a server-recorded opt-in.
    assert.equal(p.resolveClipboardPolicy(3).copy, false)
    assert.equal(p.resolveClipboardPolicy(4).copy, false)
    assert.equal(p.resolveClipboardPolicy(3, { copyPasteOptedIn: true, copyPastePenaltyPercent: 25 }).copy, true)
  })
})

test('levels 1 and 2 hard-block the clipboard: a server opt-in cannot re-enable it', async () => {
  await withPolicyModule((p) => {
    for (const level of [1, 2]) {
      // Even a stale/erroneous server-recorded opt-in is ignored on L1/L2.
      const policy = p.resolveClipboardPolicy(level, { copyPasteOptedIn: true, copyPastePenaltyPercent: 25 })
      assert.equal(policy.copy, false, `level ${level} copy stays blocked`)
      assert.equal(policy.paste, false, `level ${level} paste stays blocked`)
      assert.equal(policy.copyPasteOptedIn, false)
      assert.equal(policy.copyPastePenaltyPercent, 25, 'the server percent stays reported for the honest disclosure')
      assert.equal(p.shouldOpenOptInModal(policy, 'copy'), false)
      assert.equal(p.shouldOpenOptInModal(policy, 'paste'), false)
      assert.match(p.copyPasteOptInDisclosure(policy), /no opt-in and no penalty/)
      assert.doesNotMatch(p.blockedActionLabel('copy', policy), /Accepting the per-level opt-in/)
      assert.equal(p.isHardBlockedLevel(level), true)
    }
    // Level 3 keeps the documented opt-in mechanism.
    assert.equal(p.isHardBlockedLevel(3), false)
    const l3 = p.resolveClipboardPolicy(3, { copyPasteOptedIn: true, copyPastePenaltyPercent: 25 })
    assert.equal(l3.copy, true)
    assert.equal(l3.paste, true)
    assert.equal(p.shouldOpenOptInModal(p.resolveClipboardPolicy(3), 'copy'), true)
  })
})
