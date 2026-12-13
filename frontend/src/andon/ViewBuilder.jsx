import { useEffect, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '../api/client'
import ErrorAlert from '../components/ErrorAlert'
import { copyText } from '../lib/clipboard'

const DEFAULT_OPTIONS = {
  show_oee_breakdown: true,
  show_eta: true,
  show_downtime_timer: true,
  show_kiosk_clock: true,
  cards_per_page: 6,
}

const EMPTY_FORM = {
  id: null,
  name: '',
  description: '',
  scope_type: 'SITE',
  department: '',
  zone: '',
  workstation_ids: [],
  layout_mode: 'SUMMARY_AND_GRID',
  theme: 'dark',
  rotate_seconds: 0,
  refresh_seconds: 10,
  display_options: DEFAULT_OPTIONS,
  is_default: false,
}

export default function ViewBuilder({ open, onClose, initial, canWrite }) {
  const client = useQueryClient()
  const [form, setForm] = useState(EMPTY_FORM)
  const [copyNote, setCopyNote] = useState('')
  const departments = useQuery({
    queryKey: ['andon-departments'],
    queryFn: ({ signal }) => api.departments({}, signal),
    enabled: open,
  })
  const areas = useQuery({
    queryKey: ['andon-areas'],
    queryFn: ({ signal }) => api.areas({}, signal),
    enabled: open,
  })
  const stations = useQuery({
    queryKey: ['andon-stations'],
    queryFn: ({ signal }) => api.stations({ page_size: 200 }, signal),
    enabled: open,
  })
  useEffect(() => {
    if (!open) return
    if (initial) {
      setForm({
        ...EMPTY_FORM,
        ...initial,
        department: initial.department?.id || '',
        zone: initial.zone?.id || '',
        workstation_ids: initial.workstation_ids || [],
        display_options: { ...DEFAULT_OPTIONS, ...(initial.display_options || {}) },
      })
    } else {
      setForm(EMPTY_FORM)
    }
    setCopyNote('')
  }, [open, initial])
  const save = useMutation({
    mutationFn: (body) => (form.id
      ? api.updateAndonView(form.id, body)
      : api.createAndonView(body)),
    onSuccess: () => {
      client.invalidateQueries({ queryKey: ['andon-views'] })
      onClose()
    },
  })
  if (!open) return null
  const stationRows = stations.data?.results || []
  function patch(field, value) {
    setForm((prev) => ({ ...prev, [field]: value }))
  }
  function patchOption(key, value) {
    setForm((prev) => ({
      ...prev,
      display_options: { ...prev.display_options, [key]: value },
    }))
  }
  function submit(event) {
    event.preventDefault()
    if (!canWrite) return
    const body = {
      name: form.name.trim(),
      description: form.description,
      scope_type: form.scope_type,
      layout_mode: form.layout_mode,
      theme: form.theme,
      rotate_seconds: Number(form.rotate_seconds) || 0,
      refresh_seconds: Number(form.refresh_seconds) || 10,
      display_options: form.display_options,
      is_default: form.is_default,
      department: form.scope_type === 'DEPARTMENT' ? form.department : null,
      zone: form.scope_type === 'ZONE' ? form.zone : null,
      workstation_ids: form.scope_type === 'WORKSTATIONS' ? form.workstation_ids : [],
    }
    save.mutate(body)
  }
  async function copyKioskUrl() {
    const slug = form.slug || initial?.slug
    if (!slug) return
    const url = `${window.location.origin}/tv/${slug}?kiosk=1`
    if (await copyText(url)) {
      setCopyNote('Kiosk URL copied')
    } else {
      // Copying is blocked; show the URL so it can be copied by hand.
      setCopyNote(url)
    }
  }
  return (
    <div className="andon-drawer-backdrop" role="presentation" onClick={onClose}>
      <div
        className="andon-drawer"
        role="dialog"
        aria-labelledby="andon-builder-title"
        onClick={(event) => event.stopPropagation()}
      >
        <form onSubmit={submit}>
          <header className="andon-drawer-head">
            <h2 id="andon-builder-title">{form.id ? 'Edit view' : 'New Andon view'}</h2>
            <button type="button" className="andon-drawer-close" onClick={onClose}>Close</button>
          </header>
          {!canWrite && <p>Sign in as a supervisor to change saved views.</p>}
          <label className="andon-field">
            Name
            <input value={form.name} required disabled={!canWrite}
              onChange={(e) => patch('name', e.target.value)} />
          </label>
          <label className="andon-field">
            Description
            <input value={form.description} disabled={!canWrite}
              onChange={(e) => patch('description', e.target.value)} />
          </label>
          <label className="andon-field">
            Scope
            <select value={form.scope_type} disabled={!canWrite}
              onChange={(e) => patch('scope_type', e.target.value)}>
              <option value="SITE">Site</option>
              <option value="DEPARTMENT">Department</option>
              <option value="ZONE">Zone</option>
              <option value="WORKSTATIONS">Workstations</option>
            </select>
          </label>
          {form.scope_type === 'DEPARTMENT' && (
            <label className="andon-field">
              Department
              <select value={form.department} disabled={!canWrite}
                onChange={(e) => patch('department', e.target.value)}>
                <option value="">Choose…</option>
                {(departments.data?.results || []).map((row) => (
                  <option key={row.id} value={row.id}>{row.name}</option>
                ))}
              </select>
            </label>
          )}
          {form.scope_type === 'ZONE' && (
            <label className="andon-field">
              Zone
              <select value={form.zone} disabled={!canWrite}
                onChange={(e) => patch('zone', e.target.value)}>
                <option value="">Choose…</option>
                {(areas.data?.results || []).map((row) => (
                  <option key={row.id} value={row.id}>{row.name}</option>
                ))}
              </select>
            </label>
          )}
          {form.scope_type === 'WORKSTATIONS' && (
            <fieldset className="andon-field andon-checkboxes">
              <legend>Workstations</legend>
              {stationRows.map((row) => (
                <label key={row.id}>
                  <input
                    type="checkbox"
                    disabled={!canWrite}
                    checked={form.workstation_ids.includes(row.id)}
                    onChange={(e) => {
                      const next = new Set(form.workstation_ids)
                      if (e.target.checked) next.add(row.id)
                      else next.delete(row.id)
                      patch('workstation_ids', [...next])
                    }}
                  />
                  {row.name} ({row.code})
                </label>
              ))}
            </fieldset>
          )}
          <label className="andon-field">
            Layout
            <select value={form.layout_mode} disabled={!canWrite}
              onChange={(e) => patch('layout_mode', e.target.value)}>
              <option value="SUMMARY_AND_GRID">Summary + grid</option>
              <option value="GRID">Grid only</option>
              <option value="FOCUS_CAROUSEL">Focus carousel</option>
            </select>
          </label>
          <label className="andon-field">
            Theme
            <select value={form.theme} disabled={!canWrite}
              onChange={(e) => patch('theme', e.target.value)}>
              <option value="dark">Dark</option>
              <option value="light">Light</option>
            </select>
          </label>
          <label className="andon-field">
            Rotation (seconds, 0 = off)
            <input type="number" min="0" value={form.rotate_seconds} disabled={!canWrite}
              onChange={(e) => patch('rotate_seconds', e.target.value)} />
          </label>
          <label className="andon-field">
            Refresh (seconds)
            <input type="number" min="5" max="120" value={form.refresh_seconds} disabled={!canWrite}
              onChange={(e) => patch('refresh_seconds', e.target.value)} />
          </label>
          <fieldset className="andon-field andon-checkboxes">
            <legend>Display</legend>
            {Object.keys(DEFAULT_OPTIONS).filter((k) => k !== 'cards_per_page').map((key) => (
              <label key={key}>
                <input
                  type="checkbox"
                  disabled={!canWrite}
                  checked={Boolean(form.display_options[key])}
                  onChange={(e) => patchOption(key, e.target.checked)}
                />
                {key.replaceAll('_', ' ')}
              </label>
            ))}
          </fieldset>
          <label className="andon-field">
            <input type="checkbox" disabled={!canWrite} checked={form.is_default}
              onChange={(e) => patch('is_default', e.target.checked)} />
            Default view for this site
          </label>
          {save.error && <ErrorAlert error={save.error} />}
          <footer className="andon-drawer-foot">
            {form.slug && (
              <button type="button" onClick={copyKioskUrl}>Copy kiosk URL</button>
            )}
            {copyNote && <span className="andon-copy-note">{copyNote}</span>}
            {canWrite && (
              <button type="submit" className="andon-primary" disabled={save.isPending}>
                {form.id ? 'Save changes' : 'Create view'}
              </button>
            )}
          </footer>
        </form>
      </div>
    </div>
  )
}