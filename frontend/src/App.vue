<script setup>
import { createSurfaces, surfaceKey } from './lib/surfaceSelection'
import SurfaceSelectionEditor from './components/SurfaceSelectionEditor.vue'
import { flowKey, useExternalFlow } from './lib/externalFlow'
import CodexFollow from './components/CodexFollow.vue'
import { setupText as reviewText } from './utils/guidedSetup'
import CaseInputChanges from './components/CaseInputChanges.vue'
import { controlDraftReview } from './utils/propertyPanels.js'
import { uiText } from './i18n/index.js'
import LanguageSelector from './components/LanguageSelector.vue'
import { computed, nextTick, reactive, ref, onMounted, onUnmounted, watch, provide } from 'vue'
import axios from 'axios'
import {useSceneLibrary,sceneId,sceneNode} from './lib/sceneLibrary.js'
import { caseClient } from './lib/caseClient.js'
import { geometryClient } from './lib/geometryClient.js'
import { geometryStudioClient } from './lib/geometryStudioClient.js'
import SolverChangeReview from './components/SolverChangeReview.vue'
import { provideSettingsPages } from './lib/settingsPages.js'
import ExternalCadLauncher from './components/ExternalCadLauncher.vue'
import { geometryAuthoring } from './utils/geometryAuthoring.js'
import { createGeometrySynchronization } from './lib/geometrySynchronization.js'
import { solverClient } from './lib/solverClient.js'
import { workbenchClient } from './lib/workbenchClient.js'
import { FolderOpen, FolderPlus, FolderTree, FolderCode, History, Download, LoaderCircle, FileUp, FileSearch, FileCog, Box, Server } from '@lucide/vue'
import { version as frontendVersion } from '../package.json'
import CaseSaveControl from './components/CaseSaveControl.vue'
import FrontendUpdateNotice from './components/FrontendUpdateNotice.vue'
import TaskManager from './components/TaskManager.vue'

import './workspace.css'
import TreeNav from './components/TreeNav.vue'
import Properties from './components/Properties.vue'
import Viewport from './components/Viewport.vue'
import CodexConnection from './components/CodexConnection.vue'
import ServerDirectory from './components/ServerDirectory.vue'
import CaseConfiguration from './components/CaseConfiguration.vue'
import GeometryBoundaryDialog from './components/GeometryBoundaryDialog.vue'
import {geometryBoundaryScope,assignGeometryBoundarySets} from './utils/geometryBoundarySets.js'
import {assignBodyToRegion} from './utils/regionAssignments.js'
import { useSettingsSuggestions } from './lib/settingsSuggestions'
import { useCaseNavigation } from './lib/caseNavigationController.js'
import { caseLoadReason, createCaseLoader } from './lib/caseLoader.js'
import { useCaseOperationsController } from './lib/caseOperationsController.js'
import { useLayoutController } from './lib/layoutController.js'
import SuggestionReference from './components/SuggestionReference.vue'
import { interactionReference } from './utils/interactionReferences'
import CaseReadiness from './components/CaseReadiness.vue'
import Splitter from './components/Splitter.vue'
import CasePicker from './components/CasePicker.vue'
import SourceEditor from './components/SourceEditor.vue'
import CaseOverview from './components/CaseOverview.vue'
import StudyWorkspace from './components/StudyWorkspace.vue'
import GeometryStudio from './components/GeometryStudio.vue'
import ProjectDeployment from './components/ProjectDeployment.vue'
import ProjectSchematic from './components/ProjectSchematic.vue'
import CustomSystemWorkspace from './components/CustomSystemWorkspace.vue'
import TemplateLibrary from './components/TemplateLibrary.vue'
import { useWorkspaceNavigation, initialNodeForWorkflow, workspaceNode, workspaceTabUrl, workspaceTabName, workspaceEntryFromLocation, openWorkspaceTab, initializeWorkspacePage } from './lib/workspaceNavigation.js'
import { invalidateCaseAssets } from './stores/caseAssets'
import { normalizeSprinklerHead, normalizeWorkflowState } from './utils/workflowState'
import {
  isVsCodeMode,
  notifyHostReady,
  onHostMessage,
  postHostMessage,
  setApiRequestScope,
} from './lib/apiTransport'
import { canonicalCasePath } from './utils/caseScope'
import { emptyWorkflow, useCaseSession } from './lib/caseSession'
import { sceneValidationMessage } from './lib/sceneGeneration'
import { engineeringMarkers } from './utils/engineeringMarkers'
import { resolvePhysicsNodes } from './utils/openfoamWorkflowRegistry'
import { useWorkflowHistory } from './lib/workflowHistory.js'
import { useWorkflowEditController } from './lib/workflowEditController.js'
import { prepareWorkflowPatch } from './lib/workflowPatch.js'
import { shortDraftRevision, draftTimestamp } from './utils/workflowDraft'

function pickError(error) {
  const detail = error?.response?.data?.detail
  const sceneMessage = sceneValidationMessage(detail || error?.sceneDetail)
  if (sceneMessage) return sceneMessage
  if (typeof detail === 'string') return detail
  if (detail && typeof detail === 'object') return JSON.stringify(detail)
  return error?.message || String(error)
}

initializeWorkspacePage(window)

// ---------- workflow -------------------------------------------------------

const externalSourceReview = ref(null)
const boundaryDraft = ref(false)
const sourceEditorDirty = ref(false)
const sourcePane = ref(null)
const sourcePanelRef = ref(null)
const cadDraft = ref(false)
const sourceBlocked = ref(false)
const sourceReviewDialog = ref(null)
const sourceReviewBusy = ref(false)
const sourceReviewError = ref('')
const sourceReviewSaved = ref(null)
const sourceReviewChoices = ref({})
const draftSourcePaths = ref(new Set())
let draftControlsBase = null
let draftControlsFormBase = null

function onPropertiesDraft(value) {
  if (value && !sourceDraft.value) {
    draftControlsBase = savedCaseEvidence.value?.controls || null
    draftControlsFormBase = propertiesRef.value?.controlDraft() || null
  }
  sourceDraft.value = Boolean(value)
  if (!value) draftSourcePaths.value = new Set()
  else draftSourcePaths.value = new Set([...draftSourcePaths.value, typeof value === 'string' ? value : ''])
}
const caseSession = useCaseSession({
  api: axios,
  solverApi: solverClient,
  workbenchApi: workbenchClient,
  setRequestScope: setApiRequestScope, pickError,
  configurationEditor: () => configurationRef.value,
  checkpointWorkflow, cancelCheckpoint: cancelPendingWorkflowCheckpoint,
  resetView: resetCaseView,
  beforeRecoveryRestore: () => { workflowHistory.record(workflow) },
  sourceReviewMessage: () => externalSourceReview.value?.pending
    ? uiText('mesh.editorChangedDraft', { file: externalSourceReview.value.path }) : '',
  get message() { return caseMessage.value },
  set message(value) { caseMessage.value = value },
})
const { workflow, caseGate, caseGeneration, caseLoading, caseScopeKey, caseDetails, setCaseScope, beginCaseTransition, finishCaseTransition, workflowDirty, workflowDirtyReason, workflowDirtyKeys, draftRecoveryReview, clearDraftRecoveryReview, codexSavedRevision, sourceDraft, savedCaseEvidence, configurationDirty, configurationConflict, saveBusy, saveError, savedAt, savedRevisionReview, geometryRevisionReview, unsavedSources, manualFilesPending, workflowRecovery, workflowRecoveryError, workflowRecoveryStored, resetWorkflowRecovery, inspectWorkflowRecovery, persistWorkflowRecovery, acknowledgeWorkflowRecovery, workflowRecoveryRows, workflowRecoveryBlock, restoreLocalWorkflowDraft, discardStoredWorkflowDraft, saveView, saveStatus, saveStatusDetail, onCaseEvidence, onStaticCheck, workflowSnapshot, saveVersionedWorkflow, saveCase, sessionView } = caseSession
provide(flowKey, useExternalFlow(computed(() => workflow.geometry), () => savedCaseEvidence.value?.revision || workflow.pluginRevision))
const caseConflict = computed(() => configurationConflict.value || Boolean(geometryRevisionReview.value) || Boolean(externalSourceReview.value?.pending))
const inputChanges = computed(() => savedCaseEvidence.value?.case_path === workflow.geometry?.case_path
  ? savedCaseEvidence.value?.input_changes : null)
function hasLocalCaseDrafts() {
  return boundaryDraft.value || sourceEditorDirty.value || cadDraft.value || workflowDirty.value || sourceDraft.value || configurationDirty.value || draftRecoveryReview.value || configurationConflict.value
}

function resetCaseView(casePath, previousPath) {
  viewportRef.value?.invalidateCaseScope?.()
  geometryUiState.value = {}
  engineeringVisibility.value = { hiddenIds: [], hiddenKinds: [] }
  geometryBoundaryError.value = ''
  surfaceBoundaryScope.value = null
  clearWorkflowState(canonicalCasePath(casePath).split('/').filter(Boolean).at(-1) || '')
  currentNode.value = 'solver_select'
  if (previousPath) void nextTick(() => invalidateCaseAssets(previousPath))
}

const navigation = useWorkspaceNavigation({ query: window.location.search, hash: window.location.hash,
  resize: () => window.dispatchEvent(new Event('resize')) })
const { currentNode, schematicMode, templatesOpen, geometryStudioStandalone,
  geometryStudioQuery, workspaceEntry, showProject, showWorkspace, openTemplates, closeTemplates } = navigation
provide('nativeFileScope', computed(() => [caseGeneration.value, currentNode.value, schematicMode.value]))
const reportFilesEntry = workspaceEntry?.system.id === 'report' && workspaceEntry.system.cell !== 'Plots'
const customSystemEntry=workspaceEntry?.system.id==='custom-system'?workspaceEntry.system.instanceId:''
const studyPage = ref(workspaceEntry?.system.cell === 'Knowledge' ? 'knowledge' : workspaceEntry?.system.cell === 'History' ? 'evidence' : 'document')
const geometryStudioOpen = ref(geometryStudioStandalone)
const projectEditState = computed(() => ({
  casePath: workflow.geometry?.case_path || '',
  dirty: workflowDirty.value || sourceDraft.value || configurationDirty.value || draftRecoveryReview.value,
  conflict: caseConflict.value,
}))
const caseSaveState = computed(() => ({
  caseKey: `${caseScopeKey.value}:${caseGeneration.value}`, savedAt: savedAt.value,
  disabled: !workflow.geometry?.case_path || caseLoading.value || saveBusy.value,
  busy: saveBusy.value, error: saveError.value, review: saveView.value.review,
  unsaved: unsavedSources.value.length > 0, status: saveStatus.value, statusKey: saveView.value.statusKey, detail: saveStatusDetail.value,
  title: saveError.value || (unsavedSources.value.length ? unsavedSources.value.join('; ') : uiText('project.saveCaseInputs')),
}))
async function reviewProjectSave() {
  await showWorkspace(currentNode.value)
  await nextTick()
  reviewUnsavedChanges()
}
function openSchematicWorkspace(system, onOpened) {
  if (!system.bound) return navigation.openSystem(system)
  const casePath = system.targetCasePath || workflow.geometry?.case_path
  if (openWorkspaceTab(window, casePath, system)) onOpened?.()
}
async function configureProjectSolver() {
  if (!schematicMode.value || caseLoading.value || !workflow.geometry) return
  currentNode.value = 'solver_select'
  await nextTick()
  propertiesRef.value?.openSolverWizard()
}
async function selectWorkspaceEntry(system = workspaceEntry?.system) {
  if (!system) return
  await navigation.openSystem(system)
  // Apply the explicit Project entry once. Subsequent tree selection and
  // passive Case refreshes leave the user's viewport choice intact.
  if (system.bound && ['foam-generic', 'simplefoam', 'firefoam'].includes(system.id)) {
    viewportRef.value?.showWorkspaceStage(system.cell)
  }
  if (system.id === 'report' && system.cell !== 'Plots') {
    studyPage.value = system.cell === 'Knowledge' ? 'knowledge' : system.cell === 'History' ? 'evidence' : 'document'
  }
}
function onWorkspaceLocation() {
  if (!workspaceEntry || caseLoading.value || canonicalCasePath(workflow.geometry?.case_path) !== canonicalCasePath(workspaceEntry.casePath)) return
  const target = workspaceEntryFromLocation(window.location.search, window.location.hash)
  if (target) void selectWorkspaceEntry(target.system)
}
const workspaceEntryError = ref('')
async function loadWorkspaceEntry() {
  if (!workspaceEntry || caseLoading.value) return
  workspaceEntryError.value = ''
  try {
    const target = workspaceEntryFromLocation(window.location.search, window.location.hash) || workspaceEntry
    const loaded = await loadServerCase(workspaceEntry.casePath, { interaction: true, initialNode: workspaceNode(target.system) })
    if (!loaded) return
    await selectWorkspaceEntry(workspaceEntryFromLocation(window.location.search, window.location.hash)?.system)
  } catch (error) {
    workspaceEntryError.value = `Could not open this workspace: ${pickError(error)}`
  }
}
onMounted(() => {
  if (!workspaceEntry) {
    const projectCase = new URLSearchParams(window.location.search).get('project_case')
    if (projectCase && !geometryStudioStandalone) void loadServerCase(projectCase, { destination: 'project', interaction: true })
      .catch(error => { caseMessage.value = `Could not open this Project: ${pickError(error)}` })
    return
  }
  window.name = workspaceTabName(window.location.href, workspaceEntry.casePath, workspaceEntry.system)
  history.replaceState(null, '', workspaceTabUrl(window.location.href, workspaceEntry.casePath, workspaceEntry.system))
  window.addEventListener('hashchange', onWorkspaceLocation)
  void loadWorkspaceEntry()
})
onUnmounted(() => window.removeEventListener('hashchange', onWorkspaceLocation))
watch(() => workflow.geometry?.case_path, path => {
  if (path && workspaceEntry && canonicalCasePath(path) !== canonicalCasePath(workspaceEntry.casePath)) window.name = ''
})
watch([schematicMode, () => workflow.caseName, () => workflow.solverConfig?.application], () => {
  const label = schematicMode.value ? 'Project' : geometryStudioStandalone ? 'Geometry Studio'
    : { geometry: 'Geometry', parameters: 'Parameters', report: 'Report' }[workspaceEntry?.system.id]
      || workflow.solverConfig?.application || 'Case Workspace'
  document.title = [label, workflow.caseName, 'OpenFOAM Workbench'].filter(Boolean).join(' · ')
}, { immediate: true })

// Template browsing never resets the active Case. Switching is explicit, and
// callbacks from an earlier Case generation cannot replace a newer selection.
function beforeTemplateImport() {
  if (caseLoading.value) return null
  if (unsavedSources.value.length || workflowDirty.value || sourceDraft.value || configurationDirty.value || caseConflict.value) {
    if (!window.confirm('The current Case has unsaved changes. Create and open a new Case, replacing these browser edits?')) return null
  }
  return { generation: caseGate.generation }
}
async function openTemplateCase(path, context) {
  if (!context || context.generation !== caseGate.generation) return false
  if (!await loadServerCase(path, { destination: 'project' })) return false
  const url = new URL(window.location.href)
  for (const key of ['workspace', 'case_path', 'system_id', 'cell']) url.searchParams.delete(key)
  url.searchParams.set('project_case', workflow.geometry.case_path)
  url.hash = ''
  window.history.replaceState(window.history.state, '', url)
  return true
}

const engineeringMarkerRows = computed(() => engineeringMarkers(workflow))
const engineeringVisibility = ref({ hiddenIds: [], hiddenKinds: [] })
function onEngineeringVisibility({ id, kind, visible }) {
  const key = id ? 'hiddenIds' : 'hiddenKinds'
  const value = id || kind
  const hidden = new Set(engineeringVisibility.value[key])
  if (visible) hidden.delete(value)
  else hidden.add(value)
  engineeringVisibility.value = { ...engineeringVisibility.value, [key]: [...hidden] }
}
async function focusEngineering(id) {
  const result = await viewportRef.value?.focusEngineeringObject?.(id)
  if (result?.status === 'unavailable') caseMessage.value = result.detail
}
const hoverParam = ref('')   // geometry param the user is hovering in Properties
let focusedParamTimer = null
function focusGeometryParam(name) {
  currentNode.value = 'geom_params'
  hoverParam.value = name
  if (focusedParamTimer) clearTimeout(focusedParamTimer)
  focusedParamTimer = setTimeout(() => {
    if (hoverParam.value === name) hoverParam.value = ''
  }, 3500)
}
const viewportRef = ref(null)
provide('captureDocumentFigures', async spec => {
  const current = () => workflow.geometry?.case_path === spec.casePath && savedCaseEvidence.value?.revision === spec.expectedRevision
    && !workflowDirty.value && !sourceDraft.value && !configurationDirty.value && !caseConflict.value && !draftRecoveryReview.value
  if (!current()) throw new Error('Save or resolve current Case drafts before generating figures from saved inputs.')
  if (!viewportRef.value) throw new Error('Open this Case in its solver workspace before capturing figures.')
  const figures = await viewportRef.value.captureDocumentFigures(spec)
  if (!current()) throw new Error('Saved inputs changed during capture. Refresh and retry; no figures were saved.')
  return figures
})
const geometryUiState = ref({})
const geometryBoundaryBusy = ref(false)
const geometryBoundaryError = ref('')
const surfaceBoundaryScope = ref(null),surfaceBoundaryError=ref('')
const surfaceBoundaryConfiguration=computed(()=>configurationRef.value?.boundaryContext?.configuration || workflow.configurationDraft)
const surfaceBoundaryBlock=computed(()=>{
  if(!surfaceBoundaryScope.value)return ''
  const context=configurationRef.value?.boundaryContext
  if(geometryRevisionReview.value)return 'Geometry changed on the server. Review the saved revision before assigning surface roles.'
  if(context?.busy || context?.incoming || context?.invalid || saveBusy.value || caseLoading.value)return 'Review the current Case revision or draft before editing surface roles.'
  try {
    const current=geometryBoundaryScope(workflow,surfaceBoundaryScope.value.selection)
    if(current.casePath!==surfaceBoundaryScope.value.casePath || current.revision!==surfaceBoundaryScope.value.revision
      || JSON.stringify(current.faces.map(face=>face.id).sort())!==JSON.stringify(surfaceBoundaryScope.value.faces.map(face=>face.id).sort()))
      return 'Geometry or group membership changed. Close this window and select the surfaces again.'
  }catch(error){return error.message}
  return ''
})
function openSurfaceBoundaryEditor(request) {
  surfaceBoundaryError.value=''
  if(request.casePath!==workflow.geometry?.case_path || request.revision!==workflow.geometry?.params?.studio_revision)return
  try {
    surfaceBoundaryScope.value=geometryBoundaryScope(workflow,request.selection)
    viewportRef.value?.showGeometry?.()
    if(request.selection.kind==='body')viewportRef.value?.applyGeometryTreeCommand?.({type:'select',kind:'body',bodyId:request.selection.id})
  }catch(error){caseMessage.value=pickError(error)}
}
function applySurfaceBoundaryRoles({role,replace}) {
  if(surfaceBoundaryBlock.value){surfaceBoundaryError.value=surfaceBoundaryBlock.value;return}
  try {
    const scope=surfaceBoundaryScope.value
    const result=assignGeometryBoundarySets(surfaceBoundaryConfiguration.value,scope,role,replace)
    configurationRef.value.stageGeometryBoundarySets({case_id:savedCaseEvidence.value?.case_id,sets:result.sets})
    caseMessage.value=`${result.count} surface roles staged; ${result.kept} kept. Save Case settings to persist them; native boundary files still require review.`
    surfaceBoundaryScope.value=null
  }catch(error){surfaceBoundaryError.value=pickError(error)}
}
function onAssignGeometryRegion(request) {
  if (caseLoading.value || saveBusy.value || geometryRevisionReview.value || request.casePath !== workflow.geometry?.case_path) return
  try {
    const scope = geometryBoundaryScope(workflow, { kind: 'body', id: request.stableId })
    if (request.geometryRevision && request.geometryRevision !== scope.revision) throw new Error('Geometry changed. Select this body again.')
    const model = assignBodyToRegion(surfaceBoundaryConfiguration.value, scope, request.region)
    configurationRef.value.stageRegionModel({ case_id: savedCaseEvidence.value?.case_id, model })
    viewportRef.value?.applyGeometryTreeCommand?.({ type: 'select', kind: 'body', bodyId: request.stableId })
    currentNode.value = 'regions_interfaces'
    caseMessage.value = 'Body-to-region assignment staged. Save Case settings, then review native mesh zones and paired interfaces.'
  } catch (error) { caseMessage.value = pickError(error) }
}

function onGeometryUiState(state) {
  geometryUiState.value = state || {}
}

function onGeometryCommand(command) {
  if (command.type === 'select' || command.type === 'select-display-group') {
    currentNode.value = command.kind === 'face' ? `geom_face:${command.faceId}` : 'geom_params'
    viewportRef.value?.showGeometry?.()
  }
  viewportRef.value?.applyGeometryTreeCommand?.(command)
}

const CAD_BOUNDARY_ROLES = new Set(['inlet', 'outlet', 'wall', 'symmetry', 'movingWall'])

async function onAssignGeometryBoundary({ faceId, role }) {
  if (!faceId || !CAD_BOUNDARY_ROLES.has(role) || geometryBoundaryBusy.value) return
  const geometry = workflow.geometry
  if (!geometry?.case_path) return
  if (geometry.params?.source !== 'freecad' && String(faceId).startsWith('cad_entity_')) {
    geometryBoundaryError.value = 'Inspection-only CAD faces cannot mutate OpenFOAM boundary conditions.'
    return
  }
  geometryBoundaryBusy.value = true
  geometryBoundaryError.value = ''
  currentNode.value = geometry.params?.source === 'freecad'
    ? `geom_face:${faceId}`
    : `bc_${faceId}`
  try {
    if (geometry.params?.source === 'freecad') { openGeometryStudioForOperation(''); return }
    const labels = [...(workflow.labels || [])]
    const index = labels.findIndex(label => label.patch === faceId)
    const current = index >= 0 ? labels[index] : {
      patch: faceId,
      color: [0.55, 0.55, 0.55],
      n_triangles: 0,
      confidence: 0,
      assignment_source: 'manual',
    }
    const next = {
      ...current,
      bc_type: role === 'wall' ? 'wall' : role === 'symmetry' ? 'symmetry' : 'patch',
      role,
      semantic_role: role,
    }
    if (index >= 0) labels[index] = next
    else labels.push(next)
    onUpdate({ labels })
  } catch (error) {
    geometryBoundaryError.value = pickError(error)
  } finally {
    geometryBoundaryBusy.value = false
  }
}

const externalGuidance = ref(null)
const guidanceNotice = ref('')
function openExternalGuidance(text = 'Discuss your Case goals in the current Codex chat with the Workbench plugin. Use New Case or Load Case for manual setup.', image = null, request = null) {
  externalGuidance.value = { text, image, request }; guidanceNotice.value = ''
}
const annotationContextDownload = computed(() => {
  if (!externalGuidance.value?.request) return ''
  const { image_data_url, original_image_data_url, ...context } = externalGuidance.value.request
  return 'data:application/json;charset=utf-8,' + encodeURIComponent(JSON.stringify(context, null, 2))
})
async function copyExternalGuidance() {
  try { await navigator.clipboard.writeText(externalGuidance.value.text); guidanceNotice.value = 'Copied. Paste into your chosen conversation.' }
  catch { guidanceNotice.value = 'Copy unavailable. Select the text here to copy manually.' }
}
function onAnnotationTask(task) {
  if (task.request?.case_path && task.request.case_path !== workflow.geometry?.case_path) return
  openExternalGuidance(task.userIntent || task.text || task.prompt || 'Review this annotated viewport in the current chat. Monitor setup needs explicit confirmation.', task.request?.image_data_url || task.image || task.image_data_url || null, task.request || null)
}
function onTutorialDraft(request) {
  if (!request?.casePath || request.casePath !== workflow.geometry?.case_path || caseLoading.value) { request?.done?.(false); return }
  openExternalGuidance(request.text)
  request.done?.(true)
}

const tutorialTreeRef = ref(null)
async function onTutorialFocus(request) {
  if (caseLoading.value || request.casePath !== workflow.geometry?.case_path) return
  layout.leftCollapsed = false
  await nextTick()
  tutorialTreeRef.value?.revealSection(request.section)
  await onTreeSelect(request.node)
}

// Tree section currently being modified by the AI agent (green dot + spinner)
const agentSection = ref(null)

// Refs/fns the AI agent dispatcher needs to drive Properties' form state
// directly. Properties.vue calls clientRefs.register({...}) once mounted.
const clientRefs = ref({})
const propertiesRef = ref(null)
const postProcessingPreview=ref(null)
function onPostProcessingPreview(payload){
  if(payload.casePath===workflow.geometry?.case_path)postProcessingPreview.value=payload
}
function locatePostProcessing(payload){
  if(payload.casePath===workflow.geometry?.case_path)viewportRef.value?.showPostProcessing?.(payload.mode,payload.pick)
}
watch(()=>workflow.geometry?.case_path,()=>{postProcessingPreview.value=null},{flush:'sync'})
const sceneLibrary=useSceneLibrary(()=>reportFilesEntry || geometryStudioStandalone || customSystemEntry?'':workflow.geometry?.case_path,plan=>propertiesRef.value?.syncScenePlan?.(plan))
const sceneDisplayStatus=reactive({id:'',message:''})
let sceneDisplaySequence=0
async function displayNamedScene(id){
  const scene=sceneLibrary.state.items.find(row=>row.id===id)
  const path=workflow.geometry?.case_path,sequence=++sceneDisplaySequence
  sceneDisplayStatus.id=id;sceneDisplayStatus.message='Opening saved view…'
  if(!scene?.view){sceneDisplayStatus.message='Capture a view for this scene before displaying it.';return}
  try{
    await nextTick()
    if(!viewportRef.value?.applySceneView)throw new Error('The viewport is still opening. Try Display again.')
    await viewportRef.value.applySceneView(scene.view)
    if(sequence!==sceneDisplaySequence || path!==workflow.geometry?.case_path)return
    sceneDisplayStatus.message=scene.view.input_revision && scene.view.input_revision!==(workflow.pluginRevision || sceneLibrary.state.inputRevision)
      ?'View restored. Saved inputs have changed; review the displayed data.':'Saved view restored.'
  }catch(error){if(sequence===sceneDisplaySequence && path===workflow.geometry?.case_path)sceneDisplayStatus.message=error.message}
}
async function onSceneAction({action,id,mode='current'}){
  const path=workflow.geometry?.case_path
  if(!path)return
  if(action==='create'){
    let view
    try{view=mode==='current'?await viewportRef.value.captureSceneView():{mode,camera:null,settings:{},input_revision:workflow.pluginRevision || ''}}
    catch(error){sceneLibrary.state.error=error.message;currentNode.value='results_scenes';return}
    if(path!==workflow.geometry?.case_path)return
    view.input_revision ||= sceneLibrary.state.inputRevision
    const scene=sceneLibrary.create(view,mode==='current'?'Scene':{geometry:'Geometry',mesh:'Mesh',results:'Scalar'}[mode])
    if(scene)currentNode.value=sceneNode(scene.id)
    return
  }
  const scene=sceneLibrary.state.items.find(row=>row.id===id)
  if(!scene)return
  if(action==='save')return sceneLibrary.persist(id)
  if(action==='delete'){if(await sceneLibrary.persist(id,true) && path===workflow.geometry?.case_path)currentNode.value='results_scenes';return}
  if(action==='duplicate'){const row=sceneLibrary.duplicate(id);if(row)currentNode.value=sceneNode(row.id);return}
  if(action==='capture'){
    try{const view=await viewportRef.value.captureSceneView();if(path===workflow.geometry?.case_path){view.input_revision ||= sceneLibrary.state.inputRevision;scene.view=view;sceneLibrary.state.message='Current view captured. Save scene to keep it.'}}
    catch(error){sceneLibrary.state.error=error.message}
    return
  }
  const alreadySelected=currentNode.value===sceneNode(id)
  currentNode.value=sceneNode(id)
  if(action==='display' && alreadySelected)return displayNamedScene(id)
}
watch(currentNode,node=>{const id=sceneId(node);if(id)void displayNamedScene(id)})
watch(()=>workflow.geometry?.case_path,()=>{sceneDisplaySequence++;sceneDisplayStatus.id='';sceneDisplayStatus.message=''})
const {
  navigation: caseNavigation,
  regionAdvice,
} = useCaseNavigation({
  api: axios,
  solverApi: solverClient,
  casePath: () => workflow.geometry?.case_path,
  caseRevision: () => savedCaseEvidence.value?.case_path === workflow.geometry?.case_path
    ? savedCaseEvidence.value?.revision : '',
})
function onRegisterClientRefs(refs) { clientRefs.value = refs }

const sourceEditor = reactive({
  open: false,
  context: '',
  initialPath: '',
  focusText: '',
  title: 'Related case files',
  fileRefs: [],
})
const sourceFallback = ref(null)
const trackedSources = new Map()
let inspectingSource = false
let openingSource = 0
const readNativeSource = async scope => (await solverClient.sourceFileRead(scope, { timeout: 5000 })).data

async function openNativeSource(request) {
  const attempt = ++openingSource
  const token = caseGate.capture()
  const fromPane = sourcePane.value === 'file'
  const relevant = () => attempt === openingSource && caseGate.accepts(token, workflow.geometry?.case_path)
    && (!fromPane || (sourcePane.value === 'file' && sourcePanelRef.value?.relativePath === request.initialPath))
  sourceFallback.value = null
  const opened = await openCodeEditor({
    ...request,
    readSource: readNativeSource,
    accept: relevant,
    onOpened: ({ revision, content, ...scope }) => {
      if (!trackedSources.has(scope.relative_path)) trackedSources.set(scope.relative_path, { scope, revision, content, token })
    },
  })
  if (!opened && relevant() && !fromPane)
    sourceFallback.value = request
}

async function inspectNativeSource(fromJournal = false) {
  if (inputChanges.value && (fromJournal !== true || !sourceDraft.value)) return
  if (!trackedSources.size || inspectingSource || sourceReviewBusy.value || document.hidden || caseLoading.value || saveBusy.value) return
  const tracked = [...trackedSources.values()]
  const { scope, token } = tracked[0]
  const isCurrent = () => trackedSources.get(scope.relative_path) === tracked[0] && caseGate.accepts(token, workflow.geometry?.case_path)
  const hasDrafts = () => hasLocalCaseDrafts() || Boolean(surfaceBoundaryScope.value) || sourceEditor.open
  if (!isCurrent()) return
  inspectingSource = true
  try {
    const observed = await Promise.allSettled(tracked.map(async file => {
      const current = await readNativeSource(file.scope)
      if (current.relative_path !== file.scope.relative_path || !current.revision) throw new Error('Source identity changed')
      return { file, revision: current.revision, content: current.content }
    }))
    if (!isCurrent()) return
    const changed = observed.flatMap((row, index) => {
      if (row.status === 'fulfilled') return row.value.file.revision === row.value.revision ? [] : [row.value]
      return row.reason.response?.status === 404 && tracked[index].revision ? [{ file: tracked[index], revision: '' }] : []
    })
    if (!changed.length) {
      if (observed.every(row => row.status === 'fulfilled') && externalSourceReview.value?.pending) externalSourceReview.value = null
      return
    }
    const change = { path: changed.map(({ file }) => file.scope.relative_path).join(', '), files: changed, pending: true }
    const meshInput = changed.some(({ file }) => /(?:^|\/)(blockMeshDict|snappyHexMeshDict|meshDict)$/.test(file.scope.relative_path))
    const markStale = () => {
      workflow.caseStatus = { ...workflow.caseStatus, inspection_status: 'stale',
        ...(meshInput ? { mesh_synchronization: 'stale' } : {}) }
    }
    const canApply = () => isCurrent() && !hasDrafts() && !caseLoading.value && !saveBusy.value
    if (!canApply()) {
      externalSourceReview.value = change
      markStale()
      return
    }
    externalSourceReview.value = change
    const loaded = await loadCaseWorkspace(scope.case_path, { preserveUi: true, canApply })
    if (!isCurrent()) return
    if (loaded) acceptSourceFiles(changed)
    externalSourceReview.value = { ...change, pending: !loaded, meshInput }
    markStale()
  } catch (error) {
    if (isCurrent()) caseMessage.value = pickError(error)
  } finally { inspectingSource = false }
}

function acceptSourceFiles(files) {
  for (const { file, revision, content } of files) Object.assign(file, { revision, content })
}

const reviewableControlDraft = computed(() => {
  return externalSourceReview.value?.pending && sourceDraft.value && draftSourcePaths.value.size === 1
    && draftSourcePaths.value.has('system/controlDict') && draftControlsBase && draftControlsFormBase
    && !workflowDirty.value && !configurationDirty.value && !configurationConflict.value
    && !draftRecoveryReview.value && !geometryRevisionReview.value && !sourceEditor.open && !surfaceBoundaryScope.value
})
const controlReviewRows = computed(() => {
  const current = propertiesRef.value?.controlDraft()
  const disk = sourceReviewSaved.value?.controls
  return reviewableControlDraft.value && current && disk
    ? controlDraftReview(draftControlsBase, draftControlsFormBase, current, disk) : []
})
const canKeepNumericsDraft = computed(() => reviewableControlDraft.value && sourceReviewSaved.value
  && sourceReviewSaved.value.controls?.application === draftControlsBase.application
  && controlReviewRows.value.every(row => !row.conflict || sourceReviewChoices.value[row.key]))

async function openExternalSourceReview() {
  sourceReviewError.value = ''
  sourceReviewSaved.value = null
  sourceReviewChoices.value = {}
  sourceReviewDialog.value?.showModal()
  if (!reviewableControlDraft.value) return
  const path = workflow.geometry?.case_path
  const token = caseGate.capture(path)
  sourceReviewBusy.value = true
  try {
    const { data: saved } = await workbenchClient.binding(path, { headers: { 'X-Workbench-UI': '1' } })
    if (caseGate.accepts(token, path) && reviewableControlDraft.value
        && canonicalCasePath(saved.case_path) === canonicalCasePath(path)) sourceReviewSaved.value = saved
  } catch (error) {
    if (caseGate.accepts(token, path)) sourceReviewError.value = pickError(error)
  } finally { sourceReviewBusy.value = false }
}

async function acceptExternalSource() {
  const review = externalSourceReview.value
  const casePath = workflow.geometry?.case_path
  const token = caseGate.capture(casePath)
  const current = () => caseGate.accepts(token, casePath) && externalSourceReview.value === review
  if (!review?.pending || !canKeepNumericsDraft.value || sourceReviewBusy.value) return
  sourceReviewBusy.value = true
  sourceReviewError.value = ''
  try {
    const [{ data: saved }, ...files] = await Promise.all([
      workbenchClient.binding(casePath, { headers: { 'X-Workbench-UI': '1' } }),
      ...review.files.map(({ file }) => readNativeSource(file.scope)),
    ])
    if (!current() || !canKeepNumericsDraft.value) return
    if (files.some((file, index) => file.revision !== review.files[index].revision)
        || !saved.revision || saved.case_id !== savedCaseEvidence.value?.case_id
        || canonicalCasePath(saved.case_path) !== canonicalCasePath(casePath)
        || saved.revision !== sourceReviewSaved.value.revision) {
      sourceReviewError.value = uiText('mesh.editorReviewChangedAgain')
      return
    }
    const rows = controlReviewRows.value
    const fieldsFromDisk = rows.filter(row => !row.conflict || sourceReviewChoices.value[row.key] === 'disk')
    propertiesRef.value?.mergeControlDraft(Object.fromEntries(fieldsFromDisk.map(row => [row.key, row.saved])))
    const revisedFormBase = { ...draftControlsFormBase, ...Object.fromEntries(rows.map(row => [row.key, row.saved])) }
    draftControlsBase = saved.controls
    draftControlsFormBase = revisedFormBase
    onCaseEvidence(saved, token)
    onSavedInput(saved)
    acceptSourceFiles(review.files)
    invalidateCaseAssets(casePath)
    const meshInput = review.files.some(({ file }) => /(?:^|\/)(blockMeshDict|snappyHexMeshDict|meshDict)$/.test(file.scope.relative_path))
    workflow.caseStatus = { ...workflow.caseStatus, inspection_status: 'stale',
      ...(meshInput ? { mesh_synchronization: 'stale' } : {}) }
    externalSourceReview.value = { ...review, pending: false, meshInput }
    sourceReviewDialog.value?.close()
  } catch (error) {
    if (current()) sourceReviewError.value = pickError(error)
  } finally { sourceReviewBusy.value = false }
}

watch(() => inputChanges.value?.revision, (revision, prior) => {
  if (!revision || revision === prior) return
  const latest = inputChanges.value?.events?.[0]
  if (latest?.revision === revision && latest.files.some(file => trackedSources.has(file.path))) {
    void inspectNativeSource(true)
  }
})
watch(caseGeneration, () => {
  boundaryDraft.value = false
  sourceEditorDirty.value = false
  trackedSources.clear()
  draftSourcePaths.value = new Set()
  draftControlsBase = null
  draftControlsFormBase = null
  sourceReviewSaved.value = null
  sourceReviewChoices.value = {}
  sourceReviewDialog.value?.close()
  sourceReviewError.value = ''
  sourceFallback.value = null
  externalSourceReview.value = null
  openingSource++
})
let sourceCheckTimer
onMounted(() => {
  if (isVsCodeMode || geometryStudioStandalone) return
  window.addEventListener('focus', inspectNativeSource)
  document.addEventListener('visibilitychange', inspectNativeSource)
  sourceCheckTimer = window.setInterval(inspectNativeSource, 6000)
})
onUnmounted(() => {
  trackedSources.clear()
  openingSource++
  window.removeEventListener('focus', inspectNativeSource)
  document.removeEventListener('visibilitychange', inspectNativeSource)
  window.clearInterval(sourceCheckTimer)
})

function revealSettings() {
  if (schematicMode.value) void showWorkspace('geom_params')
  openSimulationTree()
  shortInspector.value = false
}
function openCadPanel() {
  if (!workflow.geometry?.case_path) return openCasePicker()
  closeHeaderMenus()
  revealSettings()
  hideSourcePanel()
  sourcePane.value = 'cad'
}
function hideSourcePanel() {
  sourcePane.value = null
  sourceBlocked.value = false
  if (!sourceEditorDirty.value && !sourcePanelRef.value?.saving) sourceEditor.open = false
}
function returnToSettings() {
  dismissSettingsPages()
  hideSourcePanel()
}
function closeSourcePanel() {
  sourceEditor.open = false
  sourceBlocked.value = false
  sourcePane.value = null
}
function openSourceEditor(request) {
  if (request?.initialPath==='system/blockMeshDict' && geometryEditing.value.pending) {
    closeHeaderMenus()
    return configurationRef.value?.open('preparation')
  }
  if (!workflow.geometry?.case_path) {
    window.alert('Generate or load a case before opening OpenFOAM source files.')
    return
  }
  if (request?.preferEditor && !isVsCodeMode) {
    void openNativeSource(request)
    return
  }
  const legacy = {
    controlDict: { context: 'solver_controlDict', initialPath: 'system/controlDict', title: 'Solver › controlDict' },
    fvSchemes: { context: 'solver_schemes', initialPath: 'system/fvSchemes', title: 'Solver › fvSchemes' },
    fvSolution: { context: 'solver_solution', initialPath: 'system/fvSolution', title: 'Solver › fvSolution' },
  }
  const resolved = typeof request === 'string' ? legacy[request] : request
  revealSettings()
  sourcePane.value = 'file'
  if (sourceEditor.open && (sourcePanelRef.value?.dirty || sourcePanelRef.value?.saving)) {
    sourceBlocked.value = resolved?.initialPath !== sourcePanelRef.value.relativePath
    return
  }
  sourceBlocked.value = false
  Object.assign(sourceEditor, {
    context: resolved?.context || 'case',
    initialPath: resolved?.initialPath || '',
    focusText: resolved?.focusText || '',
    title: resolved?.title || 'Related case files',
    fileRefs: resolved?.fileRefs || [],
  })
  sourceEditor.open = true
}
const geometryEditing=computed(()=>geometryAuthoring(workflow,caseNavigation.value))
function editGeometrySource(){
  if(!workflow.geometry?.case_path){openCasePicker();return}
  const target=geometryEditing.value
  if(target.kind==='blockmesh')openSourceEditor(target.request)
  else openCadPanel()
}
function syncSourceProperties(payload) {
  clientRefs.value?.applySourceProperties?.(payload)
}
async function onSourceSaved(payload) {
  const active = canonicalCasePath(workflow.geometry?.case_path)
  if (!active || active !== canonicalCasePath(payload?.casePath)) return
  invalidateCaseAssets(active)
  const token = caseGate.capture(active)
  try {
    if (inputChanges.value || hasLocalCaseDrafts()) {
      const { data } = await workbenchClient.binding(active, { headers: { 'X-Workbench-UI': '1' } })
      if (!caseGate.accepts(token, active)) return
      onCaseEvidence(data, token)
      onSavedInput(data)
    } else await loadServerCase(active, { preserveUi: true })
    caseMessage.value = `${payload.relativePath} saved · derived previews marked stale`
  } catch (error) {
    if (caseGate.accepts(token, active)) caseMessage.value = pickError(error)
  }
}

// Live residuals series + endTime piped from Properties → TreeNav so the
// left-side tree can show a compact progress + residual chart even when
// the user is browsing a different (non-solver) panel.
const liveResiduals = computed(() => clientRefs.value?.getResidualsRef?.()?.value ?? [])
const liveEndTime   = computed(() => clientRefs.value?.getCdRef?.()?.end_time ?? 1)

const dynamicChildren = reactive({
  geometry: [],
  bcs: [],
  mesh: [],
  ics: [],
  solver: [],
  physics: [],
  monitor: [],
  results: [],
})

function syncPhysicsNodes() {
  const nodes = resolvePhysicsNodes(workflow) || []
  dynamicChildren.physics.splice(0, dynamicChildren.physics.length, ...nodes)
}

watch(workflow, syncPhysicsNodes, { deep: true, immediate: true })

const connectionEvidence = ref(null), evidenceFile = ref(''), interactionEvidence = ref(null)
const saveChangesDialog = ref(null), exportDialog = ref(null)
function reviewUnsavedChanges() { saveChangesDialog.value?.showModal() }
watch(() => interactionEvidence.value?.event?.sequence, () => {
  const event = interactionEvidence.value?.event
  if (!event || !savedCaseEvidence.value?.case_id || event.case_id !== savedCaseEvidence.value.case_id || !event.changed_files?.length) return
  if (event.input_change_origin === 'external_or_untracked')
    caseMessage.value = `${event.changed_files.length} Case input file(s) changed outside the Workbench configuration editor. Review files and recheck before regenerating.`
})
const readinessRef = ref(null)
let displayedCommand = null
const settingsSuggestions = useSettingsSuggestions({
  saved: () => savedCaseEvidence.value,
  dirty: () => workflowDirty.value || sourceDraft.value || configurationDirty.value || draftRecoveryReview.value || caseConflict.value,
  captureDraft: () => configurationRef.value.suggestionContext(),
})
const connectionRef = ref(null)
const codexReferences = ref([]), referencePublication = ref(null)
const suggestionReferenceRef = ref(null)
async function captureSettingsDisplay() {
  const context = await configurationRef.value.suggestionContext()
  return { case_id: context.case_id, base_revision: context.base_revision, draft_hash: context.draft_hash }
}
async function createAnnotationRequest(reference, instruction, requestId, prepared = {}) {
  const isCurrentScope = () => !caseLoading.value && reference.case_path === workflow.geometry?.case_path
    && reference.case_id === savedCaseEvidence.value?.case_id && reference.input_revision === savedCaseEvidence.value?.revision
  if (!isCurrentScope()) throw new Error('Case changed; select the target again.')
  return settingsSuggestions.submit(reference, instruction, { requestId, isCurrentScope, ...prepared,
    referenceOnly: reference.intent === 'node_reference' || reference.intent === 'recommendation' })
}
function onReference(request) {
  const casePath = workflow.geometry?.case_path
  if (caseLoading.value || (request.casePath && request.casePath !== casePath)) return
  try {
    const reference = interactionReference(request.reference, workflow, savedCaseEvidence.value, workflowDirty.value || sourceDraft.value || configurationDirty.value)
    if (request.target === 'recommendation' && request.prompt) {
      reference.intent = 'recommendation'
      reference.prompt = request.prompt
      if (request.reference.details?.browser_draft) reference.state = 'browser_draft'
      if (request.reference.source === 'post_processing' && (request.reference.details?.location_kind || request.reference.details?.metric_kind)
          && savedCaseEvidence.value?.workspace_id) {
        reference.workspace_id = savedCaseEvidence.value.workspace_id
        reference.browser_origin = window.location.origin
      }
    } else {
      reference.intent = request.target === 'reference' ? 'node_reference' : 'settings_suggestion'
    }
    suggestionReferenceRef.value.start(reference, request.sourceElement)
  } catch (error) { caseMessage.value = pickError(error) }
}
function inspectEvidenceFile(target) {
  const location = typeof target === 'string' ? { file: target } : target
  const file = location?.file || ''
  if (/^(0|constant|system)\/[A-Za-z][A-Za-z0-9_/]*$/.test(file) && location?.entity) {
    openSourceEditor({
      context: `bc_${location.entity}`,
      initialPath: file,
      focusText: location.entity,
      title: `Boundary input > ${location.entity}`,
    })
    return
  }
  evidenceFile.value = file
  caseOverviewOpen.value = true
}
const configurationRef = ref(null)
const meshEnvironment=ref(null), meshEnvironmentPath=ref('')
async function openMeshEnvironment(){
  meshEnvironmentPath.value=workflow.geometry.case_path
  await nextTick()
  meshEnvironment.value?.open('runtime')
}
watch(()=>workflow.geometry?.case_path,()=>{meshEnvironmentPath.value=''})
async function syncManagedCaseIdentity(casePath = workflow.geometry?.case_path) {
  if (!casePath) return null
  const token = caseGate.capture(casePath)
  const { data: bound } = await workbenchClient.binding(casePath, {
    headers: { 'X-Workbench-UI': '1' },
  })
  await nextTick()
  if (!caseGate.accepts(token, casePath) || canonicalCasePath(bound.case_path) !== canonicalCasePath(casePath)
      || canonicalCasePath(workflow.geometry?.case_path) !== canonicalCasePath(casePath)) return null
  onCaseEvidence(bound, token)
  await nextTick()
  return bound
}
async function onEnvironmentSaved(path) {
  if (canonicalCasePath(path) !== canonicalCasePath(workflow.geometry?.case_path)) return
  try { await syncManagedCaseIdentity(path) }
  catch (error) {
    if (canonicalCasePath(path) === canonicalCasePath(workflow.geometry?.case_path)) caseMessage.value = `Environment saved; Case identity refresh failed: ${pickError(error)}`
  }
}
watch([schematicMode, () => workflow.geometry?.case_path], ([project, path]) => {
  if ((project || customSystemEntry) && path) void syncManagedCaseIdentity(path).catch(() => {
    if (canonicalCasePath(path) === canonicalCasePath(workflow.geometry?.case_path)) {
      caseMessage.value = uiText('project.bindingUnavailable')
    }
  })
})
async function openManagedSetup() {
  closeHeaderMenus()
  const bound = await syncManagedCaseIdentity()
  if (!bound) return
  return configurationRef.value?.open()
}
let draftAddRequest = 0
async function addConfigurationDraft(section) {
  const path = workflow.geometry?.case_path
  if (!path || caseLoading.value) return
  const token = caseGate.capture(path), request = ++draftAddRequest
  const current = () => request === draftAddRequest && workflow.geometry?.case_path === path && caseGate.accepts(token, path)
  // On a workspace deep link, the tree can appear before the first identity poll.
  if (!savedCaseEvidence.value?.case_id || savedCaseEvidence.value.case_path !== path) {
    const bound = await syncManagedCaseIdentity(path).catch(() => null)
    if (!current()) return
    if (!bound?.case_id || savedCaseEvidence.value?.case_id !== bound.case_id || savedCaseEvidence.value.case_path !== path) {
      caseMessage.value = uiText('project.bindingUnavailable')
      return
    }
  }
  const result = await configurationRef.value?.addDraftComponent(section)
  if (current() && result?.status === 'failed') caseMessage.value = `Draft not added · ${result.detail}`
}
function inspectSettings(node) {
  if (node === 'geom_params' && workflow.configurationDraft && !workflow.configurationDraft.backward_step) { configurationRef.value?.open(); return }
  openSimulationTree(); currentNode.value = node
}
function onSavedInput(saved) {
  if (saved.case_path !== workflow.geometry?.case_path || !saved.revision) return
  codexSavedRevision.value = saved.revision
  workflow.pluginRevision = saved.revision
}
function onPhysicalModelStatus({ casePath, status }) {
  if (casePath === workflow.geometry?.case_path) workflow.physicalModel = status
}
async function onBoundarySaved(payload) {
  const casePath = payload.case_path
  const token = caseGate.capture(casePath)
  if (!caseGate.accepts(token, casePath) || casePath !== workflow.geometry?.case_path) return
  onSavedInput({ case_path: casePath, revision: payload.input_revision })
  invalidateCaseAssets(casePath)
  workflow.caseStatus = { ...workflow.caseStatus, inspection_status: 'stale' }
  try {
    const { data } = await workbenchClient.binding(casePath, { headers: { 'X-Workbench-UI': '1' } })
    if (caseGate.accepts(token, casePath) && data.revision === payload.input_revision) onCaseEvidence(data, token)
  } catch (error) {
    if (caseGate.accepts(token, casePath)) caseMessage.value = pickError(error)
  }
}
async function onGeometryMeshPublished({ casePath }) {
  const token = caseGate.capture(casePath)
  const canApply = () => caseGate.accepts(token, casePath) && !hasLocalCaseDrafts()
  if (!caseGate.accepts(token, casePath)) return
  const retained = 'Mesh task finished. Local Case edits are retained; review them before reloading the saved mesh.'
  if (!canApply()) { caseMessage.value = retained; return }
  try {
    const loaded = await loadCaseWorkspace(casePath, { preserveUi: true, canApply })
    if (!loaded && caseGate.accepts(token, casePath)) caseMessage.value = retained
  } catch (error) {
    if (caseGate.accepts(token, casePath)) caseMessage.value = `Mesh finished; refreshing its evidence failed: ${pickError(error)}`
  }
}
function onCodexSavedState(saved, appliedRevision) {
  if (interactionEvidence.value?.binding) return
  if (saved.case_path !== workflow.geometry?.case_path) return
  if (appliedRevision && appliedRevision === saved.revision) connectionRef.value?.acknowledgeConfiguration(saved)
  const changed = workflow.pluginRevision !== saved.revision
  codexSavedRevision.value = saved.revision
  workflow.pluginRevision = saved.revision
  if (changed && (saved.workflow?.geometry?.params?.studio_revision || '') !== (workflow.geometry?.params?.studio_revision || '')) {
    void geometrySynchronization?.check()
    return
  }
  if (changed && saved.configuration?.configuration && !hasLocalCaseDrafts() && !geometryRevisionReview.value) {
    reloadCodexSavedCase().catch(error => { caseMessage.value = `Saved configuration could not reload: ${error.message}` })
    return
  }
  if (!workflowDirty.value && !sourceDraft.value) workflow.controlDict = { ...saved.controls }
}
function yieldToUser(event) {
  const link = interactionEvidence.value?.binding
  if (!link?.follow || link.follow.mode === 'manual' || event.target.closest?.('[data-testid="codex-follow"]')) return
  if (event.type === 'keydown' && !['Enter', ' ', 'Escape', 'ArrowUp', 'ArrowDown'].includes(event.key)) return
  if (event.type !== 'input' && !event.target.closest?.('button, input, textarea, select, summary, [role="button"], canvas')) return
  void connectionRef.value?.decide('takeover')
}

async function presentReview(command, saved, valid) {
  const expected = command.expected
  const unavailable = { status: 'failed', detail: reviewText('Select a visible workspace with this Case.', '请打开此算例的工作区。') }
  if (!expected || document.visibilityState !== 'visible' || templatesOpen.value || pickerOpen.value || sourceEditor.open
      || document.querySelector('dialog[open]') || geometryStudioStandalone) return unavailable
  openSimulationTree()
  if (schematicMode.value) await showWorkspace(expected.node)
  else currentNode.value = expected.node
  await nextTick()
  if (!valid()) return { status: 'pending' }
  const node = await tutorialTreeRef.value?.revealSelected()
  if (!valid()) return { status: 'pending' }
  if (node !== expected.node) return unavailable
  const view = await viewportRef.value?.presentTarget(command, saved.case_path, valid)
  if (!valid()) return { status: 'pending' }
  if (view?.status !== 'ready') return view || unavailable
  const selection = { node, ...view.selection }
  if (expected.field) {
    const result = await propertiesRef.value?.focusBoundary({ ...expected, revision: saved.revision })
    if (!valid()) return { status: 'pending' }
    if (result?.status !== 'ready') return result || unavailable
    for (const key of ['field', 'path', 'patch_type']) selection[key] = result[key]
  }
  if (command.step.expected_normal) {
    const actual = expected.normal
    if (!actual || actual !== command.step.expected_normal) {
      const found = actual || reviewText('unknown', '未知')
      return { status: 'failed', selection: { ...selection, normal: actual }, detail: reviewText(
        'CAD normal ' + found + ' · expected ' + command.step.expected_normal + '. Take over to correct the target.',
        'CAD 面法向 ' + found + '，预期 ' + command.step.expected_normal + '。请接管并核对目标。') }
    }
    selection.normal = actual
  }
  if (currentNode.value !== node || document.visibilityState !== 'visible' || schematicMode.value ||
      Object.entries(expected).some(([key, value]) => JSON.stringify(value) !== JSON.stringify(selection[key])))
    return { status: 'failed', detail: reviewText('The selected target changed.', '当前选中目标已改变。') }
  return { status: 'ready', selection }
}

async function applyLinkedSnapshot(snapshot, isCurrent) {
  const saved = snapshot.saved
  if (snapshot.binding.command?.step && workflow.geometry?.case_path !== saved.case_path)
    return { status: 'failed', detail: reviewText('Case changed. Rebind this page.', '算例已切换，请重新绑定。') }
  if (!isCurrent() || caseLoading.value) return { status: 'pending' }
  if (hasLocalCaseDrafts() || caseConflict.value) return { status: 'conflict' }
  if (workflow.geometry?.case_path !== saved.case_path) {
    const loaded = await loadServerCase(saved.case_path, { interaction: true, destination: schematicMode.value ? 'project' : 'workspace' })
    if (!loaded || !isCurrent()) return { status: 'pending' }
  }
  if (!isCurrent() || workflow.geometry?.case_path !== saved.case_path) return { status: 'pending' }
  if (hasLocalCaseDrafts() || caseConflict.value) return { status: 'conflict' }
  cancelPendingWorkflowCheckpoint()
  workflowHistory.withSuspended(() => {
    // Retain unchanged geometry references, camera and selections on numerical edits.
    for (const [key, value] of Object.entries(saved.workflow)) {
      if (JSON.stringify(workflow[key]) !== JSON.stringify(value)) workflow[key] = cloneWorkflow(value)
    }
    if (JSON.stringify(workflow.controlDict) !== JSON.stringify(saved.controls)) workflow.controlDict = { ...saved.controls }
  })
  onCaseEvidence(saved)
  await nextTick()
  if (!isCurrent()) return { status: 'pending' }
  const panel = await configurationRef.value?.synchronize(saved)
  if (!isCurrent()) return { status: 'pending' }
  if (panel?.status === 'conflict') return panel
  const command = snapshot.binding.command
  if (command?.step) {
    const valid = () => isCurrent() && !caseLoading.value && !hasLocalCaseDrafts() && !caseConflict.value
      && saved.case_path === workflow.geometry?.case_path
    const result = await presentReview(command, saved, valid)
    if (!valid()) return { status: 'pending' }
    if (result.status === 'ready') workflow.pluginRevision = codexSavedRevision.value = saved.revision
    return result
  }
  const commandKey = command && `${snapshot.binding.client_session_id}:${command.command_id}`
  if (command && commandKey !== displayedCommand) {
    let result = { status: 'ready' }
    if (command.kind === 'present_case') viewportRef.value?.showGeometry()
    else if (command.kind === 'focus_section') {
      if (command.target === 'geometry') { currentNode.value = 'geom_params'; viewportRef.value?.showGeometry() }
      else if (['boundaries', 'mesh', 'solver'].includes(command.target)) {
        openSimulationTree()
        await showWorkspace({ boundaries: 'bc_overview', mesh: 'mesh_overview', solver: 'solver_select' }[command.target])
        if (command.target === 'mesh') viewportRef.value?.showMesh()
        if (!(await tutorialTreeRef.value?.revealSelected())) result = { status: 'failed', detail: 'Section unavailable.' }
      }
      else if (command.target === 'inspection') result = await readinessRef.value?.openReport()
      else result = await configurationRef.value?.open(command.target)
    }
    else if (command.kind === 'highlight_component') result = viewportRef.value?.highlightComponent(command.target)
    if (!isCurrent()) return { status: 'pending' }
    if (!result) return { status: 'failed', detail: 'The requested display target is unavailable.' }
    if (result.status !== 'ready') return result
    displayedCommand = commandKey
  }
  await nextTick()
  const render = await viewportRef.value?.confirmDisplayed(saved.case_path)
  if (!isCurrent()) return { status: 'pending' }
  if (render?.status !== 'ready') return render || { status: 'pending' }
  workflow.pluginRevision = saved.revision
  codexSavedRevision.value = saved.revision
  return { status: 'ready' }
}
async function reloadCodexSavedCase() {
  const path = workflow.geometry?.case_path
  if (!path) return
  cancelPendingWorkflowCheckpoint()
  sourceDraft.value = false
  await loadServerCase(path, { preserveUi: true })
}
let checkpointTimer = null
let checkpointPromise = null
let workflowPublishTimer = null

function cloneWorkflow(value = workflow) {
  return JSON.parse(JSON.stringify(value))
}

const workflowHistory = useWorkflowHistory({ clone: cloneWorkflow })
const { undoStack, redoStack } = workflowHistory
function publishWorkflowState() {
  if (!isVsCodeMode) return
  if (workflowPublishTimer) clearTimeout(workflowPublishTimer)
  workflowPublishTimer = setTimeout(() => {
    workflowPublishTimer = null
    postHostMessage({
      type: 'prepfoam:workflow-state',
      casePath: workflow.geometry?.case_path || '',
      workflow: cloneWorkflow(),
    })
  }, 80)
}

function scheduleWorkflowCheckpoint(label = 'workflow edit') {
  if (checkpointTimer) clearTimeout(checkpointTimer)
  if (!workflow.geometry?.case_path || caseSession.restoredWorkflowDraft || workflowRecovery.value) return
  if (workflow.configurationDraft) {
    if (workflowDirtyKeys.value.length && workflowDirtyKeys.value.every(key => ['solverConfig', 'snapshots', 'runExecution'].includes(key))) {
      if (caseMessage.value === 'Not saved: use Engineering draft to edit this versioned configuration.') caseMessage.value = ''
    } else if (label !== 'case loaded') {
      caseMessage.value = `Not saved: ${workflowDirtyKeys.value.join(', ') || 'this workflow edit'} has no direct versioned save mapping. Review the affected fields in Engineering draft.`
    }
    return
  }
  checkpointTimer = setTimeout(() => {
    checkpointTimer = null
    void checkpointWorkflow(label)
  }, 900)
}

async function checkpointWorkflow(label = 'Save Case') {
  if (checkpointPromise) {
    const prior = await checkpointPromise
    return (prior.status === 'saved' || prior.status === 'partial') && workflowDirty.value ? checkpointWorkflow(label) : prior
  }
  const checkpointCasePath = workflow.geometry?.case_path
  const expectedRevision = codexSavedRevision.value || savedCaseEvidence.value?.revision
  if (!checkpointCasePath || !expectedRevision) return { status: 'failed', detail: 'Load the saved Case revision before saving.' }
  const token = caseGate.capture(checkpointCasePath)
  const checkpointSnapshot = cloneWorkflow(workflowSnapshot())
  const request = (async () => {
    try {
      const { data } = await caseClient.checkpoint({
        case_path: checkpointCasePath,
        workflow: checkpointSnapshot,
        label,
        expected_revision: expectedRevision,
      })
      if (!caseGate.accepts(token, checkpointCasePath)) return { status: 'pending' }
      codexSavedRevision.value = data.saved_revision
      workflow.pluginRevision = data.saved_revision
      const unchanged = JSON.stringify(workflowSnapshot()) === JSON.stringify(checkpointSnapshot)
      if (unchanged) {
        workflowDirty.value = false
        workflowDirtyKeys.value = []
        workflowDirtyReason.value = ''
        if (!sourceDraft.value) clearDraftRecoveryReview()
      } else scheduleWorkflowCheckpoint('later workflow edit')
      acknowledgeWorkflowRecovery(checkpointSnapshot, data.saved_revision)
      postHostMessage({ type: 'prepfoam:workflow-saved', casePath: checkpointCasePath })
      return { status: unchanged ? 'saved' : 'partial', revision: data.saved_revision }
    } catch (error) {
      const detail = error.response?.data?.detail?.message || error.message
      if (caseGate.accepts(token, checkpointCasePath)) caseMessage.value = `Not saved: ${detail}`
      return { status: 'failed', detail }
    }
  })()
  checkpointPromise = request
  try { return await request }
  finally { if (checkpointPromise === request) checkpointPromise = null }
}

function cancelPendingWorkflowCheckpoint() {
  if (!checkpointTimer) return
  clearTimeout(checkpointTimer)
  checkpointTimer = null
}

async function onTreeSelect(node) {
  if (node !== currentNode.value && boundaryDraft.value && !window.confirm(uiText('boundary.discardDraft'))) return
  returnToSettings()
  if(sceneId(node) && currentNode.value===node){await displayNamedScene(sceneId(node));return}
  if (node?.startsWith('draft_monitor:')) {
    currentNode.value = node
    viewportRef.value?.showGeometry?.()
    return
  }
  if (node?.startsWith('draft_sprinkler:') || node?.startsWith('draft_ignitor:')) {
    currentNode.value = node
    await nextTick()
    await focusEngineering(node.split(':').slice(1).join(':'))
    return
  }
  if (node === 'geom_params' && workflow.configurationDraft && !workflow.configurationDraft.backward_step) {
    currentNode.value = node
    await openManagedSetup()
    return
  }
  currentNode.value = node
}

async function openResultProperties(node,page) {
  await onTreeSelect(node)
  await nextTick()
  propertiesRef.value?.openResultProperties(page)
}

async function focusInletPatch(patch) {
  await onTreeSelect('bc_' + patch)
  if (workflow.caseStatus?.has_mesh) {
    await nextTick()
    viewportRef.value?.showMesh?.()
  }
}

function openOpenScadEditor() {
  openSourceEditor({ context: 'geom_freeform', initialPath: 'freeform.scad', title: 'Saved geometry source' })
}

async function generatePendingTutorialMesh() {
  if (!workflow.geometry?.case_path || loadBusy.value) return
  const token = caseGate.capture(), requestedPath = workflow.geometry.case_path
  const selectedSolverConfig = workflow.solverConfig
  loadBusy.value = true
  caseMessage.value = 'generating mesh…'
  try {
    const controls = workflow.geometry.params?.geometry_controls || {}
    const base = workflow.geometry.params?.template_key || workflow.caseName || 'tutorial'
    const res = await geometryClient.applyTutorialGeometry({
      case_path: workflow.geometry.case_path,
      case_name: `${base}_geometry`,
      geometry_controls: controls,
      build_mesh: true,
    })
    if (!caseGate.accepts(token, requestedPath)) return
    await resetWorkflow()
    restoreWorkflowSnapshot({
      ...emptyWorkflow(res.data.case_name),
      solverConfig: selectedSolverConfig,
      ...(res.data.workflow_patch || {}),
    })
    currentNode.value = 'mesh_overview'
    caseMessage.value = `mesh generated · ${res.data.case_name}`
  } catch (e) {
    caseMessage.value = `mesh generation failed: ${e?.response?.data?.detail ? JSON.stringify(e.response.data.detail) : e?.message || e}`
    currentNode.value = initialNodeForWorkflow(workflow)
  } finally {
    loadBusy.value = false
  }
}

async function generateFromMeshHeader() {
  const editor=propertiesRef.value
  if(!editor || editor.meshGeneration.disabled)return
  await editor.generateMesh()
}

// Case transitions select Geometry before the workflow arrives. Other
// geometry creation paths can choose their own destination explicitly (for
// example AI Freeform continues to Mesh Overview after accepting geometry).
watch(() => workflow.geometry, (newVal, oldVal) => {
  if (newVal && !oldVal && !currentNode.value) {
    currentNode.value = 'geom_params'
  }
})

watch(workflow, publishWorkflowState, { deep: true, flush: 'post' })

// Geometry owns patch editing. Mesh stays on its single Overview node
// while its legend owns patch visibility.
function onPickPatch(name) {
  if (currentNode.value.startsWith('bc_') || currentNode.value.startsWith('geom_')) {
    currentNode.value = `bc_${name}`
  }
}

const viewportPickable = computed(
  () => currentNode.value.startsWith('bc_') || currentNode.value.startsWith('geom_'),
)

function onAddCustomNode(sectionKey) {
  const title = window.prompt('Name for new sub-node?')
  if (!title) return
  const id = `${sectionKey}_${Date.now()}`
  dynamicChildren[sectionKey].push({
    id, title,
    body: 'Placeholder — connect to a backend action or ask the Co-Pilot to populate.',
  })
  currentNode.value = id
}


// ---------- case bundle: save / load ---------------------------------------

const loadBusy = ref(false)
const caseMessage = ref('')
const workflowEditController = useWorkflowEditController({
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
})
const {
  onUpdate,
  restoreWorkflowSnapshot,
  undoWorkflow,
  redoWorkflow,
} = workflowEditController
provide(surfaceKey, createSurfaces({
  workflow, node:currentNode, scope:caseScopeKey, generation:caseGeneration,
  revision:computed(() => savedCaseEvidence.value?.revision || workflow.pluginRevision),
  selectNode:async node => {
    await onTreeSelect(node)
    if (currentNode.value === node) viewportRef.value?.showBoundaryView()
  }, showMesh:()=>viewportRef.value?.showMesh(), reference:onReference,
}))
const serviceVersion = ref('')
const serviceWorkspaceId = ref('')
const serverDirectory = ref(null)
const versionDialog = ref(null)
const helpDialog = ref(null)
const helpTopic = ref('shortcuts')
const updateNotice = ref(null)
const updateStatus = ref('')
const taskManager = ref(null)
const pickerOpen = ref(false)
const pickerDestination = ref('workspace')
const menuBar = ref(null)
function closeHeaderMenus(except = null) {
  for (const menu of menuBar.value?.querySelectorAll('details[open]') || []) {
    if (menu !== except) menu.open = false
  }
}
function dismissHeaderMenus(event) {
  if (event.type === 'keydown') {
    if (event.key !== 'Escape') return
    const open = menuBar.value?.querySelector('details[open]')
    open?.querySelector('summary')?.focus()
    closeHeaderMenus()
    return
  }
  const menu = event.target.closest?.('details')
  closeHeaderMenus(menuBar.value?.contains(menu) ? menu : null)
}
function openHelp(topic) {
  helpTopic.value = topic
  helpDialog.value?.showModal()
}
async function checkForUpdates() {
  updateStatus.value = 'checking'
  openHelp('updates')
  updateStatus.value = await updateNotice.value?.check() || 'unavailable'
}
function openCadImport() {
  closeHeaderMenus()
  editGeometrySource()
}
function openCasePicker() {
  if (isVsCodeMode) { postHostMessage({ type: 'prepfoam:open-case' }); return }
  pickerDestination.value = schematicMode.value ? 'project' : 'workspace'
  pickerOpen.value = true
}
function geometryStudioTabUrl(operationId = '') {
  const casePath = workflow.geometry?.case_path
  if (!casePath) return null
  const url = new URL(window.location.href)
  url.search = ''
  url.hash = ''
  url.searchParams.set('geometry-studio', '1')
  url.searchParams.set('case_path', casePath)
  url.searchParams.set('case_id', savedCaseEvidence?.case_id || workflow.caseName || casePath.split('/').filter(Boolean).at(-1) || '')
  if (operationId) url.searchParams.set('operation', operationId)
  return url.toString()
}
function openGeometryStudioForOperation(operationId) {
  const url = geometryStudioTabUrl(operationId)
  if (url) window.open(url, '_blank', 'noopener,noreferrer')
}

const revisionOpen = ref(false)
const caseOverviewOpen = ref(false)
const revisionsBusy = ref(false)
const revisionRows = ref([])

function clearWorkflowState(caseName = '') {
  cancelPendingWorkflowCheckpoint()
  for (const key of Object.keys(workflow)) delete workflow[key]
  Object.assign(workflow, emptyWorkflow(caseName))
  for (const children of Object.values(dynamicChildren)) children.splice(0)
  hoverParam.value = ''
  closeSourcePanel()
  dismissSettingsPages()
  caseOverviewOpen.value = false
  currentNode.value = ''
  workflowHistory.clear()
}

async function resetWorkflow(caseName = '') {
  const token = caseGate.begin('')
  setCaseScope(token)
  try { await connectionRef.value?.selectCase(null) }
  catch (error) {
    caseMessage.value = `Page target could not change: ${pickError(error)}. Reconnect and retry.`
    setCaseScope(caseGate.begin(canonicalCasePath(workflow.geometry?.case_path)))
    return
  }
  if (token.generation !== caseGate.generation) return
  caseLoading.value = false
  const previousPath = canonicalCasePath(workflow.geometry?.case_path)
  workflowDirty.value = false
  workflowDirtyKeys.value = []
  clearWorkflowState(caseName)
  caseDetails.value = null
  currentNode.value = 'solver_select'
  if (previousPath) void nextTick(() => invalidateCaseAssets(previousPath))
}

const caseOperations = useCaseOperationsController({
  workflow,
  workflowSnapshot,
  unsavedSources,
  axios,
  caseApi: caseClient,
  workbenchApi: workbenchClient,
  caseMessage,
  pickError,
  isVsCodeMode,
  postHostMessage,
})
const {
  exportBusy,
  openFolderBusy,
  exportIncludeResults,
  exportCase,
  openCaseFolder,
  openCodeEditor,
  revealCaseFolder,
} = caseOperations

async function openRevisionHistory() {
  if (!workflow.geometry?.case_path) return
  revisionOpen.value = true
  revisionsBusy.value = true
  try {
    const res = await caseClient.revisions(workflow.geometry.case_path)
    revisionRows.value = res.data.revisions || []
  } catch (e) {
    caseMessage.value = `history failed: ${pickError(e)}`
  } finally {
    revisionsBusy.value = false
  }
}

async function restoreRevision(revision) {
  if (revisionsBusy.value) return
  const ok = window.confirm(`Restore workflow checkpoint “${revision.label}” from ${revision.created_at}?\n\nGeometry/OpenFOAM source files are not rewritten.`)
  if (!ok) return
  revisionsBusy.value = true
  try {
    const res = await caseClient.restoreRevision(workflow.geometry.case_path, revision.id)
    workflowHistory.record(workflow)
    restoreWorkflowSnapshot({
      ...emptyWorkflow(res.data.workflow_patch?.caseName || workflow.caseName),
      ...(res.data.workflow_patch || {}),
    })
    revisionOpen.value = false
    caseMessage.value = `restored workflow checkpoint · ${revision.label}`
  } catch (e) {
    caseMessage.value = `restore failed: ${pickError(e)}`
  } finally {
    revisionsBusy.value = false
  }
}

const { loadServerCase: loadCaseWorkspace } = createCaseLoader({
  api: axios,
  caseApi: caseClient,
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
})

async function loadServerCase(path, { navigate = true, ...options } = {}) {
  const loaded = await loadCaseWorkspace(path, options)
  if (loaded && navigate) navigation.caseLoaded(options)
  return loaded
}

let geometrySynchronization = null
function geometryScope() {
  return { casePath: canonicalCasePath(workflow.geometry?.case_path), generation: caseGeneration.value,
    revision: workflow.geometry?.params?.studio_revision || '' }
}
onMounted(() => {
  if (geometryStudioStandalone) return
  geometrySynchronization = createGeometrySynchronization({ host: window, scope: geometryScope,
    hasDrafts: () => hasLocalCaseDrafts() || Boolean(surfaceBoundaryScope.value), loading: () => caseLoading.value || saveBusy.value,
    readCurrent: path => geometryStudioClient.current(path).then(response => response.data),
    refresh: (path, canApply) => loadCaseWorkspace(path, { preserveUi: true, canApply: () => canApply() && !surfaceBoundaryScope.value }),
    onPending: update => caseSession.noteGeometryRevision(update),
    onFresh: update => caseSession.acknowledgeGeometryRevision(update),
    onError: error => { caseMessage.value = `Geometry updates could not refresh: ${pickError(error)}` },
  })
  void geometrySynchronization.check()
})
onUnmounted(() => geometrySynchronization?.dispose())
watch([caseScopeKey, caseLoading, saveBusy, () => workflow.geometry?.params?.studio_revision,
  workflowDirty, sourceDraft, configurationDirty, draftRecoveryReview, configurationConflict],
  () => { void geometrySynchronization?.check() })

async function reloadGeometryRevision() {
  const path = canonicalCasePath(workflow.geometry?.case_path)
  if (!path || caseLoading.value || saveBusy.value) return
  const token = caseGate.capture(path)
  if (hasLocalCaseDrafts() && !window.confirm('Replace this tab’s unsaved edits with the saved server Case? Cancel keeps every local draft.')) return
  if (!caseGate.accepts(token, path)) return
  await loadServerCase(path, { destination: schematicMode.value ? 'project' : 'workspace' })
}

async function onViewportLoadCase(request) {
  try {
    const loaded = await loadServerCase(request.casePath)
    request.resolve?.(loaded)
  } catch (error) {
    request.reject?.(error)
  }
}

async function onPickerLoad(payload) {
  const destination = payload.openSetup ? 'workspace' : pickerDestination.value
  const navigationEpoch = navigation.navigationEpoch.value
  loadBusy.value = true
  caseMessage.value = ''
  let operationGeneration = caseGate.generation
  try {
    if (payload.mode === 'server') {
      const pendingLoad = loadServerCase(payload.path, { navigate: false })
      operationGeneration = caseGate.generation
      const loaded = await pendingLoad
      if (!loaded) return
      scheduleWorkflowCheckpoint('case loaded')
      // The Case response was already applied. Binding is a separate, privileged read.
      let bound
      try {
        bound = await syncManagedCaseIdentity(payload.path)
      } catch {
        if (operationGeneration !== caseGate.generation) return
        caseMessage.value = uiText('project.bindingUnavailable')
      }
      if (operationGeneration !== caseGate.generation) return
      if (bound && payload.openSetup) {
        if (workflow.configurationDraft?.backward_step) inspectSettings('geom_params')
        else await configurationRef.value?.open()
      }
    } else if (payload.mode === 'file') {
      const token = beginCaseTransition('')
      operationGeneration = token.generation
      const form = new FormData()
      form.append('file', payload.file)
      form.append('overwrite', 'false')
      const res = await caseClient.importCase(form)
      if (token.generation !== caseGate.generation) return
      const resolvedCase = canonicalCasePath(res.data.workflow_patch?.geometry?.case_path)
      finishCaseTransition(token, resolvedCase)
      clearWorkflowState()
      restoreWorkflowSnapshot({
        ...emptyWorkflow(res.data.case_name),
        ...(res.data.workflow_patch || {}),
      })
      currentNode.value = initialNodeForWorkflow(workflow)
      workflowDirty.value = false
      if (workflow.geometry?.case_path) invalidateCaseAssets(workflow.geometry.case_path)
      const compatibility = res.data.compatibility && res.data.compatibility !== 'current'
        ? ` · ${res.data.compatibility}`
        : ''
      caseMessage.value = `imported · ${res.data.case_name} · ${res.data.files_extracted} files · schema v${res.data.schema_version || '?'}${compatibility}`
      scheduleWorkflowCheckpoint('case imported')
    }
    pickerOpen.value = false
    navigation.caseLoaded({ destination, preserveUi: navigation.navigationEpoch.value !== navigationEpoch })
  } catch (e) {
    if (operationGeneration === caseGate.generation) {
      caseLoading.value = false
      caseMessage.value = `load failed: ${caseLoadReason(e)}`
    }
  } finally {
    if (operationGeneration === caseGate.generation) loadBusy.value = false
  }
}

async function refreshWorkspaceCase(message) {
  const casePath = canonicalCasePath(message.casePath || workflow.geometry?.case_path)
  if (!casePath || casePath !== canonicalCasePath(workflow.geometry?.case_path)) return
  invalidateCaseAssets(casePath)
  if (message.origin === 'api') return
  if (workflowDirty.value) {
    const changed = (message.paths || []).slice(0, 4).join(', ')
    const decision = isVsCodeMode
      ? await requestExternalConflictDecision(casePath, message.paths || [])
      : window.confirm(
        `OpenFOAM files changed outside prepFOAM${changed ? `:\n${changed}` : '.'}\n\nReload the case and replace unsaved GUI changes?`,
      ) ? 'reload' : 'keep'
    if (decision !== 'reload') {
      caseMessage.value = 'external files changed · reload deferred because GUI changes are unsaved'
      postHostMessage({
        type: 'prepfoam:conflict-deferred',
        casePath,
        decision,
      })
      return
    }
  }
  try {
    await loadServerCase(casePath, { preserveUi: true })
    if ((message.paths || []).some((path) => path === 'system/controlDict')) {
      const { data } = await solverClient.sourceRead({
        case_path: casePath,
        name: 'controlDict',
      })
      syncSourceProperties(data)
    }
    caseMessage.value = `refreshed after external file change · ${(message.paths || []).join(', ')}`
  } catch (error) {
    caseMessage.value = `external refresh failed: ${pickError(error)}`
  }
}

const externalConflictResolvers = new Map()
let externalConflictCounter = 0

function requestExternalConflictDecision(casePath, paths) {
  externalConflictCounter += 1
  const conflictId = `conflict-${Date.now()}-${externalConflictCounter}`
  return new Promise((resolve) => {
    const timeout = window.setTimeout(() => {
      externalConflictResolvers.delete(conflictId)
      resolve('cancel')
    }, 120_000)
    externalConflictResolvers.set(conflictId, (decision) => {
      window.clearTimeout(timeout)
      externalConflictResolvers.delete(conflictId)
      resolve(decision)
    })
    postHostMessage({
      type: 'prepfoam:external-conflict',
      conflictId,
      casePath,
      paths,
      workflow: JSON.parse(JSON.stringify(workflow)),
    })
  })
}

async function handleHostMessage(message) {
  if (message.type === 'prepfoam:external-conflict-resolution') {
    externalConflictResolvers.get(message.conflictId)?.(message.decision || 'cancel')
    return
  }
  if (message.type === 'prepfoam:workspace-context') {
    if (!message.casePath) {
      await resetWorkflow()
      caseMessage.value = message.message || 'Select an OpenFOAM case from the prepFOAM sidebar.'
      return
    }
    if (canonicalCasePath(workflow.geometry?.case_path) !== canonicalCasePath(message.casePath)) {
      loadBusy.value = true
      try {
        await loadServerCase(message.casePath, { destination: schematicMode.value ? 'project' : 'workspace' })
      } catch (error) {
        caseMessage.value = `workspace case load failed: ${pickError(error)}`
      } finally {
        loadBusy.value = false
      }
    }
    if (message.startTemplate === 'ai_freeform') openGeometryStudioForOperation('')
    return
  }
  if (message.type === 'prepfoam:case-files-changed') {
    await refreshWorkspaceCase(message)
    return
  }
  if (message.type === 'prepfoam:navigate') {
    await showWorkspace(message.node || 'geom_params')
  }
}

let disposeHostMessages = () => {}
onMounted(() => {
  if (!isVsCodeMode) return
  disposeHostMessages = onHostMessage(handleHostMessage)
  notifyHostReady()
})

// ---------- layout (persisted) ---------------------------------------------

const {
  layout,
  columns, treeWidth, maxTreeWidth, settingsWidth, maxSettingsWidth, sidebarWidth,
  resizeTree, resizeSettings, resetSplit,
  dragRight,
  dragLeftTop,
  sidebarColumn,
  minTreeHeight,
  maxTreeHeight,
  splitterHeight,
  openSimulationTree,
} = useLayoutController()

// A collapsed disclosure temporarily yields space without rewriting the user's split.
const shortInspector = ref(false)
const { host: settingsHost, paused: pausedSettings, occupied: inspecting, dismiss: dismissSettingsPages } =
  provideSettingsPages(() => !schematicMode.value && !customSystemEntry && !geometryStudioStandalone, () => {
    revealSettings()
    hideSourcePanel()
  }, () => !!sourcePane.value)
watch([currentNode, schematicMode], returnToSettings, { flush: 'sync' })
watch(() => workflow.geometry?.case_path, () => {
  closeSourcePanel()
  cadDraft.value = false
  dismissSettingsPages()
})
const treeHeight = computed(() => shortInspector.value ? maxTreeHeight.value + 160 - 92 : layout.leftTopHeight)
provide('foldBoundary', closed => { shortInspector.value = closed })
watch(currentNode, async () => {
  shortInspector.value = false
  await nextTick()
  const item = sidebarColumn.value?.querySelector('[aria-current="page"]')
  if (item) item.scrollIntoView({block:'nearest'})
})
function fitInspector() {
  if (columns.value) return resetSplit()
  if (sourcePane.value || inspecting.value) return resetSplit()
  const panel = sidebarColumn.value?.querySelector('.properties-content')
  if (!panel) return
  const height = Array.from(panel.children).reduce((sum, el) => sum + el.offsetHeight, 0)
  shortInspector.value = false
  dragLeftTop(sidebarColumn.value.clientHeight - splitterHeight - height - 64 - layout.leftTopHeight)
}
provide('fitInspector', fitInspector)

function onUndoKey(event) {
  const target = event.target
  if (target?.matches?.('input, textarea, select, [contenteditable="true"]')) return
  if (schematicMode.value || templatesOpen.value || geometryStudioStandalone) return
  if (!(event.ctrlKey || event.metaKey) || event.key.toLowerCase() !== 'z') return
  event.preventDefault()
  if (event.shiftKey) redoWorkflow()
  else undoWorkflow()
}
function onBeforeWorkspaceUnload(event) {
  if (!workspaceEntry || !hasLocalCaseDrafts()) return
  event.preventDefault()
  event.returnValue = ''
}

onMounted(() => {
  window.addEventListener('keydown', onUndoKey)
  window.addEventListener('beforeunload', onBeforeWorkspaceUnload)
})
onUnmounted(() => {
  if (checkpointTimer) clearTimeout(checkpointTimer)
  if (focusedParamTimer) clearTimeout(focusedParamTimer)
  window.removeEventListener('keydown', onUndoKey)
  window.removeEventListener('beforeunload', onBeforeWorkspaceUnload)
  if (workflowPublishTimer) clearTimeout(workflowPublishTimer)
  disposeHostMessages()
})

// ---------- backend status -------------------------------------------------

const backendStatus = ref('checking')

onMounted(async () => {
  try {
    const res = await workbenchClient.health()
    backendStatus.value = res.data?.status ?? 'unknown'
  } catch (e) {
    backendStatus.value = 'offline'
  }
  try {
    const { data } = await workbenchClient.bridgeInfo()
    serviceVersion.value = data.version || ''
    serviceWorkspaceId.value = data.workspace_id || ''
  } catch { serviceVersion.value = '' }
})
onMounted(() => {
  document.addEventListener('pointerdown', dismissHeaderMenus, true)
  document.addEventListener('click', dismissHeaderMenus, true)
  document.addEventListener('keydown', dismissHeaderMenus)
})
onUnmounted(() => {
  document.removeEventListener('pointerdown', dismissHeaderMenus, true)
  document.removeEventListener('click', dismissHeaderMenus, true)
  document.removeEventListener('keydown', dismissHeaderMenus)
})
watch([currentNode, pickerOpen, caseOverviewOpen, revisionOpen, schematicMode, () => sourceEditor.open], () => closeHeaderMenus())
</script>

<template>
  <div class="h-screen w-screen flex flex-col bg-gray-100 text-slate-900"
    @pointerdown.capture="yieldToUser" @keydown.capture="yieldToUser" @input.capture="yieldToUser">
    <CodexFollow :interaction="interactionEvidence" :dirty="!!(hasLocalCaseDrafts() || caseConflict)"
      @decide="action => connectionRef?.decide(action)" />
    <CustomSystemWorkspace v-if="customSystemEntry" :saved="savedCaseEvidence" :create-review-request="createAnnotationRequest" :case-path="workflow.geometry?.case_path || ''" :instance-id="customSystemEntry" :initial-stage="workspaceEntry?.system.cell || ''" @inputs-changed="onEnvironmentSaved"/>
    <ServerDirectory ref="serverDirectory" :workspace="serviceWorkspaceId || connectionEvidence?.workspace_id || ''"
      :version="serviceVersion" :status="backendStatus" />
    <FrontendUpdateNotice ref="updateNotice" :project="schematicMode" :case-path="workflow.geometry?.case_path || ''" />
    <ProjectSchematic v-if="schematicMode" :active="!templatesOpen && !pickerOpen && !caseOverviewOpen" :workflow="workflow" :evidence="savedCaseEvidence || {}" :details="caseDetails || {}" :file-nodes="caseNavigation?.nodes || []" :edit-state="projectEditState" :save-control-state="caseSaveState"
      :create-review-request="createAnnotationRequest"
      :save-inputs="saveCase" @review-save="reviewProjectSave"
      @environment-saved="onEnvironmentSaved" @configure-solver="configureProjectSolver"
      @open-servers="serverDirectory?.open()" @open-case-identity="readinessRef?.openIdentity()" @open-workspace="openSchematicWorkspace" @open-templates="openTemplates" @load-case="openCasePicker" @open-editor="openCodeEditor" @edit-geometry-source="editGeometrySource" />
    <TemplateLibrary :open="templatesOpen" :before-import="beforeTemplateImport" :open-case="openTemplateCase" @close="closeTemplates" />
    <!-- Keep the detail workspace mounted so project navigation retains local drafts. -->
    <div v-if="!customSystemEntry" v-show="!schematicMode && !geometryStudioStandalone" class="flex min-h-0 flex-1 flex-col">
    <header class="workbench-header">
      <button type="button" class="brand" :title="uiText('project.versionDetails')" @click="versionDialog.showModal()"><span class="brand-mark">O</span><span class="brand-label"><span class="brand-name">OpenFOAM Workbench</span><small>{{ serviceVersion ? `v${serviceVersion}` : 'version unavailable' }}</small></span></button>
      <button type="button" class="header-check" :aria-label="uiText('project.schematic')" @click="showProject"><FolderTree :size="16" /><span>{{ uiText('project.title') }}</span></button>
      <CaseReadiness :session="sessionView" :service-version="serviceVersion" ref="readinessRef" :workflow="workflow" :saved="savedCaseEvidence" :details="caseDetails" :connection="connectionEvidence" :interaction="interactionEvidence" :dirty="workflowDirty || sourceDraft || configurationDirty || draftRecoveryReview || caseConflict"
        @navigate="inspectSettings" @file="inspectEvidenceFile" @checked="onStaticCheck" @draft="configurationRef?.open()" />
      <div class="header-actions">
        <CaseSaveControl compact :state="caseSaveState" @save="saveCase" @review="reviewUnsavedChanges" />
        <button type="button" class="header-check" :disabled="!savedCaseEvidence?.case_id || readinessRef?.busy || saveBusy || caseLoading"
          :aria-label="uiText('project.check')" :title="uiText('project.checkSavedHelp')" @click="readinessRef?.checkCase()"><FileSearch :size="16" /></button>
        <CaseConfiguration ref="configurationRef" @mesh-environment="openMeshEnvironment" :saved="savedCaseEvidence" :dirty="workflowDirty || sourceDraft" :show-trigger="false" @dirty-change="configurationDirty = $event" @conflict-change="configurationConflict = $event" @saved="onCodexSavedState" @focus-inlet="focusInletPatch" />

        <CodexConnection ref="connectionRef" :workflow="workflow" :references="codexReferences" :backend-status="backendStatus" :dirty="hasLocalCaseDrafts() || caseConflict" :capture="includeImage => viewportRef?.captureCodexContext(includeImage)"
          :settings-context="captureSettingsDisplay" :apply-snapshot="applyLinkedSnapshot" @interaction="interactionEvidence = $event" @revision-review="savedRevisionReview = $event"
          @publication="value => referencePublication = value"
          @saved-state="onCodexSavedState" @status="onCaseEvidence" @connection="value => connectionEvidence = value" @reload="reloadCodexSavedCase" />
        <button class="toolbar-icon" :disabled="loadBusy" :title="uiText('project.openCreate')" :aria-label="uiText('project.loadCase')"
          @click="openCasePicker"><component :is="loadBusy ? LoaderCircle : FolderOpen" :size="16" /></button>
        <nav ref="menuBar" class="workspace-menus" :aria-label="uiText('project.workspaceMenus')">
        <details class="file-menu">
          <summary :title="uiText('project.caseFiles')">{{ uiText('project.menuFile') }}</summary>
          <div class="file-menu-items" @click="closeHeaderMenus()">
            <button @click="isVsCodeMode ? postHostMessage({ type: 'prepfoam:new-case' }) : openCasePicker()"><FolderPlus :size="14" />{{ uiText('project.openCreate') }}</button>
            <button :disabled="caseSaveState.disabled" @click="saveCase"><span>{{ uiText('common.save') }}</span></button>
            <button @click="openCadImport"><FileUp :size="14" />{{ uiText('geometry.importStudio') }}</button>
            <template v-if="workflow.geometry">
              <button @click="evidenceFile = ''; caseOverviewOpen = true"><FolderTree :size="14" />{{ uiText('project.viewFiles') }}</button>
              <button v-if="!isVsCodeMode" :disabled="openFolderBusy" @click="openCaseFolder"><FolderCode :size="14" />{{ uiText('project.openFolder') }}</button>
              <button v-if="!isVsCodeMode" @click="openCodeEditor"><FolderCode :size="14" />{{ uiText('project.editor') }}</button>
              <button @click="openRevisionHistory"><History :size="14" />{{ uiText('project.history') }}</button>
              <button :disabled="exportBusy" @click="exportDialog.showModal()"><Download :size="14" />{{ uiText('project.exportCase') }}</button>
            </template>
          </div>
        </details>
        <details class="edit-menu">
          <summary>{{ uiText('project.menuEdit') }}</summary>
          <div class="file-menu-items" @click="closeHeaderMenus()">
            <button :disabled="!undoStack.length" @click="undoWorkflow">{{ uiText('project.undoWorkflow') }}</button>
            <button :disabled="!redoStack.length" @click="redoWorkflow">{{ uiText('project.redoWorkflow') }}</button>
            <button :disabled="!unsavedSources.length" @click="reviewUnsavedChanges">{{ uiText('project.reviewUnsaved') }}</button>
            <button v-if="workflow.configurationDraft" @click="openManagedSetup"><FileCog :size="14" />{{ uiText('project.advanced') }}</button>
            <button v-else :disabled="!savedCaseEvidence?.case_id" @click="configurationRef?.open()">{{ uiText('project.editCaseSettings') }}</button>
            <button v-if="workflow.geometry" class="geometry-authoring-link" @click="editGeometrySource"><Box :size="14" />{{ geometryEditing.kind==='blockmesh'?geometryEditing.label:uiText('project.externalCad') }}</button>
          </div>
        </details>
        <details class="view-menu">
          <summary>{{ uiText('project.menuView') }}</summary>
          <div class="file-menu-items">
            <div @click="closeHeaderMenus()">
              <button @click="showProject">{{ uiText('project.schematic') }}</button>
              <button :disabled="!workflow.geometry" @click="openSimulationTree(); currentNode = 'geom_params'; viewportRef?.showGeometry()">{{ uiText('project.system_geometry') }}</button>
              <button :disabled="!workflow.geometry" @click="inspectSettings('mesh_overview'); viewportRef?.showMesh()">{{ uiText('project.cell_Mesh') }}</button>
              <button :disabled="!workflow.geometry" @click="inspectSettings('results_fields'); viewportRef?.showPostProcessing('results')">{{ uiText('project.cell_Results') }}</button>
              <button :disabled="!workflow.geometry" @click="layout.leftCollapsed = !layout.leftCollapsed">{{ uiText(layout.leftCollapsed ? 'project.showSidebar' : 'project.hideSidebar') }}</button>
              <button :disabled="!workflow.geometry" @click="viewportRef?.resetView()">{{ uiText('geometry.resetView') }}</button>
              <button @click="taskManager?.open()">{{ uiText('project.taskManager') }}</button>
            </div>
            <div class="menu-language" @change="closeHeaderMenus()"><LanguageSelector v-if="!schematicMode" /></div>
          </div>
        </details>
        <details class="help-menu">
          <summary>{{ uiText('project.menuHelp') }}</summary>
          <div class="file-menu-items" @click="closeHeaderMenus()">
            <a href="https://github.com/zhuxu317/openfoam-workbench-community#readme" target="_blank" rel="noopener noreferrer">{{ uiText('project.documentation') }}</a>
            <button @click="openHelp('shortcuts')">{{ uiText('project.keyboardShortcuts') }}</button>
            <a href="https://github.com/zhuxu317/openfoam-workbench-community/releases" target="_blank" rel="noopener noreferrer">{{ uiText('project.whatsNew') }}</a>
            <hr>
            <button @click="openHelp('troubleshooting')">{{ uiText('project.troubleshooting') }}</button>
            <button @click="serverDirectory?.open()"><Server :size="14" />{{ uiText('project.servers') }}</button>
            <button @click="connectionRef?.open()">{{ uiText('project.connectionDiagnostics') }}</button>
            <hr>
            <button @click="checkForUpdates">{{ uiText('project.checkForUpdates') }}</button>
            <button @click="versionDialog.showModal()">{{ uiText('project.aboutWorkbench') }}</button>
          </div>
        </details>
        </nav>
      </div>
    </header>
    <SolverChangeReview :case-path="workflow.geometry?.case_path || ''" :observed-revision="savedCaseEvidence && savedCaseEvidence.case_path===workflow.geometry?.case_path?savedCaseEvidence.revision:''" />
    <TaskManager ref="taskManager" :case-path="workflow.geometry?.case_path" :case-name="workflow.caseName" @logs="inspectSettings('results_logs')" />
    <dialog ref="versionDialog" class="version-dialog" :aria-label="uiText('project.versionDetails')"><h3>{{ uiText('project.aboutWorkbench') }}</h3>
      <p>{{ uiText('project.interfaceVersion') }} {{ frontendVersion }}</p><p>{{ uiText('project.serviceVersion') }} {{ serviceVersion || '—' }}</p><p>{{ backendStatus }}</p>
      <button @click="versionDialog.close()">{{ uiText('common.close') }}</button>
    </dialog>
    <dialog ref="helpDialog" class="version-dialog" :aria-label="uiText('project.menuHelp')">
      <template v-if="helpTopic==='updates'"><h3>{{ uiText('project.checkForUpdates') }}</h3><p role="status">{{ uiText('project.updateCheck_' + updateStatus) }}</p></template>
      <template v-else-if="helpTopic==='shortcuts'"><h3>{{ uiText('project.keyboardShortcuts') }}</h3>
        <p><kbd>{{ uiText('project.shortcutUndo') }}</kbd> · {{ uiText('project.undoWorkflow') }}</p>
        <p><kbd>{{ uiText('project.shortcutRedo') }}</kbd> · {{ uiText('project.redoWorkflow') }}</p>
      </template>
      <template v-else><h3>{{ uiText('project.troubleshooting') }}</h3>
        <p>{{ uiText('project.checkSavedHelp') }}</p>
        <button @click="helpDialog.close(); connectionRef?.open()">{{ uiText('project.connectionDiagnostics') }}</button>
        <button @click="helpDialog.close(); taskManager?.open()">{{ uiText('project.taskManager') }}</button>
      </template>
      <button @click="helpDialog.close()">{{ uiText('common.close') }}</button>
    </dialog>
    <dialog ref="exportDialog" class="version-dialog" :aria-label="uiText('project.exportCase')">
      <h3>{{ uiText('project.exportCase') }}</h3>
      <p>{{ uiText('project.savedOnly') }}</p>
      <label><input type="checkbox" v-model="exportIncludeResults" /> {{ uiText('project.includeResults') }}</label>
      <div class="export-actions"><button :disabled="exportBusy" @click="exportDialog.close(); exportCase('local')"><Download :size="14" />{{ uiText('project.downloadArchive') }}</button>
        <button :disabled="exportBusy" @click="exportDialog.close(); exportCase('server')"><Server :size="14" />{{ uiText('project.createArchive') }}</button></div>
      <button @click="exportDialog.close()">{{ uiText('common.close') }}</button>
    </dialog>
    <dialog ref="saveChangesDialog" class="version-dialog save-review-dialog" :aria-label="uiText('project.unsavedDetails')">
      <h3>{{ unsavedSources.length ? 'Unsaved browser changes' : 'Save status' }}</h3>
      <div v-if="savedRevisionReview" data-testid="saved-revision-review">
        <p class="text-amber-800">{{ savedRevisionReview.message }}</p>
        <p>{{ savedRevisionReview.detail }}</p>
        <p>Saved revision changes and unsaved browser edits are separate. Review both before replacing local data.</p>
        <button @click="saveChangesDialog.close(); connectionRef?.open()">{{ uiText('project.reviewDraft') }}</button>
      </div>
      <p v-for="source in unsavedSources" :key="source">{{ source }}</p>
      <p v-if="manualFilesPending">Settings are saved; native files are pending. Use the existing reviewed preparation action.</p>
      <p>Saved inputs do not certify generated files, mesh validity or simulation results.</p>
      <section v-if="workflowRecovery" :aria-label="uiText('project.recovery')">
        <p>Stored in this tab {{ draftTimestamp(workflowRecovery.updatedAt) }}. Restore brings these edits into local inputs only.</p>
        <p>Base revision {{ shortDraftRevision(workflowRecovery.baseRevision) }} · Current saved {{ shortDraftRevision(savedCaseEvidence?.revision) }}</p>
        <table class="w-full text-left text-xs" :aria-label="uiText('project.draftChanges')">
          <thead><tr><th>{{ uiText('project.changedField') }}</th><th>{{ uiText('project.base') }}</th><th>{{ uiText('common.draft') }}</th><th>{{ uiText('project.currentSaved') }}</th></tr></thead>
          <tbody><tr v-for="row in workflowRecoveryRows" :key="row.key">
            <th class="py-1 pr-2 font-medium">{{ row.label }}</th><td class="pr-2">{{ row.base }}</td><td class="pr-2">{{ row.draft }}</td><td>{{ row.saved }}</td>
          </tr></tbody>
        </table>
        <details class="mt-2"><summary>{{ uiText('common.details') }}</summary>
          <p>Base revision: {{ workflowRecovery.baseRevision }}</p><p>Current saved revision: {{ savedCaseEvidence?.revision }}</p>
          <pre class="whitespace-pre-wrap break-all text-xs">{{ JSON.stringify(workflowRecovery, null, 2) }}</pre>
        </details>
        <p v-if="!workflowRecoveryBlock && workflowRecovery.baseRevision !== savedCaseEvidence?.revision">Saved Case changed, but these resource settings still match their original base. Restore keeps the current saved Case and brings only these edits into a local draft for a fresh Save.</p>
        <p v-if="workflowRecoveryBlock">{{ workflowRecoveryBlock }}</p>
        <button :disabled="!!workflowRecoveryBlock" @click="restoreLocalWorkflowDraft">{{ uiText('project.restoreDraft') }}</button>
      </section>
      <p v-if="workflowRecoveryStored">Supported workflow edits are stored in this browser tab, not saved on the server.</p>
      <p v-if="workflowDirty">Workflow recovery covers solver selection, snapshot scheduling and execution resources. Other workflow edits require their existing save actions; keep this page open.</p>
      <p v-if="workflowRecoveryError" role="status">{{ workflowRecoveryError }}</p>
      <button v-if="workflowRecovery || workflowRecoveryError" @click="discardStoredWorkflowDraft">{{ uiText('project.discardDraft') }}</button>
      <p>{{ uiText('project.exportSavedOnly') }}</p>
      <p v-if="configurationDirty">Use Engineering draft to preview and save the versioned configuration. Your current JSON text is preserved.</p>
      <p v-if="workflowDirty && workflow.configurationDraft">Solver selection, execution resources and supported volume field-output scheduling use one versioned Save. Other workflow fields still need their existing save mapping. Keep conflicting Engineering draft JSON for review.</p>
      <p v-if="workflowDirty && !workflow.configurationDraft && !restoredWorkflowDraft">Workflow edits are checkpointed automatically; check the message bar for a save or conflict error.</p>
      <p v-if="sourceDraft">Properties or source edits remain local. Complete their own Save action before switching Case.</p>
      <p v-if="draftRecoveryReview && !workflowRecovery">Recovery content unavailable. The page was rebuilt after local edits. An earlier in-memory workflow draft may not be recoverable; inspect the current form and saved Case before acknowledging this warning.</p>
      <button v-if="configurationDirty && !workflowDirty && !sourceDraft" @click="saveChangesDialog.close(); configurationRef?.open()">{{ uiText('project.openDraft') }}</button>
      <button v-if="draftRecoveryReview && !workflowRecovery && !workflowRecoveryError && !workflowDirty && !sourceDraft && !configurationDirty" @click="clearDraftRecoveryReview(); saveChangesDialog.close()">{{ uiText('project.reviewed') }}</button>
      <button @click="saveChangesDialog.close()">{{ uiText('common.close') }}</button>
    </dialog>
    <div v-if="externalSourceReview && !inputChanges" class="case-feedback" role="status" data-testid="external-source-review">
      {{ uiText(externalSourceReview.pending ? 'mesh.editorChangedDraft' : externalSourceReview.meshInput ? 'mesh.editorChangedMesh' : 'mesh.editorChanged', { file: externalSourceReview.path }) }}
      <button v-if="externalSourceReview.pending" type="button" class="ml-2 underline" @click="openExternalSourceReview">{{ uiText('mesh.editorReviewDiff') }}</button>
    </div>
    <dialog ref="sourceReviewDialog" class="case-dialog w-[min(64rem,94vw)] rounded-lg border border-slate-300 bg-white p-4 text-slate-900" :aria-label="uiText('mesh.editorReviewDiff')">
      <h2 class="font-semibold">{{ uiText('mesh.editorReviewDiff') }}</h2>
      <section v-for="{ file, revision, content } in externalSourceReview?.files || []" :key="file.scope.relative_path" class="my-3">
        <h3><code>{{ file.scope.relative_path }}</code></h3>
        <div class="grid gap-2 md:grid-cols-2">
          <div><strong>{{ uiText('mesh.editorOpenedSource') }}</strong><pre class="max-h-64 overflow-auto rounded bg-slate-50 p-2 text-sm">{{ file.content }}</pre></div>
          <div><strong>{{ uiText('mesh.editorDiskSource') }}</strong><pre class="max-h-64 overflow-auto rounded bg-slate-50 p-2 text-sm">{{ revision ? content : uiText('mesh.editorDeletedSource') }}</pre></div>
        </div>
      </section>
      <div v-if="controlReviewRows.some(row => row.conflict)" class="my-3 space-y-2" data-testid="control-draft-conflicts">
        <label v-for="row in controlReviewRows.filter(row => row.conflict)" :key="row.key" class="flex flex-wrap items-center gap-2">
          <strong>{{ row.label }}</strong>
          <select v-model="sourceReviewChoices[row.key]" class="rounded border border-slate-300 p-1">
            <option disabled :value="undefined">{{ uiText('mesh.editorChooseField') }}</option>
            <option value="draft">{{ uiText('mesh.editorKeepField', { value: row.local }) }}</option>
            <option value="disk">{{ uiText('mesh.editorUseDiskField', { value: row.saved }) }}</option>
          </select>
        </label>
      </div>
      <p v-if="externalSourceReview?.pending && (!reviewableControlDraft || sourceReviewSaved && sourceReviewSaved.controls?.application !== draftControlsBase?.application)" class="my-2 text-sm">{{ uiText('mesh.editorOverlapDraft') }}</p>
      <p v-if="sourceReviewError" role="alert" class="my-2 text-sm text-rose-700">{{ sourceReviewError }}</p>
      <button v-if="reviewableControlDraft" type="button" :disabled="sourceReviewBusy || !canKeepNumericsDraft" @click="acceptExternalSource">{{ uiText('mesh.editorAcceptKeepDraft') }}</button>
      <button type="button" @click="sourceReviewDialog.close()">{{ uiText('common.close') }}</button>
    </dialog>
    <div v-if="caseMessage" class="case-feedback" role="status" :title="caseMessage">
      {{ caseMessage }}
      <button v-if="sourceFallback" type="button" class="ml-1 underline" @click="openSourceEditor({ ...sourceFallback, preferEditor: false }); sourceFallback = null">{{ uiText('mesh.viewSource') }}</button>
    </div>
    <div v-if="workspaceEntryError" class="case-feedback" role="alert">{{ workspaceEntryError }} <button type="button" :disabled="caseLoading" @click="loadWorkspaceEntry">{{ uiText('project.retryWorkspace') }}</button></div>

    <div class="flex-1 flex overflow-hidden min-h-0">
      <Transition name="simulation-tree">
        <div
          v-if="workflow.geometry || ['solver_select', 'run_execution'].includes(currentNode)"
          data-testid="simulation-sidebar" :inert="layout.leftCollapsed" :data-layout="columns ? 'columns' : 'stacked'"
          class="flex flex-none min-w-0 overflow-hidden transition-[width,opacity,transform] duration-300 ease-out"
          :class="layout.leftCollapsed ? 'pointer-events-none -translate-x-3 opacity-0' : ''"
          :style="{ width: layout.leftCollapsed ? '0px' : (sidebarWidth + 4) + 'px' }"
        >
          <div
            ref="sidebarColumn"
            class="flex flex-none min-w-0" :class="columns ? 'flex-row' : 'flex-col'"
            :style="{ width: sidebarWidth + 'px' }"
          >
            <TreeNav
              :session="sessionView"
              ref="tutorialTreeRef"
              class="overflow-y-auto"
              :style="columns ? { width: treeWidth + 'px', flex: 'none' } : { height: treeHeight + 'px' }"
              :workflow="workflow"
              :case-navigation="caseNavigation"
              :region-advice="regionAdvice"
              :region-model="surfaceBoundaryConfiguration?.region_model"
              :case-details="caseDetails"
              :freeform-active="false"
              :selected="sourcePane === 'cad' || (sourcePane === 'file' && sourceEditor.context === 'geometry') ? 'geometry_authoring' : currentNode"
              :dynamic-children="dynamicChildren"
              :agent-section="agentSection"
              :live-residuals="liveResiduals"
              :live-end-time="liveEndTime"
              :geometry-ui-state="geometryUiState"
              :engineering-markers="engineeringMarkerRows"
              :engineering-visibility="engineeringVisibility"
              :geometry-boundary-busy="geometryBoundaryBusy"
              :mesh-generation="propertiesRef?.meshGeneration"
              :scenes="sceneLibrary.state.items"
              @scene-action="onSceneAction"
              @results-properties="openResultProperties"
              @generate-mesh="generateFromMeshHeader"
              @select="onTreeSelect"
              @add-custom-node="onAddCustomNode"
              @open-source="openSourceEditor"
              @open-openscad="openOpenScadEditor"
              @geometry-command="onGeometryCommand"
              @open-external-cad="openCadPanel"
              @import-cad="openCadImport"
              @edit-configuration="addConfigurationDraft"
              @assign-geometry-boundary="onAssignGeometryBoundary"
              @assign-geometry-region="onAssignGeometryRegion"
              @edit-surface-boundaries="openSurfaceBoundaryEditor"
              @reference="onReference"
              @inspect-status="readinessRef?.openReport()"
              @engineering-visibility="onEngineeringVisibility"
            />
            <Splitter :direction="columns ? 'vertical' : 'horizontal'" data-testid="properties-splitter"
              :aria-valuemin="columns ? 210 : minTreeHeight" :aria-valuemax="columns ? maxTreeWidth : maxTreeHeight"
              :style="columns ? {} : { height: splitterHeight + 'px' }" :position="columns ? treeWidth : layout.leftTopHeight"
              :double-click-title="columns ? reviewText('Resize tree · double-click to reset','调整树宽度 · 双击复位') : uiText('project.resizeProperties')"
              @drag="shortInspector = false; resizeTree($event)" @double-click="shortInspector = false; resetSplit()" />
            <div class="settings-workspace" data-testid="workspace-settings">
              <div ref="settingsHost" class="settings-pages" :inert="!!sourcePane" v-show="!sourcePane"></div>
              <div class="settings-slot" :inert="inspecting && !sourcePane">
                <button v-for="panel in pausedSettings" :key="panel.resumeLabel" type="button" class="draft-link"
                  @click="panel.show()">{{ reviewText('Resume', '继续编辑') }} · {{ panel.resumeLabel }}</button>
                <button v-if="sourceEditorDirty && sourcePane !== 'file'" type="button" class="draft-link"
                  @click="sourcePane='file'">{{ reviewText('Resume file draft', '返回文件草稿') }} · {{ sourcePanelRef?.relativePath }}</button>
                <button v-if="cadDraft && sourcePane !== 'cad'" type="button" class="draft-link"
                  @click="openCadPanel">{{ reviewText('Resume CAD draft', '返回 CAD 草稿') }}</button>
                <div v-if="sourceBlocked && sourceEditorDirty && sourcePane === 'file'" role="status" class="draft-link">
                  {{ reviewText('Save or discard this draft before switching files.', '请先保存或放弃当前文件草稿，再切换文件。') }}
                </div>
                <Properties v-show="!sourcePane"
                  ref="propertiesRef"
                  :case-navigation="caseNavigation"
                  :session="sessionView"
                  class="flex-1 min-h-0"
                  :workflow="workflow"
                  :selected="currentNode"
                  :scene-library="sceneLibrary"
                  :scene-display-status="sceneDisplayStatus"
                  @scene-action="onSceneAction"
                  @plan-observed="sceneLibrary.observe"
                  @preview-location="onPostProcessingPreview" @locate-location="locatePostProcessing"
                  :dynamic-children="dynamicChildren"
                  :focused-param="hoverParam"
                  :geometry-boundary-busy="geometryBoundaryBusy"
                  :geometry-boundary-error="geometryBoundaryError"
                  :engineering-markers="engineeringMarkerRows"
                  :configuration-editor="configurationRef"
                  :review-saved="savedCaseEvidence"
                  :create-review-request="createAnnotationRequest"
                  @update="onUpdate"
                  @draft-change="onPropertiesDraft"
                  :external-source-conflict="Boolean(externalSourceReview?.pending)"
                  @reference="onReference"
                  @settings-menu="({ event, kind, id, label, options }) => tutorialTreeRef?.openSettingsMenu(event, kind, id, label, options)"
                  @saved-input="onSavedInput"
                  @boundary-saved="onBoundarySaved"
                  @boundary-draft="boundaryDraft = $event"
                  @physical-model-status="onPhysicalModelStatus"
                  @case-evidence="onCaseEvidence"
                  @channel-environment="openMeshEnvironment"
                  @hover-param="(p) => hoverParam = p"
                  @register-client-refs="onRegisterClientRefs"
                  @open-source="openSourceEditor"
                  @generate-tutorial-mesh="generatePendingTutorialMesh"
                  @mesh-published="onGeometryMeshPublished"
                  @assign-geometry-boundary="onAssignGeometryBoundary"
                  @locate-engineering="focusEngineering"
                  @open-configuration="openManagedSetup"
                  @open-project="showProject"
                  @open-log="currentNode = 'solver_log'"
                  @select="onTreeSelect"
                  @edit-geometry-source="editGeometrySource"
                />
                <ExternalCadLauncher :active="sourcePane === 'cad'" :geometry="workflow.geometry" :case-path="workflow.geometry?.case_path || ''"
                  :saved="savedCaseEvidence" :create-review-request="createAnnotationRequest" @inputs-changed="onEnvironmentSaved"
                  @dirty="cadDraft=$event" @close="sourcePane=null" />
                <SourceEditor ref="sourcePanelRef" v-show="sourcePane === 'file'"
                  :open="sourceEditor.open"
                  :case-path="workflow.geometry?.case_path || ''"
                  :context="sourceEditor.context"
                  :initial-path="sourceEditor.initialPath"
                  :focus-text="sourceEditor.focusText"
                  :title="sourceEditor.title"
                  :application="workflow.solverConfig?.application || 'fireFoam'"
                  :file-refs="sourceEditor.fileRefs"
                  :input-changes="inputChanges"
                  @dirty-change="sourceEditorDirty = $event"
                  @close="closeSourcePanel"
                  @editor="openNativeSource"
                  :can-launch="!isVsCodeMode"
                  @sync="syncSourceProperties"
                  @saved="onSourceSaved"
                />
              </div>
            </div>
          </div>
          <Splitter
            data-testid="simulation-tree-splitter"
            direction="vertical"
            :aria-valuemin="columns ? 250 : 180" :aria-valuemax="columns ? maxSettingsWidth : undefined"
            :position="columns ? settingsWidth : undefined"
            :double-click-title="reviewText('Resize settings · double-click to collapse','调整设置栏 · 双击收起')"
            @drag="resizeSettings"
            @double-click="layout.leftCollapsed = true"
          />
        </div>
      </Transition>

      <button
        v-if="(workflow.geometry || ['solver_select', 'run_execution'].includes(currentNode)) && layout.leftCollapsed"
        type="button"
        data-testid="simulation-sidebar-toggle"
        class="relative flex w-9 flex-none items-center justify-center border-r border-slate-200 bg-gray-50 text-slate-600 hover:bg-blue-50 hover:text-blue-700"
        :title="uiText('project.openTree')"
        @click="openSimulationTree"
      >
        <span class="rotate-180 text-[10px] font-semibold uppercase tracking-widest [writing-mode:vertical-rl]">{{ uiText('project.tree') }}</span>
      </button>

      <ProjectDeployment v-if="meshEnvironmentPath && !schematicMode" ref="meshEnvironment" dialog-only
        :case-path="meshEnvironmentPath" :observed-revision="savedCaseEvidence?.revision" :evidence="savedCaseEvidence || {}"
        :create-request="createAnnotationRequest" @open-servers="serverDirectory?.open()" @environment-saved="onEnvironmentSaved" />
      <Viewport
        v-if="!reportFilesEntry"
        :active="!schematicMode && !geometryStudioStandalone && !templatesOpen && !pickerOpen"
        ref="viewportRef"
        :native-trial="propertiesRef?.nativeTrial"
        :configuration-editor="configurationRef"
        @mesh-environment="openMeshEnvironment"
        @managed-generate="propertiesRef?.generateMesh()"
        class="flex-1 min-w-0"
        :workflow="workflow"
        :current-node="currentNode"
        :mesh-generation="propertiesRef?.meshGeneration"
        :post-processing-preview="postProcessingPreview"
        @sampling-visibility="propertiesRef?.setSamplingVisibility($event)"
        :hover-param="hoverParam"
        :pickable="viewportPickable"
        :case-loading="caseLoading"
        :case-generation="caseGeneration"
        :case-scope-key="caseScopeKey"
        :interaction="interactionEvidence"
        :engineering-markers="engineeringMarkerRows"
        :engineering-visibility="engineeringVisibility"
        :highlight-patch="(
          (currentNode.startsWith('bc_') && currentNode !== 'bc_overview') ? currentNode.slice(3)
          : '')"
        @update="onUpdate"
        @pick-patch="onPickPatch"
        @annotation-task="onAnnotationTask"
        @external-guidance="openExternalGuidance()"
        @tutorial-draft="onTutorialDraft"
        @tutorial-focus="onTutorialFocus"
        @saved-input="onSavedInput"
        @reset-workflow="resetWorkflow()"
        @set-node="onTreeSelect"
        @focus-param="focusGeometryParam"
        @open-source="openSourceEditor"
        @load-case="onViewportLoadCase"
        @home-load-case="openCasePicker" @open-templates="openTemplates"
        @home-import-cad="openCadImport"
        @edit-geometry-source="editGeometrySource"
        @geometry-ui-state="onGeometryUiState"
        @reference="onReference"
        @engineering-visibility="onEngineeringVisibility"
      />

    </div>

    <SurfaceSelectionEditor v-if="!schematicMode" />
    <SuggestionReference ref="suggestionReferenceRef" :saved="savedCaseEvidence" :case-path="workflow.geometry?.case_path" :create-request="createAnnotationRequest"  />
    <GeometryBoundaryDialog v-if="surfaceBoundaryScope" :scope="surfaceBoundaryScope" :configuration="surfaceBoundaryConfiguration"
      :blocked="surfaceBoundaryBlock" :error="surfaceBoundaryError" @apply="applySurfaceBoundaryRoles" @close="surfaceBoundaryScope=null" />
    <div v-if="externalGuidance" class="fixed inset-0 z-[120] grid place-items-center bg-slate-900/40 p-4" @click.self="externalGuidance = null">
      <section aria-label="External Codex guidance" class="w-[min(520px,94vw)] rounded border bg-white p-4 text-sm shadow-lg">
        <header class="flex items-center"><strong class="flex-1">Continue in your Codex chat</strong><button type="button" aria-label="Close external guidance" @click="externalGuidance = null">×</button></header>
        <p class="mt-3 select-text whitespace-pre-wrap">{{ externalGuidance.text }}</p>
        <img v-if="externalGuidance.image" :src="externalGuidance.image" alt="Annotated viewport for manual chat attachment" class="mt-2 max-h-64" />
        <a v-if="externalGuidance.image" :href="externalGuidance.image" download="workbench-annotation.png" class="mt-2 block">Download image to attach</a>
        <a v-if="annotationContextDownload" :href="annotationContextDownload" download="workbench-annotation.json" class="mt-2 block">Download editable annotation and context</a>
        <a v-if="externalGuidance.request?.original_image_data_url" :href="externalGuidance.request.original_image_data_url" download="workbench-original.png" class="mt-2 block">Download original image</a>
        <p class="mt-2 text-xs text-slate-500">Use the Workbench plugin in the current conversation. Copying does not send a message or change the Case.</p>
        <button type="button" class="mt-3 rounded border px-3 py-1" @click="copyExternalGuidance">Copy request</button>
        <p role="status" class="mt-2 text-xs">{{ guidanceNotice }}</p>
      </section>
    </div>
    <div v-if="revisionOpen" class="fixed inset-0 z-[121] flex items-center justify-center bg-slate-900/50 p-4"
         @click.self="revisionOpen = false">
      <div class="w-full max-w-xl max-h-[75vh] overflow-hidden rounded-lg border border-slate-200 bg-white shadow-xl flex flex-col">
        <header class="h-11 shrink-0 px-4 border-b border-slate-200 bg-gray-50 flex items-center">
          <span class="font-semibold text-sm text-slate-800">Workflow history · {{ workflow.caseName }}</span>
          <button type="button" class="ml-auto text-slate-500 hover:text-slate-900" @click="revisionOpen = false">×</button>
        </header>
        <div class="flex-1 overflow-auto p-3 space-y-1.5 text-xs">
          <div class="rounded border border-amber-200 bg-amber-50 p-2 text-[10px] text-amber-800">
            {{ uiText('project.checkpointHelp') }}
          </div>
          <div v-if="revisionsBusy" class="py-8 text-center text-slate-400">Loading history…</div>
          <div v-else-if="!revisionRows.length" class="py-8 text-center text-slate-400">{{ uiText('project.noCheckpoints') }}</div>
          <button v-for="revision in revisionRows" :key="revision.id" type="button"
                  @click="restoreRevision(revision)"
                  class="w-full rounded border border-slate-200 bg-white px-3 py-2 text-left hover:border-blue-400 hover:bg-blue-50">
            <span class="block text-[11px] font-medium text-slate-800">{{ revision.label }}</span>
            <span class="block text-[9px] font-mono text-slate-400">{{ revision.created_at }} · {{ revision.digest?.slice(0, 10) }}</span>
          </button>
        </div>
      </div>
    </div>

    </div>
    <CaseInputChanges :key="caseScopeKey" :observation="inputChanges" :dirty="hasLocalCaseDrafts()"
      :review-draft="Boolean(externalSourceReview?.pending)" @review-draft="openExternalSourceReview" />
    <CaseOverview
      v-if="!reportFilesEntry || schematicMode"
      :open="caseOverviewOpen"
      :standalone="reportFilesEntry && !schematicMode"
      :case-path="workflow.geometry?.case_path || ''"
      :case-name="workflow.caseName || ''"
      :focus-path="evidenceFile"
      @close="caseOverviewOpen = false; if (reportFilesEntry) showProject()"
      @open-folder="revealCaseFolder"
    />
    <StudyWorkspace v-if="reportFilesEntry && !schematicMode" :case-path="workflow.geometry?.case_path || ''" :initial-page="studyPage" @close="showProject()" @open-folder="revealCaseFolder" />
    <CasePicker :open="pickerOpen" @close="pickerOpen = false" @load="onPickerLoad" />
    <GeometryStudio
      v-if="geometryStudioStandalone"
      :open="geometryStudioOpen"
      standalone
      :case-path="geometryStudioQuery?.get('case_path') || ''"
      :case-id="geometryStudioQuery?.get('case_id') || ''"
      :initial-operation-id="geometryStudioQuery?.get('operation') || ''"
      base-revision=""
      @close="geometryStudioOpen = false"
    />
    <div v-if="geometryRevisionReview" class="case-feedback" data-testid="geometry-revision-review" role="status">
      <span>{{ geometryRevisionReview.message }} Local edits are kept; the displayed mesh needs review.</span>
      <button class="ml-2 underline" :disabled="caseLoading || saveBusy" @click="reloadGeometryRevision">Reload saved Case…</button>
    </div>
    <div v-if="schematicMode && caseMessage" class="case-feedback" role="status">{{ caseMessage }}</div>
  </div>
</template>

<style scoped>
.workbench-header { display: flex; gap: 14px; align-items: center; flex-shrink: 0; min-height: 62px; padding: 7px 14px; border-bottom: 1px solid #e2e8f0; background: white; }
.brand { display: flex; gap: 10px; align-items: center; color: #1d4ed8; font-size: 13px; font-weight: 600; white-space: nowrap; text-align: left; }
.brand-label { display: flex; flex-direction: column; line-height: 1.15; }
.brand-label small { font-size: 10px; color: #64748b; font-weight: 400; }
.brand-mark { display: grid; place-items: center; width: 26px; height: 26px; background: #2563eb; color: white; border-radius: 5px; }
.version-dialog { margin: auto; width: min(360px, calc(100vw - 24px)); padding: 18px; border: 1px solid #cbd5e1; border-radius: 6px; background: white; font-size: 12px; }
.save-review-dialog { width: min(640px, calc(100vw - 24px)); max-height: calc(100vh - 32px); overflow-y: auto; }
.version-dialog::backdrop { background: #0006; }
.version-dialog h3 { font-size: 15px; font-weight: 600; }
.version-dialog p { margin: 10px 0; }
.version-dialog button { padding: 5px 10px; border: 1px solid #cbd5e1; border-radius: 4px; }
.header-actions { display: flex; align-items: flex-start; gap: 6px; flex-shrink: 0; max-width: 100%; }
.export-actions { display: flex; flex-wrap: wrap; gap: 6px; margin: 12px 0; }
.header-check { display: inline-flex; align-items: center; justify-content: center; gap: 5px; height: 32px; padding: 0 9px; border: 1px solid #cbd5e1; border-radius: 4px; color: #1d4ed8; background: white; white-space: nowrap; flex-shrink: 0; }
.header-check:hover:not(:disabled) { background: #eff6ff; }
.header-check:disabled { opacity: .45; }
.toolbar-icon { display: inline-flex; align-items: center; justify-content: center; width: 32px; height: 32px; border: 1px solid #cbd5e1; border-radius: 4px; color: #475569; background: white; cursor: pointer; flex-shrink: 0; }
.toolbar-icon:disabled { opacity: .35; } .toolbar-icon:hover { background: #eff6ff; }
.workspace-menus { position: relative; display: flex; gap: 1px; align-items: center; }
.workspace-menus summary { list-style: none; padding: 7px 9px; border-radius: 4px; cursor: pointer; font-size: 13px; white-space: nowrap; }
.workspace-menus summary::-webkit-details-marker { display: none; }
.workspace-menus summary:hover, .workspace-menus details[open] summary { background: #eff6ff; }
.workspace-menus summary:focus-visible { outline: 2px solid #2563eb; }
.file-menu-items { position: absolute; top: 36px; right: 0; width: 220px; padding: 5px; border: 1px solid #cbd5e1; border-radius: 4px; background: white; box-shadow: 0 4px 16px #0002; z-index: 130; font-size: 11px; }
.file-menu-items button, .file-menu-items label, .file-menu-items a { display: flex; align-items: center; gap: 8px; padding: 8px; width: 100%; text-align: left; }
.file-menu-items button:hover, .file-menu-items a:hover { background: #eff6ff; }
.file-menu-items button:disabled { opacity: .45; }
.file-menu-items hr { margin: 4px 0; border-color: #e2e8f0; }
.menu-language { border-top: 1px solid #e2e8f0; margin-top: 4px; }
.menu-language label { padding-block: 5px; }
.file-menu-items a { color: inherit; text-decoration: none; } .case-feedback { flex-shrink: 0; font-size: 10px; padding: 2px 14px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; background: #f8fafc; color: #64748b; }
@media(max-width: 1200px) { .brand-name { display: none; } }
@media(max-width: 700px) { .workbench-header { gap: 8px; flex-wrap: wrap; } .workbench-header :deep(.case-readiness) { flex-basis: calc(100% - 36px); } .header-actions { margin-left: auto; } }
@media(max-width: 540px) { .workbench-header { gap: 6px; } .brand-label { display: none; } .workbench-header :deep(.case-readiness) { flex-basis: 0; } .header-actions { width: 100%; min-width: 0; flex-wrap: wrap; justify-content: flex-end; } }

.simulation-tree-enter-active,
.simulation-tree-leave-active {
  transition: width 260ms cubic-bezier(0.22, 1, 0.36, 1),
    opacity 180ms ease,
    transform 260ms cubic-bezier(0.22, 1, 0.36, 1);
  will-change: width, opacity, transform;
}

.simulation-tree-enter-from,
.simulation-tree-leave-to {
  width: 0 !important;
  opacity: 0;
  transform: translateX(-14px);
}

@media (prefers-reduced-motion: reduce) {
  .simulation-tree-enter-active,
  .simulation-tree-leave-active {
    transition: none;
  }
}
</style>

<style scoped>
.settings-slot { flex:1; min-height:0; display:flex; flex-direction:column; overflow:hidden; }
.draft-link { background:#fff7e3; color:#774510; padding:6px 10px; font-size:12px; text-align:left; overflow-wrap:anywhere; }
button.draft-link:hover { text-decoration:underline; }
</style>
