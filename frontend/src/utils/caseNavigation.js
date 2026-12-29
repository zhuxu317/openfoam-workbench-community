export const CASE_NAVIGATION_SECTIONS = Object.freeze([
  ['geometry', 'Geometry'],
  ['mesh', 'Mesh'],
  ['physics', 'Physics'],
  ['regions_interfaces', 'Regions & Interfaces'],
  ['boundary_conditions', 'Boundary Conditions'],
  ['initial_conditions', 'Initial Conditions'],
  ['numerics', 'Numerics'],
  ['run_execution', 'Run / Execution'],
  ['stopping_criteria', 'Stopping Criteria'],
  ['monitors', 'Monitors'],
  ['solution_history', 'Solution History'],
  ['scenes', 'Scenes'],
  ['plots_reports', 'Plots / Reports'],
  ['automation', 'Automation'],
  ['validation', 'Validation'],
  ['tools_provenance', 'Tools / Provenance'],
])

export const LEGACY_NODE_ALIASES = Object.freeze({
  bcs: 'boundary_conditions',
  ic_overview: 'initial_conditions',
  solver_run: 'run_execution',
  solver_physics: 'physics',
})

// Registry nodes resolve to existing semantic Properties routes until a
// dedicated editor exists. The tree remains honest about ownership without
// sending a user click to an empty/unknown panel.
export const SEMANTIC_NODE_TARGETS = Object.freeze({
  'geometry-source': 'geom_params',
  'regions-topology': 'geom_params',
  'geometry-files': 'geom_freeform',
  'mesh-method': 'mesh_method',
  'mesh-controls': 'mesh_controls',
  'boundary-topology': 'bc_overview',
  'mesh-quality': 'mesh_quality',
  'mesh-validation': 'mesh_validation',
  regions: 'regions_interfaces',
  regions_interfaces: 'regions_interfaces',
  boundary_conditions: 'bc_overview',
  initial_conditions: 'ic_overview',
  numerics: 'solver_controlDict',
  run_execution: 'run_execution',
  stopping_criteria: 'solver_controlDict',
  monitors: 'monitor_overview',
  solution_history: 'results_vtk',
  scenes: 'results_vtk',
  plots_reports: 'results_vtk',
  automation: 'run_execution',
  validation: 'run_execution',
  tools_provenance: 'run_execution',
})

export function normalizeFileRef(ref = {}) {
  ref = ref && typeof ref === 'object' ? ref : {}
  const path = ref.path || ref.relative_path || ''
  return {
    ...ref,
    path,
    relative_path: ref.relative_path || path,
    role: ref.role || 'source',
    source: ref.source || 'native',
    status: ['present', 'missing', 'generated', 'unsupported'].includes(ref.status) ? ref.status : 'present',
    editable: Boolean(ref.editable) && ref.status !== 'missing' && ref.status !== 'unsupported',
    generatedBy: ref.generatedBy || null,
    relatedModelId: ref.relatedModelId || null,
  }
}

export function navigationNodes(data = {}) {
  const nodes = Array.isArray(data?.nodes) ? data.nodes.filter(node => node && typeof node === 'object') : []
  return nodes.map(node => ({
    ...node,
    refs: (node.refs || []).map(normalizeFileRef),
    children: (Array.isArray(node.children) ? node.children : [])
      .filter(child => child && typeof child === 'object')
      .map(child => ({ ...child, refs: (Array.isArray(child.refs) ? child.refs : []).map(normalizeFileRef) })),
  }))
}

export function semanticTarget(node = {}) {
  if (node.propertyNode) return node.propertyNode === 'solver_run' ? 'run_execution' : node.propertyNode
  const rawKey = node.semanticKey || node.id || ''
  const key = LEGACY_NODE_ALIASES[rawKey] || rawKey
  if (SEMANTIC_NODE_TARGETS[key]) return SEMANTIC_NODE_TARGETS[key]
  if (key === 'run_execution' || key === 'run') return 'run_execution'
  if (key === 'boundary_conditions' || key === 'bcs') return 'bc_overview'
  if (key === 'physics' || key.startsWith('turbulence.') || key.startsWith('radiation.') || key.startsWith('transport.')) return 'solver_physics'
  if (key === 'solver' || key === 'numerics') return 'solver_select'
  return node.propertyNode || node.id || key
}

export function doubleClickRequest(node = {}) {
  const refs = (node.refs || []).map(normalizeFileRef)
  const firstReadable = refs.find(ref => ['present', 'generated'].includes(ref.status))
  return {
    nodeId: node.id,
    context: node.context || node.semanticKey || node.id,
    title: node.label || node.id,
    initialPath: firstReadable?.path || '',
    fileRefs: refs,
    readOnly: !firstReadable || !firstReadable.editable,
  }
}

export function buildNavigationFallback(workflow = {}) {
  const candidates = workflow?.resolvedPhysicsContext?.effectiveModels || workflow?.resolvedPhysicsContext?.modelIds || workflow?.physics?.enabledModels || []
  const models = Array.isArray(candidates) ? candidates : []
  const nodes = CASE_NAVIGATION_SECTIONS.map(([id, label]) => ({ id, label, semanticKey: id, refs: [], children: [] }))
  const physics = nodes.find(node => node.id === 'physics')
  physics.children = models.map(modelId => ({ id: `physics:${modelId}`, label: modelId, semanticKey: modelId, relatedModelId: modelId, refs: [] }))
  return nodes
}
