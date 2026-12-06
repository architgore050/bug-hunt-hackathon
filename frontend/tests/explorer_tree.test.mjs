// Unit tests for the explorer tree model (src/lib/explorer-tree.ts) that the
// level 3 workspace sidebar renders: the flat server-ordered file manifest is
// folded into the nested collapsible tree. The module is pure, so the bulk of
// the assertions run against the module itself through the Vite SSR pipeline
// the same way diff.test.mjs drives src/lib/diff.ts; the expansion set is
// what FileTree derives its auto-expand folders from when the active path
// changes, and the last test pins the rendered tree markup (nesting, chevron
// state, active row) the ExplorerSidebar actually mounts.

import assert from 'node:assert/strict'
import { test } from 'node:test'
import { createServer } from 'vite'

async function withExplorerTreeModule(run) {
  const server = await createServer({
    configFile: './vite.config.ts',
    server: { middlewareMode: true, ws: false },
    appType: 'custom',
    logLevel: 'error',
  })
  try {
    const mod = await server.ssrLoadModule('/src/lib/explorer-tree.ts')
    return await run(mod)
  } finally {
    await server.close()
  }
}

test('buildFileNodes nests slash paths three or more levels deep', async () => {
  await withExplorerTreeModule(({ buildFileNodes }) => {
    const tree = buildFileNodes(['db/queries/admin/users.js', 'db/queries/list.js', 'db/schema.sql', 'README.md'])
    const [db, readme] = tree
    assert.equal(db.kind, 'dir', 'db is a directory node')
    assert.equal(db.name, 'db')
    assert.equal(db.path, 'db')
    assert.equal(readme.kind, 'file', 'README.md stays a root-level file')
    assert.equal(readme.path, 'README.md')
    const queries = db.children.find((child) => child.kind === 'dir' && child.name === 'queries')
    assert.ok(queries, 'the intermediate queries folder is materialized as a dir node')
    assert.equal(queries.path, 'db/queries')
    assert.deepEqual(
      queries.children.map((child) => child.name),
      ['admin', 'list.js'],
      'queries holds the admin folder (at its first file encounter) then list.js in server order',
    )
    const admin = queries.children[0]
    assert.equal(admin.kind, 'dir')
    assert.equal(admin.path, 'db/queries/admin')
    const users = admin.children[0]
    assert.equal(users.kind, 'file', 'the deepest file is a leaf')
    assert.equal(users.name, 'users.js')
    assert.equal(users.path, 'db/queries/admin/users.js')
  })
})

test('buildFileNodes preserves the server manifest order, never sorting', async () => {
  await withExplorerTreeModule(({ buildFileNodes }) => {
    // Server order interleaves dirs and files; first encounter fixes a dir's
    // slot inside its parent.
    const tree = buildFileNodes([
      'zeta.js',
      'alpha/gamma.js',
      'alpha/beta.js',
      'root.js',
      'alpha/beta/nested.js',
      'omega/delta.js',
    ])
    assert.deepEqual(
      tree.map((node) => node.name),
      ['zeta.js', 'alpha', 'root.js', 'omega'],
      'root-level order follows the manifest: zeta.js first, then the dirs at their first-encounter slot',
    )
    const alpha = tree[1]
    assert.equal(alpha.kind, 'dir')
    assert.deepEqual(
      alpha.children.map((node) => node.name),
      ['gamma.js', 'beta.js', 'beta'],
      'inside alpha: gamma.js, beta.js in server order, then the deeper beta dir at its first file encounter',
    )
    const beta = alpha.children[2]
    assert.equal(beta.kind, 'dir')
    assert.deepEqual(
      beta.children.map((node) => node.name),
      ['nested.js'],
    )
    const omega = tree[3]
    assert.equal(omega.kind, 'dir')
    assert.deepEqual(
      omega.children.map((node) => node.name),
      ['delta.js'],
    )
  })
})

test('buildFileNodes handles single root files, deduplicates repeats, and skips empty segments', async () => {
  await withExplorerTreeModule(({ buildFileNodes }) => {
    const onlyRoot = buildFileNodes(['solo.py'])
    assert.equal(onlyRoot.length, 1)
    assert.equal(onlyRoot[0].kind, 'file')
    assert.equal(onlyRoot[0].name, 'solo.py')
    assert.equal(onlyRoot[0].path, 'solo.py')

    const dedup = buildFileNodes(['a.js', 'a.js', 'b.js'])
    assert.equal(dedup.length, 2, 'a repeated manifest path renders once')

    assert.deepEqual(buildFileNodes([]), [], 'an empty manifest builds an empty tree')
  })
})

test('buildFileNodes folds repeated separators into one canonical folder, no empty-named node', async () => {
  await withExplorerTreeModule(({ buildFileNodes }) => {
    const tree = buildFileNodes(['db//queries/admin.js', 'db/queries/notes.js'])
    assert.equal(tree.length, 1, 'one root node: both rows fold under the same db chain')
    const db = tree[0]
    assert.equal(db.kind, 'dir', 'db is a directory node')
    assert.equal(db.name, 'db')
    assert.equal(db.path, 'db')
    const queries = db.children[0]
    assert.equal(queries.kind, 'dir', 'the doubled separator does not materialize an empty db/ node')
    assert.equal(queries.name, 'queries')
    assert.equal(queries.path, 'db/queries', 'the folder path is the canonical db/queries spelling')
    assert.deepEqual(
      queries.children.map((child) => child.name),
      ['admin.js', 'notes.js'],
      'both files nest under the one db/queries folder in manifest order',
    )
    assert.equal(queries.children[0].path, 'db//queries/admin.js', 'the file leaf keeps its raw manifest path')
    // Walk every node: no empty-named (empty segment) dir survives anywhere.
    const names = []
    const walk = (node) => {
      names.push(node.name)
      if (node.kind === 'dir') node.children.forEach(walk)
    }
    tree.forEach(walk)
    assert.ok(!names.includes(''), 'no node is ever named "" for an empty segment')
  })
})

test('buildFileNodes treats a leading slash as no root segment, never an empty root node', async () => {
  await withExplorerTreeModule(({ buildFileNodes }) => {
    const tree = buildFileNodes(['/etc/passwd', 'etc/shadow'])
    assert.equal(tree.length, 1, 'the leading-slash row lands under the same etc chain as the plain row')
    const etc = tree[0]
    assert.equal(etc.kind, 'dir', 'etc is a directory node, not an empty-named root dir')
    assert.equal(etc.name, 'etc')
    assert.equal(etc.path, 'etc')
    assert.deepEqual(
      etc.children.map((child) => child.name),
      ['passwd', 'shadow'],
      'both rows nest under one etc folder in manifest order',
    )
    assert.equal(etc.children[0].path, '/etc/passwd', 'the file leaf keeps its raw manifest path')
  })
})

test('ancestorsOfPath lists every parent folder of the active file, excluding the file itself', async () => {
  await withExplorerTreeModule(({ ancestorsOfPath }) => {
    assert.deepEqual(
      ancestorsOfPath('db/queries/admin/users.js'),
      ['db', 'db/queries', 'db/queries/admin'],
      'deep nesting expands the whole chain down to the file',
    )
    assert.deepEqual(ancestorsOfPath('README.md'), [], 'a root file has no ancestor folders')
    assert.deepEqual(ancestorsOfPath(null), [], 'no active file expands nothing')
    assert.deepEqual(ancestorsOfPath(''), [], 'an empty active path expands nothing')
    assert.deepEqual(ancestorsOfPath('top/leaf.js'), ['top'], 'a one-dir file expands only that dir')
  })
})

test('ancestorsOfPath normalizes away empty segments the same way buildFileNodes does', async () => {
  await withExplorerTreeModule(({ ancestorsOfPath }) => {
    assert.deepEqual(
      ancestorsOfPath('db//queries/admin.js'),
      ['db', 'db/queries'],
      'the doubled separator collapses: ancestors are the canonical prefixes with no empty ones',
    )
    assert.deepEqual(
      ancestorsOfPath('/etc/passwd'),
      ['etc'],
      'a leading slash contributes no root segment, so only etc expands',
    )
  })
})

test('built trees never contain empty directories: every dir holds at least one file descendant', async () => {
  await withExplorerTreeModule(({ buildFileNodes }) => {
    const tree = buildFileNodes(['a/b/c/d/only.js'])
    let node = tree[0]
    const chain = []
    while (node && node.kind === 'dir') {
      assert.ok(node.children.length > 0, `${node.path}/ cannot be empty: the manifest path ends in a file`)
      chain.push(node.path)
      node = node.children[0]
    }
    assert.equal(node.kind, 'file', 'the deepest node is the manifest file itself')
    assert.deepEqual(chain, ['a', 'a/b', 'a/b/c', 'a/b/c/d'])
  })
})

test('FileTree renders the nested collapsible markup with the active file expanded and highlighted', async () => {
  const server = await createServer({
    configFile: './vite.config.ts',
    server: { middlewareMode: true, ws: false },
    appType: 'custom',
    logLevel: 'error',
  })
  try {
    const { FileTree } = await server.ssrLoadModule('/src/components/workspace/CodeViewer.tsx')
    const { renderToStaticMarkup } = await import('react-dom/server')
    const { createElement } = await import('react')
    const files = [
      { path: 'db/queries/admin.js', lang: 'js', size_bytes: 1024, line_count: 20 },
      { path: 'db/schema.sql', lang: 'sql', size_bytes: 2048, line_count: 40 },
      { path: 'README.md', lang: 'md', size_bytes: 512, line_count: 5 },
    ]

    // Active file deep in the tree: every ancestor folder row carries
    // aria-expanded, the leaf is the only aria-current row, and the tree/
    // treeitem/group roles survive the nesting.
    const html = renderToStaticMarkup(
      createElement(FileTree, { files, activePath: 'db/queries/admin.js', onSelect: () => {} }),
    )
    assert.match(html, /class="filetree" role="tree"/, 'the root keeps role=tree')
    assert.match(html, /aria-expanded="true"/, 'an active-path ancestor renders expanded')
    assert.match(html, /class="filetree-row active"/, 'the active file row is highlighted')
    assert.match(html, /aria-current="true"/, 'the active row identifies itself')
    assert.match(html, /role="group" aria-label="queries\/"/, 'the nested folder is a group')
    assert.match(html, /filetree-chevron filetree-chevron-open/, 'the expanded chevron is rotated open')
    assert.ok(html.indexOf('db/queries/admin.js') !== -1, 'the full path stays available for the title')

    // No active file: nothing expanded, nothing highlighted, root files
    // still render as plain rows.
    const idle = renderToStaticMarkup(createElement(FileTree, { files, activePath: null, onSelect: () => {} }))
    assert.ok(!idle.includes('aria-expanded="true"'), 'folders start collapsed with no active path')
    assert.ok(!idle.includes('aria-current'), 'no row is marked active')
    assert.match(idle, /filetree-name">db</, 'the db folder row still renders')
    assert.ok(!idle.includes('role="group"'), 'no nested groups render while collapsed')
  } finally {
    await server.close()
  }
})
