// First-sign-in guidance on the public login page: the "first sign-in" toggle
// adds a confirm field, blocks mismatched passwords client-side, and the chosen
// password is exactly what the real login handler sends. The server remains
// the authority on whether a password is claimed; this suite only pins the
// guided path.

import { test } from 'node:test'
import { startHarness, exposedAuthContext, authValue, clearExposedAuthContext, assert } from '../harness.mjs'
import { mountPage, click, type, submit, React } from './setup.mjs'

const USER = {
  id: '44444444-4444-4444-8444-444444444444',
  email: 'leader@example.com',
  name: 'Team Leader',
  role: 'participant',
  team: null,
  rules_accepted: true,
  rules_version: 1,
}

test('first-time toggle guides the password choice and sends it on sign-in', async () => {
  const { load, stop } = await startHarness({ exposeAuthContext: true })
  try {
    const calls = []
    const login = async (email, password) => {
      calls.push({ email, password })
      return {
        access_token: 'token',
        expires_at: '',
        server_time: '',
        user: { id: USER.id, email, name: USER.name, role: 'participant' },
        first_password_claimed: true,
      }
    }
    const Login = (await load('/src/pages/Login.tsx')).default
    const page = await mountPage(
      React.createElement(
        exposedAuthContext().Provider,
        { value: { ...authValue(USER, 'anon'), login } },
        React.createElement(Login),
      ),
      { path: '/login' },
    )

    // No confirm field in the normal sign-in mode.
    assert.equal(page.$('#login-password-confirm'), null)
    await type(page.$('#login-email'), 'leader@example.com')
    await type(page.$('#login-password'), 'first-password-123')
    await click(page.$('input[type=checkbox]'))
    assert.ok(page.$('#login-password-confirm'), 'confirm field appears in first-time mode')

    const submitButton = () => page.$$('button').find((b) => b.textContent.includes('Set password'))
    assert.equal(submitButton().disabled, true, 'cannot submit before confirming')

    await type(page.$('#login-password-confirm'), 'different-password-123')
    await submit(page.$('form'))
    assert.ok(page.text().includes('do not match'))
    assert.equal(calls.length, 0, 'a mismatch never reaches the server')

    await type(page.$('#login-password-confirm'), 'first-password-123')
    await submit(page.$('form'))
    assert.equal(calls.length, 1)
    assert.deepEqual(calls[0], { email: 'leader@example.com', password: 'first-password-123' })

    await page.unmount()
  } finally {
    clearExposedAuthContext()
    await stop()
  }
})
