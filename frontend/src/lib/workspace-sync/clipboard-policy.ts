// Per-level copy/paste policy with explicit opt-in (Fall Back product rule).
//
// There is NO platform-provided coding agent. Copy and paste are blocked by
// default in every level. On an attempted copy or paste the participant is
// shown a modal with exactly two choices:
//   * accept the penalty -> copy/paste is enabled for THIS level only, and
//     the penalty percent is applied to that level's score; or
//   * decline -> keep working with copy/paste blocked.
// The opt-in never carries over: the next level starts blocked again.
//
// SERVER OWNS ALL TRUTH. The policy is resolved from server-owned state only:
//   - `level` (server workspace level, never a route parameter);
//   - `copyPasteOptedIn` (server-recorded per-(stage, team) accepted opt-in
//     for THIS level; the client cannot widen it);
//   - `copyPastePenaltyPercent` (server-owned runtime penalty, single source
//     of truth app.copy_paste_settings; NOT hardcoded on the client; null
//     until the server payload arrives, so no penalty is ever invented).
//
// Before the server payload exists, restrictiveClipboardPolicy() applies:
// everything blocked, read-only, no opt-in, unknown penalty. A stale client
// cannot enable copy/paste by changing local state; recheckClipboardPolicy
// always recomputes from server state.
//
// This remains a deterrent, not a security boundary; the participant-facing
// disclosure (CLIPBOARD_DISCLOSURE) says so honestly. Scoring applies the
// penalty server-side for a recorded opt-in regardless of local behavior.

export type WorkspaceLevel = 1 | 2 | 3 | 4

/** The lowest level where the penalty opt-in exists at all (levels 1-2 are hard-blocked). */
export const COPY_PASTE_OPT_IN_MIN_LEVEL = 3

/** Levels 1 and 2 are hard-blocked: no opt-in, no penalty, no config can enable the clipboard. */
export function isHardBlockedLevel(level: number): boolean {
  return level < COPY_PASTE_OPT_IN_MIN_LEVEL
}

/** Interactions the policy tracks (copy/paste opt-in governs copy + paste). */
export type ClipboardAction = 'copy' | 'cut' | 'paste' | 'drop'

/** Server-owned copy/paste state accompanying a workspace/level payload. */
export interface ClipboardServerState {
  /** Server-recorded accepted opt-in for THIS level only. */
  copyPasteOptedIn?: boolean
  /** Runtime penalty percent (0-100), server-owned; null = not known yet. */
  copyPastePenaltyPercent?: number | null
  /** Server read-only flag; defaults derive from level when absent. */
  readOnly?: boolean
}

export interface ClipboardPolicy {
  /** Server-owned level the policy was resolved from. */
  level: WorkspaceLevel
  /** True for read-only editor levels (1 and 2). */
  readOnly: boolean
  /** Server-recorded copy/paste opt-in for THIS level. */
  copyPasteOptedIn: boolean
  /** Runtime penalty percent applied to this level's points when opted in. */
  copyPastePenaltyPercent: number | null
  /** Copy allowed only when opted in. */
  copy: boolean
  /** Cut always blocked (copy/paste opt-in only); read-only levels blocked. */
  cut: boolean
  /** Paste allowed only when opted in (and not read-only). */
  paste: boolean
  /** Text drop / drag-insertion of external text; always blocked. */
  drop: boolean
  /** Suppress the in-editor context menu (its items are clipboard actions). */
  suppressContextMenu: boolean
}

export interface LeaseSnapshot {
  /** Server lease epoch; a mismatched epoch invalidates the lease. */
  write_epoch?: number | null
  auth_version?: number | string | null
  /** ISO deadline of the write lease. */
  expires_at?: string | null
}

/** DOM + keyboard events intercepted when a clipboard action is blocked. */
export const CLIPBOARD_DOM_EVENTS = ['copy', 'cut', 'paste', 'drop', 'dragenter', 'dragover'] as const

/** The container context menu is suppressed separately (its items are clipboard actions). */
export const CONTEXT_MENU_EVENT = 'contextmenu' as const

/** Keymap bindings suppressed when the matching clipboard action is blocked (Mod = Ctrl/Cmd). */
export const CLIPBOARD_KEYMAP_BINDINGS = ['Mod-c', 'Mod-x', 'Mod-v'] as const

/** Actions whose attempt opens the copy/paste opt-in modal. */
export const CLIPBOARD_OPT_IN_TRIGGERS: ClipboardAction[] = ['copy', 'paste']

/** Honest deterrent disclosure shown with the policy UI. */
export const CLIPBOARD_DISCLOSURE =
  'Clipboard controls are a deterrence policy, not a security boundary. ' +
  'OS clipboard shortcuts, screenshots, OCR, browser developer tools, assistive ' +
  'technology, another device, and manual retyping remain possible.'

/** Honest per-level opt-in disclosure; penalty percent is server-owned. */
export function copyPasteOptInDisclosure(policy: ClipboardPolicy): string {
  if (policy.level < COPY_PASTE_OPT_IN_MIN_LEVEL) {
    return (
      `Copy/paste is blocked for all of Level ${policy.level}; there is no opt-in and no penalty on this level. ` +
      'Line selection stays available for bug reports. ' +
      'There is no platform-provided coding agent. ' +
      CLIPBOARD_DISCLOSURE
    )
  }
  const penalty =
    policy.copyPastePenaltyPercent === null
      ? 'the penalty shown by the server'
      : `${formatPercent(policy.copyPastePenaltyPercent)} of this level's points`
  return (
    'Copy/paste is blocked by default on every level. You can enable it for this level only, ' +
    `at a penalty of ${penalty}, which is subtracted from this level's score and shown in your breakdown. ` +
    'Declining keeps you working with copy/paste blocked. The next level starts blocked again. ' +
    'There is no platform-provided coding agent.'
  )
}

/** Format a server penalty percent without inventing precision. */
export function formatPercent(value: number): string {
  const rounded = Math.round(value * 100) / 100
  return `${rounded}%`
}

export function isWorkspaceLevel(value: number): value is WorkspaceLevel {
  return value === 1 || value === 2 || value === 3 || value === 4
}

function clampPercent(value: unknown): number | null {
  if (typeof value !== 'number' || !Number.isFinite(value)) return null
  return Math.max(0, Math.min(100, value))
}

/**
 * The MOST restrictive policy, used until the server-owned level + copy/paste
 * state arrives (a route level is client-controlled and must never widen the
 * policy). Everything is blocked, the editor is read-only, no opt-in is
 * assumed and the penalty is UNKNOWN (null) rather than hardcoded.
 */
export function restrictiveClipboardPolicy(): ClipboardPolicy {
  return {
    level: 1,
    readOnly: true,
    copyPasteOptedIn: false,
    copyPastePenaltyPercent: null,
    copy: false,
    cut: false,
    paste: false,
    drop: false,
    suppressContextMenu: true,
  }
}

/**
 * Resolve the policy from server-owned state. This is the ONLY policy
 * producer; callers must not branch on client state before calling it, and
 * callers that render before the server payload exists must hold
 * restrictiveClipboardPolicy() instead of resolving from a route parameter.
 *
 * copy/paste (and paste's insertion) are allowed ONLY when the server says
 * this team accepted the opt-in for THIS level; cut/drop stay blocked; the
 * penalty percent is server-owned and never hardcoded.
 */
export function resolveClipboardPolicy(serverLevel: number, serverState: ClipboardServerState = {}): ClipboardPolicy {
  const level: WorkspaceLevel = isWorkspaceLevel(serverLevel) ? serverLevel : 1
  const readOnly = serverState.readOnly ?? (level === 1 || level === 2)
  // HARD block on Levels 1-2: even a server-recorded opt-in (a stale row from
  // before the policy change, or an operator error) can never enable the
  // clipboard there. Only Levels 3-4 keep the penalty opt-in.
  const copyPasteOptedIn = !isHardBlockedLevel(level) && serverState.copyPasteOptedIn === true
  const allow = copyPasteOptedIn
  return {
    level,
    readOnly,
    copyPasteOptedIn,
    copyPastePenaltyPercent: clampPercent(serverState.copyPastePenaltyPercent ?? null),
    copy: allow,
    cut: false,
    paste: allow && !readOnly,
    drop: false,
    suppressContextMenu: !allow,
  }
}

export type PolicyDecision = 'allowed' | 'blocked-readonly-level' | 'blocked-level-policy'

/** Why one interaction is (dis)allowed; drives tests and aria/hint text. */
export function policyDecision(policy: ClipboardPolicy, action: ClipboardAction): PolicyDecision {
  const allowed = policy[action]
  if (allowed) return 'allowed'
  if (policy.readOnly) return 'blocked-readonly-level'
  return 'blocked-level-policy'
}

/**
 * Re-check triggered on level/lease changes. The outcome derives ONLY from
 * server state; a client that mutates its local level cannot widen the
 * policy. Returns the recomputed policy plus whether it changed.
 */
export function recheckClipboardPolicy(
  current: ClipboardPolicy,
  serverLevel: number,
  serverState: ClipboardServerState = {},
): { policy: ClipboardPolicy; changed: boolean } {
  const next = resolveClipboardPolicy(serverLevel, serverState)
  const changed =
    next.level !== current.level ||
    next.copyPasteOptedIn !== current.copyPasteOptedIn ||
    next.copyPastePenaltyPercent !== current.copyPastePenaltyPercent ||
    next.readOnly !== current.readOnly
  return { policy: next, changed }
}

/** Whether an attempted interaction should open the copy/paste opt-in modal. */
export function shouldOpenOptInModal(policy: ClipboardPolicy, action: ClipboardAction): boolean {
  if (!CLIPBOARD_OPT_IN_TRIGGERS.includes(action)) return false
  // Levels 1-2 have no opt-in: the attempt stays blocked with a disclosure.
  if (isHardBlockedLevel(policy.level)) return false
  if (policy[action]) return false // already allowed (server-recorded opt-in)
  // Paste cannot insert on a read-only level; don't offer a paste opt-in there.
  if (action === 'paste' && policy.readOnly) return false
  return true
}

/**
 * The DOM events a container must attach: only blocked interactions are
 * intercepted; allowed copy/paste are left to the browser. Context menu is
 * suppressed while any clipboard action is blocked.
 */
export function policyDomEvents(policy: ClipboardPolicy): string[] {
  const events: string[] = []
  if (!policy.copy) events.push('copy')
  if (!policy.cut) events.push('cut')
  if (!policy.paste) events.push('paste')
  if (!policy.drop) events.push('drop', 'dragenter', 'dragover')
  if (policy.suppressContextMenu && !events.includes(CONTEXT_MENU_EVENT)) events.push(CONTEXT_MENU_EVENT)
  return events
}

/**
 * Identity of the lease/freeze state a policy re-check must observe (v3.6
 * 10.1.1: "re-checked on level/lease changes"). A fresh lease record (issue,
 * renewal, revocation - auth_version and write_epoch ride it), a freeze flip
 * or a new workspace descriptor produces a different key; the UI re-runs
 * recheckClipboardPolicy whenever this key changes, without a reload.
 */
export function policyRecheckTriggers(lease: LeaseSnapshot | null | undefined, frozen: boolean): string {
  const auth = lease?.auth_version ?? 'none'
  const epoch = lease?.write_epoch ?? 'none'
  return `${auth}/${epoch}/${frozen ? 'frozen' : 'open'}`
}

/** True when the lease snapshot is usable for writes at `nowMs`. */
export function isLeaseUsable(lease: LeaseSnapshot | null | undefined, nowMs: number): boolean {
  if (!lease) return false
  if (typeof lease.write_epoch !== 'number' || lease.write_epoch < 1) return false
  if (!lease.expires_at) return false
  const expires = Date.parse(lease.expires_at)
  if (Number.isNaN(expires)) return false
  return expires > nowMs
}

/**
 * Lease re-check used on lease changes: the policy itself never widens from
 * a lease, but an expired lease on an editable level must at least stop the
 * participant from assuming writes will be accepted (used by the status UI).
 */
export function leaseRecheckOutcome(
  lease: LeaseSnapshot | null | undefined,
  nowMs: number,
): 'lease-valid' | 'lease-expired' | 'lease-unknown' {
  if (!lease || lease.expires_at === undefined || lease.expires_at === null) return 'lease-unknown'
  return isLeaseUsable(lease, nowMs) ? 'lease-valid' : 'lease-expired'
}

/** Short participant-facing label for a blocked action. */
export function blockedActionLabel(action: ClipboardAction, policy: ClipboardPolicy): string {
  const decision = policyDecision(policy, action)
  if (isHardBlockedLevel(policy.level)) {
    return `Copy, cut and paste are disabled in read-only level ${policy.level}; there is no opt-in on this level; line selection stays available for bug reports. ${CLIPBOARD_DISCLOSURE}`
  }
  const penalty =
    policy.copyPastePenaltyPercent === null
      ? ''
      : ` Accepting the per-level opt-in reduces this level's points by ${formatPercent(policy.copyPastePenaltyPercent)}.`
  if (decision === 'blocked-readonly-level') {
    return `Copy, cut and paste are disabled in read-only level ${policy.level}; line selection stays available for bug reports.${penalty}`
  }
  return `${action.charAt(0).toUpperCase()}${action.slice(1)} is disabled by the level ${policy.level} policy until you accept the per-level copy/paste opt-in.${penalty} ${CLIPBOARD_DISCLOSURE}`
}
