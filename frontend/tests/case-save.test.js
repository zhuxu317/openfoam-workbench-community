import test from 'node:test'
import assert from 'node:assert/strict'
import { sameSolverSelection, versionedSolverConfiguration } from '../src/utils/caseSave.js'

const preset = {
  key: 'fm-firefoam-v2306', application: 'fireFoam', openfoam_version: 'v2306',
  transient: true, description: 'FM FireFOAM v2306', atomic_bundles: ['fm-charring-rack'],
}
const selection = {
  profile: preset.key, application: preset.application, openfoam_version: preset.openfoam_version,
  transient: true, description: preset.description, capability_bundle: 'fm-charring-rack', fire_phase: 'free_burn',
}

test('versioned solver selection keeps unrelated draft data and records selection only', () => {
  const original = { schema_version: 2, solver_profile: preset.key, materials: [{ name: 'Paper' }], intent: { combustion: { value: true } } }
  const updated = versionedSolverConfiguration(original, selection, null, preset)
  assert.equal(updated.solver_profile, preset.key)
  assert.deepEqual(updated.solver_selection, { capability_bundle: 'fm-charring-rack', fire_phase: 'free_burn' })
  assert.equal(updated.materials, original.materials)
  assert.equal(updated.intent, original.intent)
  assert.equal(sameSolverSelection(updated, updated), true)
  assert.equal(sameSolverSelection(original, updated), false)
  assert.equal('free_burn_passed' in updated, false)
})

test('unsupported or contradictory workflow fields cannot be dropped during versioned save', () => {
  const config = { schema_version: 2 }
  assert.throws(() => versionedSolverConfiguration(config, { ...selection, custom_physics: true }, null, preset), /custom_physics/)
  assert.throws(() => versionedSolverConfiguration(config, { ...selection, application: 'pimpleFoam' }, null, preset), /application/)
  assert.throws(() => versionedSolverConfiguration(config, { ...selection, capability_bundle: 'unknown' }, null, preset), /not supported/)
  assert.throws(() => versionedSolverConfiguration(config, { ...selection, capability_bundle: null }, null, preset), /requires a physics package/)
})

test('profile-only selection does not introduce null fields and clears an old bundle', () => {
  const legacy = { schema_version: 2, solver_profile: preset.key }
  const profileOnly = { ...selection, capability_bundle: null, fire_phase: null }
  assert.deepEqual(versionedSolverConfiguration(legacy, profileOnly, null, preset), legacy)
  const withBundle = { ...legacy, solver_selection: { capability_bundle: 'fm-charring-rack', fire_phase: 'free_burn' } }
  assert.deepEqual(versionedSolverConfiguration(withBundle, profileOnly, selection, preset), legacy)
})

test('volume output saves jointly without modifying the retained seconds cadence', async () => {
  const { versionedWorkflowConfiguration, sameWorkflowSettings } = await import('../src/utils/caseSave.js')
  const flow = { key: 'pimpleFoam-v2206', application: 'pimpleFoam', openfoam_version: 'v2206', transient: true, description: 'Flow' }
  const baseline = { schema_version: 2, solver_profile: preset.key, parameters: { write_interval: { value: 0.025, unit: 's', status: 'user' } } }
  const workflow = { solverConfig: { profile: flow.key, application: flow.application }, snapshots: { enabled: true, interval: 25 } }
  const candidate = versionedWorkflowConfiguration(baseline, workflow, {}, flow, ['solverConfig', 'snapshots'])
  assert.deepEqual(candidate.field_output, { enabled: true, interval_steps: 25 })
  assert.deepEqual(candidate.parameters, baseline.parameters)
  assert.equal(candidate.solver_profile, flow.key)
  const disabled = versionedWorkflowConfiguration(candidate, { snapshots: { enabled: false, interval: 25 } }, {}, null, ['snapshots'])
  assert.deepEqual(disabled.field_output, { enabled: false, interval_steps: 25 })
  assert.deepEqual(disabled.parameters, baseline.parameters)
  assert.equal(sameWorkflowSettings(candidate, disabled), false)
  assert.equal(sameWorkflowSettings(disabled, structuredClone(disabled)), true)
})

test('cadence save rejects invalid values, unsupported profiles and unrelated groups', async () => {
  const { versionedWorkflowConfiguration } = await import('../src/utils/caseSave.js')
  const config = { solver_profile: 'pimpleFoam-v2206' }
  for (const interval of [0, -1, 1.2, null, '20', NaN, Infinity]) {
    assert.throws(() => versionedWorkflowConfiguration(config, { snapshots: { enabled: false, interval } }, {}, null, ['snapshots']), /positive whole number/)
  }
  assert.throws(() => versionedWorkflowConfiguration({ solver_profile: preset.key }, { snapshots: { enabled: true, interval: 10 } }, {}, null, ['snapshots']), /supported only/)
  assert.throws(() => versionedWorkflowConfiguration(config, {}, {}, null, ['monitors']), /no versioned save mapping/)
})


test('execution saves requested resources separately from solver and native inputs', async () => {
  const { versionedWorkflowConfiguration, sameWorkflowSettings } = await import('../src/utils/caseSave.js')
  const baseline = { schema_version: 2, geometry: { boxes: [] }, solver_profile: 'pimpleFoam-v2206' }
  const workflow = { runExecution: { target: 'hpc', cpu_processes: 8, double_precision: true, working_directory: '/scratch/case' } }
  const candidate = versionedWorkflowConfiguration(baseline, workflow, {}, null, ['runExecution'])
  assert.deepEqual(candidate.run_execution, { ...workflow.runExecution, gpu_enabled: false })
  assert.equal(candidate.geometry, baseline.geometry)
  assert.equal(candidate.solver_profile, baseline.solver_profile)
  assert.equal(sameWorkflowSettings(baseline, candidate), false)
  assert.equal(sameWorkflowSettings(candidate, structuredClone(candidate)), true)
  for (const invalid of [{ cpu_processes: 0 }, { cpu_processes: 1.5 }, { cpu_processes: 129 }, { target: 'shell' }, { working_directory: 'a\nb' }, { gpu_enabled: 'true' }, { arbitrary_command: 'run' }])
    assert.throws(() => versionedWorkflowConfiguration(baseline, { runExecution: invalid }, {}, null, ['runExecution']), /Review execution/)
})
