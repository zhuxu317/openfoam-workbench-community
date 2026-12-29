export type CaseStatusTone = 'ready' | 'warning' | 'missing' | 'unknown'

export interface CaseStatusItem {
  key: 'geometry' | 'mesh' | 'boundary' | 'initial' | 'validation' | 'results'
  label: string
  description: string
  tone: CaseStatusTone
  node: string
}


export function deriveCaseStatus(workflow: Record<string, unknown> | undefined): CaseStatusItem[] {
  const state = workflow || {}
  const geometry = objectValue(state.geometry)
  const caseStatus = objectValue(state.caseStatus)
  const geometryParams = objectValue(geometry.params)
  const patches = arrayValue(geometry.patches).map(String)
  const labels = arrayValue(state.labels)
  const overrides = arrayValue(state.bcOverrides)
  const assignedPatches = new Set(
    [...labels, ...overrides]
      .map((entry) => objectValue(entry).patch)
      .filter((value): value is string => typeof value === 'string' && value.length > 0),
  )
  const initial = objectValue(state.initial)
  const configuredInitialCount = arrayValue(initial.uniform_defaults).length
    + arrayValue(initial.regions).length
  const initialFieldCount = finiteNumber(caseStatus.n_initial_fields)
  const cells = finiteNumber(geometry.tets) || finiteNumber(caseStatus.mesh_cells)
  const hasMesh = Boolean(caseStatus.has_mesh) || cells > 0
  const meshPending = Boolean(geometryParams.mesh_pending)
  const validation = objectValue(caseStatus.validation)
  const validationState = String(validation.status || 'not_validated')
  const hasResults = Boolean(caseStatus.has_results)
  const snapshots = finiteNumber(caseStatus.n_vtk_snapshots)
  const hasGeometry = Boolean(caseStatus.has_geometry)
    || cells > 0
    || typeof geometryParams.source === 'string'
  const meshPatches = hasMesh ? patches : []

  return [
    {
      key: 'geometry',
      label: 'Geometry',
      description: hasGeometry
        ? `${String(geometryParams.source || geometry.mesh_kind || 'configured')}`
        : 'Not configured',
      tone: hasGeometry ? 'ready' : 'missing',
      node: 'geom_params',
    },
    {
      key: 'mesh',
      label: 'Mesh',
      description: meshPending
        ? 'Stale · regenerate required'
        : hasMesh
          ? `${formatInteger(cells)} cells · ready`
          : 'Not generated',
      tone: meshPending ? 'warning' : hasMesh ? 'ready' : 'missing',
      node: 'mesh_overview',
    },
    {
      key: 'boundary',
      label: 'Boundary Conditions',
      description: meshPatches.length
        ? `${meshPatches.filter((patch) => assignedPatches.has(patch)).length}/${meshPatches.length} assigned`
        : 'No mesh patches',
      tone: meshPatches.length > 0 && meshPatches.every((patch) => assignedPatches.has(patch))
        ? 'ready'
        : meshPatches.length > 0 ? 'warning' : 'missing',
      node: 'bc_overview',
    },
    {
      key: 'initial',
      label: 'Initial Conditions',
      description: initialFieldCount > 0
        ? `${formatInteger(initialFieldCount)} field${initialFieldCount === 1 ? '' : 's'}`
        : configuredInitialCount > 0
          ? 'Configured · not written'
          : 'Not configured',
      tone: initialFieldCount > 0 ? 'ready' : configuredInitialCount > 0 ? 'warning' : 'missing',
      node: 'ic_overview',
    },
    {
      key: 'validation',
      label: 'Validation',
      description: validationState === 'ready'
        ? 'Prepare & Validate passed'
        : validationState === 'stale'
          ? 'Stale after case changes'
          : 'Not validated',
      tone: validationState === 'ready' ? 'ready' : validationState === 'stale' ? 'warning' : 'missing',
      node: 'solver_run',
    },
    {
      key: 'results',
      label: 'Results',
      description: hasResults
        ? snapshots > 0 ? `${formatInteger(snapshots)} VTK snapshot${snapshots === 1 ? '' : 's'}` : 'Solver time directories found'
        : 'No results',
      tone: hasResults ? 'ready' : 'missing',
      node: 'results_overview',
    },
  ]
}


function objectValue(value: unknown): Record<string, unknown> {
  return value && typeof value === 'object' && !Array.isArray(value)
    ? value as Record<string, unknown>
    : {}
}


function arrayValue(value: unknown): unknown[] {
  return Array.isArray(value) ? value : []
}


function finiteNumber(value: unknown): number {
  const number = Number(value)
  return Number.isFinite(number) && number > 0 ? number : 0
}


function formatInteger(value: number): string {
  return Math.round(value).toLocaleString('en-US')
}
