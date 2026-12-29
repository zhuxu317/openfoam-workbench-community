export const settingLabels = { 'mesh.cells_x': 'Cells X', 'mesh.cells_y': 'Cells Y', 'mesh.cells_z': 'Cells Z',
  'solver.delta_t': 'Time step', 'solver.end_time': 'End time', 'solver.write_interval': 'Write interval' }

export function settingValue(configuration, key) {
  if (key.startsWith('mesh.')) return configuration.parameters?.mesh_cells?.value?.['xyz'.indexOf(key.at(-1))]
  const name = key.split('.')[1]
  if (name === 'write_interval' && configuration.field_output?.enabled) return configuration.field_output.interval_steps
  return configuration.parameters?.[name]?.value
}
export function settingsAdvice(request) {
  const proposal = request.proposal
  const choices = (proposal?.changes || []).map(change =>
    `${settingLabels[change.key]}: ${change.before} ${change.unit} → ${change.after} ${change.unit}. ${change.reason}`)
  return [proposal?.advice || 'The exact suggestion request is prepared.', ...choices,
    'Advice only; no settings were saved. Discuss your choice in Codex chat and explicitly confirm its exact changes before application.',
    request.draft_dirty || request.source_dirty ? 'Unsaved edits were captured. Preserve/review them and select the target again before requesting application.' : '',
    `Exact request: ${request.suggestion_request_id}; Case: ${request.case_id}; base revision: ${request.base_revision}.`,
  ].filter(Boolean).join('\n\n')
}
export async function draftHash(text) {
  const bytes = new TextEncoder().encode(text)
  return [...new Uint8Array(await crypto.subtle.digest('SHA-256', bytes))].map(byte => byte.toString(16).padStart(2, '0')).join('')
}
