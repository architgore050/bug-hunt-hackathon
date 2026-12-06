// Honest clipboard policy disclosure (per-level copy/paste opt-in).
//
// Shows the participant exactly what the current level allows and blocks,
// whether a per-level opt-in is active, the server-owned penalty percent,
// plus the deterrent disclosure stating plainly that OS clipboard operations,
// screenshots, OCR, browser developer tools, assistive technology, another
// device, and manual retyping remain possible. No platform-provided coding
// agent exists.

import type { JSX } from 'react'
import {
  CLIPBOARD_DISCLOSURE,
  copyPasteOptInDisclosure,
  formatPercent,
  policyDecision,
} from '../../../lib/workspace-sync/clipboard-policy'
import type { ClipboardAction, ClipboardPolicy } from '../../../lib/workspace-sync/clipboard-policy'
import { Chip } from '../../../ui/components'

const ACTIONS: ClipboardAction[] = ['copy', 'cut', 'paste', 'drop']

export function ClipboardDisclosure({ policy }: { policy: ClipboardPolicy }): JSX.Element {
  const allowed = ACTIONS.filter((action) => policyDecision(policy, action) === 'allowed')
  const blocked = ACTIONS.filter((action) => policyDecision(policy, action) !== 'allowed')
  const penalty = policy.copyPastePenaltyPercent === null ? 'unknown' : formatPercent(policy.copyPastePenaltyPercent)

  return (
    <div className="stack" style={{ gap: 6 }} role="note" aria-label="Clipboard policy">
      <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', alignItems: 'center' }}>
        <Chip tone={policy.copyPasteOptedIn ? 'ok' : 'warn'}>{`level ${policy.level} clipboard policy`}</Chip>
        {policy.copyPasteOptedIn ? (
          <Chip tone="ok">{`copy/paste opted in for this level only`}</Chip>
        ) : (
          <Chip tone="info">copy/paste blocked</Chip>
        )}
        <Chip tone="info">{`${policy.copyPasteOptedIn ? 'penalty applied' : 'penalty if enabled'}: ${penalty}`}</Chip>
        {allowed.map((action) => (
          <Chip key={action} tone="ok">
            {`${action} allowed`}
          </Chip>
        ))}
        {blocked.map((action) => (
          <Chip key={action} tone="danger">
            {`${action} blocked`}
          </Chip>
        ))}
        {policy.readOnly && <Chip tone="info">line selection available</Chip>}
      </div>
      <p className="small muted" style={{ margin: 0 }}>
        {copyPasteOptInDisclosure(policy)}
      </p>
      <p className="small muted" style={{ margin: 0 }}>
        {CLIPBOARD_DISCLOSURE}
      </p>
    </div>
  )
}
