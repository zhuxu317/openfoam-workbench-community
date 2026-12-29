import { normalizeRunExecution, versionedRunExecution } from './solverExecution.js'

const solverFields = new Set([
  'profile', 'application', 'openfoam_version', 'transient', 'description',
  'capability_bundle', 'fire_phase',
])

export function versionedSolverConfiguration(configuration, current, saved, preset) {
  if (!configuration || !current || !preset || current.profile !== preset.key) {
    throw new Error('Solver selection cannot be matched to a supported profile. Keep the browser draft and review the selection.')
  }
  const derived = {
    profile: preset.key,
    application: preset.application,
    openfoam_version: preset.openfoam_version,
    transient: preset.transient,
    description: preset.description,
  }
  for (const [key, value] of Object.entries(current)) {
    if (!solverFields.has(key)) {
      if (JSON.stringify(value) !== JSON.stringify(saved?.[key]))
        throw new Error(`Solver field ${key} has no versioned save mapping. The browser edit remains unsaved.`)
    } else if (key in derived && value !== derived[key]) {
      throw new Error(`Solver field ${key} disagrees with the selected profile. The browser edit remains unsaved.`)
    }
  }
  const bundle = current.capability_bundle || null
  const phase = bundle ? current.fire_phase || null : null
  if (bundle && !(preset.atomic_bundles || []).includes(bundle))
    throw new Error('The selected physics package is not supported by this solver profile.')
  if (current.fire_phase && !bundle)
    throw new Error('A fire validation stage requires a physics package.')
  const { solver_selection: _previousSelection, ...unchanged } = configuration
  return {
    ...unchanged,
    solver_profile: preset.key,
    ...(bundle ? { solver_selection: { capability_bundle: bundle, ...(phase ? { fire_phase: phase } : {}) } } : {}),
  }
}

export function sameSolverSelection(configuration, candidate) {
  return configuration?.solver_profile === candidate?.solver_profile
    && configuration?.solver_selection?.capability_bundle === candidate?.solver_selection?.capability_bundle
    && configuration?.solver_selection?.fire_phase === candidate?.solver_selection?.fire_phase
}


export const fieldOutputProfiles = ['pimpleFoam-v2206', 'buoyantPimpleFoam-v2206']
export function versionedWorkflowConfiguration(configuration, workflow, saved, preset, keys) {
  if (keys.some(key => !['solverConfig', 'snapshots', 'runExecution'].includes(key)))
    throw new Error('This workflow edit has no versioned save mapping. Keep the browser draft.')
  const result = keys.includes('solverConfig')
    ? versionedSolverConfiguration(configuration, workflow.solverConfig, saved?.solverConfig, preset)
    : { ...configuration }
  if (keys.includes('snapshots')) {
    if (!fieldOutputProfiles.includes(result.solver_profile))
      throw new Error('Volume field-output scheduling is supported only for pimpleFoam-v2206 and buoyantPimpleFoam-v2206. These edits remain unsaved.')
    const snapshots = workflow.snapshots
    if (typeof snapshots?.enabled !== 'boolean' || !Number.isSafeInteger(snapshots.interval) || snapshots.interval <= 0)
      throw new Error('Snapshot interval must be a positive whole number of time-steps, including while disabled.')
    if (Object.keys(snapshots).some(key => !['enabled', 'interval'].includes(key)))
      throw new Error('Unknown snapshot fields have no versioned save mapping.')
    result.field_output = { enabled: snapshots.enabled, interval_steps: snapshots.interval }
  }
  if (keys.includes('runExecution')) result.run_execution = versionedRunExecution(workflow.runExecution)
  if (result.field_output && !fieldOutputProfiles.includes(result.solver_profile))
    throw new Error('The selected profile cannot represent the saved volume field-output schedule. Review the configuration before changing profiles.')
  return result
}
export function sameWorkflowSettings(configuration, candidate) {
  return sameSolverSelection(configuration, candidate)
    && JSON.stringify(normalizeRunExecution(configuration?.run_execution)) === JSON.stringify(normalizeRunExecution(candidate?.run_execution))
    && configuration?.field_output?.enabled === candidate?.field_output?.enabled
    && configuration?.field_output?.interval_steps === candidate?.field_output?.interval_steps
}
