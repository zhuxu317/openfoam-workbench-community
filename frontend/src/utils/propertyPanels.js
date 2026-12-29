import { meshStatistics } from './meshStatistics.js'
import { uiText } from '../i18n/index.js'

export const MESH_PROPERTY_NODES = Object.freeze({
  mesh_overview: 'Overview', mesh_method: 'Method', mesh_controls: 'Controls',
  mesh_quality: 'Quality', mesh_validation: 'Validation',
})

export function propertySource(path, context = 'solver', title = 'Related files') {
  return { context, initialPath: path, title }
}

export function boxPropertyGroups(form, selected) {
  if (!form) return []
  const thermal = form.profile === 'buoyantPimpleFoam-v2206'
  const field = (key, label, unit = '', source = '') => ({ key, label, unit, source, editor: key === 'fluid' ? 'text' : 'number' })
  const groups = {
    mesh_controls: [{ title: 'Cell counts', fields: ['nx', 'ny', 'nz'].map((key, i) => ({ ...field(key, `Cells ${'XYZ'[i]}`, 'cells', 'system/blockMeshDict'), step: 1, min: 1 })) }],
    geom_materials: [{ title: 'Material', fields: [field('fluid', 'Fluid name'), ...(thermal ? [
      field('molecularWeight', 'Molecular weight', 'kg/kmol'), field('specificHeat', 'Specific heat', 'J/(kg K)'),
      field('dynamicViscosity', 'Dynamic viscosity', 'Pa s'), field('prandtl', 'Prandtl number'),
    ].map(row => ({ ...row, source: 'constant/thermophysicalProperties' })) : [field('viscosity', 'Kinematic viscosity', 'm²/s', 'constant/transportProperties')])] }],
    solver_controlDict: [{ title: 'Time and output', fields: [
      field('endTime', 'endTime', 's', 'system/controlDict'), field('deltaT', 'deltaT', 's', 'system/controlDict'),
      field('writeInterval', 'writeInterval', 's', 'system/controlDict'),
    ] }],
    ic_defaults: [{ title: 'Initial values', fields: [
      ...['Ux', 'Uy', 'Uz'].map((axis, i) => field(`initialU:${i}`, `Initial ${axis}`, 'm/s', '0/U')),
      field('initialPressure', 'Initial pressure', thermal ? 'Pa' : 'm²/s²', '0/p'),
      ...(thermal ? [field('initialTemperature', 'Initial temperature', 'K', '0/T')] : []),
    ] }],
  }
  return groups[selected === 'ic_overview' ? 'ic_defaults' : selected] || []
}

export function meshAvailability(workflow = {}) {
  const geometry = workflow.geometry || {}
  const present = workflow.caseStatus?.has_mesh === true || Boolean(geometry.mesh_path)
  const pending = geometry.params?.mesh_pending === true
    || geometry.params?.geometry_mesh_evidence?.status === 'stale'
    || ['stale', 'stale_or_pending'].includes(workflow.caseStatus?.mesh_synchronization)
  return {
    present, pending,
    status: !present ? uiText('mesh.notGenerated') : pending ? uiText('mesh.outdated') : uiText('mesh.available'),
    state: !present || pending ? 'warning' : '',
  }
}

export function meshPropertySummary(workflow = {}, preparation = null) {
  const geometry = workflow.geometry || {}, statistics = meshStatistics(workflow)
  const availability = meshAvailability(workflow)
  const evidence = workflow.caseStatus?.mesh_evidence
  const managed = workflow.caseStatus?.managed_mesh
  const checked = managed?.status === 'current' ? managed.check_mesh : geometry.params?.checked_mesh
  const quality = evidence?.check_mesh_log ? {
    strict_full_check_passed: evidence.check_mesh_ok,
    freshness: evidence.freshness,
    source: evidence.check_mesh_log,
    check_mode: evidence.freshness === 'recorded_inputs_current' ? 'checkMesh · saved inputs match' : 'Saved checkMesh log · input binding unverified',
    issues: evidence.findings || [],
    metrics: { n_failed_checks: evidence.failed_checks, max_non_ortho: evidence.max_non_orthogonality,
      max_skewness: evidence.max_skewness },
  } : checked?.mesh_ok != null && availability.present && !availability.pending ? {
    check_mode: checked.mesh_ok ? 'checkMesh · Mesh OK' : 'checkMesh · Failed',
    metrics: checked,
  } : geometry.params?.mesh_quality || null
  const studioMesh = geometry.params?.source === 'geometry-studio'
  const prepared = studioMesh ? geometry.params?.geometry_mesh_evidence?.status === 'current'
    : preparation?.status === 'native_generated'
  const source = studioMesh ? '' : String(geometry.mesh_kind || '').toLowerCase().includes('snappy')
    ? 'system/snappyHexMeshDict' : String(geometry.mesh_kind || '').toLowerCase() === 'blockmesh'
      ? 'system/blockMeshDict' : ''
  return {
    ...availability, source,
    method: geometry.mesh_kind || null,
    cells: availability.present ? statistics.cells : null,
    points: availability.present ? statistics.nodes : null,
    domain: geometry.domain || null,
    needsPreparation: !prepared && (studioMesh || Boolean(preparation?.status)),
    preparation: studioMesh ? prepared ? uiText('mesh.preparedInTask') : uiText('mesh.previewRequired')
      : prepared ? uiText('mesh.prepared')
      : preparation?.status ? uiText('mesh.needsUpdate') : uiText('mesh.notChecked'),
    quality,
    checks: quality ? [
      { label: 'Failed checks', value: quality.metrics?.n_failed_checks ?? null },
      { label: 'Max non-orthogonality', value: quality.metrics?.max_non_ortho ?? null, unit: '°' },
      { label: 'Max skewness', value: quality.metrics?.max_skewness ?? null },
      { label: 'Strict geometry audit', value: quality.strict_full_check_passed == null ? null : quality.strict_full_check_passed ? 'Passed' : 'Failed' },
      { label: 'Engineering gate', value: quality.engineering_gate_passed == null ? null : quality.engineering_gate_passed ? 'Passed' : 'Failed' },
    ] : [],
  }
}

// Presentation of entries already owned by solver_sources; native patching and
// validation stay in that service. Unknown source content is never regenerated.
export const NATIVE_PROPERTY_FIELDS = Object.freeze({
  controlDict: [
    { key: 'start_from', label: 'startFrom', editor: 'select', options: ['firstTime', 'latestTime', 'startTime'], group: 'Time' },
    { key: 'start_time', label: 'startTime', editor: 'number', group: 'Time', time: true },
    { key: 'end_time', label: 'endTime', editor: 'number', group: 'Time', time: true },
    { key: 'delta_t', label: 'deltaT', editor: 'number', group: 'Time', time: true },
    { key: 'write_control', label: 'writeControl', editor: 'select', options: ['timeStep', 'runTime', 'adjustable', 'adjustableRunTime', 'cpuTime'], group: 'Output' },
    { key: 'write_interval', label: 'writeInterval', editor: 'number', group: 'Output' },
    { key: 'write_format', label: 'writeFormat', editor: 'select', options: ['binary', 'ascii'], group: 'Output' },
    { key: 'purge_write', label: 'purgeWrite', editor: 'number', min: 0, group: 'Output' },
    { key: 'adjust_time_step', label: 'adjustTimeStep', editor: 'boolean', group: 'Adaptive time step' },
    { key: 'max_co', label: 'maxCo', editor: 'number', group: 'Adaptive time step' },
    { key: 'max_di', label: 'maxDi', editor: 'number', application: 'fireFoam', group: 'Adaptive time step' },
    { key: 'max_delta_t', label: 'maxDeltaT', editor: 'number', group: 'Adaptive time step', time: true },
  ],
  fvSchemes: [
    { key: 'ddt', label: 'ddtSchemes default', editor: 'text', group: 'Time discretization' },
    { key: 'grad', label: 'gradSchemes default', editor: 'text', group: 'Spatial discretization' },
    { key: 'div_default', label: 'divSchemes default', editor: 'text', group: 'Spatial discretization' },
    { key: 'div_phi_U', label: 'div(phi,U)', editor: 'text', group: 'Spatial discretization' },
    { key: 'div_phi_k', label: 'div(phi,k)', editor: 'text', group: 'Spatial discretization' },
    { key: 'laplacian', label: 'laplacianSchemes default', editor: 'text', group: 'Spatial discretization' },
    { key: 'interp', label: 'interpolationSchemes default', editor: 'text', group: 'Spatial discretization' },
    { key: 'snGrad', label: 'snGradSchemes default', editor: 'text', group: 'Spatial discretization' },
  ],
  fvSolution: [
    { key: 'solver_p_rgh', label: 'p_rgh solver', editor: 'text', group: 'Linear solvers' },
    { key: 'tol_p_rgh', label: 'p_rgh tolerance', editor: 'number', group: 'Linear solvers' },
    { key: 'solver_U', label: 'U solver', editor: 'text', group: 'Linear solvers' },
    { key: 'tol_U', label: 'U tolerance', editor: 'number', group: 'Linear solvers' },
    { key: 'nNonOrthoCorr', label: 'nNonOrthoCorr', editor: 'number', min: 0, step: 1, group: 'Algorithm' },
    { key: 'nCorrectors', label: 'nCorrectors', editor: 'number', min: 0, step: 1, group: 'Algorithm' },
  ],
})

export function nativePropertyGroups(name, values = {}) {
  const groups = new Map()
  for (const field of NATIVE_PROPERTY_FIELDS[name] || []) {
    if (field.application && field.application !== values.application) continue
    const unit = field.time ? values.application === 'simpleFoam' ? 'iterations' : 's'
      : field.key === 'write_interval' && name === 'controlDict'
        ? ['runTime', 'adjustableRunTime', 'adjustable'].includes(values.write_control) ? 's'
          : values.write_control === 'cpuTime' ? 'CPU s' : 'steps' : ''
    if (!groups.has(field.group)) groups.set(field.group, [])
    groups.get(field.group).push({ ...field, unit, source: `system/${name}` })
  }
  return [...groups].map(([title, fields]) => ({ title, fields }))
}

/** Resolve only fields represented by the native controlDict form. */
export function controlDraftReview(savedBase, formBase, draft, disk) {
  return nativePropertyGroups('controlDict', draft).flatMap(group => group.fields).flatMap(({ key, label }) => {
    if (!Object.hasOwn(disk, key) || Object.is(disk[key], savedBase[key])) return []
    const local = draft[key], saved = disk[key]
    return [{ key, label, local, saved,
      conflict: !Object.is(local, formBase[key]) && !Object.is(local, saved) }]
  })
}
