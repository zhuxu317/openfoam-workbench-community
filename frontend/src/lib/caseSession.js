import { formatDate } from '../i18n/index.js'
import { computed, nextTick, onScopeDispose, reactive, ref, watch } from 'vue'
import { canonicalCasePath, createCaseRequestGate } from '../utils/caseScope.js'
import { sameWorkflowSettings, versionedWorkflowConfiguration } from '../utils/caseSave.js'
import { savePresentation } from '../utils/savePresentation.js'
import { workflowDraftFields, workflowDraftValues, workflowDraftKey, makeWorkflowDraft, readWorkflowDraft, writeWorkflowDraft, workflowRestoreBlock, workflowDraftRows } from '../utils/workflowDraft.js'
import { normalizeRunExecution } from '../utils/solverExecution.js'
import { nativeFilesPending } from '../utils/nativeBoxSetup.js'
import { caseSessionView } from '../utils/caseSessionView.js'
import {runControlIssues, sameRunControls} from '../utils/runControls.js'

export function emptyWorkflow(caseName = '') {
  return {
    caseName,
    projectDescription: null,
    geometry: null,
    geometryGroups: [],
    managedGeometryGroups: [],
    pluginRevision: null,
    labels: null,
    labelsViewUrl: null,
    jobId: null,
    solverConfig: null,
    bcOverrides: [],
    monitors: {
      cross_sections: [], patch_monitors: [], volume_monitors: [],
      cloud_monitors: [], probes: [], iso_surfaces: [],
    },
    paperSpecification: null,
    benchmarkSeed: null,
    firePhysicalModel: null,
    externalHeatFluxes: [],
    airflow: { forced_boundaries: [], porous_cell_zones: [] },
    sources: [],
    initial: { uniform_defaults: [], regions: [] },
    suppression: { enabled: true, wall_interaction: 'rebound', surface_film: false, sprinklers: [] },
    materials: { assignments: [], library_schema: 1 },
    measurements: { schema_version: 1, unit: 'm', items: [] },
    physicsMeshPlan: null,
    freeBurnGate: null,
    resultArtifacts: { patch_temperature: {} },
    caseStatus: {},
    snapshots: { enabled: false, interval: 100 },
    runExecution: normalizeRunExecution(),
  }
}

/** @param {import('./caseSession').CaseSessionOptions} options */
export function useCaseSession(options) {
  const solverApi = options.solverApi || {
    list: (config = {}) => options.api.get('/api/solver/list', config),
  }
  const workbenchApi = options.workbenchApi || {
    execute: (payload, config = {}) =>
      options.api.post('/api/codex-bridge/execute', payload, config),
    caseById: (caseId, config = {}) =>
      options.api.get('/api/codex-bridge/cases/' + caseId, config),
  }
  let disposed = false, saveAttempt = 0, evidenceEpoch = 0, loadSequence = 0
  const caseLoadEvidence = ref(null)
  const subscriptions = []
  const subscribe = (...args) => { const stop = watch(...args); subscriptions.push(stop); return stop }
  const caseDetails = ref(null)
  function cloneWorkflow(value = workflow) { return JSON.parse(JSON.stringify(value)) }
  const workflow = reactive(emptyWorkflow())
  const caseGate = createCaseRequestGate()
  const caseGeneration = ref(0)
  const caseLoading = ref(false)
  const caseScopeKey = computed(() => {
    void caseGeneration.value
    return canonicalCasePath(workflow.geometry?.case_path) || caseGate.caseKey
  })

  function setCaseScope(token) {
    if (token.generation !== caseGeneration.value) {
      saveAttempt++
      saveBusy.value = false
      savedCaseEvidence.value = null
      caseLoadEvidence.value = null
      evidenceEpoch++
      codexSavedRevision.value = null
      sourceDraft.value = false
      configurationDirty.value = false
      configurationConflict.value = false
      geometryRevisionReview.value = null
    }
    caseGeneration.value = token.generation
    options.setRequestScope?.(token)
  }

  function beginCaseTransition(casePath = '') {
    options.cancelCheckpoint?.()
    const previousPath = canonicalCasePath(workflow.geometry?.case_path)
    const token = caseGate.begin(casePath)
    setCaseScope(token)
    caseLoading.value = true
    caseDetails.value = null
    resetWorkflowRecovery()
    workflowDirty.value = false
    workflowDirtyKeys.value = []
    options.resetView?.(casePath, previousPath)
    return token
  }

  function finishCaseTransition(token, resolvedCasePath = token.caseKey) {
    if (token.generation !== caseGate.generation) return false
    caseGate.adopt(resolvedCasePath, token)
    setCaseScope(token)
    caseLoading.value = false
    return true
  }

  const workflowDirty = ref(false)
  const workflowDirtyReason = ref('')
  const workflowDirtyKeys = ref([])
  const draftRecoveryReview = ref(false)
  function recoveryKey(path) { return `ofw:unsaved-review:v1:${encodeURIComponent(canonicalCasePath(path))}` }
  function clearDraftRecoveryReview() {
    const path = workflow.geometry?.case_path
    try { if (path) workflowStorage().removeItem(recoveryKey(path)) } catch {}
    draftRecoveryReview.value = false
  }
  const codexSavedRevision = ref(null)
  const sourceDraft = ref(false)
  const savedCaseEvidence = ref(null)
  const configurationDirty = ref(false), configurationConflict = ref(false)
  const saveBusy = ref(false)
  const saveError = ref('')
  const savedAt = ref('')
  const savedRevisionReview = ref(null)
  const geometryRevisionReview = ref(null)

  function noteGeometryRevision({ casePath, revision }) {
    if (canonicalCasePath(casePath) !== canonicalCasePath(workflow.geometry?.case_path)) return
    if (revision === (workflow.geometry?.params?.studio_revision || '')) return
    geometryRevisionReview.value = { casePath, revision,
      message: 'Geometry changed in another tab.', detail: 'Local edits are kept. Review the saved geometry before replacing this tab.' }
    caseLoadEvidence.value = null
    evidenceEpoch++
    workflow.caseStatus = { ...workflow.caseStatus, mesh_synchronization: 'stale', inspection_status: 'stale' }
  }

  function acknowledgeGeometryRevision({ casePath, revision }) {
    if (canonicalCasePath(casePath) === canonicalCasePath(workflow.geometry?.case_path)
        && revision === (workflow.geometry?.params?.studio_revision || '')) geometryRevisionReview.value = null
  }
  const unsavedSources = computed(() => [
    workflowDirty.value ? `Workflow: ${workflowDirtyReason.value || 'browser workflow edit'}` : '',
    sourceDraft.value ? 'Properties/source form: local unsaved input' : '',
    configurationDirty.value ? 'Engineering draft JSON: local edits not saved' : '',
    draftRecoveryReview.value ? 'Browser edits existed before this page was rebuilt. Review local drafts and saved revision before continuing.' : '',
  ].filter(Boolean))
  const manualFilesPending = computed(() => nativeFilesPending(savedCaseEvidence.value?.configuration))
  const workflowRecovery = ref(null)
  const workflowRecoveryError = ref('')
  const workflowRecoveryStored = ref(false)
  let draftIdentity = null, draftBase = null, draftBaseRevision = '', draftStoredText = null
  let restoredWorkflowDraft = false
  function workflowStorage() { try { return options.storage || globalThis.sessionStorage } catch { return null } }
  function resetWorkflowRecovery() {
    workflowRecovery.value = null; workflowRecoveryError.value = ''; workflowRecoveryStored.value = false
    draftIdentity = null; draftBase = null; draftBaseRevision = ''; draftStoredText = null
    restoredWorkflowDraft = false
    savedAt.value = ''; saveError.value = ''; savedRevisionReview.value = null
  }
  function inspectWorkflowRecovery(saved) {
    const key = workflowDraftKey(saved)
    if (!key) return
    if (key !== workflowDraftKey(draftIdentity)) {
      resetWorkflowRecovery()
      draftIdentity = { workspace_id: saved.workspace_id, case_id: saved.case_id, case_path: saved.case_path }
      draftBase = workflowDraftValues(workflowDirty.value ? { ...emptyWorkflow(), ...saved.workflow } : workflow)
      draftBaseRevision = saved.revision
      const result = readWorkflowDraft(workflowStorage(), draftIdentity)
      workflowRecovery.value = result.draft
      workflowRecoveryError.value = result.error
      try { draftStoredText = workflowStorage().getItem(key) } catch {}
      if (result.draft || result.error) draftRecoveryReview.value = true
      else if (workflowDirty.value) persistWorkflowRecovery()
    } else if (!workflowDirty.value && !workflowRecovery.value) {
      draftBase = workflowDraftValues(workflow)
      draftBaseRevision = saved.revision
    }
  }
  function persistWorkflowRecovery() {
    if (workflowRecovery.value || (draftRecoveryReview.value && workflowRecoveryError.value)) {
      workflowRecoveryError.value = 'Earlier stored draft retained. Current edits cannot replace it until you review or discard that draft.'
      return
    }
    if (!draftIdentity || canonicalCasePath(draftIdentity.case_path) !== canonicalCasePath(workflow.geometry?.case_path) || !draftBase || !draftBaseRevision) {
      workflowRecoveryError.value = 'Workflow recovery requires the saved Case identity and revision. Keep this page open.'
      return
    }
    const draft = makeWorkflowDraft(draftIdentity, draftBaseRevision, draftBase, workflowDraftValues(workflow))
    if (!writeWorkflowDraft(workflowStorage(), draftIdentity, draft, draftStoredText)) {
      workflowRecoveryStored.value = false
      workflowRecoveryError.value = 'Workflow draft could not be stored. Keep this page open; recovery is not guaranteed.'
      return
    }
    draftStoredText = draft.changes.length ? JSON.stringify(draft) : null
    workflowRecoveryStored.value = Boolean(draft.changes.length)
    workflowRecoveryError.value = ''
  }
  function acknowledgeWorkflowRecovery(snapshot, revision, fields = Object.keys(workflowDraftFields)) {
    if (!draftBase || workflowRecovery.value) return
    const values = workflowDraftValues(snapshot)
    for (const field of fields) draftBase[field] = values[field]
    draftBaseRevision = revision
    persistWorkflowRecovery()
  }
  const workflowRecoveryRows = computed(() => workflowDraftRows(workflowRecovery.value, savedCaseEvidence.value?.workflow))
  const workflowRecoveryBlock = computed(() => workflowRestoreBlock(workflowRecovery.value, savedCaseEvidence.value,
    workflowDraftValues(workflow), workflowDirty.value || sourceDraft.value || configurationDirty.value))
  function restoreLocalWorkflowDraft() {
    if (workflowRecoveryBlock.value) return
    const draft = workflowRecovery.value
    options.beforeRecoveryRestore?.()
    for (const row of draft.changes) {
      // Preserve fields outside this stage's explicit recovery scope.
      workflow[row.field] = row.value === null ? null : {
        ...Object.fromEntries(Object.entries(workflow[row.field] || {}).filter(([key]) => !workflowDraftFields[row.field].includes(key))),
        ...cloneWorkflow(row.value),
      }
    }
    workflowDirty.value = true
    workflowDirtyKeys.value = draft.changes.map(row => row.field)
    workflowDirtyReason.value = workflowDirtyKeys.value.join(', ')
    draftBase = workflowDraftValues(workflow)
    for (const row of draft.changes) draftBase[row.field] = cloneWorkflow(row.base)
    draftBaseRevision = savedCaseEvidence.value.revision
    workflowRecovery.value = null; draftRecoveryReview.value = false
    restoredWorkflowDraft = true
    persistWorkflowRecovery()
  }
  function discardStoredWorkflowDraft() {
    if (!draftIdentity || !writeWorkflowDraft(workflowStorage(), draftIdentity, null, draftStoredText)) {
      workflowRecoveryError.value = 'Stored workflow content could not be discarded. It remains unacknowledged.'
      return
    }
    workflowRecovery.value = null; workflowRecoveryError.value = ''; draftStoredText = null
    workflowRecoveryStored.value = false
    clearDraftRecoveryReview()
    if (workflowDirty.value) persistWorkflowRecovery()
  }
  const saveView = computed(() => savePresentation({ busy: saveBusy.value, error: saveError.value,
    unsaved: unsavedSources.value, external: geometryRevisionReview.value || savedRevisionReview.value, filesPending: manualFilesPending.value,
    savedAt: savedAt.value ? formatDate(savedAt.value) : '', recoveryError: workflowRecoveryError.value }))
  const saveStatus = computed(() => saveView.value.status)
  const saveStatusDetail = computed(() => saveView.value.details.join('; '))
  subscribe(() => workflow.geometry?.case_path, path => {
    if (draftIdentity && canonicalCasePath(path) !== canonicalCasePath(draftIdentity.case_path)) resetWorkflowRecovery()
    try { draftRecoveryReview.value = Boolean(path && workflowStorage().getItem(recoveryKey(path))) }
    catch { draftRecoveryReview.value = false }
  })
  subscribe([workflowDirty, sourceDraft], () => {
    if (!(workflowDirty.value || sourceDraft.value) || !workflow.geometry?.case_path) return
    try { workflowStorage().setItem(recoveryKey(workflow.geometry.case_path), '1') } catch {}
  })
  function captureCaseLoadEvidence(token = caseGate.capture()) {
    return { ...token, evidenceEpoch, loadSequence: ++loadSequence }
  }
  function onCaseLoadEvidence(loaded, token) {
    const path = canonicalCasePath(loaded?.case_path)
    if (disposed || !caseGate.accepts(token, path) || token.evidenceEpoch !== evidenceEpoch || token.loadSequence !== loadSequence
        || path !== canonicalCasePath(workflow.geometry?.case_path)
        || path !== canonicalCasePath(loaded.workflow_patch?.geometry?.case_path)) return false
    caseLoadEvidence.value = { casePath: path, generation: token.generation,
      caseStatus: cloneWorkflow(loaded.workflow_patch.caseStatus || {}) }
    return true
  }
  function onCaseEvidence(saved, token = caseGate.capture()) {
    if (disposed || !caseGate.accepts(token, saved?.case_path)) return false
    if (saved.case_path !== workflow.geometry?.case_path) return
    const previous = savedCaseEvidence.value
    if ((previous && (previous.revision !== saved.revision || previous.case_id !== saved.case_id
        || previous.workspace_id !== saved.workspace_id))
        || (caseLoadEvidence.value?.caseStatus.has_mesh === true && saved.case_status?.has_mesh === false)) {
      evidenceEpoch++
      caseLoadEvidence.value = null
    }
    savedCaseEvidence.value = saved
    inspectWorkflowRecovery(saved)
    workflow.caseStatus = { ...workflow.caseStatus, ...saved.case_status }
    return true
  }
  function onStaticCheck(report, token = caseGate.capture()) {
    if (disposed || !caseGate.accepts(token, workflow.geometry?.case_path)) return false
    if (report.case_id !== savedCaseEvidence.value?.case_id) return
    savedCaseEvidence.value = { ...savedCaseEvidence.value, case_status: {
      ...savedCaseEvidence.value.case_status, inspection_status: report.input_revision === savedCaseEvidence.value.revision ? 'current' : 'stale',
      checked_at: report.checked_at, inspection_result: report.overall,
      mesh_synchronization: report.mesh?.synchronization,
      ...(report.mesh?.evidence ? { mesh_evidence: report.mesh.evidence,
        mesh_quality: report.mesh.evidence.check_mesh_ok === false ? 'failed'
          : report.mesh.evidence.check_mesh_ok === true ? 'observed_pass' : 'not_checked' } : {}),
    } }
  }
  function workflowSnapshot() {
    return {
      geometryGroups: workflow.geometryGroups,
      caseName: workflow.caseName,
      geometry: workflow.geometry,
      labels: workflow.labels,
      labelsViewUrl: workflow.labelsViewUrl,
      monitors: workflow.monitors,
      paperSpecification: workflow.paperSpecification,
      benchmarkSeed: workflow.benchmarkSeed,
      firePhysicalModel: workflow.firePhysicalModel,
      externalHeatFluxes: workflow.externalHeatFluxes,
      airflow: workflow.airflow,
      sources: workflow.sources,
      initial: workflow.initial,
      suppression: workflow.suppression,
      materials: workflow.materials,
      measurements: workflow.measurements,
      physicsMeshPlan: workflow.physicsMeshPlan,
      freeBurnGate: workflow.freeBurnGate,
      snapshots: workflow.snapshots,
      runExecution: workflow.runExecution,
      solverConfig: workflow.solverConfig,
      bcOverrides: workflow.bcOverrides,
      jobId: workflow.jobId,
    }
  }

  async function saveVersionedWorkflow(runDraft = null) {
    const saved = savedCaseEvidence.value
    const selected = cloneWorkflow(workflow.solverConfig)
    const submittedKeys = [...workflowDirtyKeys.value]
    const submittedWorkflow = cloneWorkflow(workflowSnapshot())
    const submittedText = JSON.stringify(submittedWorkflow)
    const token = caseGate.capture(workflow.geometry.case_path)
    const baseline = saved?.configuration?.configuration
    if (!saved?.case_id || !saved?.revision || !baseline)
      throw new Error('The versioned Case has no current configuration or revision. Reload saved evidence before retrying.')
    let preset = null
    if (submittedKeys.includes('solverConfig')) {
      const { data: solverList } = await solverApi.list()
      preset = (solverList.solvers || []).find(item => item.key === selected?.profile)
    }
    const configuration = versionedWorkflowConfiguration(runDraft?.configuration || baseline, submittedWorkflow, saved.workflow, preset, submittedKeys)
    const controlErrors = runControlIssues(configuration)
    if (controlErrors.length) throw new Error(controlErrors.join(' '))
    const currentRunDraft = () => !runDraft || JSON.stringify(options.configurationEditor?.()?.runControlDraft?.()) === JSON.stringify(runDraft)
    if (!caseGate.accepts(token, workflow.geometry?.case_path) || JSON.stringify(workflowSnapshot()) !== submittedText || !currentRunDraft())
      return { status: 'not_applied', detail: 'The Case or local inputs changed before save; no update was applied.' }
    if (!runDraft && sameWorkflowSettings(baseline, configuration)) {
      workflowDirty.value = false
      workflowDirtyKeys.value = []
      workflowDirtyReason.value = ''
      if (!sourceDraft.value) clearDraftRecoveryReview()
      acknowledgeWorkflowRecovery(submittedWorkflow, saved.revision, submittedKeys)
      return { status: 'saved', revision: saved.revision }
    }
    const action = { kind: 'save_case_configuration', configuration }
    const request = { case_id: saved.case_id, expected_revision: saved.revision, action }
    const headers = { 'X-Workbench-UI': '1' }
    const { data: preview } = await workbenchApi.execute({
      ...request, preview: true, request_id: crypto.randomUUID(),
    }, { headers })
    if (!caseGate.accepts(token, workflow.geometry.case_path) || JSON.stringify(workflowSnapshot()) !== submittedText || !currentRunDraft())
      return { status: 'not_applied', detail: 'The Case or browser selection changed before save; no update was applied.' }
    if ((preview.changes || []).some(change => change.name === 'freeform.scad'))
      throw new Error('This selection would change geometry. Review its preview in Engineering draft before applying.')
    const { data: applied } = await workbenchApi.execute({
      ...request, action: { ...action, preview_id: preview.preview_id }, request_id: crypto.randomUUID(),
    }, { headers })
    if (applied.status !== 'applied') throw new Error(`${applied.status}: ${JSON.stringify(applied.error || applied.recovery)}`)
    const { data: reopened } = await workbenchApi.caseById(saved.case_id, { headers })
    if (reopened.revision !== applied.revision || !sameWorkflowSettings(reopened.configuration?.configuration, configuration)
      || (runDraft && !sameRunControls(reopened.configuration?.configuration, configuration)))
      throw new Error('The save response could not be verified against server state; keep the local draft and inspect the operation.')
    if (!caseGate.accepts(token, workflow.geometry.case_path))
      return { status: 'partial', detail: 'Earlier changes were saved to the original Case, but the browser switched Case. Review its target before saving again.' }
    onCaseEvidence(reopened, token)
    const controlsAcknowledged = !runDraft || options.configurationEditor?.()?.acknowledgeRunControls?.(reopened, runDraft)
    codexSavedRevision.value = reopened.revision
    workflow.pluginRevision = reopened.revision
    if ((runDraft && controlsAcknowledged) || !configurationDirty.value) workflow.configurationDraft = reopened.configuration.configuration
    const acknowledgedWorkflow = { ...submittedWorkflow, solverConfig: reopened.workflow.solverConfig, snapshots: reopened.workflow.snapshots, runExecution: reopened.workflow.runExecution }
    if (JSON.stringify(workflowSnapshot()) !== submittedText) {
      acknowledgeWorkflowRecovery(acknowledgedWorkflow, reopened.revision, submittedKeys)
      return { status: 'partial', revision: reopened.revision, detail: 'Earlier changes saved; new edits remain.' }
    }
    for (const key of submittedKeys) workflow[key] = cloneWorkflow(reopened.workflow[key])
    acknowledgeWorkflowRecovery(acknowledgedWorkflow, reopened.revision, submittedKeys)
    workflowDirty.value = false
    workflowDirtyKeys.value = []
    workflowDirtyReason.value = ''
    if (!sourceDraft.value) clearDraftRecoveryReview()
    return controlsAcknowledged ? { status: 'saved', revision: reopened.revision }
      : {status:'partial',revision:reopened.revision,detail:'Earlier run settings saved; newer simulation-control edits remain for review.'}
  }

  async function saveCase() {
    if (saveBusy.value || !workflow.geometry?.case_path) return
    const saveToken = caseGate.capture(workflow.geometry.case_path)
    options.cancelCheckpoint?.()
    const attempt = ++saveAttempt
    saveBusy.value = true
    saveError.value = ''
    try {
      const sourceConflict = options.sourceReviewMessage?.()
      if (sourceConflict) throw new Error(sourceConflict)
      if (geometryRevisionReview.value) throw new Error('Geometry changed on the server. Review it before saving a Case snapshot; local edits are kept.')
      if (workflowRecovery.value || (workflowRecoveryError.value && draftRecoveryReview.value))
        throw new Error('Review the stored workflow draft before saving current inputs.')
      if (sourceDraft.value && !workflowDirty.value)
        throw new Error('A Properties/source form is still being edited. Save it there first; the Case draft was not discarded.')
      if (draftRecoveryReview.value && !workflowDirty.value && !configurationDirty.value)
        throw new Error('Earlier browser edits need review. Open Review unsaved changes before claiming this Case is saved.')
      let result = { status: 'saved' }
      if (workflow.configurationDraft) {
        if (workflowDirty.value && (!workflowDirtyKeys.value.length || workflowDirtyKeys.value.some(key => !['solverConfig', 'snapshots', 'runExecution'].includes(key))))
          throw new Error(`No versioned save mapping for ${workflowDirtyKeys.value.join(', ') || workflowDirtyReason.value}. The browser edit remains unsaved.`)
        const runDraft = workflowDirty.value && configurationDirty.value && workflowDirtyKeys.value.length === 1 && workflowDirtyKeys.value[0] === 'runExecution'
          ? options.configurationEditor?.()?.runControlDraft?.() : null
        const mergeRun = Boolean(runDraft && runDraft.case_id === savedCaseEvidence.value?.case_id && runDraft.revision === savedCaseEvidence.value?.revision)
        if (workflowDirty.value && configurationDirty.value && !mergeRun)
          throw new Error('Both workflow settings and Engineering draft JSON changed. Review them together before saving either version.')
        if (workflowDirty.value) result = await saveVersionedWorkflow(mergeRun ? runDraft : null)
        else if (configurationDirty.value) result = await options.configurationEditor?.()?.saveCurrent()
      } else if (workflowDirty.value) result = await options.checkpointWorkflow('Save Case')
      if (!caseGate.accepts(saveToken, workflow.geometry?.case_path)) return
      if (result?.status === 'partial') {
        savedAt.value = new Date().toISOString()
        options.message = result.detail || 'Earlier changes saved; new edits remain.'
        return
      }
      if (result?.status === 'not_applied') {
        options.message = result.detail
        return
      }
      if (result?.status !== 'saved') throw new Error(result?.detail || 'The server did not confirm a Case save.')
      if (result.saved) onCaseEvidence(result.saved)
      if (unsavedSources.value.length) {
        savedAt.value = new Date().toISOString()
        options.message = `Earlier changes saved; ${unsavedSources.value.join('; ')} remain unsaved.`
        return
      }
      savedAt.value = new Date().toISOString()
      if (/^(Case saved on server|Not fully saved:|Not saved:)/.test(options.message)) options.message = ''
    } catch (error) {
      if (!caseGate.accepts(saveToken, workflow.geometry?.case_path)) return
      saveError.value = options.pickError(error)
      options.message = `Not fully saved: ${saveError.value}`
    } finally { if (!disposed && attempt === saveAttempt && caseGate.accepts(saveToken, workflow.geometry?.case_path)) saveBusy.value = false }
  }

  const sessionView = computed(() => caseSessionView({ workflow, saved: savedCaseEvidence.value,
    generation: caseGeneration.value, loading: caseLoading.value, workflowDirty: workflowDirty.value,
    observation: caseLoadEvidence.value, sourceDirty: sourceDraft.value, configurationDirty: configurationDirty.value,
    recoveryReview: draftRecoveryReview.value, conflict: configurationConflict.value || Boolean(geometryRevisionReview.value),
    geometryReview: geometryRevisionReview.value,workflowDirtyKeys:workflowDirtyKeys.value }))
  function dispose() {
    if (disposed) return
    disposed = true
    saveAttempt++
    caseGate.begin('')
    caseLoadEvidence.value = null
    evidenceEpoch++
    for (const stop of subscriptions) stop()
    options.cancelCheckpoint?.()
  }
  subscribe(() => workflow.geometry?.case_path, path => {
    const key = canonicalCasePath(path)
    // Snapshot hydration deletes and restores properties within the same generation.
    if (!caseLoading.value && key && key !== caseGate.caseKey) setCaseScope(caseGate.begin(key))
  }, { flush: 'sync' })
  onScopeDispose(dispose)
  return { workflow, caseGate, caseGeneration, caseLoading, caseScopeKey, caseDetails, setCaseScope, beginCaseTransition, finishCaseTransition, workflowDirty, workflowDirtyReason, workflowDirtyKeys, draftRecoveryReview, clearDraftRecoveryReview, codexSavedRevision, sourceDraft, savedCaseEvidence, configurationDirty, configurationConflict, saveBusy, saveError, savedAt, savedRevisionReview, geometryRevisionReview, noteGeometryRevision, acknowledgeGeometryRevision, unsavedSources, manualFilesPending, workflowRecovery, workflowRecoveryError, workflowRecoveryStored, resetWorkflowRecovery, inspectWorkflowRecovery, persistWorkflowRecovery, acknowledgeWorkflowRecovery, workflowRecoveryRows, workflowRecoveryBlock, restoreLocalWorkflowDraft, discardStoredWorkflowDraft, saveView, saveStatus, saveStatusDetail, onCaseEvidence, onStaticCheck, workflowSnapshot, saveVersionedWorkflow, saveCase, sessionView, captureCaseLoadEvidence, onCaseLoadEvidence, dispose,
    get restoredWorkflowDraft() { return restoredWorkflowDraft },
  }
}
