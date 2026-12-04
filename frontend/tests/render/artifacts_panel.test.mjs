// Render tests for the participant artifact management panel (REM-045), the
// surface that links the three artifact-lifecycle endpoints the workspace
// previously never called: GET /v1/uploads (own list + team quota),
// GET /v1/uploads/{artifact_id} (per-row status) and DELETE
// /v1/uploads/{artifact_id} (free quota by deleting a staged artifact).
//
// The states pinned here:
//   - CLOSED (the workspace default): only the toggle and the closed hint
//     render and NO request leaves the page (the workspace's pinned network
//     contract of three session GETs is unchanged);
//   - OPEN + LOADED: the server list renders rows with lifecycle chips, the
//     quota line, and the staged-row actions (Use for submission / Delete) and
//     the per-row Refresh status control;
//   - OPEN + NETWORK FAILURE: the honest connection banner with Retry.
//
// SSR tier: prefetch is test-owned; the query-contract test below pins the
// panel's real fetch URLs (PDF-MAJ-4) so key/URL drift fails this suite.

import { test } from 'node:test'
import { readFile } from 'node:fs/promises'
import { fileURLToPath } from 'node:url'
import { createElement } from 'react'
import { renderToString } from 'react-dom/server'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { startHarness, mockFetch, unmockFetch, hasText, plainText, assertQueryContract, assert } from './harness.mjs'

const PANEL_SRC = fileURLToPath(new URL('../../src/components/workspace/ArtifactsPanel.tsx', import.meta.url))
const API_LEVELS_SRC = fileURLToPath(new URL('../../src/lib/api-levels.ts', import.meta.url))

function artifactsPayload() {
  return {
    artifacts: [
      {
        artifact_id: '11111111-2222-4333-8444-555555555555',
        level_no: 3,
        kind: 'diff',
        filename: 'fix-notes.diff',
        size_bytes: 4096,
        status: 'staged',
        created_at: '2026-12-05T10:00:00Z',
      },
      {
        artifact_id: 'aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee',
        level_no: 3,
        kind: 'zip',
        filename: 'repair-set.zip',
        size_bytes: 204800,
        status: 'used',
        created_at: '2026-12-04T09:30:00Z',
      },
    ],
    used_bytes: 208896,
    quota_bytes: 20 * 1024 * 1024,
  }
}

const PANEL_PROPS = {
  levelNo: 3,
  selectedArtifactId: null,
  onSelect: () => undefined,
  onClearSelection: () => undefined,
  refreshTick: 0,
}

test('ArtifactsPanel stays closed by default and issues no request', async () => {
  const { load, stop } = await startHarness()
  try {
    const ArtifactsPanel = (await load('/src/components/workspace/ArtifactsPanel.tsx')).ArtifactsPanel
    const calls = mockFetch([])
    const { html } = await renderPanel({ load, element: createElement(ArtifactsPanel, PANEL_PROPS), queries: [] })
    assert.ok(html.includes('My artifacts'), 'the panel title renders')
    assert.ok(html.includes('Artifacts'), 'the toggle control renders')
    assert.ok(
      html.includes('Open to list your level 3 artifacts, check the team quota or delete a staged artifact.'),
      'the closed hint states what the panel offers',
    )
    assert.ok(!html.includes('Loading artifacts'), 'no loading shell while closed')
    assert.equal(calls.length, 0, 'the closed panel must not fetch (REM-045 surface is on-demand)')
  } finally {
    unmockFetch()
    await stop()
  }
})

test('ArtifactsPanel renders the server list with quota, lifecycle chips and staged-row actions', async () => {
  const { load, stop } = await startHarness()
  try {
    const ArtifactsPanel = (await load('/src/components/workspace/ArtifactsPanel.tsx')).ArtifactsPanel
    const calls = mockFetch([{ match: '/v1/uploads', body: artifactsPayload() }])
    const { html } = await renderPanel({
      load,
      element: createElement(ArtifactsPanel, { ...PANEL_PROPS, initialOpen: true }),
      queries: [{ key: ['artifacts'], path: '/v1/uploads' }],
    })
    // Rows from the server payload.
    assert.ok(html.includes('fix-notes.diff'), 'the staged artifact filename renders')
    assert.ok(html.includes('repair-set.zip'), 'the used artifact filename renders')
    // Quota line from GET /v1/uploads {used_bytes, quota_bytes}.
    assert.ok(hasText(html, 'Quota 204.0 KiB of 20.00 MiB used'), 'the team quota line renders')
    // Lifecycle chips: staged row is mutable, used row is immutable.
    assert.ok(html.includes('staged'), 'the staged lifecycle chip renders')
    assert.ok(html.includes('used'), 'the used lifecycle chip renders')
    assert.ok(html.includes('Use for submission'), 'the staged row offers the submission target action')
    assert.ok(html.includes('Delete'), 'the staged row offers the delete action')
    assert.ok(html.includes('Refresh status'), 'each row offers the per-row status refresh')
    assert.equal(calls.length, 1, 'only the prefetched list GET fired (no polling between actions)')
    assert.equal(calls[0].path, '/v1/uploads')
  } finally {
    unmockFetch()
    await stop()
  }
})

test('ArtifactsPanel surfaces a rejected list fetch as the connection banner with Retry', async () => {
  const { load, stop } = await startHarness()
  try {
    const ArtifactsPanel = (await load('/src/components/workspace/ArtifactsPanel.tsx')).ArtifactsPanel
    // No /v1/uploads route: the harness rejects the fetch outright, which
    // api() normalizes to a NETWORK ApiRequestError.
    mockFetch([])
    const { api } = await load('/src/lib/api.ts')
    const qc = new QueryClient({
      defaultOptions: { queries: { retry: false, gcTime: Infinity, staleTime: Infinity, retryOnMount: false } },
    })
    await qc.fetchQuery({ queryKey: ['artifacts'], queryFn: () => api('/v1/uploads') }).catch(() => undefined)
    const html = renderToString(
      createElement(QueryClientProvider, { client: qc }, createElement(ArtifactsPanel, { ...PANEL_PROPS, initialOpen: true })),
    )
    assert.ok(html.includes('Connection problem'), 'the network banner title renders (ErrorBanner overrides the title for network failures)')
    assert.ok(html.includes('Cannot reach the platform API.'), 'the network failure message renders')
    assert.ok(plainText(html).includes('code: NETWORK'), 'the banner states the NETWORK code')
    assert.ok(html.includes('>Retry</button>'), 'the retry control renders')
    assert.ok(!html.includes('fix-notes.diff'), 'no artifact rows render without server data')
  } finally {
    unmockFetch()
    await stop()
  }
})

test('query contract: the artifact lifecycle and recover URLs appear in api-levels (PDF-MAJ-4)', async () => {
  const apiLevelsSrc = await readFile(API_LEVELS_SRC, 'utf8')
  assertQueryContract(apiLevelsSrc, [{ key: '/v1/uploads' }], 'src/lib/api-levels.ts')
  assertQueryContract(apiLevelsSrc, [{ key: '/v1/uploads/${artifactId}' }], 'src/lib/api-levels.ts')
  assertQueryContract(apiLevelsSrc, [{ key: '/v1/levels/${levelNo}/recover' }], 'src/lib/api-levels.ts')
  const panelSrc = await readFile(PANEL_SRC, 'utf8')
  assertQueryContract(panelSrc, [{ key: 'queryKey: [\'artifacts\']' }], 'src/components/workspace/ArtifactsPanel.tsx')
})

/* ---------- shared render helper (panel needs no router/auth) ---------- */

async function renderPanel({ load, element, queries = [] }) {
  const { api } = await load('/src/lib/api.ts')
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: Infinity, staleTime: Infinity, retryOnMount: false } },
  })
  for (const q of queries) {
    await qc.prefetchQuery({ queryKey: q.key, queryFn: () => api(q.path) })
  }
  const html = renderToString(createElement(QueryClientProvider, { client: qc }, element))
  return { html, qc }
}
