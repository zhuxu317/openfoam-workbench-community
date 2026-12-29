/**
 * Owns workflow edit application and bounded undo/redo coordination.
 *
 * Persistence/checkpoint policy stays injectable so App can retain its existing
 * case-session and revision guards while this module owns edit state changes.
 */
export function useWorkflowEditController({
  workflow,
  workflowHistory,
  prepareWorkflowPatch,
  normalizeWorkflowState,
  cloneWorkflow,
  currentNode,
  workflowDirty,
  workflowDirtyKeys,
  workflowDirtyReason,
  caseMessage,
  saveError,
  savedAt,
  persistWorkflowRecovery,
  scheduleWorkflowCheckpoint,
}) {
  function onUpdate(patch) {
    const focusNode = patch?._focusNode
    if (Object.keys(patch).length === 1 && Object.hasOwn(patch, 'jobId')) {
      workflow.jobId = patch.jobId
      return
    }
    const prepared = prepareWorkflowPatch(patch, workflow)
    patch = prepared.patch
    if (focusNode && !Object.keys(patch).length) {
      currentNode.value = focusNode
      return
    }

    if (!Object.keys(patch).length) return
    workflowHistory.record(workflow)
    Object.assign(workflow, patch)
    if (focusNode) currentNode.value = focusNode
    workflowDirty.value = true
    workflowDirtyKeys.value = [...new Set([...workflowDirtyKeys.value, ...Object.keys(patch)])]
    workflowDirtyReason.value = Object.keys(patch).join(', ')
    saveError.value = ''
    savedAt.value = ''
    persistWorkflowRecovery()
    scheduleWorkflowCheckpoint('workflow edit')
  }

  function restoreWorkflowSnapshot(snapshot) {
    const next = normalizeWorkflowState(cloneWorkflow(snapshot))
    workflowHistory.withSuspended(() => {
      // Preserve same-Case identity for synchronous watchers during readback.
      Object.assign(workflow, next)
      for (const key of Object.keys(workflow)) {
        if (!Object.hasOwn(next, key)) delete workflow[key]
      }
    })
  }

  function undoWorkflow() {
    const snapshot = workflowHistory.undo(workflow)
    if (!snapshot) return
    restoreWorkflowSnapshot(snapshot)
    workflowDirty.value = true
    workflowDirtyKeys.value = ['history']
    workflowDirtyReason.value = 'undo'
    caseMessage.value = 'undid the last workflow edit'
    persistWorkflowRecovery()
    scheduleWorkflowCheckpoint('undo')
  }

  function redoWorkflow() {
    const snapshot = workflowHistory.redo(workflow)
    if (!snapshot) return
    restoreWorkflowSnapshot(snapshot)
    workflowDirty.value = true
    workflowDirtyKeys.value = ['history']
    workflowDirtyReason.value = 'redo'
    caseMessage.value = 'redid the workflow edit'
    persistWorkflowRecovery()
    scheduleWorkflowCheckpoint('redo')
  }

  return {
    onUpdate,
    restoreWorkflowSnapshot,
    undoWorkflow,
    redoWorkflow,
  }
}
