// Keep internal classification fields out of the workflow. The server derives them
// regardless of JavaScript, including for crafted submissions.
document.addEventListener('DOMContentLoaded', () => {
  const type = document.getElementById('id_reason_type');
  const visibility = document.getElementById('id_operator_selectable');
  const outcomes = document.querySelector('.form-row.field-applies_to');
  if (!type || !visibility) return;
  let visibilityEdited = false;
  visibility.addEventListener('change', () => { visibilityEdited = true; });
  const initialType = type.value;
  const isAdd = document.getElementById('django-admin-form-add-constants')?.hasAttribute('data-model-name');
  function sync(changed) {
    const legacy = type.value.startsWith('LEGACY_');
    const quality = ['SCRAP', 'REWORK'].includes(type.value);
    if (outcomes) {
      outcomes.style.display = quality ? '' : 'none';
      // Old outcomes are irrelevant when switching between quality reason types.
      if (changed && type.value !== initialType) {
        outcomes.querySelectorAll('input[type=checkbox]').forEach(input => { input.checked = false; });
      }
    }
    visibility.disabled = legacy;
    if (legacy) visibility.checked = false;
    else if (changed && isAdd && !visibilityEdited) {
      visibility.checked = type.value !== 'PLANNED_NON_PRODUCTION';
    }
  }
  sync(false);
  type.addEventListener('change', () => sync(true));
});
