import { useState } from 'react'
import { nextTheme, setTheme, themeLabel, useTheme } from './theme'

// One button that cycles the colour theme. The swatch reads the live tokens,
// so it needs no hardcoded colour. Announcements go through a polite live region.
export default function ThemeToggle() {
  const current = useTheme()
  const next = nextTheme(current)
  const [announcement, setAnnouncement] = useState('')

  return (
    <div className="theme-toggle-wrap">
      <button
        type="button"
        className="theme-toggle"
        onClick={() => {
          setTheme(next)
          setAnnouncement(`Theme: ${themeLabel(next)}`)
        }}
        aria-label={`Theme: ${themeLabel(current)}. Activate to switch to ${themeLabel(next)}`}
      >
        <span className="theme-swatch" aria-hidden="true">
          <span className="theme-swatch__ink" />
          <span className="theme-swatch__signal" />
        </span>
        <span className="theme-toggle__label">Theme: {themeLabel(current)}</span>
      </button>
      <span className="sr-only" role="status" aria-live="polite">
        {announcement}
      </span>
    </div>
  )
}
