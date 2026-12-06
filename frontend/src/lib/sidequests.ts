// Participant-safe side quest catalogue (SQ-1..SQ-8).
//
// SECURITY: this module is the ONLY participant-visible source of side quest
// copy. It carries non-spoiler titles, objectives and progressive hints only.
// It must never contain a flag plaintext, a hash, an answer, or any organizer
// filename (the side-quest leakage lint in scripts/build_marina_challenge.py
// scans frontend/src for those tokens and fails the build). The actual codes
// are generated at packaging time into untracked organizer-only manifests and
// are verified server-side; nothing here can reveal them.
//
// The eight side quests are optional bonus items. SQ-1..SQ-5 come from the
// offline pack handed out at the event; SQ-6..SQ-8 are on the Marina app audit
// routes. Codes are submitted through POST /v1/submissions with
// kind "ctf_flag" and the code string; the server owns eligibility, the
// per-stage bonus cap and the verdict.

export interface SideQuestHint {
  /** One-based hint number; hint 1 is shown by default. */
  level: number
  text: string
}

export interface SideQuest {
  /** Stable key, SQ-1..SQ-8. */
  key: string
  title: string
  /** Where the quest is found (non-spoiler). */
  surface: string
  /** One-line objective (non-spoiler). */
  objective: string
  /** Progressive hints; index 0 is the first hint, revealed by default. */
  hints: SideQuestHint[]
}

export const SIDE_QUESTS: SideQuest[] = [
  {
    key: 'SQ-1',
    title: 'Field notes',
    surface: 'Offline pack (handed out at the event)',
    objective: 'Read the field notes closely and recover the code they point to.',
    hints: [
      { level: 1, text: 'The answer is hidden in plain sight in the notes. Read every line, including the ones that look like filler.' },
      { level: 2, text: 'One line is not what it first appears. Look for a value that is written in a different base or encoding than the rest.' },
    ],
  },
  {
    key: 'SQ-2',
    title: 'Gateway log',
    surface: 'Offline pack (handed out at the event)',
    objective: 'Find the request in the gateway log that does not belong.',
    hints: [
      { level: 1, text: 'Most log lines are noise. One request stands out because its shape differs from the others.' },
      { level: 2, text: 'Compare the fields of each line. The odd one out carries the code in one of its values.' },
    ],
  },
  {
    key: 'SQ-3',
    title: 'Ghost bundle',
    surface: 'Offline pack (handed out at the event)',
    objective: 'Recover the file that a later commit tried to hide.',
    hints: [
      { level: 1, text: 'The bundle is a repository. Its current state is not the whole story; an earlier commit holds what you need.' },
      { level: 2, text: 'Inspect the history, not just the tip. A file was reverted; read the version that came before the revert.' },
    ],
  },
  {
    key: 'SQ-4',
    title: 'Notice',
    surface: 'Offline pack (handed out at the event)',
    objective: 'Read the notice for the one detail that encodes the code.',
    hints: [
      { level: 1, text: 'The notice is mostly ordinary text. A single detail is encoded rather than written plainly.' },
      { level: 2, text: 'Look for a short token that decodes into something readable. The encoding is a common web-safe one.' },
    ],
  },
  {
    key: 'SQ-5',
    title: 'Campus image',
    surface: 'Offline pack (handed out at the event)',
    objective: 'Extract the code carried inside the image file.',
    hints: [
      { level: 1, text: 'The picture is a carrier, not the message. The code rides alongside the visible pixels.' },
      { level: 2, text: 'Inspect the file metadata and any trailing data after the image ends. The code is stored as text there.' },
    ],
  },
  {
    key: 'SQ-6',
    title: 'Audit pages',
    surface: 'Marina app: /api/audit/pages',
    objective: 'The pages endpoint promises an inclusive upper bound, yet one row is missing when you request the full total.',
    hints: [
      { level: 1, text: 'The pages endpoint promises an inclusive upper bound, yet one row is missing when you request the full total. Inspect the skipped last row alongside the first.' },
      { level: 2, text: 'Request a range that includes the omitted upper-bound row, then read the first and last rows together. Decode each and join them in order, skipping the placeholder row.' },
    ],
  },
  {
    key: 'SQ-7',
    title: 'Audit digest',
    surface: 'Marina app: /api/audit/digest/*',
    objective: 'Drive the three seeded events through the digest and read the outbox fragments in order.',
    hints: [
      { level: 1, text: 'Reset the audit digest, drive the three seeded events (EV-1 through EV-3) through the digest run route, and decode the outbox fragments in order.' },
      { level: 2, text: 'The outbox returns one fragment per event in ordinal order. Decode each fragment and concatenate them in that order to form the code.' },
    ],
  },
  {
    key: 'SQ-8',
    title: 'Audit schedule',
    surface: 'Marina app: /api/audit/schedule',
    objective: 'The schedule promises 23:59 IST deadlines, yet compares against midnight UTC.',
    hints: [
      { level: 1, text: 'The audit schedule promises 23:59 IST deadlines, yet compares against midnight UTC. Check the fragments returned by the schedule route.' },
      { level: 2, text: 'Read the two returned fragment rows, decode each, and concatenate them in order to form the code.' },
    ],
  },
]

/** Total nominal points across the eight quests (display only; the server caps payouts). */
export const SIDEQUEST_COUNT = SIDE_QUESTS.length