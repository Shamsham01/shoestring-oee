/** Mention helpers for location chat. A mention is stored server-side as a user id. */

const TRIGGER = /(^|\s)@([\w.+-]*)$/

/** The @query being typed just before the caret, or null. */
export function mentionQuery(text, caret = text.length) {
  const match = TRIGGER.exec(text.slice(0, caret))
  return match ? match[2] : null
}

/** Replace the @query before the caret with @username and a space. */
export function insertMention(text, caret, username) {
  const before = text.slice(0, caret).replace(/@([\w.+-]*)$/, '@' + username + ' ')
  return { text: before + text.slice(caret), caret: before.length }
}

function escape(value) {
  return value.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
}

/** The body with each structured mention highlighted. */
export function MentionText({ body, mentions }) {
  const names = (mentions || []).map((row) => row.username).filter(Boolean)
  if (!names.length) return body
  const pattern = new RegExp('(@(?:' + names.map(escape).join('|') + '))(?![\\w.+-])', 'gi')
  const parts = body.split(pattern)
  return parts.map((part, index) => (
    index % 2 === 1
      ? <mark key={index} className="op-chat-mention" data-testid="chat-mention">{part}</mark>
      : part
  ))
}
