import assert from 'node:assert/strict'
import { effectScope, reactive, ref } from 'vue'
import { test } from 'node:test'
import { useSourcePropertiesController } from '../src/lib/sourcePropertiesController.js'

function makeController(deferred = null) {
  const workflow = reactive({
    geometry: { case_path: '/cases/demo' },
    solverConfig: { application: 'fireFoam' },
    pluginRevision: 'rev-1',
  })
  const controlDict = reactive({ application: 'fireFoam', end_time: 1 })
  const solverProfile = ref('profile-a')
  const emitted = []
  const calls = []
  const solverClient = {
    sourceProperties: async payload => {
      calls.push(payload)
      if (deferred) await deferred
      return { data: {
        name: payload.name,
        properties: payload.name === 'controlDict'
          ? { application: 'pimpleFoam', end_time: 2 }
          : { ddt: 'backward' },
        warnings: ['review generated entry'],
        saved_revision: 'rev-2',
      } }
    },
  }
  const scope = effectScope()
  let controller
  scope.run(() => {
    controller = useSourcePropertiesController({
      workflow,
      solverClient,
      solverProfile,
      controlDict,
      emit: (...args) => emitted.push(args),
    })
  })
  return { controller, workflow, controlDict, calls, emitted, scope }
}

test('source properties controller applies validated controlDict response', async () => {
  const { controller, controlDict, calls, emitted, scope } = makeController()
  await controller.applyPropertiesToSource('controlDict', controlDict)
  assert.equal(calls[0].application, 'fireFoam')
  assert.equal(calls[0].solver_profile, 'profile-a')
  assert.equal(calls[0].expected_revision, 'rev-1')
  assert.equal(controlDict.application, 'pimpleFoam')
  assert.equal(controlDict.end_time, 2)
  assert.deepEqual(controller.sourceWarnings.controlDict, ['review generated entry'])
  assert.deepEqual(emitted, [
    ['saved-input', { case_path: '/cases/demo', revision: 'rev-2' }],
    ['update', { solverConfig: { application: 'pimpleFoam' } }],
    ['draft-change', false],
  ])
  assert.equal(controller.sourceApplyState.busy, '')
  assert.match(controller.sourceApplyState.message, /controlDict updated/)
  scope.stop()
})

test('source properties controller hydrates fvSchemes without crossing dictionary state', async () => {
  const { controller, controlDict, calls, scope } = makeController()
  await controller.applyPropertiesToSource('fvSchemes', controller.schemes)
  assert.equal(calls[0].name, 'fvSchemes')
  assert.equal(controller.schemes.ddt, 'backward')
  assert.equal(controller.solution.solver_p_rgh, 'GAMG')
  assert.equal(controlDict.application, 'fireFoam')
  scope.stop()
})

test('obsolete source Apply after A→B→A cannot hydrate the current Case', async () => {
  let release
  const deferred = new Promise(resolve => { release = resolve })
  const { controller, workflow, controlDict, emitted, scope } = makeController(deferred)
  const pending = controller.applyPropertiesToSource('controlDict', controlDict)
  workflow.geometry = { case_path: '/cases/other' }
  workflow.geometry = { case_path: '/cases/demo' }
  release()
  await pending
  assert.equal(controlDict.end_time, 1)
  assert.deepEqual(emitted, [])
  assert.equal(controller.sourceApplyState.message, '')
  scope.stop()
})

test('newer native form edits survive Apply response and retain dirty state', async () => {
  let release
  const deferred = new Promise(resolve => { release = resolve })
  const { controller, controlDict, emitted, scope } = makeController(deferred)
  const pending = controller.applyPropertiesToSource('controlDict', controlDict)
  controlDict.end_time = 9
  release()
  await pending
  assert.equal(controlDict.end_time, 9)
  assert.equal(emitted.some(([name]) => name === 'saved-input'), true)
  assert.equal(emitted.some(([name]) => name === 'draft-change'), false)
  assert.match(controller.sourceApplyState.message, /newer edits remain unsaved/)
  scope.stop()
})

test('same-Case geometry readback does not invalidate a pending source Apply', async () => {
  let release
  const deferred = new Promise(resolve => { release = resolve })
  const { controller, workflow, controlDict, emitted, scope } = makeController(deferred)
  const pending = controller.applyPropertiesToSource('controlDict', controlDict)
  workflow.geometry = { case_path: '/cases/demo', observed: true }
  release()
  await pending
  assert.equal(controlDict.end_time, 2)
  assert.equal(emitted.some(([name]) => name === 'saved-input'), true)
  scope.stop()
})

test('superseding saved revision cannot be replaced by an older source Apply response', async () => {
  let release
  const deferred = new Promise(resolve => { release = resolve })
  const { controller, workflow, controlDict, emitted, scope } = makeController(deferred)
  const pending = controller.applyPropertiesToSource('controlDict', controlDict)
  workflow.pluginRevision = 'rev-3'
  release()
  await pending
  assert.equal(controlDict.end_time, 1)
  assert.deepEqual(emitted, [])
  assert.match(controller.sourceApplyState.message, /reload the current inputs/)
  scope.stop()
})
