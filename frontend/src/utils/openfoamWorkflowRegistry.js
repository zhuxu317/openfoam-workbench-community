const FILE_STATUSES = new Set(['present', 'missing', 'generated', 'unsupported'])

function asStatus(value, fallback = 'missing') {
  return FILE_STATUSES.has(value) ? value : fallback
}

function slug(value) {
  return String(value || 'model')
    .replace(/^unknown\./, '')
    .replace(/[^A-Za-z0-9]+/g, '_')
    .replace(/^_+|_+$/g, '')
    .toLowerCase() || 'model'
}

export function createFileRef({
  path,
  role,
  source = 'native',
  status = 'missing',
  editable = false,
  generatedBy = null,
  relatedModelId = null,
  context = 'solver_physics',
} = {}) {
  return {
    path,
    role,
    source,
    status: asStatus(status),
    editable: editable === true,
    generatedBy: generatedBy || null,
    relatedModelId: relatedModelId || null,
    context,
  }
}

const native = (path, role, options = {}) => createFileRef({
  path,
  role,
  generatedBy: 'reviewed-preparation',
  ...options,
})

export const PHYSICS_MODEL_METADATA = Object.freeze({
  'transport.newtonian': {
    nodeId: 'physics_flow', title: 'Flow', modelLabel: 'Newtonian transport', category: 'physics',
    description: 'Transport and flow fields for the selected solver.',
    fileRefs: [
      native('constant/transportProperties', 'transport properties'),
      native('0/U', 'velocity field', { context: 'bcs' }),
    ],
  },
  'thermo.heRhoThermo': {
    nodeId: 'physics_phase', title: 'Phase', modelLabel: 'heRhoThermo energy/phase model', category: 'physics',
    description: 'Thermodynamic phase and energy-field configuration.',
    fileRefs: [
      native('constant/thermophysicalProperties', 'thermophysical model'),
      native('0/T', 'temperature field', { context: 'bcs' }),
      native('0/p_rgh', 'pressure field', { context: 'bcs' }),
    ],
  },
  'turbulence.kOmegaSST': {
    nodeId: 'physics_turbulence', title: 'Turbulence', modelLabel: 'k-ω SST turbulence', category: 'physics',
    description: 'Turbulence closure and its transported fields.',
    fileRefs: [
      native('constant/turbulenceProperties', 'turbulence model'),
      native('0/k', 'turbulent kinetic energy', { context: 'bcs' }),
      native('0/omega', 'specific dissipation rate', { context: 'bcs' }),
      native('0/nut', 'turbulent viscosity', { context: 'bcs' }),
    ],
  },
  'turbulence.laminar': {
    nodeId: 'physics_turbulence', title: 'Turbulence', modelLabel: 'Laminar flow', category: 'physics',
    description: 'Laminar flow selection and turbulence-field requirements.',
    fileRefs: [native('constant/turbulenceProperties', 'turbulence model')],
  },
  'turbulence.les': {
    nodeId: 'physics_turbulence', title: 'Turbulence', modelLabel: 'LES turbulence', category: 'physics',
    description: 'Inspect LES dictionaries for the selected distribution; file inspection does not qualify a native adapter.',
    fileRefs: [native('constant/turbulenceProperties', 'turbulence model'), native('constant/LESProperties', 'LES settings')],
  },
  'buoyancy.gravity': {
    nodeId: 'physics_buoyancy', title: 'Buoyancy', modelLabel: 'Gravity / buoyancy', category: 'physics',
    description: 'Gravity and buoyancy terms used by the active solver.',
    fileRefs: [native('constant/g', 'gravity vector')],
  },
  'combustion.edm': {
    nodeId: 'physics_combustion', title: 'Combustion', modelLabel: 'Eddy dissipation model', category: 'physics',
    description: 'Combustion model and reaction dictionaries.',
    fileRefs: [
      native('constant/combustionProperties', 'combustion model'),
      native('constant/chemistryProperties', 'chemistry model'),
      native('constant/reactions', 'reaction mechanism'),
    ],
  },
  'radiation.fvDOM': {
    nodeId: 'physics_radiation', title: 'Radiation', modelLabel: 'fvDOM radiation', category: 'physics',
    description: 'Radiation transport and boundary radiation properties.',
    fileRefs: [
      native('constant/radiationProperties', 'radiation model'),
      native('constant/boundaryRadiationProperties', 'boundary radiation model', { context: 'bcs' }),
    ],
  },
  'pyrolysis.reactingOneDim': {
    nodeId: 'physics_pyrolysis', title: 'Pyrolysis', modelLabel: 'Reacting one-dimensional pyrolysis', category: 'physics',
    description: 'Solid-region pyrolysis and coupled material inputs.',
    fileRefs: [
      native('constant/pyrolysisZones', 'pyrolysis regions'),
      native('constant/thermophysicalProperties', 'solid thermophysical model'),
    ],
  },
  'spray.coneInjection': {
    nodeId: 'physics_spray', title: 'Spray', modelLabel: 'Cone injection spray', category: 'physics',
    description: 'Lagrangian spray injection and parcel properties.',
    fileRefs: [native('constant/reactingCloud1Properties', 'spray injection')],
  },
  'surfaceFilm.thermoSurfaceFilm': {
    nodeId: 'physics_surface_film', title: 'Surface film', modelLabel: 'Thermo surface film', category: 'physics',
    description: 'Thermal surface-film region and receiver-wall coupling.',
    fileRefs: [native('constant/surfaceFilmProperties', 'surface film model')],
  },
})

export const OPENFOAM_WORKFLOW_NODES = Object.freeze({
  solver_select: {
    id: 'solver_select', title: 'Solver selection', section: 'solver', context: 'solver_select',
    fileRefs: [native('system/controlDict', 'application and profile', { context: 'solver_select' })],
  },
  solver_physics: {
    id: 'solver_physics', title: 'Physics', section: 'solver', context: 'solver_physics',
    fileRefs: [native('constant/thermophysicalProperties', 'physical-model overview')],
  },
  solver_controlDict: {
    id: 'solver_controlDict', title: 'controlDict', section: 'numerics', context: 'solver_controlDict',
    fileRefs: [native('system/controlDict', 'run controls', { context: 'solver_controlDict', editable: true, generatedBy: null })],
  },
  solver_schemes: {
    id: 'solver_schemes', title: 'fvSchemes', section: 'numerics', context: 'solver_schemes',
    fileRefs: [native('system/fvSchemes', 'discretisation schemes', { context: 'solver_schemes', editable: true, generatedBy: null })],
  },
  solver_solution: {
    id: 'solver_solution', title: 'fvSolution', section: 'numerics', context: 'solver_solution',
    fileRefs: [native('system/fvSolution', 'linear solvers and algorithms', { context: 'solver_solution', editable: true, generatedBy: null })],
  },
  run_execution: {
    id: 'run_execution', title: 'Run solver', section: 'run', context: 'solver_run',
    fileRefs: [native('system/controlDict', 'run controls', { context: 'solver_run' })],
  },
  bc_overview: {
    id: 'bc_overview', title: 'Boundary Conditions', section: 'bcs', context: 'bc_overview',
    fileRefs: [native('constant/polyMesh/boundary', 'mesh patches', { context: 'bc_overview' }), native('0/U', 'boundary fields', { context: 'bc_overview' })],
  },
})

export const WORKFLOW_NODE_ORDER = Object.freeze([
  'solver_select', 'solver_physics', 'physics', 'solver_controlDict',
  'solver_schemes', 'solver_solution', 'bc_overview', 'run_execution',
])

function suppliedFileRef(workflow, path) {
  const sources = [workflow?.fileRefs, workflow?.nativeFileRefs, workflow?.caseStatus?.fileRefs]
  for (const collection of sources) {
    const value = collection?.[path]
    if (value) return typeof value === 'string' ? { status: value } : value
  }
  return null
}

export function resolveFileRefs(definition, workflow = {}) {
  const refs = definition?.fileRefs || []
  return refs.map(ref => {
    const supplied = suppliedFileRef(workflow, ref.path) || {}
    const generated = workflow?.caseStatus?.native_inputs_generated === true
      || workflow?.caseStatus?.native_trial?.[definition?.id]?.generated === true
    const defaultStatus = generated && ref.generatedBy ? 'generated' : ref.status
    return createFileRef({ ...ref, ...supplied, relatedModelId: ref.relatedModelId || definition?.relatedModelId, status: supplied.status || defaultStatus })
  })
}

function modelContext(workflow) {
  const physics = workflow?.physics || {}
  const resolved = workflow?.resolvedPhysicsContext || {}
  const effective = Array.isArray(resolved.effectiveModels)
    ? resolved.effectiveModels
    : Array.isArray(physics.effectiveModels) ? physics.effectiveModels : []
  const enabled = Array.isArray(resolved.enabledModels)
    ? resolved.enabledModels
    : Array.isArray(physics.enabledModels) ? physics.enabledModels : []
  const models = [...new Set([...effective, ...enabled].filter(Boolean))]
  if (models.length) return models
  const configuration = workflow.configurationDraft
  if (configuration?.solver_selection) return []
  if (configuration?.backward_step && configuration.solver_profile === 'simpleFoam-v2206')
    return ['transport.newtonian', 'turbulence.kOmegaSST']
  if (configuration?.editor_origin === 'manual_box_v1' && configuration.parameters?.turbulence_model?.value === 'laminar') {
    if (configuration.solver_profile === 'pimpleFoam-v2206') return ['transport.newtonian', 'turbulence.laminar']
    if (configuration.solver_profile === 'buoyantPimpleFoam-v2206')
      return ['transport.newtonian', 'turbulence.laminar', 'thermo.heRhoThermo', 'buoyancy.gravity']
  }
  return []
}

export function resolvePhysicsNodes(workflow = {}) {
  const nodes = []
  const seen = new Set()
  for (const modelId of modelContext(workflow)) {
    const metadata = PHYSICS_MODEL_METADATA[modelId]
    const definition = metadata || {
      nodeId: `physics_${slug(modelId)}`,
      title: `Unsupported · ${modelId}`,
      modelLabel: modelId,
      category: 'physics',
      description: 'This normalized model has no frontend semantic panel yet.',
      unsupported: true,
      fileRefs: [],
    }
    if (seen.has(definition.nodeId)) continue
    seen.add(definition.nodeId)
    const refs = (definition.fileRefs || []).map(ref => createFileRef({
      ...ref,
      ...(modelId === 'transport.newtonian' && workflow.configurationDraft?.solver_profile === 'buoyantPimpleFoam-v2206'
        && ref.path === 'constant/transportProperties' ? { path: 'constant/thermophysicalProperties' } : {}),
      relatedModelId: modelId,
      status: definition.unsupported ? 'unsupported' : ref.status,
    }))
    nodes.push({
      id: definition.nodeId,
      title: definition.title,
      label: definition.modelLabel || definition.title || modelId,
      modelLabel: definition.modelLabel || modelId,
      kind: 'physics',
      propertyNode: definition.nodeId,
      category: definition.category,
      modelId,
      description: definition.description,
      unsupported: definition.unsupported === true,
      context: definition.fileRefs?.[0]?.context || 'solver_physics',
      body: `${definition.modelLabel || modelId} · ${definition.description}`,
      fileRefs: refs,
    })
  }
  return nodes
}

export function workflowNode(id, workflow = {}) {
  const physics = resolvePhysicsNodes(workflow).find(node => node.id === id)
  if (physics) return physics
  const definition = OPENFOAM_WORKFLOW_NODES[id]
  if (!definition) return null
  return { ...definition, fileRefs: resolveFileRefs(definition, workflow) }
}

export function doubleClickRoute(id, workflow = {}) {
  const node = workflowNode(id, workflow)
  if (!node) return null
  const first = node.fileRefs?.find(ref => ref.path)
  return {
    context: node.context || first?.context || 'solver_physics',
    title: `${node.title} files`,
    initialPath: first?.path || '',
    focusText: '',
  }
}

export const fileStatuses = FILE_STATUSES
