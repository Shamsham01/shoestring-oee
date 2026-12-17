// The production cell owns its location. No duplicate area/site input is needed.
document.addEventListener('DOMContentLoaded', () => {
  const parent = document.querySelector('#id_production_cell')
  if (!parent) return
  const locationFields = ['site', 'cell'].map(name => document.querySelector(`#id_${name}`))
  const syncLocation = () => {
    for (const input of locationFields) {
      if (!input) continue
      const inherited = Boolean(parent.value)
      input.disabled = inherited
      const row = input.closest('.form-row')
      if (row) row.hidden = inherited
    }
  }
  parent.addEventListener('change', syncLocation)
  syncLocation()
})
