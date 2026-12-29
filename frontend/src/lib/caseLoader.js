// Show a short diagnostic, never the raw API payload or a host path.
export function caseLoadReason(error) {
  const detail = error?.response?.data?.detail
  const issue = Array.isArray(detail) ? detail[0] : detail
  const message = typeof issue === 'string' ? issue : issue?.msg || issue?.message || error?.message
  if (typeof message === 'string' && message.trim() && !/[<>\[\]{}\\/\r\n]/.test(message)) {
    return message.trim().slice(0, 240)
  }
  return 'Check the selected Case and its input files.'
}

/**
 * Case loading controller. It coordinates the request gate and workflow
 * application, while callers provide UI-specific state and side effects.
 */
export function createCaseLoader({
  api,
  caseApi,
  workflow,
  caseGate,
  caseSession,
  caseLoading,
  caseDetails,
  workflowDirty,
  workflowDirtyKeys,
  currentNode,
  caseMessage,
  connectionRef,
  cancelPendingWorkflowCheckpoint,
  beginCaseTransition,
  finishCaseTransition,
  canonicalCasePath,
  emptyWorkflow,
  restoreWorkflowSnapshot,
  clearWorkflowState,
  initialNodeForWorkflow,
  invalidateCaseAssets,
}) {
  const http = caseApi || api

  async function loadServerCase(casePath, {
    preserveUi = false,
    interaction = false,
    initialNode = '',
    canApply = () => true,
  } = {}) {
    cancelPendingWorkflowCheckpoint()
    const requestedCase = canonicalCasePath(casePath)
    const token = preserveUi
      ? caseGate.capture(requestedCase)
      : beginCaseTransition(requestedCase)
    let response
    let loadEvidenceToken
    try {
      if (!interaction && !preserveUi) await connectionRef.value?.selectCase(casePath)
      if (!caseGate.accepts(token, requestedCase)) return null
      loadEvidenceToken = caseSession.captureCaseLoadEvidence(token)
      response = caseApi
        ? await http.load(casePath)
        : await http.post('/api/case/load', { case_path: casePath })
    } catch (error) {
      if (!preserveUi && token.generation === caseGate.generation) caseLoading.value = false
      throw error
    }
    if (!caseGate.accepts(token, requestedCase) || !canApply()) return null

    const resolvedCase = canonicalCasePath(
      response.data.workflow_patch?.geometry?.case_path || casePath,
    )
    if (!finishCaseTransition(token, resolvedCase)) return null

    const snapshot = {
      ...emptyWorkflow(response.data.case_name),
      ...(response.data.workflow_patch || {}),
    }
    if (preserveUi) {
      const selectedNode = currentNode.value
      restoreWorkflowSnapshot(snapshot)
      currentNode.value = selectedNode
    } else {
      clearWorkflowState()
      restoreWorkflowSnapshot(snapshot)
      currentNode.value = initialNode || initialNodeForWorkflow(workflow)
    }

    caseSession.onCaseLoadEvidence(response.data, loadEvidenceToken)
    workflowDirty.value = false
    workflowDirtyKeys.value = []
    if (workflow.geometry?.case_path) invalidateCaseAssets(workflow.geometry.case_path)
    caseDetails.value = {
      bytes_on_disk: response.data.bytes_on_disk,
      metadata_source: response.data.metadata_source,
      schema_version: response.data.schema_version,
      compatibility: response.data.compatibility,
      has_results: response.data.has_results,
      n_time_dirs: response.data.n_time_dirs,
    }
    caseMessage.value = ''
    return response.data
  }

  return { loadServerCase }
}
