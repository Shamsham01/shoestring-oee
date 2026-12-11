import { useEffect, useState } from 'react'
import { currentTheme, setTheme } from '../shell/theme'

export default function ThemeToggle() {
  const [theme, setLocal] = useState(currentTheme)

  useEffect(() => {
    function sync(event) {
      if (event?.key && event.key !== 'shoestring-theme') return
      const next = event?.key ? (event.newValue === 'dark' ? 'dark' : 'light') : currentTheme()
      if (event?.key) setTheme(next)
      setLocal(next)
    }
    window.addEventListener('storage', sync)
    window.addEventListener('shoestring-theme', sync)
    return () => {
      window.removeEventListener('storage', sync)
      window.removeEventListener('shoestring-theme', sync)
    }
  }, [])

  const dark = theme === 'dark'
  return (
    <button
      type="button"
      className="ss-theme"
      aria-pressed={dark}
      onClick={() => {
        const next = dark ? 'light' : 'dark'
        setTheme(next)
        setLocal(next)
      }}
    >
      {dark ? 'Light theme' : 'Dark theme'}
    </button>
  )
}
