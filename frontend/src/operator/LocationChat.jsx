import { useEffect, useMemo, useRef, useState } from 'react'
import { Button } from 'react-bootstrap'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '../api/client'
import ErrorAlert from '../components/ErrorAlert'
import Loading from '../components/Loading'
import { describeEvent, formatWhen } from './words'
import { resizeImageFile } from './locationChatImage'
import { MentionText, insertMention, mentionQuery } from './mentions'

function eventDot(type) {
  if (type === 'JOB_PAUSED') return 'warn'
  if (type === 'JOB_COMPLETED' || type === 'JOB_SUSPENDED' || type === 'SESSION_SUSPENDED') return 'bad'
  if (type === 'QUANTITY_RECORDED') return 'good'
  return 'neutral'
}

function compactEventText(event) {
  const full = describeEvent(event)
  const parts = full.split(' — ')
  if (parts.length > 1) return parts.slice(1).join(' — ')
  const when = formatWhen(event.occurred_at)
  if (full.startsWith(`${when} `)) return full.slice(when.length + 1)
  return full
}

function roleLabel(role) {
  if (role === 'administrator') return 'Admin'
  if (role === 'supervisor') return 'Supervisor'
  return null
}

function IconAttachPhoto() {
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" aria-hidden="true" focusable="false">
      <path
        d="M4 7a2 2 0 012-2h2.2l1.2-1.6A2 2 0 0111.1 2h1.8a2 2 0 011.7 1.4L15.8 5H18a2 2 0 012 2v11a2 2 0 01-2 2H6a2 2 0 01-2-2V7z"
        stroke="currentColor"
        strokeWidth="1.75"
        strokeLinejoin="round"
      />
      <circle cx="12" cy="13" r="3.25" stroke="currentColor" strokeWidth="1.75" />
    </svg>
  )
}

function formatClock(value) {
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return ''
  return date.toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit', hourCycle: 'h23' })
}

function isGroupableQuantity(event) {
  return event?.event_type === 'QUANTITY_RECORDED' && event.quantity_method !== 'CUMULATIVE'
}

function groupEvents(events) {
  const rows = []
  for (const event of events || []) {
    const previous = rows[rows.length - 1]
    const entered = Number(event.quantity_entered ?? event.quantity) || 0
    if (
      previous?.kind === 'quantity'
      && isGroupableQuantity(event)
      && (event.operator_name || '') === previous.operator
    ) {
      const gap = new Date(event.occurred_at) - new Date(previous.latestAt)
      if (gap >= 0 && gap <= 5 * 60 * 1000) {
        previous.events.push(event)
        previous.total += entered
        previous.latestAt = event.occurred_at
        previous.at = event.occurred_at
        continue
      }
    }
    if (isGroupableQuantity(event)) {
      rows.push({
        kind: 'quantity',
        id: `qty-${event.id}`,
        at: event.occurred_at,
        latestAt: event.occurred_at,
        operator: event.operator_name || '',
        total: entered,
        events: [event],
      })
    } else {
      rows.push({
        kind: 'event',
        id: `event-${event.id}`,
        at: event.occurred_at,
        event,
      })
    }
  }
  return rows
}

function quantityCopy(row) {
  if (row.events.length === 1) return compactEventText(row.events[0])
  const who = row.operator ? ` · ${row.operator}` : ''
  return `Quantity recorded · +${row.total} good (${row.events.length} entries)${who}`
}

export default function LocationChat({
  workstationId, jobId, events, eventsLoading, onRefresh, onCodeEvent,
  initialTab = 'events', focusMessageId = '',
}) {
  const queryClient = useQueryClient()
  const listRef = useRef(null)
  const fileRef = useRef(null)
  const [text, setText] = useState('')
  const [attachment, setAttachment] = useState(null)
  const [previewUrl, setPreviewUrl] = useState('')
  const [lightbox, setLightbox] = useState('')
  const [composeError, setComposeError] = useState('')
  const [tab, setTab] = useState(initialTab)
  const inputRef = useRef(null)
  const [mention, setMention] = useState(null)
  const mentionable = useQuery({
    queryKey: ['chat-mentionable', workstationId, mention],
    queryFn: ({ signal }) => api.chatMentionable(workstationId, mention, signal),
    enabled: Boolean(workstationId) && mention !== null,
    staleTime: 30_000,
  })
  const suggestions = mention !== null ? (mentionable.data?.results ?? []) : []

  function onType(event) {
    setText(event.target.value)
    setMention(mentionQuery(event.target.value, event.target.selectionStart ?? event.target.value.length))
  }

  function pickMention(user) {
    const input = inputRef.current
    const caret = input?.selectionStart ?? text.length
    const next = insertMention(text, caret, user.username)
    setText(next.text)
    setMention(null)
    requestAnimationFrame(() => {
      input?.focus()
      input?.setSelectionRange?.(next.caret, next.caret)
    })
  }

  const chatQuery = useQuery({
    queryKey: ['location-chat', workstationId],
    queryFn: ({ signal }) => api.workstationChat(workstationId, signal),
    enabled: Boolean(workstationId),
  })

  useEffect(() => {
    setText('')
    setAttachment(null)
    setPreviewUrl('')
    setComposeError('')
    setLightbox('')
    setTab(initialTab)
  }, [workstationId, initialTab])

  useEffect(() => {
    if (!attachment) {
      setPreviewUrl('')
      return undefined
    }
    const url = URL.createObjectURL(attachment)
    setPreviewUrl(url)
    return () => URL.revokeObjectURL(url)
  }, [attachment])

  const messages = chatQuery.data?.messages || []
  const eventRows = useMemo(() => groupEvents(events), [events])
  const feed = useMemo(
    () => (tab === 'chat'
      ? messages.map((message) => ({
        kind: 'message',
        id: `msg-${message.id}`,
        at: message.created_at,
        message,
      }))
      : eventRows),
    [tab, messages, eventRows],
  )

  useEffect(() => {
    const list = listRef.current
    if (!list) return
    const target = focusMessageId && list.querySelector('[data-message-id="' + focusMessageId + '"]')
    if (target) {
      target.scrollIntoView?.({ block: 'center' })
      return
    }
    list.scrollTop = list.scrollHeight
  }, [feed.length, workstationId, focusMessageId])

  useEffect(() => {
    if (!lightbox) return undefined
    function onKey(event) {
      if (event.key === 'Escape') setLightbox('')
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [lightbox])

  const sendMutation = useMutation({
    mutationFn: async () => {
      if (!workstationId) return null
      return api.postWorkstationChat(workstationId, {
        body: text,
        jobId,
        image: attachment,
      })
    },
    onSuccess: (message) => {
      if (!workstationId) return
      queryClient.setQueryData(['location-chat', workstationId], (current) => {
        const prev = current?.messages || []
        return { messages: [...prev, message] }
      })
      setText('')
      setAttachment(null)
      setComposeError('')
      onRefresh?.()
    },
    onError: (error) => {
      setComposeError(error?.message || 'Could not send the message.')
    },
  })

  async function onPickFile(event) {
    const file = event.target.files?.[0]
    event.target.value = ''
    if (!file) return
    try {
      const resized = await resizeImageFile(file)
      setAttachment(resized)
      setComposeError('')
    } catch (error) {
      setComposeError(error.message || 'Could not prepare the photo.')
    }
  }

  const busy = sendMutation.isPending
  const canSend = Boolean(workstationId) && (text.trim() || attachment) && !busy

  return (
    <section className="op-cockpit-location-chat" aria-labelledby="location-chat-heading">
      <h3 id="location-chat-heading" className="visually-hidden">Location Chat</h3>
      <div className="op-rail-tabs" role="tablist" aria-label="Events and chat">
        <button
          type="button"
          role="tab"
          aria-selected={tab === 'events'}
          className={tab === 'events' ? 'is-active' : ''}
          onClick={() => setTab('events')}
        >
          Events ({eventRows.length})
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={tab === 'chat'}
          className={tab === 'chat' ? 'is-active' : ''}
          onClick={() => setTab('chat')}
        >
          Chat ({messages.length})
          {messages.length > 0 && <span className="op-rail-unread" aria-label="Unread notes" />}
        </button>
      </div>
      {(chatQuery.error || composeError) && (
        <ErrorAlert
          error={chatQuery.error || { message: composeError }}
          onRetry={chatQuery.error ? () => chatQuery.refetch() : undefined}
        />
      )}
      <div className="op-location-chat-feed" ref={listRef} data-testid="location-chat-feed">
        {chatQuery.isPending && eventsLoading && <Loading label="Loading chat" />}
        {feed.length === 0 && !chatQuery.isPending && (
          <p className="op-location-chat-empty">No messages yet — drop a note or handover.</p>
        )}
        <ul className="op-location-chat-list">
          {feed.map((item) => {
            if (item.kind === 'event' || item.kind === 'quantity') {
              const event = item.kind === 'quantity' ? item.events[0] : item.event
              const copy = item.kind === 'quantity' ? quantityCopy(item) : compactEventText(event)
              const canCode = item.kind === 'event'
                && event.event_type === 'JOB_PAUSED'
                && !event.reason_name
                && event.id
                && event.session_id
                && onCodeEvent
              return (
                <li key={item.id} className="op-location-chat-event">
                  <time className="op-location-chat-clock ss-mono" dateTime={item.at}>{formatClock(item.at)}</time>
                  <span
                    className={`op-cockpit-event-dot op-cockpit-event-dot-${eventDot(event.event_type)}`}
                    aria-hidden="true"
                  />
                  <span className="op-location-chat-event-copy">{copy}</span>
                  {canCode && (
                    <button type="button" className="op-location-chat-code" onClick={() => onCodeEvent(event)}>
                      Code
                    </button>
                  )}
                </li>
              )
            }
            const { message } = item
            const pill = roleLabel(message.author_role)
            return (
              <li
                key={item.id}
                className={'op-location-chat-message' + (message.id === focusMessageId ? ' is-focused' : '')}
                data-message-id={message.id}
                data-testid={message.id === focusMessageId ? 'chat-focused-message' : undefined}
              >
                <header className="op-location-chat-meta">
                  <span className="op-location-chat-author">{message.author_name}</span>
                  {pill && <span className="op-location-chat-role">{pill}</span>}
                  <time className="op-location-chat-time tabular-nums" dateTime={message.created_at}>
                    {formatWhen(message.created_at)}
                  </time>
                </header>
                {message.job_number && (
                  <span className="op-location-chat-job ss-mono">{message.job_number}</span>
                )}
                {message.body && (
                  <p className="op-location-chat-body">
                    <MentionText body={message.body} mentions={message.mentions} />
                  </p>
                )}
                {message.image_url && (
                  <button
                    type="button"
                    className="op-location-chat-thumb-btn"
                    onClick={() => setLightbox(message.image_url)}
                  >
                    <img
                      src={message.image_url}
                      alt="Attached fault photo"
                      className="op-location-chat-thumb"
                      width={message.image_width || undefined}
                      height={message.image_height || undefined}
                    />
                  </button>
                )}
              </li>
            )
          })}
        </ul>
      </div>
      {tab === 'chat' && <form
        className="op-location-chat-compose"
        onSubmit={(event) => {
          event.preventDefault()
          if (canSend) sendMutation.mutate()
        }}
      >
        {attachment && previewUrl && (
          <div className="op-location-chat-attach">
            <img src={previewUrl} alt="" className="op-location-chat-attach-thumb" />
            <span className="op-location-chat-attach-label">Photo attached</span>
            <button
              type="button"
              className="op-location-chat-attach-remove"
              aria-label="Remove photo"
              onClick={() => setAttachment(null)}
            >
              ×
            </button>
          </div>
        )}
        <div className="op-location-chat-compose-stack">
          {suggestions.length > 0 && (
            <ul className="op-chat-mention-list" role="listbox" aria-label="People to mention" data-testid="mention-suggestions">
              {suggestions.map((user) => (
                <li key={user.id} role="option" aria-selected="false">
                  <button type="button" onMouseDown={(event) => event.preventDefault()} onClick={() => pickMention(user)}>
                    <strong>@{user.username}</strong> {user.display_name !== user.username && user.display_name}
                  </button>
                </li>
              ))}
            </ul>
          )}
          <textarea
            ref={inputRef}
            className="op-location-chat-input"
            rows={2}
            placeholder="Drop a shift note or handover… Type @ to mention someone"
            value={text}
            onChange={onType}
            onKeyDown={(event) => {
              if (event.key === 'Escape') setMention(null)
              if (event.key === 'Enter' && suggestions.length > 0 && !event.shiftKey) {
                event.preventDefault()
                pickMention(suggestions[0])
              }
            }}
            disabled={!workstationId || busy}
            aria-label="Location chat message"
          />
          <div className="op-location-chat-compose-actions">
            <input
              ref={fileRef}
              type="file"
              accept="image/*"
              capture="environment"
              className="visually-hidden"
              onChange={onPickFile}
            />
            <Button
              type="button"
              variant="outline-secondary"
              className="op-location-chat-camera"
              aria-label="Attach photo"
              title="Attach photo"
              disabled={!workstationId || busy}
              onClick={() => fileRef.current?.click()}
            >
              <IconAttachPhoto />
            </Button>
            <Button
              type="submit"
              variant="primary"
              className="op-location-chat-send"
              disabled={!canSend}
              aria-label="Send message"
            >
              Send
            </Button>
          </div>
        </div>
      </form>}
      {lightbox && (
        <div
          className="op-location-chat-lightbox"
          role="presentation"
          onClick={() => setLightbox('')}
          onKeyDown={(event) => {
            if (event.key === 'Escape') setLightbox('')
          }}
        >
          <button
            type="button"
            className="op-location-chat-lightbox-close"
            aria-label="Close photo"
            onClick={() => setLightbox('')}
          >
            ×
          </button>
          <img src={lightbox} alt="Full size attachment" className="op-location-chat-lightbox-img" />
        </div>
      )}
    </section>
  )
}