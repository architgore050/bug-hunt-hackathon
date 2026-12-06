// CodeMirror extensions implementing the per-level copy/paste policy.
//
// Copy/paste are blocked by default in every level. When (and only when) the
// server records a per-level opt-in, copy and paste are allowed for THIS
// level; cut and drop stay blocked; read-only levels stay read-only. Blocked
// copy/paste attempts call `onAttempt` so the surface can show the opt-in
// modal (accept penalty -> enable for this level only, or decline).
//
// The application NEVER invokes clipboard APIs on the participant's behalf:
// there is no navigator.clipboard.writeText anywhere in this path. Line
// selection, keyboard focus and screen-reader workflows are NOT touched in
// any level: only the clipboard/drop events are intercepted.

import { Prec, EditorState } from '@codemirror/state'
import type { Extension } from '@codemirror/state'
import { EditorView, keymap } from '@codemirror/view'
import type { ClipboardAction, ClipboardPolicy } from '../../../lib/workspace-sync/clipboard-policy'

/** Callback fired on a blocked copy/paste attempt to open the opt-in modal. */
export type ClipboardAttemptHandler = (action: ClipboardAction) => void

/**
 * DOM-level clipboard/drop interception for blocked interactions. Every
 * blocked handler calls preventDefault() (the actual deterrent) and returns
 * true so CodeMirror skips its own handling; blocked copy/paste attempts
 * also invoke `onAttempt`.
 */
function blockedClipboardDomHandlers(policy: ClipboardPolicy, onAttempt?: ClipboardAttemptHandler): Extension {
  const reason = policy.readOnly
    ? `Clipboard actions are disabled in read-only level ${policy.level}; line selection remains available.`
    : `Copy/paste is disabled on level ${policy.level} until you accept the per-level opt-in; cut/drop stay blocked.`
  const handlers: Record<string, (event: Event, view: EditorView) => boolean> = {}
  if (!policy.copy) {
    handlers.copy = (event) => {
      event.preventDefault()
      onAttempt?.('copy')
      return true
    }
  }
  if (!policy.cut) {
    handlers.cut = (event) => {
      event.preventDefault()
      return true
    }
  }
  if (!policy.paste) {
    handlers.paste = (event) => {
      event.preventDefault()
      onAttempt?.('paste')
      return true
    }
  }
  if (!policy.drop) {
    handlers.dragenter = (event) => {
      event.preventDefault()
      return true
    }
    handlers.dragover = (event) => {
      event.preventDefault()
      return true
    }
    handlers.drop = (event) => {
      event.preventDefault()
      return true
    }
  }
  // The editor context menu's items are clipboard actions; suppress it when
  // anything is blocked (devtools and OS-level paths remain possible and the
  // disclosure says so honestly).
  if (policy.suppressContextMenu) {
    handlers.contextmenu = (event) => {
      event.preventDefault()
      event.stopPropagation()
      return true
    }
  }
  const viewHandlers = EditorView.domEventHandlers({
    ...handlers,
    // Read-only levels keep native editing keys disabled by CodeMirror's own
    // readOnly facet; this title hint explains the clipboard policy on hover.
    focus: (_event, view) => {
      if (policy.readOnly) {
        view.contentDOM.setAttribute('title', reason)
      }
      return false
    },
  })
  return viewHandlers
}

/** Keyboard suppression of blocked clipboard shortcuts. */
function blockedClipboardKeymap(policy: ClipboardPolicy, onAttempt?: ClipboardAttemptHandler): Extension {
  const bindings: { key: string; run: () => boolean }[] = []
  // Mod = Ctrl/Cmd per CodeMirror. Only suppress combos whose action is
  // blocked; an allowed copy/paste is left to the browser.
  if (!policy.copy) {
    bindings.push({
      key: 'Mod-c',
      run: () => {
        onAttempt?.('copy')
        return true // preventDefault inside CodeMirror; native copy never fires
      },
    })
  }
  if (!policy.cut) {
    bindings.push({ key: 'Mod-x', run: () => true })
  }
  if (!policy.paste) {
    bindings.push({
      key: 'Mod-v',
      run: () => {
        onAttempt?.('paste')
        return true
      },
    })
  }
  // Highest precedence so the override wins over standardKeymap/history.
  return Prec.high(keymap.of(bindings))
}

/**
 * Extensions for the resolved policy. Blocked interactions install
 * interception; an allowed copy/paste leaves those actions to the browser.
 * readOnly comes ONLY from the policy; editing guards are managed separately.
 */
export function clipboardPolicyExtensions(policy: ClipboardPolicy, onAttempt?: ClipboardAttemptHandler): Extension[] {
  const readOnlyFacet = policy.readOnly
    ? [EditorState.readOnly.of(true), EditorView.editable.of(false)]
    : [EditorState.readOnly.of(false), EditorView.editable.of(true)]
  return [blockedClipboardDomHandlers(policy, onAttempt), blockedClipboardKeymap(policy, onAttempt), ...readOnlyFacet]
}
