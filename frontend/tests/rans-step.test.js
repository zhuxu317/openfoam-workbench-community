import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { changeStepSetting, stepFields, stepPatchNames, stepMonitorNames } from '../src/utils/ransStepSetup.js'
import { nativeFilesPending } from '../src/utils/nativeBoxSetup.js'
const example = JSON.parse(readFileSync(new URL('../../harness/common/backward_step_example.json', import.meta.url)))
test('SST Properties draft keeps source topology and dimensional settings without changing saved inputs', () => {
  const changed = changeStepSetting(example, 'inlet_omega', 1000)
  assert.equal(changed.parameters.inlet_omega.value, 1000)
  assert.equal(changed.parameters.inlet_omega.unit, '1/s')
  assert.equal(changed.parameters.inlet_omega.status, 'user')
  assert.equal(example.parameters.inlet_omega.value, 181728)
  assert.deepEqual(changed.boundaries, example.boundaries)
  assert.deepEqual(changed.backward_step, example.backward_step)
  assert.equal(changeStepSetting(example, 'step_height_m', .02).backward_step.step_height_m, .02)
  assert.equal(changeStepSetting(example, 'cells:3', 20).backward_step.cells[3], 20)
  const unknown = changeStepSetting(example, 'inlet_k', '')
  assert.equal(unknown.parameters.inlet_k.value, null)
  assert.equal(unknown.parameters.inlet_k.status, 'unknown')
  assert.throws(() => changeStepSetting(example, 'turbulence_model', 'kEpsilon'))
})
test('SST Save truthfully reports pending native files and does not infer mesh or runtime validity', () => {
  assert.equal(nativeFilesPending({ configuration: example, preparation: {status:'not_prepared'} }), true)
  assert.equal(nativeFilesPending({ configuration: example, preparation: {status:'native_generated'} }), false)
})

import { findingDestination } from '../src/utils/caseReadiness.js'
test('SST inlet/outlet and iteration/solution groups follow actual native setting ownership', () => {
  assert.equal(stepFields.inlet_k[2], 'inlet')
  assert.equal(stepFields.outlet_pressure[2], 'outlet')
  assert.equal(stepFields.max_iterations[2], 'control')
  assert.equal(stepFields.write_interval[2], 'control')
  assert.equal(stepFields.velocity_relaxation[2], 'solution')
  assert.equal(stepFields.residual_tolerance[2], 'solution')
  assert.equal(stepPatchNames.length, 8)
  assert.deepEqual(stepMonitorNames, ['residuals', 'inletFlow', 'outletFlow', 'downstream'])
  assert.equal(findingDestination({ id: 'rans-input:missing_input:parameters.outlet_pressure' }), 'bc_outlet')
  assert.equal(findingDestination({ id: 'rans-input:missing_input:parameters.write_interval', location: { node: 'solver_controlDict' } }), 'solver_controlDict')
  assert.equal(findingDestination({ id: 'rans-input:step_patch_role_mismatch:boundaries.front', location: { node: 'bc_front' } }), 'bc_front')
})
