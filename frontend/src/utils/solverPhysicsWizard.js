const MODEL_IDS = Object.freeze({
  transport: 'transport.newtonian',
  laminar: 'turbulence.laminar',
  ras: 'turbulence.kOmegaSST',
  les: 'turbulence.les',
  energy: 'thermo.heRhoThermo',
  combustion: 'combustion.edm',
  radiation: 'radiation.fvDOM',
  multiphase: 'phase.multiphase',
  rotation: 'rotation.mrf',
  dynamicMesh: 'mesh.dynamic',
  lagrangian: 'lagrangian.particles',
})

export const SOLVER_WIZARD_STEPS = Object.freeze([
  { id: 'flow', label: 'Flow', description: 'Choose the time treatment.' },
  { id: 'compressibility', label: 'Compressibility', description: 'Choose the pressure/density family.' },
  { id: 'phase', label: 'Phase', description: 'Choose single-phase or multiphase flow.' },
  { id: 'models', label: 'Models', description: 'Add physics that should participate in the case.' },
  { id: 'review', label: 'Review', description: 'Inspect the inferred context before applying it.' },
])

export const SOLVER_MODEL_OPTIONS = Object.freeze([
  { key: 'turbulence', label: 'Turbulence', description: 'Laminar, RAS or LES closure.', options: ['laminar', 'ras', 'les'] },
  { key: 'energy', label: 'Energy / heat transfer', description: 'Enable thermodynamic and temperature fields.' },
  { key: 'combustion', label: 'Combustion / species', description: 'Enable a combustion model; energy is required.' },
  { key: 'radiation', label: 'Radiation', description: 'Enable radiation transport; energy is required.' },
  { key: 'rotation', label: 'Rotation / MRF / AMI', description: 'Mark rotating-frame coupling for review.' },
  { key: 'dynamicMesh', label: 'Dynamic Mesh', description: 'Mark moving-mesh support for review.' },
  { key: 'lagrangian', label: 'Lagrangian / Particles', description: 'Mark parcel or particle tracking for review.' },
])

const APPLICATION_FEATURES = Object.freeze({
  simpleFoam: { flowMode: 'steady', compressibility: 'incompressible', phaseModel: 'single', energy: false, combustion: false },
  pimpleFoam: { flowMode: 'transient', compressibility: 'incompressible', phaseModel: 'single', energy: false, combustion: false },
  rhoSimpleFoam: { flowMode: 'steady', compressibility: 'compressible', phaseModel: 'single', energy: true, combustion: false },
  rhoPimpleFoam: { flowMode: 'transient', compressibility: 'compressible', phaseModel: 'single', energy: true, combustion: false },
  buoyantPimpleFoam: { flowMode: 'transient', compressibility: 'compressible', phaseModel: 'single', energy: true, combustion: false },
  interFoam: { flowMode: 'transient', compressibility: 'incompressible', phaseModel: 'multiphase', energy: false, combustion: false },
  fireFoam: { flowMode: 'transient', compressibility: 'compressible', phaseModel: 'single', energy: true, combustion: true, radiation: true },
})
const FEATURE_LABELS = { flowMode: 'Time mode', compressibility: 'Compressibility', phaseModel: 'Phase',
  energy: 'Energy', combustion: 'Combustion', radiation: 'Radiation', rotation: 'Rotation', dynamicMesh: 'Dynamic mesh', lagrangian: 'Particles', les: 'LES' }

const asObject = value => value && typeof value === 'object' && !Array.isArray(value) ? value : {}
const asArray = value => Array.isArray(value) ? value : []
const has = (values, id) => values.includes(id)

function currentApplication(workflow) {
  return workflow?.solver?.application || workflow?.solverConfig?.application || ''
}

function currentModels(workflow) {
  return asArray(workflow?.physics?.enabledModels).length
    ? asArray(workflow.physics.enabledModels)
    : asArray(workflow?.resolvedPhysicsContext?.effectiveModels)
}

export function inferSolverWizardState(workflow = {}) {
  const solverConfig = asObject(workflow.solverConfig)
  const solver = asObject(workflow.solver)
  const physics = asObject(workflow.physics)
  const settings = asObject(physics.settings)
  const models = currentModels(workflow)
  const app = currentApplication(workflow)
  const transient = settings.flowMode
    ? settings.flowMode === 'transient'
    : solverConfig.transient === true || /pimple|firefoam/i.test(app)
  const compressible = settings.compressibility
    ? settings.compressibility === 'compressible'
    : /rho|firefoam|buoyant/i.test(app) || has(models, 'thermo.heRhoThermo')
  const multiphase = settings.phaseModel
    ? settings.phaseModel === 'multiphase'
    : has(models, MODEL_IDS.multiphase)
  const turbulence = has(models, MODEL_IDS.les) ? 'les'
    : has(models, MODEL_IDS.laminar) ? 'laminar'
      : 'ras'
  return {
    profile: solver.profile || solverConfig.profile || '',
    flowMode: transient ? 'transient' : 'steady',
    compressibility: compressible ? 'compressible' : 'incompressible',
    phaseModel: multiphase ? 'multiphase' : 'single',
    turbulence,
    energy: has(models, MODEL_IDS.energy) || has(models, MODEL_IDS.combustion) || has(models, MODEL_IDS.radiation),
    combustion: has(models, MODEL_IDS.combustion),
    radiation: has(models, MODEL_IDS.radiation),
    rotation: has(models, MODEL_IDS.rotation),
    dynamicMesh: has(models, MODEL_IDS.dynamicMesh),
    lagrangian: has(models, MODEL_IDS.lagrangian),
  }
}

function selectedModels(state) {
  const models = [MODEL_IDS.transport]
  if (state.turbulence === 'laminar') models.push(MODEL_IDS.laminar)
  if (state.turbulence === 'les') models.push(MODEL_IDS.les)
  if (state.turbulence === 'ras') models.push(MODEL_IDS.ras)
  if (state.phaseModel === 'multiphase') models.push(MODEL_IDS.multiphase)
  if (state.energy || state.combustion || state.radiation) models.push(MODEL_IDS.energy)
  if (state.combustion) models.push(MODEL_IDS.combustion)
  if (state.radiation) models.push(MODEL_IDS.radiation)
  if (state.rotation) models.push(MODEL_IDS.rotation)
  if (state.dynamicMesh) models.push(MODEL_IDS.dynamicMesh)
  if (state.lagrangian) models.push(MODEL_IDS.lagrangian)
  return [...new Set(models)]
}

export function rankSolverCandidates(state, workflow = {}, availableSolvers = []) {
  const profiles = asArray(availableSolvers).filter(item => item.application && item.key)
  const pool = [...profiles, ...Object.keys(APPLICATION_FEATURES).filter(application => !profiles.some(item => item.application === application))
    .map(application => ({ application, key: null, description: `${application} family; profile and version require review.`,
      openfoam_version: 'not resolved', distribution: 'not resolved', referenceOnly: true }))]
  const requested = { flowMode: state.flowMode, compressibility: state.compressibility, phaseModel: state.phaseModel,
    energy: Boolean(state.energy || state.combustion || state.radiation), combustion: Boolean(state.combustion),
    ...Object.fromEntries(['radiation', 'rotation', 'dynamicMesh', 'lagrangian'].filter(key => state[key]).map(key => [key, true])),
    ...(state.turbulence === 'les' ? { les: true } : {}) }
  const currentProfile = workflow.solver?.profile || workflow.solverConfig?.profile
  const candidates = pool.map(profile => {
    const features = { ...APPLICATION_FEATURES[profile.application],
      ...(typeof profile.transient === 'boolean' ? { flowMode: profile.transient ? 'transient' : 'steady' } : {}),
      ...asObject(profile.decision_features) }
    for (const [tag, key] of [['radiation', 'radiation'], ['combustion', 'combustion'], ['LES', 'les']])
      if (asArray(profile.tags).includes(tag) && !Object.hasOwn(features, key)) features[key] = true
    const checks = Object.entries(requested).map(([key, expected]) => ({ key, label: FEATURE_LABELS[key], expected,
      observed: features[key] ?? null, status: features[key] == null ? 'unknown' : features[key] === expected ? 'match' : 'conflict' }))
    const matched = checks.filter(row => row.status === 'match').length
    const conflicts = checks.filter(row => row.status === 'conflict')
    const unknown = checks.filter(row => row.status === 'unknown')
    const tier = !matched ? 3 : conflicts.length ? 2 : unknown.length ? 1 : 0
    return { ...profile, id: profile.key ? `profile:${profile.key}` : `application:${profile.application}`, checks,
      matched, conflicts, unknown, tier, compatible: tier === 0, supported: profile.available === true, inferred: true,
      matchLabel: ['Matches selected basics', 'Needs capability review', 'Partial match', 'Capabilities unspecified'][tier] }
  })
  return candidates.sort((a, b) => a.tier - b.tier || a.conflicts.length - b.conflicts.length
    || b.matched - a.matched || a.unknown.length - b.unknown.length || Number(Boolean(a.referenceOnly)) - Number(Boolean(b.referenceOnly)) || Number(b.supported) - Number(a.supported)
    || Number(b.key === currentProfile) - Number(a.key === currentProfile)
    || Number(b.default_for_fire === true) - Number(a.default_for_fire === true) || a.id.localeCompare(b.id))
}

export function resolveSolverWizard(state, workflow = {}, availableSolvers = [], selectedCandidateId = '') {
  const enabledModels = selectedModels(state)
  const candidates = rankSolverCandidates(state, workflow, availableSolvers)
  const candidate = candidates.find(item => item.id === selectedCandidateId) || candidates[0]
  const dependencies = []
  if (state.combustion && !state.energy) dependencies.push({ model: MODEL_IDS.combustion, requires: MODEL_IDS.energy, action: 'enabled automatically' })
  if (state.radiation && !state.energy) dependencies.push({ model: MODEL_IDS.radiation, requires: MODEL_IDS.energy, action: 'enabled automatically' })
  const uncertain = []
  if (!candidate.supported) uncertain.push(`Runtime not verified for ${candidate.application}; confirm the installed profile before writing files.`)
  for (const row of candidate.conflicts) uncertain.push(`${row.label}: requested ${row.expected}, candidate ${row.observed}.`)
  for (const row of candidate.unknown) uncertain.push(`${row.label}: candidate capability is unverified.`)
  for (const modelId of [MODEL_IDS.les, MODEL_IDS.multiphase, MODEL_IDS.rotation, MODEL_IDS.dynamicMesh, MODEL_IDS.lagrangian]) {
    if (enabledModels.includes(modelId)) uncertain.push(`${modelId} is represented in context only; backend/file generation support needs review.`)
  }
  const settings = {
    ...asObject(workflow.physics?.settings),
    flowMode: state.flowMode,
    compressibility: state.compressibility,
    phaseModel: state.phaseModel,
    wizardSelections: { ...state },
  }
  const resolvedPhysicsContext = {
    schemaVersion: 2,
    modelIds: enabledModels,
    enabledModels,
    effectiveModels: enabledModels,
    dependencies,
    conflicts: candidate.conflicts,
    solverCandidates: candidates.map(item => ({ profile: item.key, application: item.application, matched: item.matched,
      conflicts: item.conflicts.map(row => row.key), unverified: item.unknown.map(row => row.key), runtimeAvailable: item.available ?? null })),
    derivedTabs: [
      'flow',
      state.phaseModel === 'multiphase' ? 'multiphase' : 'phase',
      'turbulence',
      ...(enabledModels.includes(MODEL_IDS.energy) ? ['thermodynamics'] : []),
      ...(state.combustion ? ['combustion'] : []),
      ...(state.radiation ? ['radiation'] : []),
      ...(state.rotation ? ['rotation'] : []),
      ...(state.dynamicMesh ? ['dynamicMesh'] : []),
      ...(state.lagrangian ? ['lagrangian'] : []),
    ],
    runConstraints: uncertain.length ? ['solver_or_physics_capability_review'] : [],
    source: 'frontend-wizard',
    needsReview: uncertain.length > 0,
    uncertain,
  }
  return {
    candidate,
    candidates,
    uncertain,
    solver: {
      application: candidate.application,
      version: candidate.openfoam_version || 'unknown',
      distribution: candidate.distribution || 'not resolved',
      profile: candidate.key || null,
      source: 'solver-wizard',
      needsReview: !candidate.supported || !candidate.compatible,
    },
    physics: {
      enabledModels,
      settings,
      autoRecommended: false,
    },
    resolvedPhysicsContext,
  }
}
