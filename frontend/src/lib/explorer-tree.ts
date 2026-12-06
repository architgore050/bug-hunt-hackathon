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
 * their first appearance in the manifest. Paths are slash-separated, and
 * every split drops empty segments: 'db//queries/admin.js' nests under
 * db/queries (repeated separators collapse) and '/etc/passwd' nests under
 * etc (a leading slash contributes no root segment), so all raw spellings of
 * one location fold into the same canonical folders and no node is ever
 * named ''. Entries are deduplicated by full RAW path (a manifest never
 * repeats a path, but a defensive skip keeps the tree consistent if one
 * does), so two different raw spellings of one canonical location stay
 * distinct manifest rows whose tree placement agrees, and the file leaves
 * keep their raw manifest paths. Paths always end in files, so an empty
 * directory cannot occur.
 */
export function buildFileNodes(paths: string[]): ExplorerNode[] {
  const root: ExplorerDirNode = { kind: 'dir', name: '', path: '', children: [] }
  // Keyed by canonical dir path ("" for root); values hold insertion-ordered children.
  const dirs = new Map<string, ExplorerDirNode>([['', root]])
  // Full paths already placed, so a repeated manifest row cannot duplicate a row.
  const placed = new Set<string>()

  const dirFor = (dirPath: string): ExplorerDirNode => {
    const existing = dirs.get(dirPath)
    if (existing) return existing
    // Materialize every missing ancestor on the way down to keep the map and
    // the children arrays in lockstep. Segment splits drop empty segments, so
    // 'db//queries' and '/etc' both walk their canonical segment chain and
    // no node is ever named ''.
    const segments = dirPath === '' ? [] : dirPath.split('/').filter((segment) => segment !== '')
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
    // The walk above followed the canonical segment chain, so the resolved
    // node is `parent` (root when every segment was empty, e.g. '//' as a
    // dir path); a raw-path re-lookup would miss non-canonical spellings.
    return parent
  }

  for (const path of paths) {
    if (path === '' || placed.has(path)) continue
    // Dedup keys on the RAW path: two spellings of one canonical location
    // are distinct manifest rows, they just fold to the same tree spot.
    placed.add(path)
    // Split once, drop empty segments ('db//queries/admin.js' yields
    // db, queries, admin.js; '/etc/passwd' yields etc, passwd), then the
    // last segment is the file name and the rest is the canonical dir path.
    const segments = path.split('/').filter((segment) => segment !== '')
    const name = segments.length === 0 ? path : segments[segments.length - 1]
    const dirPath = segments.length <= 1 ? '' : segments.slice(0, -1).join('/')
    const parent = dirFor(dirPath)
    parent.children.push({ kind: 'file', name, path })
  }

  return root.children
}

/**
 * The set of folder paths that must be expanded for `activePath` to be
 * visible: every ancestor directory of the file, excluding the file itself.
 * "" (root) is never in the set because the root level is always rendered.
 * A null/unknown active path expands nothing. Ancestors follow the same
 * normalization as buildFileNodes: empty segments are dropped, so
 * 'db//queries/admin.js' expands db and db/queries (no empty prefixes) and
 * '/etc/passwd' expands etc.
 */
export function ancestorsOfPath(activePath: string | null): string[] {
  if (!activePath) return []
  const idx = activePath.lastIndexOf('/')
  if (idx <= 0) return []
  const dir = activePath.slice(0, idx)
  const segments = dir.split('/').filter((segment) => segment !== '')
  const out: string[] = []
  let prefix = ''
  for (const segment of segments) {
    prefix = prefix === '' ? segment : `${prefix}/${segment}`
    out.push(prefix)
  }
  return out
}
