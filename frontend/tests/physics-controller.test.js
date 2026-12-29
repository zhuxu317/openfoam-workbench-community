import assert from 'node:assert/strict'
import { reactive, ref } from 'vue'
import { test } from 'node:test'
import { usePhysicsController } from '../src/lib/physicsController.js'

function makeController() {
  const workflow = reactive({
    geometry: { case_path: '/cases/demo' },
    solverConfig: { application: 'fireFoam', profile: 'fire' },
    physicalModel: null,
  })
  const selected = ref('other')
  const emitted = []
  const calls = []
  const solverClient = {
    physicalModelStatus: async casePath => {
      calls.push(['status', casePath])
      return { data: {
        pyrolysis: { zones: [{ region: 'solid0' }] },
        materials: [{ region: 'solid1' }],
        runtime: { validated: true },
      } }
    },
    createPyrolysisValidationCase: async payload => {
      calls.push(['create', payload])
      return { data: {
        physical_model: { pyrolysis: { zones: [{ region: 'solid0' }] } },
        workflow_patch: { caseName: 'pyrolysis_pmma_validation', geometry: { case_path: '/cases/pyrolysis' } },
      } }
    },
  }
  const controller = usePhysicsController({
    workflow,
    selected: () => selected.value,
    solverClient,
    emit: (...args) => emitted.push(args),
    pickError: error => String(error?.message || error),
  })
  return { controller, workflow, selected, emitted, calls }
}

test('physics controller refreshes status and derives solid targets', async () => {
  const { controller, emitted, calls } = makeController()
  await controller.refreshPhysicsStatus()
  assert.deepEqual(calls[0], ['status', '/cases/demo'])
  assert.equal(emitted[0][0], 'physical-model-status')
  assert.equal(emitted[0][1].casePath, '/cases/demo')
  assert.equal(emitted[0][1].status.runtime.validated, true)
  assert.deepEqual(controller.solidInitialTargetRegions.value, [
    { value: 'solid0', label: 'Solid · solid0' },
    { value: 'solid1', label: 'Solid · solid1' },
  ])
  assert.equal(controller.physicsBusy.value, false)
})

test('physics controller serializes validation-case input and emits workflow patch', async () => {
  const { controller, calls, emitted } = makeController()
  controller.pyrolysisValidation.case_name = 'pmma_check'
  controller.pyrolysisValidation.end_time = '45'
  controller.pyrolysisValidation.delta_t = '0.25'
  controller.pyrolysisValidation.material.rho = '1200'
  await controller.createPyrolysisValidationCase()
  const payload = calls.find(call => call[0] === 'create')[1]
  assert.equal(payload.case_name, 'pmma_check')
  assert.equal(payload.end_time, 45)
  assert.equal(payload.delta_t, 0.25)
  assert.equal(payload.material.rho, 1200)
  assert.equal(payload.overwrite, false)
  assert.equal(emitted[0][1].geometry.case_path, '/cases/pyrolysis')
  assert.equal(controller.physicsStatus.value.pyrolysis.zones[0].region, 'solid0')
})
