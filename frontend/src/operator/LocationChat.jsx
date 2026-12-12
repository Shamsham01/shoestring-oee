import { useEffect, useMemo, useRef, useState } from 'react'
import { Button, Form } from 'react-bootstrap'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '../api/client'
import ErrorAlert from '../components/ErrorAlert'
import Loading from '../components/Loading'
import { describeEvent, formatWhen } from './words'
import { resizeImageFile } from './locationChatImage'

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

function mergeFeed(messages, events) {
  const system = (events || []).map((event) => ({
    kind: 'event',
    id: `event-${event.id}`,
    at: event.occurred_at,
    event,
  }))
  const human = (messages || []).map((message) => ({
    kind: 'message',
    id: `msg-${message.id}`,
    at: message.created_at,
    message,
  }))
  return [...system, ...human]
    .sort((a, b) => new Date(a.at) - new Date(b.at))
    .slice(-80)
}

export default function LocationChat({
  workstationId, jobId, events, eventsLoading, onRefresh,
}) {
  const queryClient = useQueryClient()
  const listRef = useRef(null)
  const fileRef = useRef(null)
  const [text, setText] = useState('')
  const [attachment, setAttachment] = useState(null)
  const [previewUrl, setPreviewUrl] = useState('')
  const [lightbox, setLightbox] = useState('')
  const [composeError, setComposeError] = useState('')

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
  }, [workstationId])

  useEffect(() => {
    if (!attachment) {
      setPreviewUrl('')
      return undefined
    }
    const url = URL.createObjectURL(attachment)
    setPreviewUrl(url)
    return () => URL.revokeObjectURL(url)
  }, [attachment])

  const feed = useMemo(
    () => mergeFeed(chatQuery.data?.messages, events),
    [chatQuery.data?.messages, events],
  )

  useEffect(() => {
    const list = listRef.current
    if (list) list.scrollTop = list.scrollHeight
  }, [feed.length, workstationId])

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
      <h3 id="location-chat-heading">Location Chat</h3>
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
            if (item.kind === 'event') {
              return (
                <li key={item.id} className="op-location-chat-event">
                  <span
                    className={`op-cockpit-event-dot op-cockpit-event-dot-${eventDot(item.event.event_type)}`}
                    aria-hidden="true"
                  />
                  <span className="op-location-chat-event-copy">{compactEventText(item.event)}</span>
                </li>
              )
            }
            const { message } = item
            const pill = roleLabel(message.author_role)
            return (
              <li key={item.id} className="op-location-chat-message">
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
                {message.body && <p className="op-location-chat-body">{message.body}</p>}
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
      <form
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
        <div className="op-location-chat-compose-row">
          <Form.Control
            type="text"
            className="op-location-chat-input"
            placeholder="Drop a note, handover, or fault..."
            value={text}
            onChange={(event) => setText(event.target.value)}
            disabled={!workstationId || busy}
            aria-label="Location chat message"
          />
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
            aria-label="Add photo"
            disabled={!workstationId || busy}
            onClick={() => fileRef.current?.click()}
          >
            📷
          </Button>
          <Button
            type="submit"
            className="op-location-chat-send"
            disabled={!canSend}
            aria-label="Send message"
          >
            Send
          </Button>
        </div>
      </form>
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