import assert from 'node:assert/strict'
import test from 'node:test'

import { normalizeSprinklerHead, normalizeWorkflowState } from '../src/utils/workflowState.js'

test('legacy RoomPlan sprinklers receive complete editable defaults', () => {
  const workflow = normalizeWorkflowState({
    suppression: {
      sprinklers: [{
        name: 'roomplan_sprinkler_1',
        position: [0, 1, 2.55],
        enabled: true,
      }],
    },
    materials: { assignments: [] },
  })

  const head = workflow.suppression.sprinklers[0]
  assert.deepEqual(head.position, [0, 1, 2.55])
  assert.deepEqual(head.direction, [0, 0, -1])
  assert.equal(head.activation_mode, 'scheduled')
  assert.equal(head.mass_flow_rate, 0.1)
  assert.equal(head.droplet_mean_diameter, 0.0005)
  assert.deepEqual(workflow.materials.assignments, [])
})

test('workflow normalization repairs malformed optional collections and vectors', () => {
  const workflow = normalizeWorkflowState({
    suppression: { sprinklers: [{ position: null, direction: [1, 'bad'] }] },
    materials: { assignments: null },
  })

  assert.deepEqual(workflow.suppression.sprinklers[0].position, [0, 0, 0])
  assert.deepEqual(workflow.suppression.sprinklers[0].direction, [0, 0, -1])
  assert.deepEqual(workflow.materials.assignments, [])
})

test('sprinkler normalization preserves valid user values and orders droplet bounds', () => {
  const head = normalizeSprinklerHead({
    direction: [0.1, 0.2, -0.9],
    activation_mode: 'rti_runtime',
    mass_flow_rate: 0.25,
    droplet_min_diameter: 0.002,
    droplet_mean_diameter: 0.004,
    droplet_max_diameter: 0.001,
  })

  assert.deepEqual(head.direction, [0.1, 0.2, -0.9])
  assert.equal(head.activation_mode, 'rti_runtime')
  assert.equal(head.mass_flow_rate, 0.25)
  assert.equal(head.droplet_min_diameter, 0.001)
  assert.equal(head.droplet_mean_diameter, 0.002)
  assert.equal(head.droplet_max_diameter, 0.002)
})

test('workflow sprinkler default distinguishes missing activation from explicit zero', () => {
  const missing = normalizeSprinklerHead({ position: [0, 0, 3] })
  const explicitZero = normalizeSprinklerHead({ position: [0, 0, 3], activation_time: 0 })

  assert.equal(missing.activation_time, 0)
  assert.equal(explicitZero.activation_time, 0)
  assert.equal(Object.hasOwn(missing, 'activation_time'), true)
  assert.equal(Object.hasOwn(explicitZero, 'activation_time'), true)
})

test('legacy workflows receive safe Run execution defaults', () => {
  const workflow = normalizeWorkflowState({ solverConfig: { application: 'fireFoam' } })
  assert.deepEqual(workflow.runExecution, {
    target: 'local', working_directory: '', cpu_processes: 1,
    double_precision: false, gpu_enabled: false,
  })
})

test('Run execution settings survive workflow normalization', () => {
  const workflow = normalizeWorkflowState({ runExecution: { target: 'hpc', cpu_processes: 32, double_precision: true } })
  assert.equal(workflow.runExecution.target, 'hpc')
  assert.equal(workflow.runExecution.cpu_processes, 32)
  assert.equal(workflow.runExecution.double_precision, true)
  assert.equal(workflow.runExecution.gpu_enabled, false)
})
