// Explorer tree model for the workspace repository sidebar (v3.6 level 3
// codespace). Pure data shaping, no React: the level's file manifest is a flat
// server-ordered path list, and this module folds it into the nested
// folder/file hierarchy the ExplorerSidebar renders. Keeping it here (not
// inside the component) means the nesting/ordering/expansion rules are
// unit-testable through the Vite SSR pipeline like src/lib/diff.ts.

/** One rendered leaf: a file with its server manifest row. */
export interface ExplorerFileNode {
  kind: 'file'
  name: string
  path: string
}

/** One rendered folder: children in first-encounter order. */
export interface ExplorerDirNode {
  kind: 'dir'
  name: string
  path: string
  children: ExplorerNode[]
}

export type ExplorerNode = ExplorerDirNode | ExplorerFileNode

/**
 * Fold a flat, server-ordered path list into a nested tree of top-level
 * nodes (root files and root directories).
 *
 * Ordering contract (this is the doctrine the old flat grouping preserved):
 * the server's manifest order IS the display order, so nothing is sorted
 * here. A directory appears at the position where its first descendant is
 * first encountered; within a directory, entries keep the relative order of
 * their first appearance in the manifest. Paths are slash-separated with no
 * leading slash and no empty segments; entries are deduplicated by full path
 * (a manifest never repeats a path, but a defensive skip keeps the tree
 * consistent if one does). Paths always end in files, so an empty directory
 * cannot occur.
 */
export function buildFileNodes(paths: string[]): ExplorerNode[] {
  const root: ExplorerDirNode = { kind: 'dir', name: '', path: '', children: [] }
  // Keyed by full dir path ("" for root); values hold insertion-ordered children.
  const dirs = new Map<string, ExplorerDirNode>([['', root]])
  // Full paths already placed, so a repeated manifest row cannot duplicate a row.
  const placed = new Set<string>()

  const dirFor = (dirPath: string): ExplorerDirNode => {
    let dir = dirs.get(dirPath)
    if (dir) return dir
    // Materialize every missing ancestor on the way down to keep the map and
    // the children arrays in lockstep.
    const segments = dirPath === '' ? [] : dirPath.split('/')
    let prefix = ''
    let parent = root
    for (const segment of segments) {
      prefix = prefix === '' ? segment : `${prefix}/${segment}`
      const existing = dirs.get(prefix)
      if (existing) {
        parent = existing
      } else {
        const created: ExplorerDirNode = { kind: 'dir', name: segment, path: prefix, children: [] }
        dirs.set(prefix, created)
        parent.children.push(created)
        parent = created
      }
    }
    dir = dirs.get(dirPath)
    if (!dir) throw new Error(`buildFileNodes: could not materialize ${dirPath}`)
    return dir
  }

  for (const path of paths) {
    if (path === '' || placed.has(path)) continue
    placed.add(path)
    const idx = path.lastIndexOf('/')
    const name = idx === -1 ? path : path.slice(idx + 1)
    const dirPath = idx === -1 ? '' : path.slice(0, idx)
    const parent = dirFor(dirPath)
    parent.children.push({ kind: 'file', name, path })
  }

  return root.children
}

/**
 * The set of folder paths that must be expanded for `activePath` to be
 * visible: every ancestor directory of the file, excluding the file itself.
 * "" (root) is never in the set because the root level is always rendered.
 * A null/unknown active path expands nothing.
 */
export function ancestorsOfPath(activePath: string | null): string[] {
  if (!activePath) return []
  const idx = activePath.lastIndexOf('/')
  if (idx <= 0) return []
  const dir = activePath.slice(0, idx)
  const segments = dir.split('/')
  const out: string[] = []
  let prefix = ''
  for (const segment of segments) {
    prefix = prefix === '' ? segment : `${prefix}/${segment}`
    out.push(prefix)
  }
  return out
}
