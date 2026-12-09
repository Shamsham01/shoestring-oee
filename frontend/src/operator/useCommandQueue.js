import { useCallback, useEffect, useRef, useState } from 'react'
import { api } from '../api/client'
import { clock } from './clock'
import {
  createCommand,
  dropCommand,
  failureKind,
  loadQueue,
  operatorMessage,
  reconcileQueue,
  rememberCommand,
  resetInflight,
  saveQueue,
  sendCommand,
  waitingError,
} from './queue'

export { resetInflight }

export function useCommandQueue({ username, onSessionEnd, onRefresh, onSuccess }) {
  const storage = localStorage
  const [items, setItems] = useState(() => loadQueue(storage))
  const [busyKey, setBusyKey] = useState(null)
  const [warning, setWarning] = useState('')
  const [notice, setNotice] = useState(null)
  const callbacks = useRef({ onSessionEnd, onRefresh, onSuccess })
  callbacks.current = { onSessionEnd, onRefresh, onSuccess }

  const publish = useCallback(() => {
    setItems(loadQueue(storage))
  }, [storage])

  const deliver = useCallback(async (command) => {
    setBusyKey(command.key)
    setNotice(null)
    try {
      const result = await sendCommand(command, (item) => api.command(item))
      dropCommand(storage, command.key)
      publish()
      callbacks.current.onSuccess?.(result)
      return { ok: true, result, command }
    } catch (error) {
      const kind = failureKind(error)
      if (kind !== 'retry' && kind !== 'session') dropCommand(storage, command.key)
      publish()
      if (kind === 'session') callbacks.current.onSessionEnd?.()
      if (kind === 'refresh') callbacks.current.onRefresh?.()
      const message = operatorMessage(error)
      setNotice({ message, kind })
      return { ok: false, error, kind, command, message }
    } finally {
      setBusyKey(null)
    }
  }, [publish, storage])

  useEffect(() => {
    if (!username) return undefined
    const stored = loadQueue(storage)
    const { keep, discarded } = reconcileQueue(stored, username)
    if (discarded.length) {
      saveQueue(storage, keep)
      setWarning(discarded.length === 1
        ? 'Signed in as someone else. 1 unsent action was dropped and was not sent.'
        : `Signed in as someone else. ${discarded.length} unsent actions were dropped and were not sent.`)
    }
    setItems(keep)
    let cancelled = false
    ;(async () => {
      for (const command of keep) {
        if (cancelled) return
        const outcome = await deliver(command)
        if (!outcome.ok) return
      }
    })()
    return () => { cancelled = true }
    // Flush once when the signed-in person changes. deliver is stable for a given storage.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [username])

  async function perform(path, fields, occurredAt) {
    if (!username) {
      const message = 'Sign in again to send this action.'
      setNotice({ message, kind: 'session' })
      return { ok: false, kind: 'session', message }
    }
    if (loadQueue(storage).some((item) => item.username === username)) {
      const error = waitingError()
      setNotice({ message: error.message, kind: 'waiting' })
      return { ok: false, kind: 'waiting', error, message: error.message }
    }
    const command = createCommand({
      username, path, fields, occurredAt, now: () => clock.now(), newKey: () => clock.key(),
    })
    rememberCommand(storage, command)
    publish()
    return deliver(command)
  }

  async function retryAll() {
    const pending = loadQueue(storage).filter((item) => item.username === username)
    let outcome = { ok: true }
    for (const command of pending) {
      outcome = await deliver(command)
      if (!outcome.ok) return outcome
    }
    return outcome
  }

  return { items, busyKey, warning, notice, perform, retryAll, setNotice }
}
