import assert from 'node:assert/strict'
import { test } from 'node:test'
import { createSolverClient } from '../src/lib/solverClient.js'
import { buildSolverRequest, controlDictForExecution, normalizeRunExecution } from '../src/utils/solverExecution.js'

const workflow = {
  firePhysicalModel: { application: 'fireFoam' },
  bcOverrides: [{ patch: 'inlet', field: 'U' }],
  initial: { uniform_defaults: [{ field: 'U' }] },
  suppression: { enabled: false },
  sources: [{ name: 'burner' }],
  snapshots: { enabled: true, interval: 25 },
}

test('run execution normalization keeps one stable default state model', () => {
  assert.deepEqual(normalizeRunExecution(), {
    target: 'local',
    working_directory: '',
    cpu_processes: 1,
    double_precision: false,
    gpu_enabled: false,
  })
  assert.deepEqual(
    normalizeRunExecution({ target: 'hpc', cpu_processes: 16, double_precision: true }),
    {
      target: 'hpc',
      working_directory: '',
      cpu_processes: 16,
      double_precision: true,
      gpu_enabled: false,
    },
  )
  assert.deepEqual(normalizeRunExecution(null), normalizeRunExecution())
})


test('execution control dict applies reviewed snapshot cadence without mutating draft input', () => {
  const controlDict = { write_control: 'adjustable', write_interval: 0.05 }
  const result = controlDictForExecution(controlDict, workflow)
  assert.deepEqual(result, { write_control: 'timeStep', write_interval: 25 })
  assert.deepEqual(controlDict, { write_control: 'adjustable', write_interval: 0.05 })
})

test('solver request builder keeps run resources and physical context in one contract', () => {
  const payload = buildSolverRequest({
    casePath: '/cases/demo',
    controlDict: { end_time: 10 },
    workflow,
    patchTypes: { inlet: 'patch' },
    solverProfile: 'simplefoam-v1',
    capabilityBundle: 'steady',
    firePhase: 'free_burn',
    nProcs: 0,
    execution: {
      target: 'remote',
      working_directory: '/scratch/demo',
      double_precision: true,
      gpu_enabled: true,
    },
    bootstrapTemplate: true,
  })
  assert.equal(payload.case_path, '/cases/demo')
  assert.equal(payload.control_dict.write_interval, 25)
  assert.equal(payload.capability_bundle, 'steady')
  assert.equal(payload.fire_phase, 'free_burn')
  assert.equal(payload.n_procs, 1)
  assert.equal(payload.execution_target, 'remote')
  assert.equal(payload.double_precision, true)
  assert.equal(payload.gpu_enabled, true)
  assert.deepEqual(payload.physical_model, workflow.firePhysicalModel)
  assert.equal('normalized_context' in payload, false)
})

test('run request carries the confirmed normalized solver context when available', () => {
  const payload = buildSolverRequest({
    casePath: '/cases/demo',
    workflow: {
      solver: { application: 'simpleFoam', profile: 'simpleFoam-v2206' },
      physics: { enabledModels: ['transport.newtonian'] },
      resolvedPhysicsContext: { digest: 'abc', effectiveModels: ['transport.newtonian'] },
    },
  })
  assert.deepEqual(payload.normalized_context.solver, { application: 'simpleFoam', profile: 'simpleFoam-v2206' })
  assert.equal(payload.normalized_context.resolvedPhysicsContext.digest, 'abc')
})

test('resume request deliberately omits physical model and marks latest-time restart', () => {
  const payload = buildSolverRequest({
    casePath: '/cases/demo',
    controlDict: { start_from: 'latestTime' },
    workflow,
    patchTypes: {},
    nProcs: 4,
    resume: true,
    includePhysicalModel: false,
  })
  assert.equal(payload.resume, true)
  assert.equal(payload.control_dict.start_from, 'latestTime')
  assert.equal(payload.n_procs, 4)
  assert.equal('physical_model' in payload, false)
})

test('solver client centralizes endpoint paths and query construction', () => {
  const calls = []
  const http = {
    get(url, config) {
      calls.push({ method: 'get', url, config })
      return { data: { url } }
    },
    post(url, payload, config) {
      calls.push({ method: 'post', url, payload, config })
      return { data: payload }
    },
  }
  const client = createSolverClient(http)
  client.capabilityStatus('/cases/demo', 'profile-a', undefined)
  client.sourceRead({ case_path: '/cases/demo', name: 'controlDict' })
  client.residuals('job-1', 1200)
  client.residualsByCase('/cases/demo', 800)
  client.run({ case_path: '/cases/demo' })
  client.pause({ case_path: '/cases/demo', mode: 'writeNow' })
  client.applyExternalHeatFlux({ case_path: '/cases/demo', boundaries: [] })
  client.applyAirflow({ case_path: '/cases/demo', airflow: {} })
  client.applyMonitors({ case_path: '/cases/demo', monitors: {} })

  assert.deepEqual(calls.map(call => call.url), [
    '/api/solver/capability-status',
    '/api/solver/source/read',
    '/api/solver/residuals/job-1',
    '/api/solver/residuals_by_case',
    '/api/solver/run',
    '/api/solver/pause',
    '/api/materials/external-heat-flux/apply',
    '/api/airflow/apply',
    '/api/monitor/apply',
  ])
  assert.deepEqual(calls[0].config.params, {
    case_path: '/cases/demo',
    solver_profile: 'profile-a',
    capability_bundle: undefined,
  })
  assert.equal(calls[2].config.params.max_points, 1200)
  assert.equal(calls[3].config.params.max_points, 800)
})
