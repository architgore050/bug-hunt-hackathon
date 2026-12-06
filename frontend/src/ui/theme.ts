import { useSyncExternalStore } from 'react'

// Colour themes. The order here is the cycle order of the toggle.
// Keep the ids and ink colours in sync with public/theme-init.js and
// src/styles/tokens.css (data-theme blocks).
export const THEMES = [
  { id: 'dark', label: 'Dark' },
  { id: 'light', label: 'Light' },
  { id: 'dark-pink', label: 'Dark pink' },
  { id: 'classic-light', label: 'Classic light' },
  { id: 'classic-dark', label: 'Classic dark' },
] as const

export type ThemeId = (typeof THEMES)[number]['id']

export const DEFAULT_THEME: ThemeId = 'dark-pink'
export const STORAGE_KEY = 'bhctf:theme'

const INK: Record<ThemeId, string> = {
  dark: '#0b0d10',
  light: '#f3f5f8',
  'dark-pink': '#08060a',
  'classic-light': '#f4eee1',
  'classic-dark': '#0a0c0b',
}

export function isThemeId(value: unknown): value is ThemeId {
  return THEMES.some((t) => t.id === value)
}

export function themeLabel(id: ThemeId): string {
  return THEMES.find((t) => t.id === id)?.label ?? id
}

export function nextTheme(id: ThemeId): ThemeId {
  const index = THEMES.findIndex((t) => t.id === id)
  return THEMES[(index + 1) % THEMES.length].id
}

// Blocked localStorage never throws. The data-theme attribute on <html> is the
// in-memory source of truth for the page, so the choice still applies.
function writeStored(value: string) {
  try {
    window.localStorage.setItem(STORAGE_KEY, value)
  } catch {
    /* blocked storage: the DOM attribute still carries the choice for this page */
  }
}

function currentFromDom(): ThemeId {
  if (typeof document === 'undefined') return DEFAULT_THEME
  const attr = document.documentElement.getAttribute('data-theme')
  return isThemeId(attr) ? attr : DEFAULT_THEME
}

function applyToDom(id: ThemeId) {
  const root = document.documentElement
  root.setAttribute('data-theme', id)
  const meta = document.querySelector('meta[name="theme-color"]')
  if (meta) meta.setAttribute('content', INK[id])
}

const listeners = new Set<() => void>()
function emit() {
  listeners.forEach((listener) => listener())
}

let storageListenerInstalled = false
function installStorageListener() {
  if (storageListenerInstalled || typeof window === 'undefined') return
  storageListenerInstalled = true
  // Keeps every open tab on the same theme.
  window.addEventListener('storage', (event) => {
    if (event.key !== STORAGE_KEY) return
    const next = isThemeId(event.newValue) ? event.newValue : DEFAULT_THEME
    applyToDom(next)
    emit()
  })
}

export function setTheme(id: ThemeId) {
  installStorageListener()
  writeStored(id)
  applyToDom(id)
  emit()
}

export function getTheme(): ThemeId {
  installStorageListener()
  return currentFromDom()
}

function subscribe(listener: () => void) {
  installStorageListener()
  listeners.add(listener)
  return () => {
    listeners.delete(listener)
  }
}

export function useTheme(): ThemeId {
  return useSyncExternalStore(subscribe, getTheme, () => DEFAULT_THEME)
}
