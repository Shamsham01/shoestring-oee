import { andonViewPath } from './paths'
import { useEffect, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '../api/client'
import ErrorAlert from '../components/ErrorAlert'
import { copyText } from '../lib/clipboard'
import { MAX_CARDS_PER_PAGE, MIN_CARDS_PER_PAGE } from './gridLayout'

const DEFAULT_OPTIONS = {
  show_oee_breakdown: true,
  show_eta: true,
  show_downtime_timer: true,
  show_kiosk_clock: true,
  cards_per_page: 6,
}

const DEMO_FLAGS = {
  show_reason_needed: 'Missing downtime reason alert',
  show_loss_ticker: 'Today’s top losses ticker',
  show_shift_target: 'Shift target vs actual',
  rotate_tv_pages: 'Rotate TV pages',
  page_cells: 'Cell grid',
  page_oee: 'Hourly shift OEE',
  page_pareto: 'Today’s loss Paretos',
}
const DEMO_DEFAULTS = {
  ...Object.fromEntries(Object.keys(DEMO_FLAGS).map((key) => [key, true])),
  cells_dwell: 15,
  oee_dwell: 15,
  pareto_dwell: 15,
}
const LEGACY_DEMO = {
  ...DEMO_DEFAULTS, show_reason_needed: false, show_loss_ticker: false, show_shift_target: false, rotate_tv_pages: false,
}

const PER_PAGE_PRESETS = [4, 6, 8, 12]

const EMPTY_FORM = {
  id: null,
  name: '',
  description: '',
  scope_type: 'SITE',
  department: '',
  zone: '',
  workstation_ids: [],
  scope_department_ids: [],
  scope_zone_ids: [],
  layout_mode: 'SUMMARY_AND_GRID',
  theme: 'dark',
  rotate_seconds: 0,
  refresh_seconds: 10,
  display_options: { ...DEFAULT_OPTIONS, ...DEMO_DEFAULTS },
  is_default: false,
}

const SINGLE_SCOPES = ['DEPARTMENT', 'ZONE']

function toggleId(list, id, on) {
  const next = new Set(list)
  if (on) next.add(id)
  else next.delete(id)
  return [...next]
}

export default function ViewBuilder({ open, onClose, initial, canWrite }) {
  const client = useQueryClient()
  const [form, setForm] = useState(EMPTY_FORM)
  const [copyNote, setCopyNote] = useState('')
  const [scopeError, setScopeError] = useState('')
  const [customPerPage, setCustomPerPage] = useState(false)
  const tree = useQuery({
    queryKey: ['andon-organisation-tree'],
    queryFn: ({ signal }) => api.organisationTree({}, signal),
    enabled: open,
  })
  const stations = useQuery({
    queryKey: ['andon-stations'],
    queryFn: ({ signal }) => api.stations({ page_size: 200 }, signal),
    enabled: open,
  })
  useEffect(() => {
    if (!open) return
    setScopeError('')
    if (initial) {
      // Older single department / zone views open in the multi-select scope with that
      // one item ticked, so they can be widened without re-creating the view.
      const legacyDepartment = initial.scope_type === 'DEPARTMENT' && initial.department?.id
      const legacyZone = initial.scope_type === 'ZONE' && initial.zone?.id
      const multi = SINGLE_SCOPES.includes(initial.scope_type) || initial.scope_type === 'SELECTION'
      setForm({
        ...EMPTY_FORM,
        ...initial,
        scope_type: multi ? 'SELECTION' : (initial.scope_type || 'SITE'),
        department: initial.department?.id || '',
        zone: initial.zone?.id || '',
        workstation_ids: initial.workstation_ids || [],
        scope_department_ids: legacyDepartment
          ? [initial.department.id]
          : (initial.scope_department_ids || []),
        scope_zone_ids: legacyZone ? [initial.zone.id] : (initial.scope_zone_ids || []),
        display_options: { ...DEFAULT_OPTIONS, ...LEGACY_DEMO, ...(initial.display_options || {}) },
      })
      const perPage = Number(initial.display_options?.cards_per_page ?? DEFAULT_OPTIONS.cards_per_page)
      setCustomPerPage(!PER_PAGE_PRESETS.includes(perPage))
    } else {
      setForm(EMPTY_FORM)
      setCustomPerPage(false)
    }
    setCopyNote('')
  }, [open, initial])
  const save = useMutation({
    mutationFn: (body) => (form.id
      ? api.updateAndonView(form.id, body)
      : api.createAndonView(body)),
    onSuccess: () => {
      client.invalidateQueries({ queryKey: ['andon-views'] })
      client.invalidateQueries({ queryKey: ['andon-live'] })
      onClose()
    },
  })
  if (!open) return null
  const stationRows = stations.data?.results || []
  const departments = (tree.data?.departments || []).map((row) => ({
    id: row.id,
    name: row.name,
    areas: row.areas || [],
  }))
  const unassignedAreas = tree.data?.unassigned_areas || []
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
    const selection = form.scope_type === 'SELECTION'
    if (selection && form.scope_department_ids.length === 0 && form.scope_zone_ids.length === 0) {
      setScopeError('Tick at least one department or zone.')
      return
    }
    setScopeError('')
    const perPage = Math.min(MAX_CARDS_PER_PAGE, Math.max(
      MIN_CARDS_PER_PAGE, Math.round(Number(form.display_options.cards_per_page)) || 6,
    ))
    const body = {
      name: form.name.trim(),
      description: form.description,
      scope_type: form.scope_type,
      layout_mode: form.layout_mode,
      theme: form.theme,
      rotate_seconds: Number(form.rotate_seconds) || 0,
      refresh_seconds: Number(form.refresh_seconds) || 10,
      display_options: { ...form.display_options, cards_per_page: perPage },
      is_default: form.is_default,
      department: null,
      zone: null,
      workstation_ids: form.scope_type === 'WORKSTATIONS' ? form.workstation_ids : [],
      scope_department_ids: selection ? form.scope_department_ids : [],
      scope_zone_ids: selection ? form.scope_zone_ids : [],
    }
    save.mutate(body)
  }
  async function copyKioskUrl() {
    const slug = form.slug || initial?.slug
    if (!slug) return
    const url = window.location.origin + andonViewPath(slug) + '?kiosk=1'
    if (await copyText(url)) {
      setCopyNote('Kiosk URL copied')
    } else {
      // Copying is blocked; show the URL so it can be copied by hand.
      setCopyNote(url)
    }
  }
  const perPageValue = Number(form.display_options.cards_per_page ?? DEFAULT_OPTIONS.cards_per_page)
  const perPageChoice = !customPerPage && PER_PAGE_PRESETS.includes(perPageValue)
    ? String(perPageValue)
    : 'custom'
  const savedSlug = form.slug || initial?.slug
  const kioskPath = savedSlug ? andonViewPath(savedSlug) + '?kiosk=1' : ''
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
            <select value={form.scope_type} disabled={!canWrite} data-testid="andon-scope-type"
              onChange={(e) => { patch('scope_type', e.target.value); setScopeError('') }}>
              <option value="SITE">Whole site</option>
              <option value="SELECTION">Departments and/or zones</option>
              <option value="WORKSTATIONS">Selected workstations</option>
            </select>
          </label>
          {form.scope_type === 'SELECTION' && (
            <fieldset className="andon-field andon-scope-picker" data-testid="andon-scope-picker">
              <legend>Departments and zones</legend>
              <p className="andon-hint">
                Tick whole departments, single zones, or both. A screen shows every
                workstation in the ticked departments and zones.
              </p>
              {tree.isLoading && <p className="andon-hint">Loading departments and zones…</p>}
              {tree.error && <ErrorAlert error={tree.error} />}
              {departments.map((department) => (
                <div key={department.id} className="andon-scope-group">
                  <label className="andon-scope-dept">
                    <input
                      type="checkbox"
                      disabled={!canWrite}
                      checked={form.scope_department_ids.includes(department.id)}
                      onChange={(e) => patch('scope_department_ids', toggleId(
                        form.scope_department_ids, department.id, e.target.checked,
                      ))}
                    />
                    <strong>{department.name}</strong>
                    <span className="andon-hint">whole department</span>
                  </label>
                  {department.areas.map((area) => (
                    <label key={area.id} className="andon-scope-zone">
                      <input
                        type="checkbox"
                        disabled={!canWrite}
                        checked={form.scope_zone_ids.includes(area.id)}
                        onChange={(e) => patch('scope_zone_ids', toggleId(
                          form.scope_zone_ids, area.id, e.target.checked,
                        ))}
                      />
                      {area.name}
                    </label>
                  ))}
                </div>
              ))}
              {unassignedAreas.length > 0 && (
                <div className="andon-scope-group">
                  <span className="andon-hint">Zones without a department</span>
                  {unassignedAreas.map((area) => (
                    <label key={area.id} className="andon-scope-zone">
                      <input
                        type="checkbox"
                        disabled={!canWrite}
                        checked={form.scope_zone_ids.includes(area.id)}
                        onChange={(e) => patch('scope_zone_ids', toggleId(
                          form.scope_zone_ids, area.id, e.target.checked,
                        ))}
                      />
                      {area.name}
                    </label>
                  ))}
                </div>
              )}
              {scopeError && <p className="andon-error" role="alert">{scopeError}</p>}
            </fieldset>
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
                    onChange={(e) => patch('workstation_ids', toggleId(
                      form.workstation_ids, row.id, e.target.checked,
                    ))}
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
          {(form.layout_mode === 'FOCUS_CAROUSEL' || form.display_options.rotate_tv_pages) && (
            <>
              <label className="andon-field">
                Locations per carousel page
                <select
                  value={perPageChoice}
                  disabled={!canWrite}
                  data-testid="andon-per-page"
                  onChange={(e) => {
                    if (e.target.value === 'custom') {
                      setCustomPerPage(true)
                    } else {
                      setCustomPerPage(false)
                      patchOption('cards_per_page', Number(e.target.value))
                    }
                  }}
                >
                  {PER_PAGE_PRESETS.map((value) => (
                    <option key={value} value={String(value)}>{value}</option>
                  ))}
                  <option value="custom">Custom…</option>
                </select>
              </label>
              {perPageChoice === 'custom' && (
                <label className="andon-field">
                  Custom locations per page ({MIN_CARDS_PER_PAGE}–{MAX_CARDS_PER_PAGE})
                  <input
                    type="number"
                    min={MIN_CARDS_PER_PAGE}
                    max={MAX_CARDS_PER_PAGE}
                    step="1"
                    disabled={!canWrite}
                    data-testid="andon-per-page-custom"
                    value={form.display_options.cards_per_page ?? ''}
                    onChange={(e) => patchOption('cards_per_page', e.target.value)}
                  />
                </label>
              )}
            </>
          )}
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
          <fieldset className="andon-field andon-checkboxes">
            <legend>TV demo features</legend>
            {Object.entries(DEMO_FLAGS).filter(([key]) => (
              !key.startsWith('page_') || form.display_options.rotate_tv_pages
            )).map(([key, label]) => (
              <label key={key}>
                <input type="checkbox" disabled={!canWrite} checked={Boolean(form.display_options[key])}
                  onChange={(event) => patchOption(key, event.target.checked)} />
                {label}
                {key.startsWith('page_') && form.display_options[key] && (
                  <>
                    <span>Dwell (seconds)</span>
                    <input aria-label={`${label} dwell (seconds)`} type="number" min="5" max="120"
                      disabled={!canWrite}
                      value={form.display_options[`${key.slice(5)}_dwell`]}
                      onChange={(event) => patchOption(`${key.slice(5)}_dwell`, event.target.value)} />
                  </>
                )}
              </label>
            ))}
          </fieldset>
          <label className="andon-field">
            <input type="checkbox" disabled={!canWrite} checked={form.is_default}
              onChange={(e) => patch('is_default', e.target.checked)} />
            Default view for this site
          </label>
          {kioskPath && (
            <p className="andon-hint" data-testid="andon-kiosk-path">
              Kiosk URL for a dedicated screen: <code>{kioskPath}</code>
            </p>
          )}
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
