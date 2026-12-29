import assert from 'node:assert/strict'
import { effectScope, nextTick, reactive } from 'vue'
import { test } from 'node:test'
import { useSolverSelectionController } from '../src/lib/solverSelectionController.js'

function makeController() {
  const workflow = reactive({
    geometry: { case_path: '/cases/demo' },
    solverConfig: { application: 'fireFoam', profile: 'profile-old', fire_phase: 'free_burn' },
    solver: { application: 'fireFoam', profile: 'profile-old' },
    physics: { enabledModels: ['transport.newtonian'] },
  })
  const controlDict = reactive({ application: 'fireFoam' })
  const emitted = []
  const calls = []
  const solverClient = {
    list: async () => ({ data: {
      default_fire_profile: 'profile-a',
      solvers: [{ key: 'profile-a', application: 'fireFoam', available: true, description: 'Fire profile' }],
    } }),
    capabilityStatus: async (...args) => {
      calls.push(args)
      return { data: { profile: args[1], available: true, capabilities: ['radiation'] } }
    },
  }
  const scope = effectScope()
  let controller
  scope.run(() => {
    controller = useSolverSelectionController({
      workflow,
      solverClient,
      controlDict,
      emit: (...args) => emitted.push(args),
    })
  })
  return { controller, workflow, controlDict, emitted, calls, scope }
}

test('solver selection controller snapshots profile state and commits wizard context', async () => {
  const { controller, controlDict, emitted, scope } = makeController()
  assert.equal(controlDict.application, 'fireFoam')
  await controller.loadSolvers()
  assert.equal(controller.availableSolvers.value.length, 1)
  controller.openSolverWizard()
  controller.setWizardValue('flowMode', 'transient')
  controller.setWizardValue('compressibility', 'incompressible')
  controller.setWizardValue('phaseModel', 'single')
  controller.applySolverWizard()
  assert.equal(controller.solverWizardOpen.value, false)
  assert.equal(emitted[0][0], 'update')
  assert.equal(emitted[0][1].solver.application, 'pimpleFoam')
  assert.equal(emitted[0][1].physics.settings.flowMode, 'transient')
  assert.match(controller.solverWizardNotice.value, /Context applied/)
  scope.stop()
})

test('capability audit uses the selected profile and current Case', async () => {
  const { controller, calls, scope } = makeController()
  await controller.loadSolvers()
  await controller.refreshCapabilityStatus()
  assert.deepEqual(calls, [['/cases/demo', 'profile-a', undefined]])
  assert.equal(controller.capabilityStatus.value.available, true)
  assert.equal(controller.capabilityError.value, '')
  scope.stop()
})

test('advertised FM package stages existing workflow metadata and rejects an unknown package', async () => {
  const { controller, emitted, scope } = makeController()
  await controller.loadSolvers()
  controller.availableSolvers.value[0].atomic_bundles = ['fm-charring-rack']
  controller.capabilityBundle.value = 'fm-charring-rack'
  controller.firePhase.value = 'free_burn'
  controller.onCapabilityBundleChange()
  assert.equal(emitted[0][1].solverConfig.capability_bundle, 'fm-charring-rack')
  assert.equal(emitted[0][1].solverConfig.fire_phase, 'free_burn')
  controller.capabilityBundle.value = 'unknown-package'
  controller.onCapabilityBundleChange()
  assert.equal(emitted.length, 1)
  scope.stop()
})

test('switching to a Case without solver selection clears the former Case package', async () => {
  const { controller, workflow, scope } = makeController()
  await controller.loadSolvers()
  controller.capabilityBundle.value = 'fm-charring-rack'
  controller.firePhase.value = 'startup'
  workflow.geometry.case_path = '/cases/another'
  workflow.solverConfig = null
  await nextTick()
  assert.equal(controller.capabilityBundle.value, '')
  assert.equal(controller.firePhase.value, 'free_burn')
  scope.stop()
})

test('ranked profile choice is a local draft, audits that candidate and applies its exact identity', async () => {
  const { controller, emitted, calls, scope } = makeController()
  await controller.loadSolvers()
  controller.availableSolvers.value.push({ key: 'profile-b', application: 'fireFoam', available: true, openfoam_version: 'v2206' })
  controller.openSolverWizard()
  controller.setWizardValue('combustion', true)
  controller.selectSolverCandidate('profile:profile-b')
  assert.equal(controller.solverWizardResult.value.candidate.key, 'profile-b')
  assert.equal(emitted.length, 0)
  await controller.refreshCapabilityStatus()
  assert.deepEqual(calls, [['/cases/demo', 'profile-b', undefined]])
  controller.applySolverWizard()
  assert.equal(emitted[0][1].solver.profile, 'profile-b')
  assert.equal(emitted[0][1].solverConfig.profile, 'profile-b')
  assert.equal(emitted[0][1].solverConfig.capability_bundle, null)
  scope.stop()
})

test('changing physical decisions clears a manual candidate and rejects an obsolete audit response', async () => {
  const { controller, workflow, scope } = makeController()
  await controller.loadSolvers()
  controller.openSolverWizard()
  controller.selectSolverCandidate('profile:profile-a')
  assert.equal(controller.solverWizardResult.value.candidate.key, 'profile-a')
  controller.setWizardValue('compressibility', 'incompressible')
  assert.notEqual(controller.solverWizardResult.value.candidate.key, 'profile-a')
  controller.cancelSolverWizard()
  controller.openSolverWizard()
  controller.selectSolverCandidate('profile:profile-a')
  const audit = controller.refreshCapabilityStatus()
  workflow.geometry.case_path = '/cases/other'
  await nextTick(); await audit
  assert.equal(controller.capabilityStatus.value, null)
  assert.equal(controller.capabilityBusy.value, false)
  scope.stop()
})

test('an unregistered family never borrows the previous profile for context or audit', async () => {
  const { controller, emitted, calls, scope } = makeController()
  await controller.loadSolvers()
  controller.openSolverWizard()
  controller.setWizardValue('flowMode', 'transient')
  controller.setWizardValue('compressibility', 'incompressible')
  controller.setWizardValue('phaseModel', 'multiphase')
  controller.applySolverWizard()
  const update = emitted[0][1]
  assert.equal(update.solver.application, 'interFoam')
  assert.equal(update.solver.profile, null)
  assert.match(update.solverConfig.description, /interFoam family/)
  controller.syncSolverConfig(update.solverConfig)
  assert.equal(controller.solverProfile.value, '')
  await controller.refreshCapabilityStatus()
  assert.deepEqual(calls, [])
  scope.stop()
})
