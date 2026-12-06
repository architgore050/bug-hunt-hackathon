import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import type { JSX, KeyboardEvent as ReactKeyboardEvent } from 'react'
import { fmtBytes } from '../../lib/format'
import { buildFileNodes, ancestorsOfPath } from '../../lib/explorer-tree'
import type { ExplorerNode } from '../../lib/explorer-tree'
import { useClipboardPolicyDom } from '../../lib/workspace-sync/useClipboardPolicyDom'
import { blockedActionLabel, restrictiveClipboardPolicy } from '../../lib/workspace-sync/clipboard-policy'
import type { ClipboardAction, ClipboardPolicy } from '../../lib/workspace-sync/clipboard-policy'
import { Button, Chip, EmptyState } from '../../ui/components'
import { FileIcon, FolderIcon, MagnifierIcon, ChevronDownIcon } from '../../ui/icons'
import './viewer.css'

/* Shared selection model: 1-based inclusive line range bound to one file. */

export interface CodeSelection {
  path: string
  start: number
  end: number
}

const MIN_FONT = 12
const MAX_FONT = 20

/* ---------------- CodeViewer ---------------- */

export function CodeViewer(props: {
  path: string
  content: string
  lang?: string
  selection: CodeSelection | null
  onSelectionChange: (sel: CodeSelection | null) => void
  /** Scroll this line into view when the value changes (e.g. search hit). */
  jumpToLine?: number | null
  /**
   * v3.6 level clipboard policy (10.1.1) resolved from server-owned level
   * state. When the level blocks clipboard actions the viewer attaches DOM
   * guards and the app itself never invokes clipboard APIs: there is no copy
   * button and no navigator.clipboard call anywhere on this surface. Line
   * selection stays available in read-only levels, and the participant's own
   * selection copy behaves per the level policy. Absent policy = the MOST
   * restrictive one (fail closed, like the pre-server workspace state).
   */
  clipboardPolicy?: ClipboardPolicy | null
  /** Fired on a blocked clipboard interaction (per-level opt-in modal). */
  onBlocked?: (action: ClipboardAction, event: Event) => void
}): JSX.Element {
  const { path, content, lang, selection, onSelectionChange, jumpToLine, clipboardPolicy, onBlocked } = props

  const rootRef = useRef<HTMLDivElement | null>(null)

  const [fontSize, setFontSize] = useState(14)
  const [find, setFind] = useState('')
  const [cursorLine, setCursorLine] = useState(1)

  const dragAnchor = useRef<number | null>(null)
  const matchIdx = useRef(0)

  const lines = useMemo(() => content.replaceAll('\r\n', '\n').split('\n'), [content])
  const totalLines = lines.length
  const byteCount = useMemo(() => new TextEncoder().encode(content).length, [content])

  const findLower = find.trim().toLowerCase()
  const matchLines = useMemo(() => {
    if (!findLower) return []
    const out: number[] = []
    for (let i = 0; i < lines.length; i++) {
      if (lines[i].toLowerCase().includes(findLower)) out.push(i + 1)
    }
    return out
  }, [lines, findLower])

  /* Reset the cursor when the file switches, then clear a selection that
     belongs to another path; the parent decides what to do with it. */
  useEffect(() => {
    setCursorLine(1)
  }, [path])
  useEffect(() => {
    if (selection && selection.path !== path) onSelectionChange(null)
  }, [path, selection, onSelectionChange])

  /* Keep the local cursor in sync with a controlled selection for this file. */
  useEffect(() => {
    if (selection && selection.path === path) setCursorLine(Math.max(1, Math.min(selection.end, totalLines || 1)))
  }, [selection, path, totalLines])

  /* Clamp the cursor when the line count shrinks after a refresh. */
  useEffect(() => {
    setCursorLine((c) => Math.max(1, Math.min(c, Math.max(totalLines, 1))))
  }, [totalLines])

  /* Reset match cycling when the search term changes. */
  useEffect(() => {
    matchIdx.current = 0
  }, [findLower])

  /* Scroll the requested line into view when the jump target changes. */
  useEffect(() => {
    if (jumpToLine === null || jumpToLine === undefined) return
    document.getElementById(`code-L${jumpToLine}`)?.scrollIntoView({ block: 'center' })
    setCursorLine(jumpToLine)
  }, [jumpToLine])

  const activeSel = selection && selection.path === path ? selection : null

  const commit = useCallback(
    (start: number, end: number) => {
      const lo = Math.max(1, Math.min(start, end))
      const hi = Math.min(Math.max(totalLines, 1), Math.max(start, end))
      onSelectionChange({ path, start: lo, end: hi })
      setCursorLine(hi)
    },
    [path, totalLines, onSelectionChange],
  )

  const onLineMouseDown = useCallback(
    (n: number, shift: boolean) => {
      if (shift) {
        const base = activeSel?.start ?? cursorLine ?? n
        commit(base, n)
        return
      }
      dragAnchor.current = n
      commit(n, n)
    },
    [activeSel, cursorLine, commit],
  )

  const onLineMouseMove = useCallback(
    (n: number) => {
      if (dragAnchor.current === null) return
      commit(dragAnchor.current, n)
    },
    [commit],
  )

  const onViewerMouseUp = useCallback(() => {
    dragAnchor.current = null
  }, [])

  function moveCursor(n: number) {
    setCursorLine(n)
    document.getElementById(`code-L${n}`)?.scrollIntoView({ block: 'nearest' })
  }

  function onViewerKeyDown(e: ReactKeyboardEvent<HTMLDivElement>) {
    const max = totalLines
    if (max === 0) return
    const cur = cursorLine ?? 1
    if (e.key === 'ArrowDown') {
      e.preventDefault()
      moveCursor(Math.min(max, cur + 1))
    } else if (e.key === 'ArrowUp') {
      e.preventDefault()
      moveCursor(Math.max(1, cur - 1))
    } else if (e.key === 'Home' && !e.ctrlKey) {
      e.preventDefault()
      moveCursor(1)
    } else if (e.key === 'End' && !e.ctrlKey) {
      e.preventDefault()
      moveCursor(max)
    } else if (e.key === 'Enter') {
      e.preventDefault()
      if (e.shiftKey) commit(activeSel?.start ?? cur, cur)
      else commit(cur, cur)
    }
  }

  function jumpToNextMatch() {
    if (matchLines.length === 0) return
    const target = matchLines[matchIdx.current % matchLines.length]
    matchIdx.current = (matchIdx.current + 1) % matchLines.length
    setCursorLine(target)
    document.getElementById(`code-L${target}`)?.scrollIntoView({ block: 'center' })
  }

  // The application never invokes clipboard APIs on the participant's
  // behalf, so there is no programmatic copy button here. Copy/paste are
  // blocked unless the server records a per-level opt-in; the policy guards
  // (below) intercept native copy interactions otherwise.
  const policy = clipboardPolicy ?? restrictiveClipboardPolicy()
  const copyBlocked = !policy.copy
  const copyBlockedHint = copyBlocked ? blockedActionLabel('copy', policy) : null

  // DOM-level policy guards (copy/cut/paste/drop/dragenter/dragover/context
  // menu) for the whole viewer subtree; blocked interactions only.
  useClipboardPolicyDom({ policy, container: rootRef, onBlocked })

  const matchCount = matchLines.length

  if (content === '') {
    return (
      <EmptyState
        title="Empty file"
        note="This file exists in the repository but has no content to display."
      />
    )
  }

  return (
    <div className="viewer-root" ref={rootRef}>
      <div className="code-toolbar">
        <div className="viewer-find">
          <input
            className="input mono-input"
            type="search"
            aria-label="Find in file"
            placeholder="Find in file"
            value={find}
            onChange={(e) => setFind(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter') jumpToNextMatch()
            }}
          />
          <Button size="sm" onClick={jumpToNextMatch} disabled={matchCount === 0} ariaLabel="Jump to next match">
            <MagnifierIcon size={13} />
          </Button>
          <span className="muted small" style={{ alignSelf: 'center', whiteSpace: 'nowrap' }}>
            {findLower ? `${matchCount} match${matchCount === 1 ? '' : 'es'}` : ''}
          </span>
        </div>
        <div className="viewer-meta">
          <span className="mono small viewer-live" aria-live="polite">{fontSize}px</span>
          <Button size="sm" onClick={() => setFontSize((s) => Math.max(MIN_FONT, s - 1))} ariaLabel="Decrease font size">
            A-
          </Button>
          <Button size="sm" onClick={() => setFontSize((s) => Math.min(MAX_FONT, s + 1))} ariaLabel="Increase font size">
            A+
          </Button>
          {lang && <Chip tone="muted">{lang}</Chip>}
          <span className="muted small mono">{totalLines} lines {'·'} {fmtBytes(byteCount)}</span>
        </div>
      </div>

      <div
        className="codeview"
        tabIndex={0}
        role="application"
        aria-label={`Code viewer for ${path}, ${totalLines} lines. Click a line to set the report start, shift-click or press shift-Enter to set the range end. Arrow keys move between lines.`}
        aria-keyshortcuts="ArrowDown Next line, ArrowUp Previous line, Home First line, End Last line, Enter Set selection, Shift+Enter Extend selection"
        onMouseUp={onViewerMouseUp}
        onKeyDown={onViewerKeyDown}
        style={{ fontSize }}
      >
        {lines.map((line, i) => {
          const n = i + 1
          const inSel = activeSel !== null && n >= activeSel.start && n <= activeSel.end
          const isCursor = cursorLine === n
          const isHit = findLower !== '' && line.toLowerCase().includes(findLower)
          const cls = `codeline${inSel ? ' sel' : ''}${isCursor && !inSel ? ' cursor' : ''}${isHit && !inSel ? ' hl' : ''}`
          return (
            <div
              key={n}
              id={`code-L${n}`}
              className={cls}
              onMouseDown={(e) => onLineMouseDown(n, e.shiftKey)}
              onMouseMove={() => onLineMouseMove(n)}
            >
              {/* REM-031: the line number is an anchor target, so links can
                  point at an exact line (e.g. #code-L42 in reported findings). */}
              <a
                href={`#code-L${n}`}
                className="line-no"
                aria-label={`Line ${n}${isCursor ? ' (current)' : ''}`}
                onClick={(e) => {
                  e.preventDefault()
                  commit(n, n)
                }}
              >
                {n}
              </a>
              <span className="line-code">{line === '' ? ' ' : line}</span>
            </div>
          )
        })}
      </div>

      <div className="viewer-footer muted small mono">
        Selection: {activeSel ? `lines ${activeSel.start}-${activeSel.end}` : 'none'} {'·'} Click sets the start line,
        shift-click or drag sets the range, keyboard: arrows to move, Enter to set, Shift+Enter to extend.
      </div>

      {copyBlockedHint && (
        <p className="muted small" style={{ margin: '4px 0 0' }} role="note">
          {copyBlockedHint}
        </p>
      )}
    </div>
  )
}

/* ---------------- FileTree ---------------- */

export interface FileTreeFile {
  path: string
  lang: string
  size_bytes: number
  line_count: number
}

// v3.6 level 3 explorer: the flat dir blocks are folded into one nested,
// collapsible tree (src/lib/explorer-tree.ts builds the hierarchy). Expansion
// state is component-local and never persists beyond the mount, so the tree
// re-expands from the active path each visit instead of guessing what the
// participant collapsed before the reload.
export function FileTree(props: {
  files: FileTreeFile[]
  activePath: string | null
  onSelect: (path: string) => void
}): JSX.Element {
  const { files, activePath, onSelect } = props
  const nodes = useMemo(() => buildFileNodes(files.map((f) => f.path)), [files])
  const byPath = useMemo(() => new Map(files.map((f) => [f.path, f])), [files])

  // Expansion is two signals unioned: the ancestor chain of the active path
  // (switching the active file re-opens the folder chain down to it, VS Code
  // behavior) and the folders the participant opened by hand. A manual
  // collapse only beats the auto-chain while it stands: collapsing and
  // re-expanding an ancestor folder restores it.
  const autoExpand = useMemo(() => new Set(ancestorsOfPath(activePath)), [activePath])
  const [collapsed, setCollapsed] = useState<Set<string>>(() => new Set())
  const [manualOpen, setManualOpen] = useState<Set<string>>(() => new Set())
  const expanded = useCallback(
    (dirPath: string): boolean => (autoExpand.has(dirPath) || manualOpen.has(dirPath)) && !collapsed.has(dirPath),
    [autoExpand, manualOpen, collapsed],
  )
  const toggle = useCallback(
    (dirPath: string) => {
      const willOpen = !(autoExpand.has(dirPath) || manualOpen.has(dirPath)) || collapsed.has(dirPath)
      setCollapsed((current) => {
        const next = new Set(current)
        if (willOpen) next.delete(dirPath)
        else next.add(dirPath)
        return next
      })
      setManualOpen((current) => {
        if (!willOpen) return current
        const next = new Set(current)
        next.add(dirPath)
        return next
      })
    },
    [autoExpand, manualOpen, collapsed],
  )

  if (files.length === 0) {
    return <p className="muted small">No files in this repository.</p>
  }

  return (
    <div className="filetree" role="tree" aria-label="Repository files">
      {nodes.map((node) => (
        <TreeNode
          key={node.path}
          node={node}
          depth={0}
          active={node.path === activePath}
          activePath={activePath}
          byPath={byPath}
          isExpanded={expanded}
          onToggle={toggle}
          onSelect={onSelect}
        />
      ))}
    </div>
  )
}

/* One row plus (for folders) the nested group below it. Indentation is the
   depth-scaled left padding; role="group" wraps a folder's children so the
   ARIA outline mirrors the visual nesting. */
function TreeNode({
  node,
  depth,
  active,
  activePath,
  byPath,
  isExpanded,
  onToggle,
  onSelect,
}: {
  node: ExplorerNode
  depth: number
  active: boolean
  activePath: string | null
  byPath: Map<string, FileTreeFile>
  isExpanded: (dirPath: string) => boolean
  onToggle: (dirPath: string) => void
  onSelect: (path: string) => void
}) {
  const padding = 10 + depth * 14

  if (node.kind === 'file') {
    const file = byPath.get(node.path)
    return (
      <button
        type="button"
        className={`filetree-row${active ? ' active' : ''}`}
        role="treeitem"
        aria-current={active ? 'true' : undefined}
        onClick={() => onSelect(node.path)}
        title={file ? `${node.path} · ${file.lang} · ${file.line_count} lines · ${fmtBytes(file.size_bytes)}` : node.path}
        style={{ paddingLeft: padding }}
      >
        <FileIcon size={13} />
        <span className="filetree-name">{node.name}</span>
        {file && <span className="filetree-size mono">{fmtBytes(file.size_bytes)}</span>}
      </button>
    )
  }

  const open = isExpanded(node.path)
  return (
    <div className="filetree-branch" role="treeitem" aria-label={`${node.name}/`}>
      <button
        type="button"
        className="filetree-row filetree-dir-row"
        aria-expanded={open}
        onClick={() => onToggle(node.path)}
        title={`${node.path}/`}
        style={{ paddingLeft: padding }}
      >
        <span
          className={`filetree-chevron${open ? ' filetree-chevron-open' : ''}`}
          aria-hidden="true"
        >
          <ChevronDownIcon size={12} />
        </span>
        <FolderIcon size={13} />
        <span className="filetree-name">{node.name}</span>
      </button>
      {open && (
        <div role="group" aria-label={`${node.name}/`}>
          {node.children.map((child) => (
            <TreeNode
              key={child.path}
              node={child}
              depth={depth + 1}
              active={child.path === activePath}
              activePath={activePath}
              byPath={byPath}
              isExpanded={isExpanded}
              onToggle={onToggle}
              onSelect={onSelect}
            />
          ))}
        </div>
      )}
    </div>
  )
}
