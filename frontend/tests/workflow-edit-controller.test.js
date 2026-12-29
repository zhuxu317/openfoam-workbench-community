import assert from 'node:assert/strict'
import { reactive, ref, watch } from 'vue'
import { test } from 'node:test'
import { useWorkflowHistory } from '../src/lib/workflowHistory.js'
import { useWorkflowEditController } from '../src/lib/workflowEditController.js'

function clone(value) {
  return JSON.parse(JSON.stringify(value))
}

function makeController() {
  const workflow = reactive({
    caseName: 'demo',
    solverConfig: { application: 'fireFoam' },
    geometry: { case_path: '/cases/demo' },
  })
  const workflowHistory = useWorkflowHistory({ clone })
  const currentNode = ref('')
  const workflowDirty = ref(false)
  const workflowDirtyKeys = ref([])
  const workflowDirtyReason = ref('')
  const caseMessage = ref('')
  const saveError = ref('old')
  const savedAt = ref('previous')
  const scheduled = []
  let persisted = 0
  const controller = useWorkflowEditController({
    workflow,
    workflowHistory,
    prepareWorkflowPatch: patch => ({ patch: { ...patch } }),
    normalizeWorkflowState: value => clone(value),
    cloneWorkflow: clone,
    currentNode,
    workflowDirty,
    workflowDirtyKeys,
    workflowDirtyReason,
    caseMessage,
    saveError,
    savedAt,
    persistWorkflowRecovery: () => { persisted += 1 },
    scheduleWorkflowCheckpoint: label => scheduled.push(label),
  })
  return {
    controller, workflow, workflowHistory, currentNode, workflowDirty,
    workflowDirtyKeys, workflowDirtyReason, caseMessage, saveError, savedAt,
    scheduled, get persisted() { return persisted },
  }
}

test('workflow edit controller applies patches and records edit metadata', () => {
  const state = makeController()
  state.controller.onUpdate({ solverConfig: { application: 'pimpleFoam' } })
  assert.equal(state.workflow.solverConfig.application, 'pimpleFoam')
  assert.equal(state.workflowDirty.value, true)
  assert.deepEqual(state.workflowDirtyKeys.value, ['solverConfig'])
  assert.equal(state.workflowDirtyReason.value, 'solverConfig')
  assert.equal(state.saveError.value, '')
  assert.equal(state.savedAt.value, '')
  assert.deepEqual(state.scheduled, ['workflow edit'])
  assert.equal(state.persisted, 1)

  state.controller.onUpdate({ _focusNode: 'solver_select' })
  assert.equal(state.currentNode.value, 'solver_select')
})

test('workflow edit controller preserves job-only updates and supports undo/redo', () => {
  const state = makeController()
  state.controller.onUpdate({ jobId: 'job-1' })
  assert.equal(state.workflow.jobId, 'job-1')
  assert.equal(state.workflowDirty.value, false)

  state.controller.onUpdate({ caseName: 'changed' })
  state.controller.undoWorkflow()
  assert.equal(state.workflow.caseName, 'demo')
  assert.equal(state.caseMessage.value, 'undid the last workflow edit')
  state.controller.redoWorkflow()
  assert.equal(state.workflow.caseName, 'changed')
  assert.equal(state.caseMessage.value, 'redid the workflow edit')
  assert.deepEqual(state.scheduled, ['workflow edit', 'undo', 'redo'])
  assert.equal(state.persisted, 3)
})

test('restoring a snapshot preserves same-Case identity and removes obsolete values without a temporary empty Case', () => {
  const state = makeController(), observed = []
  const stop = watch(() => state.workflow.geometry?.case_path, path => observed.push(path), { flush: 'sync' })
  state.workflow.obsolete = 'remove me'
  state.controller.restoreWorkflowSnapshot({ caseName: 'demo', geometry: { case_path: '/cases/demo', revision: 2 } })
  assert.deepEqual(observed, [], 'same-Case readback must not invalidate report/navigation watchers')
  assert.equal(state.workflow.geometry.revision, 2)
  assert.equal(Object.hasOwn(state.workflow, 'obsolete'), false)
  assert.equal(Object.hasOwn(state.workflow, 'solverConfig'), false)
  state.controller.restoreWorkflowSnapshot({ caseName: 'other', geometry: { case_path: '/cases/other' } })
  assert.deepEqual(observed, ['/cases/other'], 'a real Case change is still observed immediately')
  state.controller.restoreWorkflowSnapshot({ caseName: 'empty', geometry: null })
  assert.deepEqual(observed, ['/cases/other', undefined])
  stop()
})
