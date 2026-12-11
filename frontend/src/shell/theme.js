const KEY = 'shoestring-theme'

export function currentTheme() {
  return document.documentElement.dataset.theme === 'dark' ? 'dark' : 'light'
}

export function setTheme(theme) {
  const meta = document.querySelector('meta[name="color-scheme"]')
  const dark = theme === 'dark'
  if (dark) document.documentElement.dataset.theme = 'dark'
  else delete document.documentElement.dataset.theme
  if (meta) meta.content = dark ? 'dark' : 'light'
  try {
    localStorage.setItem(KEY, dark ? 'dark' : 'light')
  } catch {
    // Storage can be blocked. The chosen theme still applies for this view.
  }
  window.dispatchEvent(new Event('shoestring-theme'))
}
