// Side Quests (participant console / Side Quests).
//
// A first-class nav destination listing the eight optional bonus side quests
// (SQ-1..SQ-8). Side quests unlock only once the participant's server-owned
// pointer reaches Level 3; before that the page shows a locked state and the
// nav entry is disabled, mirroring the app's existing gating patterns.
//
// Each quest shows non-spoiler copy and progressive hints (hint 1 by default,
// further hints revealable). A per-quest code form posts to
// POST /v1/submissions with { kind: "ctf_flag", flag_code } through the shared
// api client under a fresh Idempotency-Key, then shows the receipt/status.
//
// SECURITY: the copy comes from lib/sidequests.ts (participant-safe, non-spoiler
// only). No answer, plaintext, hash or organizer filename is read or bundled;
// the server owns eligibility, the per-stage bonus cap and the verdict.

import { useState } from 'react'
import { Navigate } from 'react-router-dom'
import { api, ApiRequestError, newIdempotencyKey } from '../../lib/api'
import { useProgressQuery } from '../../lib/event-session'
import { SIDE_QUESTS } from '../../lib/sidequests'
import type { SideQuest } from '../../lib/sidequests'
import type { Receipt } from '../../lib/types'
import { fmtDateTime } from '../../lib/format'
import { Button, Chip, EmptyState, ErrorBanner, LoadingShell, PageHeader, Panel } from '../../ui/components'

interface QuestState {
  code: string
  submitting: boolean
  receipt: Receipt | null
  error: ApiRequestError | null
  revealed: number
}

const EMPTY_QUEST: QuestState = { code: '', submitting: false, receipt: null, error: null, revealed: 1 }

/** Side quests unlock once the server pointer has reached Level 3. */
function sidequestsUnlocked(pointerLevel: number | null): boolean {
  return pointerLevel !== null && pointerLevel >= 3
}

export default function SideQuests() {
  const progressQ = useProgressQuery()
  const pointer = progressQ.data?.pointer ?? null
  const pointerLevel = pointer?.level_no ?? null
  const unlocked = sidequestsUnlocked(pointerLevel)

  const [states, setStates] = useState<Record<string, QuestState>>({})

  // Side Quests are a Level 3-only surface. When the event does not run
  // Level 3 (levels 3/4 default off) the page does not exist for the
  // participant: redirect instead of rendering a locked dead end. The
  // server-owned progress list already carries only active levels.
  if (progressQ.data && !progressQ.data.levels.some((level) => level.level_no === 3)) {
    return <Navigate to="/dashboard" replace />
  }

  function patch(key: string, next: Partial<QuestState>): void {
    setStates((prev) => ({ ...prev, [key]: { ...(prev[key] ?? EMPTY_QUEST), ...next } }))
  }

  async function submitQuest(quest: SideQuest): Promise<void> {
    const current = states[quest.key] ?? EMPTY_QUEST
    const code = current.code.trim()
    if (code.length < 4 || current.submitting) return
    patch(quest.key, { submitting: true, error: null, receipt: null })
    try {
      const receipt = await api<Receipt>('/v1/submissions', {
        method: 'POST',
        body: { kind: 'ctf_flag', flag_code: code },
        idempotencyKey: newIdempotencyKey(),
      })
      patch(quest.key, { submitting: false, receipt, code: '' })
    } catch (err) {
      patch(quest.key, {
        submitting: false,
        error: err instanceof ApiRequestError ? err : new ApiRequestError({ code: 'NETWORK', serverMessage: 'Could not submit the code.', network: true }),
      })
    }
  }

  return (
    <div className="console-page stack-lg">
      <PageHeader
        eyebrow="Participant console / Bonus"
        title="Side Quests"
        lede="Eight optional bonus quests. They are not required to finish the event, and each accepted code pays bonus points subject to the per-stage cap. Codes are submitted here and verified by the server."
        chips={
          <>
            <Chip tone="muted">{SIDE_QUESTS.length} quests</Chip>
            <Chip tone={unlocked ? 'ok' : 'muted'}>{unlocked ? 'unlocked' : 'locked'}</Chip>
          </>
        }
      />

      {!unlocked && (
        <EmptyState
          title="Side Quests unlock in Level 3"
          note="Reach Level 3 to open the side quests. Until then this page stays locked; the quests are optional bonus items layered on top of the main four-level flow."
        />
      )}

      {unlocked && progressQ.isPending && <LoadingShell label="Checking progress" />}
      {unlocked && progressQ.isError && (
        <ErrorBanner error={progressQ.error} onRetry={() => void progressQ.refetch()} />
      )}

      {unlocked &&
        SIDE_QUESTS.map((quest) => {
          const state = states[quest.key] ?? EMPTY_QUEST
          return (
            <Panel key={quest.key} exhibit={quest.key} title={quest.title} actions={<Chip tone="info">{quest.surface}</Chip>}>
              <div className="stack" style={{ gap: 10 }}>
                <p style={{ margin: 0 }}>{quest.objective}</p>

                <div className="stack" style={{ gap: 6 }}>
                  {quest.hints.slice(0, state.revealed).map((hint) => (
                    <div key={hint.level} className="notice-inline small">
                      <strong>{`Hint ${hint.level}: `}</strong>
                      {hint.text}
                    </div>
                  ))}
                  {state.revealed < quest.hints.length && (
                    <Button size="sm" variant="ghost" onClick={() => patch(quest.key, { revealed: state.revealed + 1 })}>
                      {`Reveal hint ${state.revealed + 1}`}
                    </Button>
                  )}
                </div>

                <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center' }}>
                  <input
                    type="text"
                    value={state.code}
                    onChange={(e) => patch(quest.key, { code: e.target.value })}
                    placeholder="Paste the code you found"
                    aria-label={`Code for ${quest.key}`}
                    style={{ minWidth: 240 }}
                  />
                  <Button
                    size="sm"
                    variant="primary"
                    onClick={() => void submitQuest(quest)}
                    disabled={state.submitting || state.code.trim().length < 4}
                  >
                    {state.submitting ? 'Submitting...' : 'Submit code'}
                  </Button>
                </div>

                {state.error && (
                  <div className="banner banner-tone-warn" role="alert">
                    <span className="banner-title">Could not submit this code</span>
                    <div className="small">{state.error.serverMessage}</div>
                  </div>
                )}

                {state.receipt && (
                  <div className="notice-inline small" role="status">
                    {`Received. Receipt ${state.receipt.receipt_code} at ${fmtDateTime(state.receipt.received_at)}. Verdict details stay hidden until results are released.`}
                  </div>
                )}
              </div>
            </Panel>
          )
        })}
    </div>
  )
}