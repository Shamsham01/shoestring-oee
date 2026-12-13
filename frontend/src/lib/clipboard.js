/**
 * Copy text to the clipboard, including outside secure contexts.
 *
 * navigator.clipboard only exists in secure contexts (HTTPS or localhost), so
 * on plain HTTP over a LAN or Tailscale address it is undefined. Fall back to
 * selecting a hidden textarea and document.execCommand('copy').
 * Resolves to true when the text was copied, false when it must be copied by hand.
 */
export async function copyText(text) {
  if (globalThis.navigator?.clipboard && typeof navigator.clipboard.writeText === 'function') {
    try {
      await navigator.clipboard.writeText(text)
      return true
    } catch {
      // Fall through to the legacy copy path.
    }
  }
  return legacyCopy(text)
}

function legacyCopy(text) {
  if (typeof document === 'undefined' || typeof document.execCommand !== 'function') return false
  const previous = document.activeElement
  const textarea = document.createElement('textarea')
  textarea.value = text
  textarea.setAttribute('readonly', '')
  textarea.setAttribute('aria-hidden', 'true')
  textarea.style.position = 'fixed'
  textarea.style.top = '0'
  textarea.style.left = '0'
  textarea.style.width = '1px'
  textarea.style.height = '1px'
  textarea.style.opacity = '0'
  document.body.appendChild(textarea)
  let copied = false
  try {
    textarea.focus()
    textarea.select()
    textarea.setSelectionRange(0, text.length)
    copied = document.execCommand('copy') === true
  } catch {
    copied = false
  } finally {
    textarea.remove()
    if (previous && typeof previous.focus === 'function') previous.focus()
  }
  return copied
}
