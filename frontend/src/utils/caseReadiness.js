export function caseReadiness(saved, dirty, connectionError = '') {
  const status = saved?.case_status || {}
  const check = dirty && status.inspection_status === 'current' ? 'saved-inputs-only' : status.inspection_status || 'not_checked'
  return {
    stage: status.preparation_stage || 'unverified',
    saved: dirty ? 'Unsaved changes' : saved ? 'Saved inputs' : 'State unavailable',
    mesh: dirty && status.has_mesh ? 'Mesh consistency unverified (draft)' : ({
      absent: 'No mesh', stale_or_pending: 'Mesh needs review', configuration_conflict: 'Mesh/configuration conflict',
      unknown: status.has_mesh ? 'Mesh consistency unverified' : 'No mesh evidence',
      consistent: 'Mesh matches recorded inputs',
      recorded_inputs_current: 'Disk inputs match validation record',
    }[status.mesh_synchronization] || 'Mesh consistency unverified'),
    check, result: check === 'current' ? ({ blocked: 'Blocked', needs_preparation: 'Preparation needed',
      needs_review: 'Review needed', static_checks_clear: 'Static checks clear' }[status.inspection_result?.status] || '') : '',
    connectionError, next: status.next_action || { node: 'geom_params', label: 'Review Geometry' },
    blocker: status.primary_blocker,
  }
}

export function findingDestination(finding) {
  if (finding.location?.node) return finding.location.node
  const id = finding.id || ''
  if (id.startsWith('rans-input:')) {
    if (/backward_step|unsupported_step_geometry/.test(id)) return 'geom_params'
    if (/outlet_pressure/.test(id)) return 'bc_outlet'
    if (/inlet_/.test(id)) return 'bc_inlet'
    if (/initial_/.test(id)) return 'ic_defaults'
    if (/kinematic_viscosity|intent.fluid/.test(id)) return 'geom_materials'
    return 'solver_select'
  }
  if (/sprinkler|suppression/.test(id)) return 'geom_sprinklers'
  if (/ignitor|parent-patch/.test(id)) return 'geom_ignitors'
  if (/bounds|mesh/.test(id)) return 'mesh_overview'
  if (/field-patch|empty-patch/.test(id)) return 'bc_overview'
  if (/missing-fields/.test(id)) return 'ic_defaults'
  return 'solver_select'
}
