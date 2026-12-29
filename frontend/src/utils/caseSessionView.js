import { canonicalCasePath } from './caseScope.js'
import { nativeFilesPending } from './nativeBoxSetup.js'

export function caseSessionView({ workflow, saved, observation, generation, loading = false, workflowDirty = false,
  sourceDirty = false, configurationDirty = false, recoveryReview = false, conflict = false, geometryReview = null,workflowDirtyKeys=[] }) {
  const casePath = canonicalCasePath(workflow.geometry?.case_path)
  const current = saved && casePath && canonicalCasePath(saved.case_path) === casePath ? saved : null
  const observed = observation && observation.generation === generation
    && casePath && observation.casePath === casePath ? observation : null
  const caseStatus = { ...(observed?.caseStatus || {}), ...(current?.case_status || {}) }
  if (geometryReview) { caseStatus.mesh_synchronization = 'stale'; caseStatus.inspection_status = 'stale' }
  if (current?.case_status?.has_mesh === false) {
    delete caseStatus.mesh_boundary_patches
    delete caseStatus.native_boundary_conditions
  }
  const dirty = workflowDirty || sourceDirty || configurationDirty || recoveryReview || conflict
  return {
    identity: { casePath, caseId: current?.case_id || '', generation, loading },
    saved: current,
    draft: { dirty, workflowDirty, sourceDirty, configurationDirty, recoveryReview, conflict,workflowKeys:[...workflowDirtyKeys],
      configuration: workflow.configurationDraft || null },
    evidence: { source: current ? 'saved-server-inputs' : observed ? 'server-case-load' : 'unverified-workflow-observation',
      observation: observed ? { source: 'server-case-load', casePath, generation,
        inputRevision: null, freshness: 'observed-on-load' } : null,
      revision: current?.revision || null, caseStatus,
      geometryReview,
      preparation: current?.configuration?.preparation || null,
      nativeFilesPending: geometryReview ? true : current ? nativeFilesPending(current.configuration) : null,
      inspectionStatus: geometryReview ? 'stale' : current?.case_status?.inspection_status || 'not_checked',
      draftChecked: false, qualifiedToRun: false },
  }
}
