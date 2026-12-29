/**
 * Pure request builders for Solver and Run execution.
 *
 * Keeping these functions free of Vue refs and HTTP calls makes the
 * run/prepare/resume contract testable without mounting Properties.vue.
 */

export const DEFAULT_RUN_EXECUTION = Object.freeze({
  target: 'local',
  working_directory: '',
  cpu_processes: 1,
  double_precision: false,
  gpu_enabled: false,
})

export function normalizeRunExecution(value = {}) {
  const source = value && typeof value === 'object' && !Array.isArray(value)
    ? value
    : {}
  return { ...DEFAULT_RUN_EXECUTION, ...source }
}


export function versionedRunExecution(value) {
  const execution = normalizeRunExecution(value)
  if (Object.keys(execution).some(key => !Object.hasOwn(DEFAULT_RUN_EXECUTION, key))
      || !['local', 'remote', 'hpc'].includes(execution.target)
      || !Number.isSafeInteger(execution.cpu_processes) || execution.cpu_processes < 1 || execution.cpu_processes > 128
      || typeof execution.double_precision !== 'boolean' || typeof execution.gpu_enabled !== 'boolean'
      || typeof execution.working_directory !== 'string' || execution.working_directory.length > 4096
      || /[\0\r\n]/.test(execution.working_directory))
    throw new Error('Review execution settings: use 1–128 CPU processes, a valid target and a single working-directory path. Local edits are kept.')
  return execution
}

export function controlDictForExecution(controlDict = {}, workflow = {}) {
  const next = { ...(controlDict || {}) }
  if (!workflow.configurationDraft && workflow.snapshots?.enabled) {
    next.write_control = 'timeStep'
    next.write_interval = Math.max(1, Number(workflow.snapshots.interval) || 100)
  }
  return next
}

export function buildSolverRequest({
  casePath,
  controlDict = {},
  workflow = {},
  patchTypes = [],
  solverProfile = '',
  capabilityBundle = '',
  firePhase = '',
  nProcs = 1,
  execution = null,
  bootstrapTemplate = false,
  resume = false,
  includePhysicalModel = true,
} = {}) {
  const payload = {
    case_path: casePath,
    control_dict: controlDictForExecution(controlDict, workflow),
    bc_overrides: workflow.bcOverrides ?? [],
    patch_types: patchTypes,
    initial: workflow.initial ?? null,
    suppression: workflow.suppression ?? null,
    sources: workflow.sources ?? [],
    solver_profile: solverProfile,
    capability_bundle: capabilityBundle || null,
    fire_phase: capabilityBundle ? firePhase : null,
    n_procs: Math.max(1, Number(nProcs) || 1),
    bootstrap_template: Boolean(bootstrapTemplate),
  }
  if (includePhysicalModel) payload.physical_model = workflow.firePhysicalModel ?? null
  if (workflow.solver || workflow.physics || workflow.resolvedPhysicsContext) {
    payload.normalized_context = {
      solver: workflow.solver || {},
      physics: workflow.physics || {},
      resolvedPhysicsContext: workflow.resolvedPhysicsContext || {},
    }
  }
  if (execution) {
    payload.execution_target = execution.target
    payload.working_directory = execution.working_directory || null
    payload.double_precision = Boolean(execution.double_precision)
    payload.gpu_enabled = Boolean(execution.gpu_enabled)
  }
  if (resume) payload.resume = true
  return payload
}
