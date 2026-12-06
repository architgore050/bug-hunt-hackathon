// Per-level copy/paste opt-in modal (Fall Back product rule).
//
// Copy/paste is blocked by default in every level. On an attempted copy or
// paste this modal is shown with EXACTLY TWO choices:
//   * accept  -> copy/paste is enabled for THIS level only, at a penalty that
//     reduces this level's points by a server-owned runtime percent; or
//   * decline -> keep working with copy/paste blocked.
// The safe action (decline) receives focus; Escape/backdrop decline. The next
// level starts blocked again. The penalty percent is read from the server
// (single source of truth app.copy_paste_settings; NOT hardcoded); accepting
// is disabled until the server has told us the percent. There is no
// platform-provided coding agent.
//
// Accessibility mirrors ConfirmModal (focus trap, scroll lock, focus restore).

import { useEffect, useRef } from 'react'
import type { JSX } from 'react'
import { ConfirmModal } from '../../event/ConfirmModal'
import { formatPercent } from '../../../lib/workspace-sync/clipboard-policy'
import { Chip } from '../../../ui/components'

export interface ClipboardOptInModalProps {
  open: boolean
  /** Server-owned level this applies to. */
  level: number
  /** What was attempted: 'copy' | 'paste'. */
  action?: string
  /** Server-owned penalty percent (0-100); null until known -> accept disabled. */
  penaltyPercent: number | null
  /** While the server records the opt-in. */
  busy?: boolean
  /** Accept: enable copy/paste for THIS level only at the penalty. */
  onAccept: () => void
  /** Decline: keep working blocked. */
  onDecline: () => void
}

export function ClipboardOptInModal(props: ClipboardOptInModalProps): JSX.Element | null {
  const { open, level, action = 'copy or paste', penaltyPercent, busy = false, onAccept, onDecline } = props
  const penaltyKnown = penaltyPercent !== null && Number.isFinite(penaltyPercent)
  // One accept attempt per request: reset when the modal closes OR a request
  // finishes, so a server refusal (modal stays open) can be retried.
  const submittedRef = useRef(false)
  useEffect(() => {
    if (!open || !busy) submittedRef.current = false
  }, [open, busy])

  if (!open) return null

  const penaltyLabel = penaltyKnown ? formatPercent(penaltyPercent as number) : 'unknown until the server confirms'

  return (
    <ConfirmModal
      open={open}
      title="Enable copy/paste for this level?"
      confirmLabel={penaltyKnown ? `Accept ${penaltyLabel} penalty and enable copy/paste` : 'Accept penalty and enable copy/paste'}
      cancelLabel="Decline and keep working blocked"
      confirmVariant="danger"
      busy={busy}
      // The server percent gates ONLY the accept: declining must always work.
      confirmDisabled={!penaltyKnown}
      onConfirm={() => {
        if (submittedRef.current || busy || !penaltyKnown) return
        submittedRef.current = true
        onAccept()
      }}
      onCancel={() => {
        if (busy) return
        onDecline()
      }}
    >
      <div className="stack" style={{ gap: 8 }}>
        <p style={{ margin: 0 }}>
          {`You tried to ${action}. Copy and paste are blocked on every level until you explicitly opt in.`}
        </p>
        <p style={{ margin: 0 }}>
          <strong>{`If you accept, copy/paste is enabled for Level ${level} only.`}</strong>{' '}
          {`Your score on this level is reduced by ${penaltyLabel}.`}{' '}
          {`The reduction is applied transparently to this level's points by the server; nothing else changes.`}
        </p>
        <p style={{ margin: 0 }}>
          <Chip tone="warn">{`penalty: ${penaltyLabel}`}</Chip>{' '}
          <Chip tone="info">{`this level only (Level ${level})`}</Chip>{' '}
          <Chip tone="info">declining keeps you blocked</Chip>
        </p>
        <p style={{ margin: 0 }} className="small muted">
          {`The next level starts blocked again. There is no platform-provided coding agent. ` +
            `Clipboard controls are a deterrence policy, not a security boundary.`}
        </p>
      </div>
    </ConfirmModal>
  )
}
