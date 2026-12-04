import type { Role } from '../lib/types'

// REM-002 PR final R3 (reviewer 4 F-7): staff console paths live ONLY in the
// staff-only import graph (this module is imported by src/pages/admin/* and
// src/staff/*, never by the participant entry). The shared lib/auth.tsx
// homePathFor deliberately returns '/' for staff roles on the public origin:
// the participant SPA has no /review or /admin routes, and the CI
// participant-artifact scan bans those literals in dist/participant.
export function staffHomePathFor(role: Role): string {
  if (role === 'reviewer') return '/review'
  return '/admin'
}
