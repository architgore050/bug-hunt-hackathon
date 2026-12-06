import { useEffect, useState } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import { useAuth, homePathFor } from '../lib/auth'
import { ApiRequestError } from '../lib/api'
import { Button, ErrorBanner, Field, Panel, PortalHandoffNotice, isWrongPortal } from '../ui/components'
import ThemeToggle from '../ui/ThemeToggle'

export default function Login() {
  const { login, user, status } = useAuth()
  const navigate = useNavigate()
  const location = useLocation()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [confirmPassword, setConfirmPassword] = useState('')
  // Guidance only: the server decides whether a password is claimed. The
  // toggle never changes the request body, so it cannot become an account
  // existence oracle (the login error stays generic either way).
  const [firstTime, setFirstTime] = useState(false)
  const [formError, setFormError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<ApiRequestError | null>(null)

  // Already signed in (or signed in during this render): go to the role home.
  useEffect(() => {
    if (status === 'authed' && user) {
      const from = (location.state as { from?: string } | null)?.from
      navigate(from ?? homePathFor(user.role), { replace: true })
    }
  }, [status, user, navigate, location.state])

  async function onSubmit(e: React.FormEvent) {
    e.preventDefault()
    setFormError(null)
    if (firstTime && password !== confirmPassword) {
      setFormError('The two passwords do not match.')
      return
    }
    setBusy(true)
    setError(null)
    try {
      // D-9 (DECISIONS.md): the sign-in pages send exactly the credential
      // pair. Seeded deployments are single-tenant and administrator-created
      // accounts cannot share an email across tenants, so there is no
      // organization slug to collect.
      const res = await login(email.trim(), password)
      const from = (location.state as { from?: string } | null)?.from
      if (res.first_password_claimed) {
        // First sign-in: the password just chosen is now set. Guide the
        // student through the rest (team name if they lead the team) and keep
        // the original destination for the welcome page's continue action.
        navigate('/welcome', { replace: true, state: { firstLogin: true, from } })
        return
      }
      navigate(from ?? homePathFor(res.user.role), { replace: true })
    } catch (err) {
      setError(err instanceof ApiRequestError ? err : new ApiRequestError({ code: 'UNKNOWN', serverMessage: 'Sign in failed. Try again.' }))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="wrap page" style={{ display: 'grid', justifyContent: 'center', alignContent: 'start' }}>
      <ThemeToggle />
      <div style={{ width: 'min(100%, 440px)', display: 'grid', gap: 16, paddingTop: '7vh' }}>
        <header style={{ display: 'grid', gap: 6 }}>
          <span className="exhibit-num">EX-AUTH</span>
          <h1 className="display" style={{ fontSize: 'clamp(1.6rem, 4vw, 2.2rem)', margin: 0 }}>Sign in</h1>
          <p className="muted small">
            Sign in with your registered email. Only administrators can create accounts.
            Participants choose a password at first sign-in; no activation link is used.
          </p>
        </header>

        {/* PR #71 review finding 4: a valid STAFF credential on the public
            portal is a handoff, not a failure: the server answers
            AUTH_WRONG_PORTAL with the staff portal URL and this notice
            navigates the user there instead of dumping them on the landing
            page. Everything else keeps the generic error banner. */}
        {isWrongPortal(error) ? (
          <PortalHandoffNotice error={error} />
        ) : (
          error && <ErrorBanner error={error} title="Sign in failed" />
        )}

        <Panel as="section" ariaLabel="Sign in form">
          <form onSubmit={onSubmit} className="stack" style={{ gap: 14 }}>
            <Field label="Email" htmlFor="login-email" required>
              <input
                id="login-email"
                className="input mono"
                type="email"
                autoComplete="email"
                required
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="you@vitbhopal.ac.in"
              />
            </Field>
            <Field
              label={firstTime ? 'Choose a password' : 'Password'}
              htmlFor="login-password"
              required
              hint={firstTime ? 'At least 12 characters. It becomes your account password, stored only as a hash.' : undefined}
            >
              <input
                id="login-password"
                className="input mono"
                type="password"
                autoComplete={firstTime ? 'new-password' : 'current-password'}
                minLength={12}
                maxLength={200}
                required
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder={firstTime ? 'Your new password' : 'Your account password'}
              />
            </Field>
            {firstTime && (
              <Field label="Confirm password" htmlFor="login-password-confirm" required>
                <input
                  id="login-password-confirm"
                  className="input mono"
                  type="password"
                  autoComplete="new-password"
                  minLength={12}
                  maxLength={200}
                  required
                  value={confirmPassword}
                  onChange={(e) => setConfirmPassword(e.target.value)}
                  placeholder="Repeat the password"
                />
              </Field>
            )}
            <label className="small" style={{ display: 'flex', gap: 8, alignItems: 'flex-start' }}>
              <input
                type="checkbox"
                checked={firstTime}
                onChange={(e) => {
                  setFirstTime(e.target.checked)
                  setFormError(null)
                }}
              />
              First sign-in: I have no password yet (the one I type becomes mine)
            </label>
            {formError && <p className="field-error" role="alert">{formError}</p>}
            <Button
              type="submit"
              variant="primary"
              disabled={busy || !email || !password || (firstTime && confirmPassword.length < 12)}
            >
              {busy ? 'Signing in' : firstTime ? 'Set password and sign in' : 'Sign in'}
            </Button>
          </form>
        </Panel>

        <p className="muted small">
          Not registered? Contact an administrator. The server rejects unregistered emails and
          incorrect passwords with the same generic response.
        </p>
      </div>
    </div>
  )
}
