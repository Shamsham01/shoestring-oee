import { useEffect, useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useNavigate } from 'react-router-dom'
import { api } from '../api/client'

export const NOTIFICATION_POLL_MS = 60_000

function IconBell() {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" aria-hidden="true" focusable="false">
      <path
        d="M6 16V11a6 6 0 1112 0v5l1.5 2h-15L6 16zM10 20a2 2 0 004 0"
        stroke="currentColor"
        strokeWidth="1.75"
        strokeLinejoin="round"
        strokeLinecap="round"
      />
    </svg>
  )
}

function when(value) {
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return ''
  return date.toLocaleString(undefined, {
    day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
  })
}

/** In-app notifications for every signed-in user. Polls about once a minute. */
export default function NotificationBell() {
  const queryClient = useQueryClient()
  const navigate = useNavigate()
  const [open, setOpen] = useState(false)
  const wrap = useRef(null)
  const query = useQuery({
    queryKey: ['notifications'],
    queryFn: ({ signal }) => api.notifications(signal),
    refetchInterval: NOTIFICATION_POLL_MS,
    refetchIntervalInBackground: false,
  })
  const refresh = () => {
    queryClient.invalidateQueries({ queryKey: ['notifications'] })
    queryClient.invalidateQueries({ queryKey: ['notifications-attention'] })
  }
  const readOne = useMutation({ mutationFn: (id) => api.readNotification(id), onSettled: refresh })
  const readAll = useMutation({ mutationFn: () => api.readAllNotifications(), onSettled: refresh })

  useEffect(() => {
    if (!open) return undefined
    function onDown(event) {
      if (wrap.current && !wrap.current.contains(event.target)) setOpen(false)
    }
    function onKey(event) {
      if (event.key === 'Escape') setOpen(false)
    }
    document.addEventListener('mousedown', onDown)
    window.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('mousedown', onDown)
      window.removeEventListener('keydown', onKey)
    }
  }, [open])

  const unread = query.data?.unread_count ?? 0
  const rows = query.data?.results ?? []

  function choose(row) {
    setOpen(false)
    if (!row.read_at) readOne.mutate(row.id)
    if (row.link) navigate(row.link)
  }

  return (
    <div className="ss-bell" ref={wrap}>
      <button
        type="button"
        className="ss-icon-btn ss-bell-btn"
        aria-haspopup="true"
        aria-expanded={open}
        aria-controls="ss-bell-menu"
        data-testid="notification-bell"
        onClick={() => setOpen((value) => !value)}
      >
        <IconBell />
        <span className="visually-hidden">
          Notifications{unread ? ', ' + unread + ' unread' : ''}
        </span>
        {unread > 0 && (
          <span className="ss-bell-badge" data-testid="notification-badge" aria-hidden="true">
            {unread > 99 ? '99+' : unread}
          </span>
        )}
      </button>
      {open && (
        <div className="ss-bell-menu" id="ss-bell-menu" role="region" aria-label="Notifications">
          <div className="ss-bell-head">
            <strong>Notifications</strong>
            <button
              type="button"
              className="btn btn-link btn-sm p-0"
              disabled={unread === 0 || readAll.isPending}
              onClick={() => readAll.mutate()}
            >
              Mark all read
            </button>
          </div>
          {rows.length === 0 ? (
            <p className="ss-bell-empty">Nothing new.</p>
          ) : (
            <ul className="ss-bell-list" data-testid="notification-list">
              {rows.map((row) => (
                <li key={row.id}>
                  <button
                    type="button"
                    className={'ss-bell-item' + (row.read_at || row.stale_at ? '' : ' is-unread')
                      + (row.resolved_at || row.stale_at ? ' is-resolved' : '')}
                    onClick={() => choose(row)}
                  >
                    <span className="ss-bell-title">{row.title}</span>
                    {row.body && <span className="ss-bell-body">{row.body}</span>}
                    <span className="ss-bell-meta">
                      {when(row.created_at)}
                      {row.escalated && ' · Escalated'}
                      {row.resolved_at && ' · Explained'}
                      {!row.resolved_at && row.stale_at && ' · Closed (older than 48 h)'}
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </div>
  )
}
