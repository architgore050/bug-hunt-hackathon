// Registration-import console: route + nav + step-up gated staff page wiring.

import { test } from 'node:test'
import { readFile } from 'node:fs/promises'
import { fileURLToPath } from 'node:url'
import { join } from 'node:path'
import { createElement } from 'react'
import { renderToString } from 'react-dom/server'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { startHarness, mockFetch, unmockFetch, assert } from './harness.mjs'

const SRC_ROOT = fileURLToPath(new URL('../../src', import.meta.url))

test('staff route mounts registration-import and nav links it', async () => {
  const appSrc = await readFile(join(SRC_ROOT, 'StaffApp.tsx'), 'utf8')
  const shellSrc = await readFile(join(SRC_ROOT, 'admin/AdminShell.tsx'), 'utf8')
  assert.ok(/import\s+AdminRegistrationImport\s+from\s+["']\.\/pages\/admin\/RegistrationImport["']/.test(appSrc))
  assert.ok(/<Route\b[^>]*path=["']registration-import["'][^>]*element=\{<AdminRegistrationImport\s*\/>\}/.test(appSrc))
  assert.ok(/\/admin\/registration-import/.test(shellSrc))
})

test('page calls preview + commit registration-import endpoints, organizer step-up', async () => {
  const pageSrc = await readFile(join(SRC_ROOT, 'pages/admin/RegistrationImport.tsx'), 'utf8')
  assert.ok(pageSrc.includes('/registration-import/preview'))
  assert.ok(pageSrc.includes('/registration-import/commit'))
  assert.ok(pageSrc.includes('StepUpPanel'))
  assert.ok(pageSrc.includes("method: 'POST'"))
  assert.ok(!pageSrc.includes('dangerouslySetInnerHTML'))
})

test('renders the upload + preview flow', async () => {
  const { load, stop } = await startHarness()
  try {
    const { AuthProvider } = await load('/src/lib/auth.tsx')
    const { SelectedEventProvider } = await load('/src/admin/SelectedEvent.tsx')
    const AdminRegistrationImport = (await load('/src/pages/admin/RegistrationImport.tsx')).default
    mockFetch([{ match: '/v1/admin/events', body: { events: [], next_cursor: null, total: 0 } }])
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: Infinity } } })
    const html = renderToString(
      createElement(
        QueryClientProvider,
        { client: qc },
        createElement(
          MemoryRouter,
          { initialEntries: ['/admin/registration-import'] },
          createElement(AuthProvider, null, createElement(SelectedEventProvider, null, createElement(AdminRegistrationImport))),
        ),
      ),
    )
    assert.ok(html.includes('Registration import'))
    assert.ok(html.includes('Preview'))
    assert.ok(!html.includes('dangerouslySetInnerHTML'))
  } finally {
    unmockFetch()
    await stop()
  }
})
