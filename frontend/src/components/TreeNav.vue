<script setup>
import { Network, ChevronsDownUp, ChevronsUpDown } from '@lucide/vue'
import WorkspaceIcon from './WorkspaceIcon.vue'
import RegionalSurfaces from './RegionalSurfaces.vue'
import { useSurfaces } from '../lib/surfaceSelection'
import { uiText, labelById, formatCount, reasonMessage } from '../i18n/index.js'
import { rowIsExposed } from '../utils/renderReadiness'
import { treeSuggestionTarget } from '../utils/interactionReferences'
import { uiMessages } from '../i18n/index.js'
import { requestRowMenu, useTreeMenuGestures } from '../lib/treeMenuGestures'
import { sourcePaths } from '../utils/postProcessingObjects'
import axios from 'axios'
import ReferenceActions from './ReferenceActions.vue'
import StatusHelp from './StatusHelp.vue'
import BoundaryTypeTag from './BoundaryTypeTag.vue'
import {sceneNode} from '../lib/sceneLibrary.js'
import { flowKey, hasCad } from '../lib/externalFlow'
import { setupText as tr } from '../utils/guidedSetup'
import { inject, computed, h, nextTick, reactive, ref, watch } from 'vue'
import { Hourglass, Atom, BarChart3, ChevronDown, ChevronRight, Crosshair, Eye, EyeOff, FileCheck2, FolderOpen, Gauge, Grid3X3, Layers3, Minus, PlayCircle, Plus, Settings2, Sparkles } from '@lucide/vue'
import ResidualChart from './ResidualChart.vue'
import { buildGeometryBrowser, draftSurfaceGroups, physicalBoundaryPatches, semanticBodyGroups } from '../utils/geometryBrowser'
import { reviewedPatches } from '../utils/regionalBoundaries.js'
import { meshStatistics } from '../utils/meshStatistics'
import { boundaryAssignmentStatus, boundaryTreeCategory, needsOutletPressureEvidence, savedBoundaryRole, sortBoundaryRows } from '../utils/boundaryLabels'
import { solverClient } from '../lib/solverClient.js'
import { componentIdentity } from '../utils/engineeringMarkers'
import { stepPatchNames, stepMonitorNames } from '../utils/ransStepSetup'
import { monitorNodeId } from '../utils/savedMonitor'
import { doubleClickRoute } from '../utils/openfoamWorkflowRegistry'
import { doubleClickRequest, semanticTarget } from '../utils/caseNavigation'
import {
  aggregateSectionStatus,
  REGISTRY_RESULT_SECTION_IDS,
  REGISTRY_ROOT_SECTION_IDS,
  registryChildrenFor,
  registryNodesFor,
  registryPhysicsFor,
  registrySectionsFor,
} from '../utils/treeNavigationModel.js'
import { useTreeExpansionController } from '../lib/treeExpansionController.js'
import { useTreeNodeActionsController } from '../lib/treeNodeActionsController.js'
import { geometryAuthoring } from '../utils/geometryAuthoring.js'
import { setupEntryLabel, physicsGroups } from '../utils/guidedSetup.js'
import {
  caseStepEnabled,
  caseBoxEnabled,
  configuredBoxBoundaryNames,
  deviceCounts,
  geometrySourcesFor,
  hasSolidPyrolysis,
  initialConditionCounts,
  semanticGroupsFor,
  sourceBodyGroupsFor,
  surfaceGroupsFor,
  liveMonitorProjection,
} from '../lib/treeCaseModel.js'

const props = defineProps({
  workflow: { type: Object, default: () => ({}) },
  session: { type: Object, default: null },
  caseDetails: { type: Object, default: null },
  freeformActive: { type: Boolean, default: false },
  selected: { type: String, default: '' },
  dynamicChildren: { type: Object, required: true },
  // Section currently being modified by the AI agent — drives the
  // an explicit editing symbol so the user sees the active section.
  agentSection: { type: String, default: null },
  // Live solver telemetry piped up from Properties.vue via clientRefs.
  // Always reflects the running job; empty array when nothing is running.
  liveResiduals: { type: Array, default: () => [] },
  liveEndTime:   { type: Number, default: 1 },
  geometryUiState: { type: Object, default: () => ({}) },
  geometryBoundaryBusy: { type: Boolean, default: false },
  meshGeneration: { type:Object, default:()=>({disabled:true,busy:false,...reasonMessage('mesh.selectCase')}) },
  engineeringMarkers: { type: Array, default: () => [] },
  engineeringVisibility: { type: Object, default: () => ({ hiddenIds: [], hiddenKinds: [] }) },
  caseNavigation: { type: Object, default: null },
  regionAdvice: { type: Object, default: null },
  regionModel: { type: Object, default: null },
  scenes: {type:Array,default:()=>[]},
})
const sessionEvidence = computed(() => props.session?.evidence.caseStatus || props.workflow.caseStatus || {})
const solverApplication = computed(() => props.workflow.solverConfig?.application || '')
const hasSolverChildren = computed(() => Boolean(props.dynamicChildren.solver?.length))
const emit = defineEmits(['select', 'add-custom-node', 'open-source', 'open-openscad', 'geometry-command', 'assign-geometry-boundary', 'assign-geometry-region', 'edit-surface-boundaries', 'reference', 'import-cad', 'edit-configuration', 'engineering-visibility', 'open-external-cad', 'generate-mesh','inspect-status','scene-action','results-properties'])
const geometryEditing=computed(()=>geometryAuthoring(props.workflow,props.caseNavigation))
const scenesExpanded=ref(true),sceneMenu=ref(null)
watch(()=>props.selected,node=>{if(node?.startsWith('results_scene:'))scenesExpanded.value=true})
function openSceneMenu(event,id=''){
  event.preventDefault();event.stopPropagation()
  dismissAddMenus()
  sceneMenu.value={id,element:event.currentTarget,casePath:props.workflow.geometry?.case_path}
}
function sceneAction(action,mode){emit('scene-action',{action,mode,id:sceneMenu.value?.id});sceneMenu.value=null}
function referenceScene(target) {
  const menu = sceneMenu.value
  const scene = props.scenes.find(row => row.id === menu?.id)
  if (scene) emit('reference', { target, casePath: menu.casePath, sourceElement: menu.element,
    reference: { kind: 'results', id: sceneNode(scene.id), label: scene.name } })
  sceneMenu.value = null
}
const registryNodes = computed(() => registryNodesFor(props.caseNavigation, props.workflow))
const registryPhysics = computed(() => registryPhysicsFor(registryNodes.value, props.workflow))
const physicsSelected = computed(() => props.selected === 'solver_physics'
  || registryPhysics.value.some(model => props.selected === (model.propertyNode || model.id)))
const numericsSelected = computed(() => ['numerics', 'solver_controlDict', 'solver_schemes', 'solver_solution'].includes(props.selected))
const registryMeshChildren = computed(() => registryChildrenFor(registryNodes.value, 'mesh'))
const regionsPinned = ref(false), addSectionMenu = ref(null)
const regionEvidence = computed(() => props.caseNavigation?.casePath === props.workflow.geometry?.case_path
  ? registryNodes.value.find(node => node.id === 'regions_interfaces')?.sectionEvidence : null)
const showRegions = computed(() => regionsPinned.value || Boolean(regionEvidence.value?.required) || props.selected === 'regions_interfaces')
const registryRootSections = computed(() => registrySectionsFor(registryNodes.value, REGISTRY_ROOT_SECTION_IDS)
  .filter(node => node.id !== 'regions_interfaces' || showRegions.value))
const currentCasePath = computed(() => props.workflow.geometry?.case_path)
const regionsPreference = computed(() => 'workbench:tree:regions:' + currentCasePath.value)
const regionRecommendation = computed(() => ['review_regions', 'review_interfaces'].includes(props.regionAdvice?.decision)
  ? props.regionAdvice.decision : '')
watch(currentCasePath, () => {
  regionsPinned.value = false
  try { regionsPinned.value = localStorage.getItem(regionsPreference.value) === '1' } catch {}
  if (addSectionMenu.value) addSectionMenu.value.open = false
}, { immediate: true })

function addRegionsSection() {
  regionsPinned.value = true
  try { localStorage.setItem(regionsPreference.value, '1') } catch {}
  addSectionMenu.value.open = false
  pick('regions_interfaces')
}

function closeSectionMenu() {
  addSectionMenu.value.open = false
  addSectionMenu.value.querySelector('summary')?.focus()
}
const registryResultSections = computed(() => registrySectionsFor(registryNodes.value, REGISTRY_RESULT_SECTION_IDS))
const treeElement = ref(null)
const SECTION_ICONS = {
  geometry: FolderOpen,
  mesh: Grid3X3,
  physics: Atom,
  solver: Gauge,
  regions_interfaces: Layers3,
  numerics: Settings2,
  validation: FileCheck2,
  run_execution: PlayCircle,
  results: BarChart3,
}
function sectionIcon(id) {
  return SECTION_ICONS[id] || Layers3
}
const statusLabels={geometry:'Geometry',boundaries:'Boundary Conditions',mesh:'Mesh',physics:'Physics',solver:'Solver',ics:'Initial Conditions',monitor:'Monitor',run:'Run',results:'Results'}
const statusDraftSession=crypto.randomUUID(),statusDraftGeneration=ref(0)
watch(()=>JSON.stringify([props.session?.draft.dirty,props.workflow.configurationDraft,props.workflow.solverConfig,props.workflow.physics,
  props.workflow.controlDict,props.workflow.geometry?.params,props.workflow.runExecution]),()=>{statusDraftGeneration.value++})
const statusDraftToken=computed(()=>`${statusDraftSession}:${statusDraftGeneration.value}`)
function reviewSection(section) {
  pick({geometry:'geom_params',boundaries:'bc_overview',mesh:'mesh_controls',physics:'solver_physics',solver:'solver_select',
    ics:'ic_defaults',monitor:'monitor_overview',run:'solver_run',results:'results_fields'}[section] || section)
}
const TreeStatus = ({ status,section,label }) => h(StatusHelp, {
  status,section,label:label || statusLabels[section] || section,session:props.session,draftToken:statusDraftToken.value,
  onReview:()=>reviewSection(section),onInspect:()=>emit('inspect-status',section),onReference:request=>emit('reference',request),
})
function sectionStatus(id, nodes = []) {
  const geometry = props.workflow.geometry, evidence = sessionEvidence.value
  const checked = !props.session?.draft?.dirty && evidence.inspection_status === 'current' && evidence.inspection_result?.status === 'static_checks_clear'
  const agentId = { boundaries: 'bcs', ics: 'ics', run: 'solver' }[id] || id
  if (props.agentSection === agentId) return { key: 'running', label: 'Editing', detail: 'Agent is editing this section; no mesh or solver run is implied.' }
  if (id === 'run' && evidence.native_startup_task?.status === 'running') return aggregateSectionStatus([], { running: true })
  if (id === 'run' && evidence.native_startup_task?.status === 'failed') {
    const stopped = /^Cancel/.test(evidence.native_startup_task.error || '')
    return { ...aggregateSectionStatus([], { pending: stopped, conflict: !stopped }), detail: evidence.native_startup_task.error || 'Review the retained native startup log.' }
  }
  if (id === 'mesh') {
    const status = aggregateSectionStatus(registryMeshChildren.value, {
    pending: geometry?.params?.mesh_pending === true || ['stale', 'stale_or_pending'].includes(evidence.mesh_synchronization),
    conflict: evidence.mesh_synchronization === 'configuration_conflict' || evidence.mesh_quality === 'failed', checked,
    })
    return evidence.mesh_quality === 'failed' ? { ...status, detail: 'Saved checkMesh reports failed checks. Review Mesh Quality; a completed task does not qualify the mesh.' } : status
  }
  if (id === 'solver') return aggregateSectionStatus(props.workflow.solverConfig?.application ? [] : [{ label: 'Solver', status: 'missing' }], {
    checked, pending: (props.session?.draft?.workflowKeys || []).some(key=>['solverConfig','physics'].includes(key)), conflict: props.session?.draft?.conflict,
  })
  if (id === 'physics') return aggregateSectionStatus(registryPhysics.value, { checked })
  if (id === 'boundaries') return aggregateSectionStatus([...configuredStepPatches.value, ...configuredBoxPatches.value, ...patches.value]
    .filter(patch => patchNeedsAttention(typeof patch === 'string' ? patch : patch.name))
    .map(patch => ({ label: typeof patch === 'string' ? patch : patch.name, status: 'missing' })), { checked })
  if (['geometry', 'ics', 'monitor', 'run', 'results', 'automation', 'tools_provenance'].includes(id))
    return aggregateSectionStatus([], { running: props.agentSection === id || (id === 'run' && props.workflow.jobId && props.workflow.solverStatus === 'running') })
  return aggregateSectionStatus(nodes, { checked })
}
function isMeshRegistryCurrent(node) {
  return !['mesh_overview', 'bc_overview'].includes(props.selected) && props.selected === semanticTarget(node)
}
function openRegistryNode(node) {
  // Dynamic Physics entries are real Properties nodes.  Their semantic model
  // id (for example transport.newtonian) is used for metadata/file mapping,
  // but must not be collapsed to the shared Physics overview route.
  const propertyNode = node?.kind === 'physics' || node?.modelId || node?.relatedModelId
    ? node.id
    : semanticTarget(node)
  pick(propertyNode || semanticTarget(node))
  const source = doubleClickRequest(node)
  emit('open-source', { ...source, preferEditor: Boolean(source.initialPath && !source.readOnly) })
}

// The full Solver › Live log panel renders every equation. TreeNav only
// receives the compact projection needed for its small chart.
const liveMonitor = computed(() => liveMonitorProjection(props.liveResiduals, props.liveEndTime))
const liveSeries = computed(() => liveMonitor.value.series)
const liveLatest = computed(() => liveMonitor.value.latest)
const liveProgressPct = computed(() => liveMonitor.value.progressPct)
const showLiveMonitor = computed(() =>
  !!props.workflow.jobId || (Array.isArray(props.liveResiduals) && props.liveResiduals.length > 0)
)

const treeExpansion = useTreeExpansionController({
  freeformActive: () => props.freeformActive,
  sections: () => [
    ...(props.workflow.geometry ? ['geometryStudio'] : []),
    'geometry', 'mesh', 'physics', 'solver', 'ics', 'monitor', 'results', 'run',
    ...registryRootSections.value.map(node => node.id),
    ...registryResultSections.value.map(node => node.id),
  ],
})
const { expanded, expandedDevices, allExpanded, revealSection, toggleAllSections } = treeExpansion
defineExpose({ revealSection, revealSelected, openSettingsMenu })

const stepGeometry = computed(() => caseStepEnabled(props.workflow))
const configuredStepPatches = computed(() => stepGeometry.value ? stepPatchNames : [])
const boxGeometry = computed(() => caseBoxEnabled(props.workflow))
const icCounts = computed(() => initialConditionCounts(props.workflow, stepGeometry.value))
const deviceCountsState = computed(() => deviceCounts(props.workflow))
const ignitorCount = computed(() => deviceCountsState.value.ignitors)
const sprinklerCount = computed(() => deviceCountsState.value.sprinklers)
const materialCount = computed(() => deviceCountsState.value.materials)
const nativeTrial = computed(() => sessionEvidence.value?.native_trial)
function nativeTitle(kind) {
  const state = nativeTrial.value?.[kind]
  return state?.generated ? (state.short_smoke_tested ? 'Native inputs; bounded startup tested, not qualified' : 'Native inputs generated') : 'Saved draft; native inputs not generated'
}
function patchFieldConditions(patch) {
  return sessionEvidence.value?.native_boundary_conditions?.[patch] || {}
}
function patchNeedsAttention(patch) { return !roleFor(patch) && !Object.keys(patchFieldConditions(patch)).length }
function patchTitle(patch) {
  const fields = Object.entries(patchFieldConditions(patch)).map(([name, row]) => `${name}: ${row.type} (${row.source})`)
  return [`Semantic role: ${roleFor(patch) || 'not classified'}`, `Mesh type: ${meshPatchTypeFor(patch) || 'unknown'}`, ...fields].join('\n')
}
const studioAddOpen = ref(false)
const geometryAddOpen = ref(false)
const solverAddOpen = ref(false)
const icAddOpen = ref(false)
const monitorAddOpen = ref(false)
const settingsContext = ref(null)
const geometryBoundaryContext = ref(null)
const optionalGeometryNodes = reactive({ sprinklers: false, ignitors: false, materials: false })
const optionalSolverNodes = reactive({ solidPyrolysis: false })
const optionalIcNodes = reactive({ regions: false })
const optionalMonitorNodes = reactive({
  xsections: false,
  patches: false,
  probes: false,
  volumes: false,
  clouds: false,
  isos: false,
  snapshots: false,
})
const showSprinklers = computed(() => optionalGeometryNodes.sprinklers || sprinklerCount.value > 0)
const showIgnitors = computed(() => optionalGeometryNodes.ignitors || ignitorCount.value > 0)
const showMaterials = computed(() => stepGeometry.value || boxGeometry.value || optionalGeometryNodes.materials || materialCount.value > 0)
const hasSolidPyrolysisState = computed(() => hasSolidPyrolysis(props.workflow))
const showSolidPyrolysis = computed(() => optionalSolverNodes.solidPyrolysis || hasSolidPyrolysisState.value)
const showIcRegions = computed(() => optionalIcNodes.regions || icCounts.value.regions > 0)
const meshStats = computed(() => meshStatistics(props.workflow))
const meshAvailable = computed(() => sessionEvidence.value.has_mesh === true || Boolean(props.workflow.geometry?.mesh_path))
const meshSummary = computed(() => {
  const cells = meshStats.value.rows.find(row => row.label === meshStats.value.cellLabel)
  return cells ? `${formatCount(cells.value)} ${meshStats.value.cellLabel.toLowerCase()}` : 'Not generated / unverified'
})
const geometrySources = computed(() => geometrySourcesFor(props.workflow))
const geometryParameterRows = computed(() => props.workflow.geometry?.params?.geometry_parameters || [])
const semanticGroups = computed(() => semanticGroupsFor(props.workflow))
const regional = useSurfaces()
const surfaceGroups = computed(() => surfaceGroupsFor(props.workflow)
  .filter(group => !regional?.available || group.group_id !== 'ungrouped'))
function sourceBodyGroups(source) {
  return sourceBodyGroupsFor(props.workflow, source, semanticGroups.value)
}
const canEditCadFaceBoundaries = computed(() => props.workflow.geometry?.params?.source === 'freecad')
const surfaceBoundarySupported=computed(()=>props.workflow.geometry?.params?.source==='geometry-studio'
  && props.workflow.configurationDraft?.schema_version===2 && !props.workflow.configurationDraft?.editor_origin)
const expandedGeometrySources = reactive({})
const expandedGeometryGroups = reactive({})
const expandedGeometryBodies = reactive({})
const expandedSurfaceGroups = reactive({})
watch(() => props.selected, value => {
  if (value.startsWith('draft_sprinkler:')) expandedDevices.sprinklers = true
  if (value.startsWith('draft_ignitor:')) expandedDevices.ignitors = true
})
const treeNodeActions = useTreeNodeActionsController({
  workflow: props.workflow,
  geometrySources,
  expandedDevices,
  studioAddOpen,
  geometryAddOpen,
  solverAddOpen,
  icAddOpen,
  monitorAddOpen,
  optionalGeometryNodes,
  optionalSolverNodes,
  optionalIcNodes,
  optionalMonitorNodes,
  expandedGeometrySources,
  expandedGeometryGroups,
  expandedGeometryBodies,
  expandedSurfaceGroups,
  geometryBoundaryContext,
  settingsContext,
  pick,
  add,
  emit,
})
const {
  dismissAddMenus,
  dismissAddMenusOnKey,
  toggleAddMenu,
  navigateAddMenu,
  dismissAddMenuOnFocusOut,
  addMenuPosition,
  addGeometryNode,
  addSolverNode,
  addIcNode,
  addMonitorNode,
} = treeNodeActions

function markerFor(item, kind) {
  return props.engineeringMarkers.find(marker => marker.id === componentIdentity(item, kind))
}
function toggleEngineering(item, kind) {
  const id = componentIdentity(item, kind)
  emit('engineering-visibility', { id, visible: props.engineeringVisibility.hiddenIds?.includes(id) })
}
const geometrySelection = computed(() => props.geometryUiState.selection || null)
const selectedFaceIds = computed(() => new Set(geometrySelection.value?.patchIds || []))
const selectedGeometryBodyId = computed(() => geometrySelection.value?.kind === 'body'
  ? geometrySelection.value.bodyId
  : '')

function visibilityState(kind, stableId) {
  if (kind === 'source') return props.geometryUiState.sourceStates?.[stableId] || 'visible'
  if (kind === 'group') return props.geometryUiState.displayGroupStates?.[stableId] || 'visible'
  if (kind === 'body') return props.geometryUiState.bodyStates?.[stableId] || 'visible'
  return props.geometryUiState.effectiveFaceVisibility?.[stableId] === false ? 'hidden' : 'visible'
}

function toggleBodyGroup(group) {
  if (group.group_id === 'ungrouped') {
    for (const body of group.bodies) toggleGeometryVisibility('body', body)
    return
  }
  emit('geometry-command', { type: 'toggle-display-group', groupId: group.group_id,
    visible: visibilityState('group', group.group_id) === 'hidden' })
}

function selectSurfaceGroup(group) {
  if (group.group_id === 'ungrouped') {
    expandedSurfaceGroups[group.group_id] = !expandedSurfaceGroups[group.group_id]
    return
  }
  emit('geometry-command', { type: 'select-display-group', groupId: group.group_id })
  pick('bc_overview')
}

function selectDeviceNode(kind) {
  pick(kind === 'sprinklers' ? 'geom_sprinklers' : 'geom_ignitors')
  if (props.workflow.configurationDraft) expandedDevices[kind] = !expandedDevices[kind]
}

function visibilityIcon(kind, stableId) {
  const state = visibilityState(kind, stableId)
  return state === 'hidden' ? EyeOff : state === 'mixed' ? Minus : Eye
}

function toggleGeometryVisibility(kind, node) {
  const state = visibilityState(kind, node.stableId || node.sourceId)
  emit('geometry-command', {
    type: `toggle-${kind}`,
    sourceId: node.sourceId,
    bodyId: node.stableId,
    faceId: node.stableId,
    visible: state === 'hidden',
  })
}

function selectGeometryNode(kind, node) {
  emit('geometry-command', {
    type: 'select', kind,
    sourceId: kind === 'source' ? node.sourceId : '',
    bodyId: kind === 'body' ? node.stableId : node.bodyId,
    faceId: kind === 'face' ? node.stableId : '',
  })
}

const popup = computed(() => sceneMenu.value || settingsContext.value || geometryBoundaryContext.value)
const more = useTreeMenuGestures(treeElement, popup, () => {
  sceneMenu.value = settingsContext.value = geometryBoundaryContext.value = null
})
const resultRows = computed(() => [
  ['fields','Fields & Regions'],['locations','Sampling Locations'],
  ['quantities','Engineering Quantities'],['convergence','Convergence'],
].map(([key,label]) => ({id:'results_'+key, label:labelById('project','navigation_results_'+key,label)})))
const createSceneActions = computed(() => [
  ['current',tr('From current view','基于当前视图')],['geometry',uiText('geometry.title')],
  ['mesh',uiText('mesh.title')],['results',tr('Scalar field','标量场')],
])
const sceneActions = computed(() => [
  ['display',tr('Display','显示')],['rename',tr('Rename','重命名')],['capture',tr('Use current view','使用当前视图')],
  ['duplicate',tr('Duplicate','创建副本')],['delete',tr('Delete','删除')],
])
const RowMore = ({ label }) => h('button', {
  type: 'button', class: 'tree-row-more', 'aria-haspopup':'menu',
  'aria-label': label + ' · ' + uiText('project.targetActions'),
  onClick: event => requestRowMenu(event.currentTarget.previousElementSibling),
}, '⋯')
let lastInventory
async function checkResultSources(menu) {
  if (!menu.casePath) return
  try {
    const path = menu.casePath
    if (lastInventory?.path !== path || performance.now() - lastInventory.time > 5000) {
      const inventory = axios.get('/api/results/catalog', { params: { case_path:path } })
        .then(({data}) => data.sources.some(s => sourcePaths(s).length))
      lastInventory = { path, time:performance.now(), inventory }
    }
    const available = await lastInventory.inventory
    if (settingsContext.value === menu) menu.hasSources = available
  } catch {
    if (settingsContext.value === menu) menu.hasSources = false
  }
}

function openSettingsMenu(event, kind, id, label, options = {}) {
  if (event.target?.closest('input, textarea, [contenteditable="true"]')) return
  event.preventDefault(); event.stopPropagation()
  dismissAddMenus()
  settingsContext.value = { kind, id, label, file: options.file, suggestion: options.suggestion !== false,
    element: event.currentTarget, casePath: props.workflow.geometry?.case_path }
  if (kind === 'results' && settingsContext.value.suggestion) checkResultSources(settingsContext.value)
}
function configuredBoundaryKey(event, patch) {
  if (event.key === 'F2') { event.preventDefault(); event.stopPropagation(); browse(`bc:${patch}`, `Boundary patch › ${patch}`, '0/U', patch) }
}
function referenceSettingsTarget(target) {
  const node = settingsContext.value
  if (!node) return
  const reference = target === 'reference'
    ? { kind: node.kind === 'physics' ? 'solver' : node.kind, id: node.id, label: node.label,
        ...(node.file ? { source: node.file, details: { file: node.file } } : {}) }
    : treeSuggestionTarget(node.kind, node.id, node.label, props.workflow)
  emit('reference', { target, casePath: node.casePath, sourceElement: node.element, reference })
  settingsContext.value = null
}
function closeSettingsMenu() {
  settingsContext.value?.element.focus()
  settingsContext.value = null
}
function openResultsProperties(page) {
  emit('results-properties', settingsContext.value.id, page)
  settingsContext.value = null
}
function openGeometryBoundaryMenu(event, target) {
  event.preventDefault();event.stopPropagation()
  dismissAddMenus()
  geometryBoundaryContext.value = {
    ...target, element: event.currentTarget, casePath: props.workflow.geometry?.case_path,geometryRevision:props.workflow.geometry?.params?.studio_revision,
  }
}
function editSurfaceBoundaries(target=geometryBoundaryContext.value) {
  if(!target || !surfaceBoundarySupported.value || target.casePath!==props.workflow.geometry?.case_path)return
  emit('edit-surface-boundaries',{casePath:target.casePath,revision:target.geometryRevision || props.workflow.geometry.params.studio_revision,
    selection:{kind:target.kind,id:target.stableId}})
  geometryBoundaryContext.value=null;settingsContext.value=null
}
function assignRegion(name) {
  const target = geometryBoundaryContext.value
  if (!target || target.kind !== 'body') return
  emit('assign-geometry-region', { ...target, region: name })
  geometryBoundaryContext.value = null
}
watch(()=>[props.workflow.geometry?.case_path,props.workflow.geometry?.params?.studio_revision],()=>{
  geometryBoundaryContext.value=null;settingsContext.value=null;sceneMenu.value=null
})

const authoringLabel = computed(() => geometryEditing.value.kind==='blockmesh'?(geometryEditing.value.pending?tr('blockMeshDict · Pending','blockMeshDict · 待准备'):'blockMeshDict'):uiText('project.externalCad'))
function openGeometryAuthoring() {
  settingsContext.value = null
  if(geometryEditing.value.kind==='blockmesh')emit('open-source',geometryEditing.value.request)
  else emit('open-external-cad')
  geometryBoundaryContext.value = null
}

function createGeometryGroupFromTree() {
  const target = geometryBoundaryContext.value
  if (!target || !['body', 'face'].includes(target.kind)) return
  emit('geometry-command', { type: 'create-group', kind: target.kind,
    bodyId: target.stableId, faceId: target.stableId })
  geometryBoundaryContext.value = null
}

function referenceGeometryTarget(target) {
  const node = geometryBoundaryContext.value
  if (!node) return
  const nodeReference = target === 'reference'
  emit('reference', { target, casePath: node.casePath, sourceElement: node.element, reference: {
    kind: nodeReference && node.kind === 'group' ? 'geometry' : node.kind, id: node.stableId, label: node.displayName,
    details: { body_id: node.bodyId || null, source_id: node.sourceId || null,
      ...(nodeReference ? { entity_kind: node.kind } : { cfd_role: node.cfdRole || null }) },
  } })
  geometryBoundaryContext.value = null
}

function assignGeometryBoundary(role) {
  const target = geometryBoundaryContext.value
  if (!target || props.geometryBoundaryBusy || (target.kind === 'face' && !canEditCadFaceBoundaries.value)) return
  if (target.kind === 'face') selectGeometryNode('face', target)
  else pick(`bc_${target.stableId}`)
  emit('assign-geometry-boundary', { faceId: target.stableId, role })
  geometryBoundaryContext.value = null
}

function editGeometryBoundaryInProperties() {
  const target = geometryBoundaryContext.value
  if (!target) return
  if (target.kind === 'face') selectGeometryNode('face', target)
  else pick(`bc_${target.stableId}`)
  geometryBoundaryContext.value = null
}

let localSelection = ''
function pick(id, reveal = true) { localSelection = reveal ? '' : id; emit('select', id) }
async function revealSelected() {
  await nextTick()
  const tree = treeElement.value
  const id = props.selected?.startsWith('bc_') ? props.selected.slice(3) : ''
  const region = regional?.inventory.index.get(id)?.region
  if (region && regional.collapsed.includes(region)) {
    regional.collapsed = regional.collapsed.filter(key => key !== region)
    await nextTick()
  }
  const row = tree?.querySelector('[aria-current="page"]')
  if (!row) return
  for (let element = row; element && element !== tree; element = element.parentElement) {
    if (element.dataset.treeSection) revealSection(element.dataset.treeSection)
  }
  await nextTick()
  if (!row.isConnected) return
  const bounds = tree.getBoundingClientRect()
  const rowBounds = row.getBoundingClientRect()
  const top = bounds.top + tree.querySelector('header').offsetHeight
  if (rowBounds.top < top) tree.scrollTop += rowBounds.top - top
  else if (rowBounds.bottom > bounds.bottom) tree.scrollTop += rowBounds.bottom - bounds.bottom
  if (row.dataset.patchName) {
    const identity = [row.dataset.region, row.dataset.patchName].filter(Boolean).join('/')
    if ('bc_' + identity !== props.selected) return null
  }
  return rowIsExposed(row) && row.getAttribute('aria-current') === 'page' ? props.selected : null
}
watch(() => props.selected, value => {
  const fromTree = value === localSelection
  localSelection = ''
  if (!fromTree) void revealSelected()
}, { immediate: true, flush: 'post' })
function add(section) { emit('add-custom-node', section) }
function browse(context, title, initialPath = '', focusText = '', preferEditor = false) {
  emit('open-source', { context, title, initialPath, focusText, ...(preferEditor ? { preferEditor } : {}) })
}

function browseNode(id) {
  const route = doubleClickRoute(id, props.workflow)
  if (route) emit('open-source', route)
}

function sectionCls(name) {
  return { 'tree-assisted': props.agentSection === name }
}

const patches = computed(() => physicalBoundaryPatches(props.workflow))
const declaredRows = computed(() => reviewedPatches(props.workflow))
const configuredBoxPatches = computed(() => patches.value.length ? [] : configuredBoxBoundaryNames(props.workflow))
const nativePatchByName = computed(() => new Map((sessionEvidence.value?.mesh_boundary_patches || []).map(row => [row.name, row])))
const boundaryRows = computed(() => {
  const names = stepGeometry.value ? configuredStepPatches.value
    : configuredBoxPatches.value.length ? configuredBoxPatches.value : patches.value
  return names.map(name => {
    const label = labelFor(name)
    const role = savedBoundaryRole(props.workflow, name)
      || (label?.review_status === 'needs_review' ? '' : boundaryAssignmentStatus(label).role)
    const topology = nativePatchByName.value.get(name) || label
    return { name, role, topology, fields: patchFieldConditions(name) }
  })
})
const outletEvidence = ref({})
const outletEvidenceScope = computed(() => JSON.stringify([
  props.workflow.geometry?.case_path || '',
  props.session?.evidence.revision || props.workflow.pluginRevision || '',
  boundaryRows.value.filter(({ name, role, topology, fields }) => needsOutletPressureEvidence(name, role, topology, fields))
    .map(({ name }) => name),
]))
watch(outletEvidenceScope, async (scope, _, onCleanup) => {
  outletEvidence.value = {}
  const [casePath, , names] = JSON.parse(scope)
  if (!casePath || !names.length) return
  const controller = new AbortController()
  onCleanup(() => controller.abort())
  // Case-load summaries can miss same-line dictionary entries. Read the
  // bounded native catalog only for pressure outlets missing that evidence.
  const results = await Promise.allSettled(names.map(async name => {
    const { data } = await solverClient.sourceFields({ case_path: casePath, context: 'bc:' + name },
      { signal: controller.signal, timeout: 10_000 })
    if (data.patch !== name) return null
    const pressure = data.fields.find(field => field.field === 'p_rgh' && field.patch_type)
      || data.fields.find(field => field.field === 'p' && field.patch_type)
    return pressure ? [name, { [pressure.field]: { type: pressure.patch_type } }] : null
  }))
  if (!controller.signal.aborted) {
    outletEvidence.value = Object.fromEntries(results.flatMap(result =>
      result.status === 'fulfilled' && result.value ? [result.value] : []))
  }
}, { immediate: true })
const flow = inject(flowKey, null)
const cadActive = computed(() => hasCad(props.workflow.geometry?.params))
const bodyName = name => flow?.bodies.find(m => m.body_id === name)?.display_name || name
const showFireTools = computed(() => (!cadActive.value && !regional?.available)
  || /fire|reacting/i.test(props.workflow.solverConfig?.application))
const visibleBoundaryRows = computed(() => {
  const rows = sortBoundaryRows(boundaryRows.value.map(({ name, role, topology, fields }) => ({
    name, category: boundaryTreeCategory(name, role, topology, { ...fields, ...outletEvidence.value[name] }),
  })))
  if (!cadActive.value) return rows
  const order = ['inlet','outlet','farfield']
  const rank = name => order.includes(name) ? order.indexOf(name) : order.length
  return rows.sort((a,b) => rank(a.name) - rank(b.name))
})
function labelFor(patch) {
  return (props.workflow.labels ?? []).find(l => l.patch === patch) ?? null
}

function roleFor(patch) { return savedBoundaryRole(props.workflow, patch) || boundaryAssignmentStatus(labelFor(patch)).role }

function meshPatchTypeFor(patch) {
  return nativePatchByName.value.get(patch)?.mesh_patch_type
    || labelFor(patch)?.mesh_patch_type || ''
}

function boundaryRoleFor(patch) {
  const label = labelFor(patch)
  const role = label?.role || label?.semantic_role
  if (['inlet', 'outlet', 'wall', 'symmetry', 'movingWall'].includes(role)) return role
  const boundaryType = meshPatchTypeFor(patch)
  return ['wall', 'symmetry'].includes(boundaryType) ? boundaryType : ''
}

const monitorCounts = computed(() => ({
  xs: props.workflow.monitors?.cross_sections?.length ?? 0,
  pm: props.workflow.monitors?.patch_monitors?.length ?? 0,
  vm: props.workflow.monitors?.volume_monitors?.length ?? 0,
  cm: props.workflow.monitors?.cloud_monitors?.length ?? 0,
  probes: props.workflow.monitors?.probes?.length ?? 0,
  isos: props.workflow.monitors?.iso_surfaces?.length ?? 0,
}))
const draftMonitorCount = computed(() => props.workflow.configurationDraft?.monitors?.length || 0)
const nativeMonitorCount = computed(() => Object.values(monitorCounts.value).reduce((total, count) => total + count, 0))
const showMonitorXsections = computed(() => optionalMonitorNodes.xsections || monitorCounts.value.xs > 0)
const showMonitorPatches = computed(() => optionalMonitorNodes.patches || monitorCounts.value.pm > 0)
const showMonitorProbes = computed(() => optionalMonitorNodes.probes || monitorCounts.value.probes > 0)
const showMonitorVolumes = computed(() => optionalMonitorNodes.volumes || monitorCounts.value.vm > 0)
const showMonitorClouds = computed(() => optionalMonitorNodes.clouds || monitorCounts.value.cm > 0)
const showMonitorIsos = computed(() => optionalMonitorNodes.isos || monitorCounts.value.isos > 0)
const showMonitorSnapshots = computed(() => optionalMonitorNodes.snapshots || Boolean(props.workflow.snapshots?.enabled))
</script>

<template>
  <nav ref="treeElement" :aria-label="uiText('project.treeName')" class="tree-nav h-full flex flex-col overflow-y-auto min-w-0">
    <header class="min-h-7 shrink-0 px-2.5 border-b border-slate-200 flex items-center gap-2 sticky top-0 bg-gray-50 z-10">
      <span class="pane-title"><Network :size="15" aria-hidden="true" />{{ tr('Model tree','模型树') }}</span>
      <span v-if="freeformActive"
            class="rounded border border-slate-200 bg-white px-1 py-0.5 text-[8px] font-semibold uppercase tracking-wider text-slate-600">
        {{ uiText('common.draft') }}
      </span>
      <button type="button" @click="revealSelected" :disabled="!selected" :aria-label="uiText('common.locate')" :title="uiText('common.reveal')"
        class="ml-auto rounded p-1 text-slate-500 hover:bg-white hover:text-blue-700 disabled:opacity-30">
        <Crosshair :size="13" aria-hidden="true" />
      </button>
      <button type="button" @click="dismissAddMenus(); toggleAllSections()"
              class="shrink-0 rounded border border-slate-300 bg-white px-1.5 py-0.5 text-[9px] font-semibold text-slate-600 hover:border-blue-400 hover:text-blue-700"
              :title="uiText(allExpanded ? 'common.collapseAll' : 'common.expandAll')"
              :aria-label="uiText(allExpanded ? 'common.collapseAll' : 'common.expandAll')">
        <component :is="allExpanded ? ChevronsDownUp : ChevronsUpDown" :size="15" aria-hidden="true" />
      </button>
      <details v-if="currentCasePath && !showRegions" ref="addSectionMenu" class="relative shrink-0"
        @keydown.escape.stop.prevent="closeSectionMenu">
        <summary class="list-none cursor-pointer flex items-center gap-1 rounded border border-slate-300 bg-white px-1.5 py-0.5 text-slate-600 hover:text-blue-700"
          :aria-label="uiText('project.addTreeSection')"
          :title="uiText(regionRecommendation ? 'project.sectionAdviceAvailable' : 'project.addTreeSection')">
          <Plus :size="13" aria-hidden="true" />
          <Sparkles v-if="regionRecommendation" :size="13" class="text-blue-700" aria-hidden="true" />
        </summary>
        <div class="absolute right-0 top-full mt-1 w-56 max-w-[80vw] rounded border border-slate-200 bg-white p-1.5 shadow-lg">
          <button type="button" class="w-full rounded px-2 py-1.5 text-left text-xs hover:bg-blue-50" @click="addRegionsSection">
            {{ uiText('project.navigation_regions_interfaces') }}
          </button>
          <p v-if="regionRecommendation" class="px-2 pb-1.5 text-xs text-blue-800" role="status">
            {{ uiText('project.sectionAdvice_' + regionRecommendation) }}
          </p>
          <p v-else-if="regionAdvice?.status === 'pending'" class="px-2 pb-1.5 text-xs text-slate-600" role="status">
            {{ uiText('project.sectionAdvicePending') }}
          </p>
        </div>
      </details>
    </header>

    <!-- ========== LIVE MONITOR (visible across all sections during a run) ========== -->
    <div v-if="showLiveMonitor"
         class="border-b border-slate-200 bg-gradient-to-b from-slate-50 to-white px-2 py-2 space-y-1.5">
      <div class="flex items-center gap-1.5 text-[10px] uppercase tracking-widest text-slate-500">
        <span class="relative flex h-2 w-2">
          <span class="animate-ping absolute inline-flex h-full w-full rounded-full bg-emerald-400 opacity-75"></span>
          <span class="relative inline-flex rounded-full h-2 w-2 bg-emerald-500"></span>
        </span>
        {{ uiText('project.live') }}
        <span class="ml-auto font-mono text-blue-700 normal-case">
          {{ liveProgressPct.toFixed(1) }}%
        </span>
      </div>

      <!-- progress bar -->
      <div class="h-1.5 bg-slate-200 rounded overflow-hidden">
        <div class="h-full bg-blue-600 transition-all"
             :style="{ width: liveProgressPct + '%' }"></div>
      </div>
      <div class="flex justify-between text-[10px] font-mono text-slate-600">
        <span>t = {{ (liveLatest?.time ?? 0).toFixed(3) }}s</span>
        <span class="text-slate-500">→ {{ liveEndTime }}s</span>
        <span v-if="liveLatest?.max_T !== undefined" class="text-rose-700 font-semibold">
          {{ liveLatest.max_T.toFixed(0) }}K
        </span>
      </div>

      <!-- compact residual chart -->
      <div v-if="liveSeries.length" class="bg-white border border-slate-200 rounded p-1">
        <ResidualChart :series="liveSeries" :width="280" :height="90" />
        <div class="flex flex-wrap gap-x-1.5 mt-0.5 text-[9px] font-mono leading-tight">
          <span v-for="s in liveSeries" :key="s.label" class="inline-flex items-center gap-0.5">
            <span class="inline-block w-1.5 h-1.5 rounded-full" :style="{ background: s.color }"></span>
            <span class="text-slate-700">{{ s.label }}</span>
          </span>
        </div>
      </div>
      <div v-else class="text-[10px] text-slate-500 italic px-1 py-0.5">
        {{ uiText('project.waitingResiduals') }}
      </div>

      <!-- click-through to full Live log panel -->
      <button @click="pick('solver_log')" :aria-current="selected === 'solver_log' ? 'page' : undefined"
              data-tree-menu @contextmenu="openSettingsMenu($event, 'solver', 'solver_log', 'Solver log')"
              @dblclick.stop.prevent="browse('solver_log', 'Solver logs', 'log.solver.txt')"
              class="w-full text-[10px] text-blue-700 hover:text-blue-900 hover:underline">
        <WorkspaceIcon name="solver_log" />{{ uiText('project.openLiveLog') }}
      </button>
    </div>

    <!-- ========== GEOMETRY ========== -->
    <div v-if="workflow.geometry" class="tree-section relative order-2">
      <div class="relative">
      <button :aria-label="uiText('geometry.title')" :aria-description="sectionStatus('geometry').detail" class="tree-group-header w-full flex items-center text-left"
              data-tree-menu @contextmenu="openSettingsMenu($event, 'geometry', 'geom_params', uiText('geometry.title'), { suggestion: false })"
              :class="sectionCls('geometry')"
              :title="`${geometrySources.reduce((total, source) => total + source.bodies.length, 0)} bodies · ${geometryParameterRows.length} parameters; inspect geometry or open Geometry Studio`"
              :aria-expanded="expanded.geometryStudio !== false"
              @click="expanded.geometryStudio = expanded.geometryStudio === false">
        <span class="text-slate-500 w-3 text-xs">{{ expanded.geometryStudio === false ? '▸' : '▾' }}</span>
        <FolderOpen :size="14" class="tree-section-icon text-slate-500" aria-hidden="true" />
        <span class="tree-section-title">{{ uiText('geometry.title') }}</span>
        <TreeStatus :status="sectionStatus('geometry')" section="geometry" />

      </button>
      <button type="button" class="tree-add-button" @pointerdown.stop :aria-label="uiText('project.addGeometryCapability')" :title="uiText('project.addGeometryCapability')" data-testid="studio-add-capability" aria-haspopup="menu" :aria-expanded="studioAddOpen" aria-controls="tree-add-studio" @click="toggleAddMenu('studio', $event)" @keydown.down.prevent="toggleAddMenu('studio', $event)">+</button>
      </div>
      <Teleport to="body">
      <div id="tree-add-studio" data-tree-add-menu="studio" role="menu" :aria-label="uiText('project.addGeometryCapability')" :style="addMenuPosition" @keydown="navigateAddMenu" @focusout="dismissAddMenuOnFocusOut" v-if="studioAddOpen" data-testid="studio-add-menu"
           class="fixed z-[90] w-48 max-h-[calc(100vh-16px)] overflow-y-auto rounded border border-slate-300 bg-white py-1 text-[10px] shadow-lg"
           @pointerdown.stop>
        <button v-if="cadActive" role="menuitem" type="button" class="block w-full px-2.5 py-2 text-left text-blue-700 hover:bg-blue-50"
          @click="dismissAddMenus();pick('external_flow')"><WorkspaceIcon name="external_flow" />{{ tr('Create external flow domain','创建外部流场域') }}</button>
        <button v-if="showFireTools" type="button" role="menuitem" class="block w-full px-2.5 py-1.5 text-left text-slate-700 hover:bg-blue-50" @click="addGeometryNode('sprinklers')">{{ uiText('project.addSprinklers') }}</button>
        <button v-if="showFireTools" type="button" role="menuitem" class="block w-full px-2.5 py-1.5 text-left text-slate-700 hover:bg-blue-50" @click="addGeometryNode('ignitors')">{{ uiText('project.addIgnitors') }}</button>
        <button type="button" role="menuitem" class="block w-full px-2.5 py-1.5 text-left text-slate-700 hover:bg-blue-50" @click="addGeometryNode('materials')">{{ uiText('project.addMaterials') }}</button>
        <button type="button" role="menuitem" class="block w-full border-t border-slate-100 px-2.5 py-1.5 text-left text-slate-700 hover:bg-blue-50" @click="studioAddOpen=false;emit('open-external-cad')">{{ uiText('project.externalCad') }}</button>
      </div>
      </Teleport>
      <div v-show="expanded.geometryStudio !== false" data-tree-section="geometryStudio" class="pb-1">
        <button v-if="cadActive" type="button" class="w-full pl-7 pr-2 py-1 text-left text-xs hover:bg-blue-50"
          :aria-current="selected === 'external_flow' ? 'page' : undefined" :class="selected === 'external_flow' && 'bg-blue-50'"
          data-tree-menu @contextmenu="openSettingsMenu($event,'geometry','external_flow',tr('External flow','外部流场'),{suggestion:false})"
          @click="pick('external_flow')"><WorkspaceIcon name="external_flow" />{{ tr('External flow','外部流场') }} {{ flow?.dirty ? '•' : '' }}</button>
        <button type="button" class="w-full pl-7 pr-2 py-1 text-left text-xs text-blue-700 hover:bg-blue-50" data-testid="geometry-authoring" :aria-current="selected==='geometry_authoring' ? 'page' : undefined"
          data-tree-menu @contextmenu="openSettingsMenu($event,'geometry','geometry_authoring',authoringLabel,{suggestion:false,file:geometryEditing.pending?undefined:geometryEditing.request?.initialPath})"
          @click="openGeometryAuthoring()"><WorkspaceIcon name="geometry" />{{ authoringLabel }}
        </button>
        <button v-if="freeformActive || ['openscad', 'room_capture'].includes(workflow.geometry?.params?.source)"
          @click="pick('geom_freeform')"
          data-tree-menu @contextmenu="openSettingsMenu($event,'geometry','geom_freeform',tr('Saved geometry source','已保存的几何来源'),{suggestion:false})"
          @dblclick.stop.prevent="workflow.geometry?.params?.source === 'freecad'
            ? browse('geom_freeform', 'Imported CAD files', '.prepfoam/freecad/manifest.json')
            : browse('geom_freeform', workflow.geometry?.params?.source === 'room_capture' ? 'Room Capture files' : 'AI Freeform files', 'freeform.scad')"
          :title="uiText('geometry.inspect')"
          class="w-full pl-7 pr-2 py-1 text-left text-xs hover:bg-gray-50"
          :aria-current="selected === 'geom_freeform' ? 'page' : undefined"
          :class="selected === 'geom_freeform' ? 'bg-blue-50 border-l-2 border-blue-600 text-slate-900 font-medium' : 'text-slate-700 border-l-2 border-transparent'">
          <WorkspaceIcon name="geom_freeform" /><span class="text-blue-600 mr-1">✦</span>{{ workflow.geometry?.params?.source === 'freecad' ? 'Imported CAD' : workflow.geometry?.params?.source === 'room_capture' ? 'Room Capture' : 'AI Freeform' }}
        </button>
        <div v-for="source in geometrySources" :key="source.sourceId" class="border-y border-slate-100 bg-slate-50/60" data-testid="geometry-source-node">
          <div class="flex min-w-0 items-center pr-1">
            <button type="button" class="flex h-7 w-6 shrink-0 items-center justify-center text-slate-500 hover:text-slate-900"
              :aria-label="`${expandedGeometrySources[source.sourceId] ? 'Collapse' : 'Expand'} source ${source.displayName}`"
              @click="expandedGeometrySources[source.sourceId] = !expandedGeometrySources[source.sourceId]">
              <ChevronDown v-if="expandedGeometrySources[source.sourceId]" :size="13" />
              <ChevronRight v-else :size="13" />
            </button>
            <button type="button" class="min-w-0 flex-1 truncate py-1 text-left text-[11px] font-semibold text-slate-800"
              data-tree-menu @contextmenu="openSettingsMenu($event, 'geometry', source.sourceId, source.displayName, { suggestion: false })"
              :title="`${source.displayName} · ${source.bodies.length} bodies`" @click="selectGeometryNode('source', source)">{{ source.displayName }}</button>
            <button type="button" class="flex h-6 w-6 shrink-0 items-center justify-center rounded text-slate-500 hover:bg-white hover:text-blue-700"
              :aria-label="`${visibilityState('source', source.sourceId) === 'hidden' ? 'Show' : 'Hide'} source ${source.displayName}`"
              :title="`${visibilityState('source', source.sourceId)} · viewport only`"
              @click.stop="toggleGeometryVisibility('source', source)">
              <component :is="visibilityIcon('source', source.sourceId)" :size="13" />
            </button>
          </div>
          <div v-if="expandedGeometrySources[source.sourceId]" class="pb-1">
            <div v-for="group in sourceBodyGroups(source)" :key="group.group_id">
              <div v-if="!group.flat && (group.group_id !== 'ungrouped' || group.bodies.length > 1)" class="flex items-center pl-3 pr-1 text-[10px] text-slate-700" data-testid="geometry-body-group">
                <button type="button" class="flex h-7 w-5 shrink-0 items-center justify-center" :aria-label="`${expandedGeometryGroups[group.group_id] ? 'Collapse' : 'Expand'} group ${group.name}`"
                  @click="expandedGeometryGroups[group.group_id] = !expandedGeometryGroups[group.group_id]">
                  <ChevronDown v-if="expandedGeometryGroups[group.group_id]" :size="12" /><ChevronRight v-else :size="12" />
                </button>
                <button type="button" class="min-w-0 flex-1 truncate text-left" :title="`${group.name} · ${group.bodies.length} bodies${group.inferred ? '; inferred display group, not a physical region' : ''}`" @click="group.group_id === 'ungrouped' ? expandedGeometryGroups[group.group_id] = !expandedGeometryGroups[group.group_id] : emit('geometry-command', { type: 'select-display-group', groupId: group.group_id })">{{ group.name }}</button>
                <button v-if="group.group_id !== 'ungrouped'" type="button" class="flex h-6 w-6 items-center justify-center text-slate-500" :aria-label="`${visibilityState('group', group.group_id) === 'hidden' ? 'Show' : 'Hide'} group ${group.name}`" @click="toggleBodyGroup(group)">
                  <component :is="visibilityIcon('group', group.group_id)" :size="12" />
                </button>
              </div>
              <div v-if="group.flat || (group.group_id === 'ungrouped' && group.bodies.length === 1) || expandedGeometryGroups[group.group_id]">
            <div v-for="body in group.bodies" :key="body.stableId" data-testid="geometry-body-node">
              <div class="flex min-w-0 items-center pr-1" :class="selectedGeometryBodyId === body.stableId ? 'bg-blue-50' : ''" data-tree-menu @contextmenu.prevent.stop="openGeometryBoundaryMenu($event, { ...body, kind: 'body' })">
                <button type="button" class="ml-3 flex h-7 w-5 shrink-0 items-center justify-center text-slate-400 hover:text-slate-900"
                  :disabled="!body.faces.length"
                  :aria-label="`${expandedGeometryBodies[body.stableId] ? 'Collapse' : 'Expand'} body ${body.displayName}`"
                  @click="expandedGeometryBodies[body.stableId] = !expandedGeometryBodies[body.stableId]">
                  <ChevronDown v-if="body.faces.length && expandedGeometryBodies[body.stableId]" :size="12" />
                  <ChevronRight v-else-if="body.faces.length" :size="12" />
                </button>
                <button type="button" class="min-w-0 flex-1 truncate py-1 text-left text-[10px] text-slate-700"
                  :title="`${body.displayName}\nstable_id: ${body.stableId}\nsource: ${body.sourceLabel}${body.nameOrigin === 'inferred' ? `\nInferred display name · confidence ${body.confidence}` : ''}`"
                  data-row-label @click="selectGeometryNode('body', body)">{{ body.displayName }}</button>
                <button type="button" class="flex h-6 w-6 shrink-0 items-center justify-center rounded text-slate-500 hover:bg-white hover:text-blue-700"
                  :aria-label="`${visibilityState('body', body.stableId) === 'hidden' ? 'Show' : 'Hide'} body ${body.displayName}`"
                  :title="`${visibilityState('body', body.stableId)} · viewport only`"
                  @click.stop="toggleGeometryVisibility('body', body)">
                  <component :is="visibilityIcon('body', body.stableId)" :size="12" />
                </button>
              </div>
              <div v-if="body.faces.length && expandedGeometryBodies[body.stableId]" class="max-h-64 overflow-y-auto" data-testid="geometry-face-list">
                <div v-for="face in body.faces" :key="face.stableId" class="flex min-w-0 items-center py-0.5 pl-10 pr-1"
                  :class="selectedFaceIds.has(face.stableId) ? 'bg-orange-50 text-orange-900' : 'text-slate-600'"
                  data-testid="geometry-face-node"
                  data-tree-menu @contextmenu.prevent.stop="openGeometryBoundaryMenu($event, { ...face, kind: 'face' })">
                  <button type="button" class="min-w-0 flex-1 truncate text-left font-mono text-[9px]"
                    :title="`${face.displayName}\nstable_id: ${face.stableId}\nsource label: ${face.sourceLabel || 'none'}${face.cfdRole ? `\nCFD role: ${face.cfdRole}; patch: ${face.patchName}` : ''}`"
                    data-row-label @click="selectGeometryNode('face', face)">{{ face.displayName }}</button>
                  <button type="button" class="flex h-5 w-5 shrink-0 items-center justify-center rounded text-slate-400 hover:bg-white hover:text-blue-700"
                    :aria-label="`${visibilityState('face', face.stableId) === 'hidden' ? 'Show' : 'Hide'} face ${face.displayName}`"
                    :title="uiText('project.visibilityOnly')" @click.stop="toggleGeometryVisibility('face', face)">
                    <component :is="visibilityIcon('face', face.stableId)" :size="11" />
                  </button>
                </div>
              </div>
            </div>
              </div>
            </div>
          </div>
        </div>

        <button v-if="workflow.geometry" data-testid="geometry-parameters-node" @click="pick('geom_params')"
          data-tree-menu @contextmenu="openSettingsMenu($event, 'geometry', 'geom_params', uiText('geometry.parameters'), { suggestion: false })"
          @dblclick.stop.prevent="['openscad', 'room_capture'].includes(workflow.geometry?.params?.source) && emit('open-openscad')"
          :title="uiText('geometry.parameters')"
          class="w-full pl-7 pr-2 py-1 text-left text-xs hover:bg-gray-50"
          :aria-current="selected === 'geom_params' ? 'page' : undefined"
          :class="selected === 'geom_params' ? 'bg-blue-50 border-l-2 border-blue-600 text-slate-900 font-medium' : 'text-slate-700 border-l-2 border-transparent'">
          <WorkspaceIcon name="geom_params" />{{ uiText('common.parameters') }}
        </button>
        <div v-if="geometryParameterRows.length" class="max-h-28 overflow-y-auto border-t border-slate-100 px-7 py-1">
          <button v-for="parameter in geometryParameterRows" :key="parameter.name" type="button" class="flex w-full items-center py-0.5 text-left text-[9px] text-slate-600 hover:text-blue-700" :title="`${parameter.label || parameter.name}: ${parameter.value} ${parameter.unit || ''}`" @click="pick('geom_params')"
            data-tree-menu @contextmenu="openSettingsMenu($event, 'parameter', parameter.name, parameter.label || parameter.name, { suggestion: false })">
            <WorkspaceIcon name="geom_params" /><span class="min-w-0 truncate font-mono">{{ parameter.name }}</span>
          </button>
        </div>
      </div>
    </div>

    <!-- ========== BOUNDARY CONDITIONS ========== -->
    <div class="tree-section relative order-2">
      <div class="relative">
      <button :aria-label="uiText('physics.boundaryConditions')" :aria-description="sectionStatus('boundaries').detail" class="tree-group-header w-full flex items-center text-left"
              :class="agentSection === 'bcs' ? sectionCls('bcs') : sectionCls('geometry')"
              :title="`${stepGeometry ? `${configuredStepPatches.length} configured` : `${patches.length} patches`}; double-click to inspect boundary-condition files`"
              @dblclick.stop.prevent="browse('bcs', 'Boundary-condition files', '0/T')"
              :aria-expanded="expanded.geometry" data-tree-menu @contextmenu="openSettingsMenu($event, 'geometry', 'geometry', 'Boundary Conditions')"
              @click="expanded.geometry = !expanded.geometry">
        <span class="text-slate-500 w-3 text-xs">{{ expanded.geometry ? '▾' : '▸' }}</span>
        <FolderOpen :size="14" class="tree-section-icon text-slate-500" aria-hidden="true" />
        <span class="tree-section-title">{{ uiText('physics.boundaryConditions') }}</span>
        <TreeStatus :status="sectionStatus('boundaries')" section="boundaries" />

      </button>
      <button type="button" class="tree-add-button" @pointerdown.stop :aria-label="uiText('project.addBoundaryCapability')" :title="uiText('project.addBoundaryCapability')" data-testid="geometry-add-capability" aria-haspopup="menu" :aria-expanded="geometryAddOpen" aria-controls="tree-add-geometry" @click="toggleAddMenu('geometry', $event)" @keydown.down.prevent="toggleAddMenu('geometry', $event)">+</button>
      </div>
      <Teleport to="body">
      <div id="tree-add-geometry" data-tree-add-menu="geometry" role="menu" :aria-label="uiText('project.addBoundaryCapability')" :style="addMenuPosition" @keydown="navigateAddMenu" @focusout="dismissAddMenuOnFocusOut" v-if="geometryAddOpen"
           data-testid="geometry-add-menu"
           class="fixed z-[90] w-48 max-h-[calc(100vh-16px)] overflow-y-auto rounded border border-slate-300 bg-white py-1 text-[10px] shadow-lg"
           @pointerdown.stop>
        <button v-if="regional?.available && regional.documentRevision && regional.inventory.source!=='review'"
          data-new-set role="menuitem" type="button" :disabled="regional.busy || !!regional.edit || !!regional.request"
          class="block w-full px-2.5 py-1.5 text-left text-blue-700 hover:bg-blue-50"
          @click="dismissAddMenus();regional.start()">{{ tr('New group','新建分组') }}</button>
        <button v-if="cadActive" role="menuitem" type="button" class="block w-full px-2.5 py-2 text-left text-blue-700 hover:bg-blue-50"
          @click="dismissAddMenus();pick('external_flow')"><WorkspaceIcon name="external_flow" />{{ tr('Create external flow domain','创建外部流场域') }}</button>
        <button v-if="showFireTools" type="button" role="menuitem" class="block w-full px-2.5 py-1.5 text-left text-slate-700 hover:bg-blue-50" @click="addGeometryNode('sprinklers')">{{ workflow.configurationDraft ? 'Add draft sprinkler…' : 'Add Sprinklers' }}</button>
        <button v-if="showFireTools" type="button" role="menuitem" class="block w-full px-2.5 py-1.5 text-left text-slate-700 hover:bg-blue-50" @click="addGeometryNode('ignitors')">{{ workflow.configurationDraft ? 'Add draft ignitor…' : 'Add Ignitors' }}</button>
        <button type="button" role="menuitem" class="block w-full px-2.5 py-1.5 text-left text-slate-700 hover:bg-blue-50" @click="addGeometryNode('materials')">{{ workflow.configurationDraft ? 'Add draft material…' : 'Add Materials' }}</button>
        <button type="button" role="menuitem" class="block w-full border-t border-slate-100 px-2.5 py-1.5 text-left text-slate-700 hover:bg-blue-50" @click="addGeometryNode('cad')">{{ uiText('geometry.importStudioMenu') }}</button>
        <button type="button" role="menuitem" class="block w-full border-t border-slate-100 px-2.5 py-1.5 text-left text-slate-500 hover:bg-slate-50" @click="addGeometryNode('custom')">{{ uiText('project.addCustomNode') }}</button>
      </div>
      </Teleport>
      <div v-show="expanded.geometry" data-tree-section="geometry" class="pb-1">
        <button v-if="!regional?.available && (freeformActive || ['openscad', 'room_capture'].includes(workflow.geometry?.params?.source))"
          @click="pick('geom_freeform')"
          @dblclick.stop.prevent="workflow.geometry?.params?.source === 'freecad'
            ? browse('geom_freeform', 'Imported CAD files', '.prepfoam/freecad/manifest.json')
            : browse('geom_freeform', workflow.geometry?.params?.source === 'room_capture' ? 'Room Capture files' : 'AI Freeform files', 'freeform.scad')"
          :title="workflow.geometry?.params?.source === 'freecad'
            ? 'Double-click to inspect the imported CAD model and manifest'
            : workflow.geometry?.params?.source === 'room_capture' ? 'Double-click to inspect Room Capture evidence and generated OpenSCAD' : 'Double-click to inspect AI Freeform source and references'"
          class="w-full pl-7 pr-2 py-1 text-left text-xs hover:bg-gray-50"
          :aria-current="selected === 'geom_freeform' ? 'page' : undefined"
          :class="selected === 'geom_freeform' ? 'bg-blue-50 border-l-2 border-blue-600 text-slate-900 font-medium' : 'text-slate-700 border-l-2 border-transparent'" data-tree-menu @contextmenu="openSettingsMenu($event, 'geometry', 'geom_freeform', 'Saved geometry source')">
          <WorkspaceIcon name="geom_freeform" /><span class="text-blue-600 mr-1">✦</span>{{ workflow.geometry?.params?.source === 'freecad' ? 'Imported CAD · Experimental' : workflow.geometry?.params?.source === 'room_capture' ? 'Room Capture' : 'AI Freeform' }}
        </button>
        <button v-if="workflow.geometry && !regional?.available" @click="pick('bc_overview')"
          @dblclick.stop.prevent="browse('bc_overview', 'Boundary-condition files', '0/T')"
          :title="declaredRows.length ? tr('Review declarations and regional patches','核对声明与分区边界') : `${stepGeometry ? `${configuredStepPatches.length} configured · ${sessionEvidence.mesh_boundary_patches?.length || 0} generated` : `${patches.length} generated`}; review surface candidates and generated mesh patches`"
          class="w-full pl-7 pr-2 py-1 text-left text-xs hover:bg-gray-50 flex items-center gap-1"
          :aria-current="selected === 'bc_overview' ? 'page' : undefined"
          :class="selected === 'bc_overview' ? 'bg-blue-50 border-l-2 border-blue-600 text-slate-900 font-medium' : 'text-slate-700 border-l-2 border-transparent'" data-tree-menu @contextmenu="openSettingsMenu($event, 'boundaries', 'bc_overview', 'Boundaries')">
          <WorkspaceIcon name="bc_overview" />{{ uiText('geometry.boundaries') }}
        </button>
        <div v-if="declaredRows.length" data-testid="reviewed-boundaries">
          <p v-if="workflow.caseStatus?.boundary_review?.planned" class="pl-8 text-[10px] text-slate-600">{{ tr('Planned · not written','计划 · 未写入') }}</p>
          <p v-if="workflow.caseStatus?.boundary_review?.historical_root" class="pl-8 text-[10px] text-slate-600">{{ tr('Historical gas region · read only','历史气相区 · 只读') }}</p>
          <RegionalSurfaces v-if="regional?.available" place="tree" :overview-label="uiText('geometry.boundaries')"
            :overview-active="selected==='bc_overview'" @overview="pick('bc_overview')"
            @source="browse('bc_overview', 'Boundary-condition files', '0/T')"
            @settings="(event,id)=>openSettingsMenu(event,'boundaries',id,id)" />
          <template v-else>
          <template v-for="(row,index) in declaredRows" :key="row.id">
            <div v-if="row.region && row.region !== declaredRows[index-1]?.region" class="pl-8 text-[10px] font-semibold text-slate-500">{{ row.region }}</div>
            <button type="button" data-testid="reviewed-boundary" data-tree-menu :data-region="row.region" :data-patch-name="row.name"
              class="flex w-full items-center gap-1 py-0.5 pl-10 pr-2 text-left text-xs hover:bg-blue-50"
              :title="row.id + ' · ' + (row.planned ? tr('Planned · not written','计划 · 未写入') : row.generated ? tr('Mesh patch','网格边界') : tr('Declared · unverified','已声明 · 未核实'))"
              :aria-current="selected === 'bc_'+row.id ? 'page' : undefined" :class="{'bg-blue-50 text-blue-800':selected === 'bc_'+row.id}"
              @click="pick('bc_'+row.id)" @contextmenu="openSettingsMenu($event, 'boundaries', row.id, row.id)">
              <WorkspaceIcon :name="row.name" /><span class="min-w-0 flex-1 truncate font-mono">{{ row.name }}</span>
              <span v-if="row.issues.length" class="font-bold text-amber-700" :aria-label="tr('Review','待核对')">!</span>
            </button>
          </template>
          </template>
        </div>
        <div v-if="workflow.configurationDraft && surfaceGroups.length && !cadActive" data-testid="surface-candidate-groups">
          <div v-for="group in surfaceGroups" :key="group.group_id" data-testid="surface-candidate-group"
            data-tree-menu @contextmenu="openGeometryBoundaryMenu($event,{kind:'group',stableId:group.group_id,displayName:group.displayName,boundaryScope:true})">
            <div class="flex min-w-0 items-center pl-7 pr-1 text-[10px] text-slate-700">
              <button type="button" class="flex h-6 w-4 shrink-0 items-center justify-center"
                :aria-label="`${expandedSurfaceGroups[group.group_id] ? 'Collapse' : 'Expand'} surface group ${group.displayName}`"
                @click="expandedSurfaceGroups[group.group_id] = !expandedSurfaceGroups[group.group_id]">
                <ChevronDown v-if="expandedSurfaceGroups[group.group_id]" :size="12" /><ChevronRight v-else :size="12" />
              </button>
              <button type="button" class="min-w-0 flex-1 truncate text-left" aria-keyshortcuts="Shift+F10"
                :title="`${group.displayName}${group.inferred ? ` · inferred from ${group.name}` : ''} · ${group.bodies.length} bodies${group.missing_ids?.length ? ` · ${group.missing_ids.length} missing references; review targets` : ''} · geometry only; not a mesh patch`"
                data-row-label @click="selectSurfaceGroup(group)">{{ group.displayName }}</button>
              <button v-if="group.group_id !== 'ungrouped' && group.bodies.length" type="button"
                class="flex h-6 w-6 shrink-0 items-center justify-center text-slate-500"
                :aria-label="`${visibilityState('group', group.group_id) === 'hidden' ? 'Show' : 'Hide'} surface group ${group.displayName}`"
                :title="uiText('project.visibilityOnly')" @click="toggleBodyGroup(group)">
                <component :is="visibilityIcon('group', group.group_id)" :size="12" />
              </button>
            </div>
            <div v-if="expandedSurfaceGroups[group.group_id]" class="max-h-40 overflow-y-auto pl-11 pr-2">
              <button v-for="body in group.bodies" :key="body.stableId" type="button" data-testid="surface-candidate-body"
                data-tree-menu @contextmenu="openGeometryBoundaryMenu($event,{...body,kind:'body',boundaryScope:true})" aria-keyshortcuts="Shift+F10"
                class="block w-full truncate py-0.5 text-left text-[10px] text-slate-600 hover:bg-blue-50"
                :title="body.sourceLabel || body.stableId" data-row-label @click="selectGeometryNode('body', body)">{{ body.displayName }}</button>
            </div>
          </div>
        </div>
        <div v-if="stepGeometry" data-testid="configured-step-patches">
          <button v-for="{ name: p, category } in visibleBoundaryRows" :key="p" type="button" data-testid="configured-step-patch-node" :data-patch-name="p" data-tree-menu @contextmenu="openSettingsMenu($event, 'boundaries', p, p)"
              @keydown="configuredBoundaryKey($event, p)" aria-keyshortcuts="F2 Shift+F10"
              @dblclick.stop.prevent="browse(`bc:${p}`, `Boundary patch › ${p}`, '0/U', p)"
            @click="pick(`bc_${p}`)" :title="`Configured source target ${p}; semantic role: ${roleFor(p) || 'not classified'}; F2 or double-click to inspect files; generated mesh type: ${meshPatchTypeFor(p) || 'unverified'}`"
            class="w-full pl-9 pr-2 py-1 text-left text-xs hover:bg-gray-50 flex min-w-0 items-center gap-2 overflow-hidden"
            :aria-current="selected === `bc_${p}` ? 'page' : undefined"
          :class="selected === `bc_${p}` ? 'bg-blue-50 border-l-2 border-blue-600 text-slate-900 font-medium' : 'text-slate-700 border-l-2 border-transparent'">
            <WorkspaceIcon :name="category" />
            <span class="font-mono min-w-0 flex-1 truncate" :title="p">{{ p }}</span>
            <BoundaryTypeTag :category="category" />
          </button>
        </div>
        <div v-else-if="configuredBoxPatches.length" data-testid="configured-box-patches">
          <button v-for="{ name: p, category } in visibleBoundaryRows" :key="p" type="button" data-testid="configured-box-patch-node" :data-patch-name="p"
            @click="pick(`bc_${p}`)" @dblclick.stop.prevent="browse(`bc:${p}`, `Boundary patch › ${p}`, '0/U', p)"
            data-tree-menu @contextmenu="openSettingsMenu($event, 'boundaries', p, p)" @keydown="configuredBoundaryKey($event, p)" aria-keyshortcuts="F2 Shift+F10"
            :title="`Configured target ${p}; role: ${roleFor(p) || 'not classified'}; generated field types need review`"
            :aria-current="selected === `bc_${p}` ? 'page' : undefined"
            class="w-full pl-9 pr-2 py-1 text-left text-xs hover:bg-gray-50 flex min-w-0 items-center gap-2"
            :class="selected === `bc_${p}` ? 'bg-blue-50 border-l-2 border-blue-600 font-medium' : 'border-l-2 border-transparent text-slate-700'">
            <WorkspaceIcon :name="category" />
            <span class="font-mono min-w-0 flex-1 truncate" :title="p">{{ p }}</span>
            <BoundaryTypeTag :category="category" />
          </button>
        </div>
        <template v-else-if="!declaredRows.length && (workflow.geometry?.params?.source !== 'freecad' || workflow.geometry?.params?.rotor37_faces)">
          <button v-for="{ name: p, category } in visibleBoundaryRows" :key="p" data-testid="mesh-boundary-node" :data-patch-name="p" @click="pick(`bc_${p}`)"
            data-tree-menu @contextmenu.prevent.stop="openGeometryBoundaryMenu($event, { kind: 'patch', stableId: p, displayName: p, cfdRole: boundaryRoleFor(p) })"
            @dblclick.stop.prevent="browse(`bc:${p}`, `Boundary patch › ${p}`, '0/T', p)"
            :title="`${patchTitle(p)}\nClick to edit; right-click to assign a boundary role`"
            class="w-full min-w-0 pl-9 pr-2 py-1 text-left text-xs hover:bg-gray-50 flex items-center gap-2 overflow-hidden"
            :aria-current="selected === `bc_${p}` ? 'page' : undefined"
          :class="selected === `bc_${p}` ? 'bg-blue-50 border-l-2 border-blue-600 text-slate-900 font-medium' : 'text-slate-700 border-l-2 border-transparent'">
            <span class="font-mono min-w-0 flex-1 truncate whitespace-nowrap" :title="p" :class="{'direction-suffix': /_[xyz](min|max)$/.test(p)}">{{ bodyName(p) }}</span>
            <span v-if="cadActive && flow?.evidence[p]?.summary" class="field-summary">{{ flow.evidence[p].summary }}</span>
            <BoundaryTypeTag v-else :category="category" :class="{uncertain:category === 'unclassified'}" />
          </button>
        </template>
        <button v-if="workflow.geometry && showSprinklers" data-testid="geometry-sprinklers-node" @click="selectDeviceNode('sprinklers')" data-tree-menu @contextmenu="openSettingsMenu($event, 'sprinklers', 'geom_sprinklers', 'Sprinklers')"
          @dblclick.stop.prevent="browse('geom_sprinklers', 'Sprinkler files', 'constant/reactingCloud1Properties')"
          :title="`${sprinklerCount} sprinklers · ${nativeTitle('sprinklers')}; double-click to inspect dictionaries and metadata`"
          :aria-expanded="workflow.configurationDraft ? expandedDevices.sprinklers : undefined"
          class="w-full pl-7 pr-2 py-1 text-left text-xs hover:bg-gray-50 flex items-center gap-1"
          :aria-current="selected === 'geom_sprinklers' ? 'page' : undefined"
          :class="selected === 'geom_sprinklers' ? 'bg-blue-50 border-l-2 border-blue-600 text-slate-900 font-medium' : 'text-slate-700 border-l-2 border-transparent'">
          <component v-if="workflow.configurationDraft" :is="expandedDevices.sprinklers ? ChevronDown : ChevronRight" :size="12" class="mr-1 shrink-0" />
          {{ uiText('physics.sprinklers') }}
        </button>
        <div v-if="workflow.configurationDraft && showSprinklers && expandedDevices.sprinklers" class="max-h-36 overflow-y-auto">
          <div v-for="item in workflow.configurationDraft.sprinklers || []" :key="componentIdentity(item, 'sprinklers')" class="flex items-center pr-2">
            <button type="button" data-testid="draft-sprinkler-row"
              class="min-w-0 flex-1 truncate py-0.5 pl-10 text-left text-[10px] text-slate-600 hover:bg-blue-50"
              :aria-current="selected === `draft_sprinkler:${componentIdentity(item, 'sprinklers')}` ? 'page' : undefined"
          :class="selected === `draft_sprinkler:${componentIdentity(item, 'sprinklers')}` ? 'bg-blue-50 text-blue-800' : ''"
              :title="markerFor(item, 'sprinklers')?.position ? (nativeTrial?.sprinklers?.generated ? 'Position marker · native RTI injector input generated; not a spray result' : 'Draft marker · not generated') : 'Pending location · no marker in viewport'"
              @click="pick(`draft_sprinkler:${componentIdentity(item, 'sprinklers')}`)" data-tree-menu @contextmenu="openSettingsMenu($event, 'sprinklers', componentIdentity(item, 'sprinklers'), item.name)">{{ item.name }}</button>
            <button type="button" class="text-slate-500" :aria-label="`${engineeringVisibility.hiddenIds?.includes(componentIdentity(item, 'sprinklers')) ? 'Show' : 'Hide'} ${item.name} marker`" @click.stop="toggleEngineering(item, 'sprinklers')"><component :is="engineeringVisibility.hiddenIds?.includes(componentIdentity(item, 'sprinklers')) ? EyeOff : Eye" :size="12" /></button>
          </div>
        </div>
        <button v-if="workflow.geometry && showIgnitors" data-testid="geometry-ignitors-node" @click="selectDeviceNode('ignitors')" data-tree-menu @contextmenu="openSettingsMenu($event, 'ignition', 'geom_ignitors', 'Ignition')"
          @dblclick.stop.prevent="browse('geom_ignitors', 'Ignitor files', '.prepfoam_sources.json')"
          :title="`${ignitorCount} ignitors · ${nativeTitle('ignitors')}; double-click to inspect boundary and source metadata`"
          :aria-expanded="workflow.configurationDraft ? expandedDevices.ignitors : undefined"
          class="w-full pl-7 pr-2 py-1 text-left text-xs hover:bg-gray-50 flex items-center gap-1"
          :aria-current="selected === 'geom_ignitors' ? 'page' : undefined"
          :class="selected === 'geom_ignitors' ? 'bg-blue-50 border-l-2 border-blue-600 text-slate-900 font-medium' : 'text-slate-700 border-l-2 border-transparent'">
          <component v-if="workflow.configurationDraft" :is="expandedDevices.ignitors ? ChevronDown : ChevronRight" :size="12" class="mr-1 shrink-0" />
          {{ workflow.configurationDraft ? 'Ignition' : 'Ignitors' }}
        </button>
        <div v-if="workflow.configurationDraft && showIgnitors && expandedDevices.ignitors" class="max-h-36 overflow-y-auto">
          <div v-for="item in workflow.configurationDraft.ignitors || []" :key="componentIdentity(item, 'ignitors')" class="flex items-center pr-2">
            <button type="button" data-testid="draft-ignitor-row"
              class="min-w-0 flex-1 truncate py-0.5 pl-10 text-left text-[10px] text-slate-600 hover:bg-blue-50"
              :aria-current="selected === `draft_ignitor:${componentIdentity(item, 'ignitors')}` ? 'page' : undefined"
          :class="selected === `draft_ignitor:${componentIdentity(item, 'ignitors')}` ? 'bg-blue-50 text-blue-800' : ''"
              :title="markerFor(item, 'ignitors')?.position ? (nativeTrial?.ignitors?.generated ? 'Position marker · diagnostic gas-cell source, not inlet patch' : 'Draft marker · not generated') : 'Pending location · no marker in viewport'"
              @click="pick(`draft_ignitor:${componentIdentity(item, 'ignitors')}`)" data-tree-menu @contextmenu="openSettingsMenu($event, 'ignition', componentIdentity(item, 'ignitors'), item.name)">{{ item.name }}</button>
            <button type="button" class="text-slate-500" :aria-label="`${engineeringVisibility.hiddenIds?.includes(componentIdentity(item, 'ignitors')) ? 'Show' : 'Hide'} ${item.name} marker`" @click.stop="toggleEngineering(item, 'ignitors')"><component :is="engineeringVisibility.hiddenIds?.includes(componentIdentity(item, 'ignitors')) ? EyeOff : Eye" :size="12" /></button>
          </div>
        </div>
        <button v-if="workflow.suppression?.surface_film" type="button" data-testid="geometry-film-node"
          class="w-full pl-7 pr-2 py-1 text-left text-xs hover:bg-gray-50" @click="pick('geom_sprinklers')"
          data-tree-menu @contextmenu="openSettingsMenu($event, 'film', 'surface_film', 'Surface film')"><WorkspaceIcon name="geom_sprinklers" />{{ uiText('physics.film') }}</button>
        <button v-if="workflow.geometry && showMaterials" data-testid="geometry-materials-node" @click="pick('geom_materials')"
          @dblclick.stop.prevent="browse('geom_materials', 'Material files', '.prepfoam_materials.json')"
          :title="`${stepGeometry ? 'Configured Newtonian fluid; native inputs require review' : `${materialCount} materials · ${nativeTitle('materials')}`}; double-click to inspect material and region files`"
          class="w-full pl-7 pr-2 py-1 text-left text-xs hover:bg-gray-50 flex items-center gap-1"
          :aria-current="selected === 'geom_materials' ? 'page' : undefined"
          :class="selected === 'geom_materials' ? 'bg-blue-50 border-l-2 border-blue-600 text-slate-900 font-medium' : 'text-slate-700 border-l-2 border-transparent'" data-tree-menu @contextmenu="openSettingsMenu($event, 'materials', 'geom_materials', 'Materials')">
          <WorkspaceIcon name="geom_materials" />{{ stepGeometry ? 'Newtonian transport' : 'Materials' }}
        </button>
        <button v-for="c in dynamicChildren.geometry" :key="c.id" @click="pick(c.id)" data-tree-menu @contextmenu="openSettingsMenu($event, 'geometry', c.id, c.title)"
          @dblclick.stop.prevent="browse('geometry', c.title + ' files')"
          :title="uiText('common.inspectRelated')"
          class="w-full pl-7 pr-2 py-1 text-left text-xs hover:bg-gray-50"
          :aria-current="selected === c.id ? 'page' : undefined"
          :class="selected === c.id ? 'bg-blue-50 border-l-2 border-blue-600 text-slate-900 font-medium' : 'text-slate-700 border-l-2 border-transparent'">
          <WorkspaceIcon :name="c.id" /><span class="text-amber-600 mr-1">+</span>{{ c.title }}
        </button>
        <button v-for="c in dynamicChildren.bcs" :key="c.id" @click="pick(c.id)"
          data-tree-menu @contextmenu="openSettingsMenu($event, 'boundaries', c.id, c.title, { suggestion: false })"
          @dblclick.stop.prevent="browse('bcs', c.title + ' files', '0/T')"
          :title="uiText('project.inspectBoundaryConditionFiles')"
          class="w-full pl-7 pr-2 py-1 text-left text-xs hover:bg-gray-50"
          :aria-current="selected === c.id ? 'page' : undefined"
          :class="selected === c.id ? 'bg-blue-50 border-l-2 border-blue-600 text-slate-900 font-medium' : 'text-slate-700 border-l-2 border-transparent'">
          <WorkspaceIcon :name="c.id" /><span class="text-amber-600 mr-1">+</span>{{ c.title }}
        </button>
      </div>
    </div>

    <!-- ========== MESH ========== -->
    <div class="tree-section relative order-3">
      <div class="mesh-group-header flex items-center" :class="sectionCls('mesh')">
      <button :aria-label="uiText('mesh.title')" :aria-description="sectionStatus('mesh').detail" class="tree-group-header min-w-0 flex-1 flex items-center gap-2 px-2 py-1.5 text-left transition-colors"
              :class="sectionCls('mesh')"
              :title="`${meshSummary}; double-click to inspect meshing dictionaries and logs`"
              @dblclick.stop.prevent="browse('mesh', 'Mesh files', 'system/snappyHexMeshDict')"
              :aria-expanded="expanded.mesh" data-tree-menu @contextmenu="openSettingsMenu($event, 'mesh', 'mesh', 'Mesh')"
              @click="expanded.mesh = !expanded.mesh">
        <span class="text-slate-500 w-3 text-xs">{{ expanded.mesh ? '▾' : '▸' }}</span>
        <Grid3X3 :size="14" class="tree-section-icon text-slate-500" aria-hidden="true" />
        <span class="tree-section-title">{{ uiText('mesh.title') }}</span>
        <TreeStatus :status="sectionStatus('mesh')" section="mesh" />
      </button>
      <StatusHelp section="mesh" :label="uiText('mesh.title')" :status="sectionStatus('mesh')" :session="session" :availability="meshGeneration" :draft-token="statusDraftToken" @review="reviewSection('mesh')" @inspect="emit('inspect-status','mesh')" @reference="emit('reference',$event)"><button type="button" class="mesh-generate" data-testid="mesh-header-generate" :disabled="meshGeneration.disabled"
        :aria-label="uiMessages.mesh.generateLabel" :aria-busy="meshGeneration.busy"
        :aria-description="meshGeneration.reasonKey ? uiText(meshGeneration.reasonKey) : meshGeneration.reason || uiText('mesh.readyLabel')"
        @click.stop="emit('generate-mesh')">
        <Hourglass v-if="meshGeneration.busy" :size="13" aria-hidden="true" />
        <span v-else class="mesh-generate-icon" aria-hidden="true"><Grid3X3 :size="14" /><PlayCircle :size="9" /></span>
        <span>{{ uiMessages.mesh.generate }}</span>
      </button></StatusHelp>
      </div>
      <div v-show="expanded.mesh" data-tree-section="mesh" class="pb-1">
        <button @click="pick('mesh_overview')" data-tree-menu @contextmenu="openSettingsMenu($event, 'mesh', 'mesh_overview', 'Mesh overview')"
          @dblclick.stop.prevent="browse('mesh_overview', 'Mesh files', 'system/snappyHexMeshDict')"
          :title="uiText('project.inspectMeshingDictionariesAndLogs')"
          class="w-full pl-7 pr-2 py-1 text-left text-xs hover:bg-gray-50"
          :aria-current="selected === 'mesh_overview' ? 'page' : undefined"
          :class="selected === 'mesh_overview' ? 'bg-blue-50 border-l-2 border-blue-600 text-slate-900 font-medium' : 'text-slate-700 border-l-2 border-transparent'">
          <WorkspaceIcon name="mesh_overview" />{{ uiText('common.overview') }}
        </button>
        <button v-for="node in registryMeshChildren" :key="node.id"
          :data-testid="`mesh-registry-node-${node.id.split(':').pop()}`"
          @click="pick(semanticTarget(node))" @dblclick.stop.prevent="openRegistryNode(node)"
          data-tree-menu @contextmenu="openSettingsMenu($event, 'mesh', semanticTarget(node), labelById('project', 'navigation_' + node.id, node.label), { suggestion: false })"
          :title="`${node.label} · ${node.status || 'present'}; double-click for properties and file references`"
          class="w-full pl-7 pr-2 py-1 text-left text-xs hover:bg-gray-50 flex items-center gap-1"
          :aria-current="isMeshRegistryCurrent(node) ? 'page' : undefined"
          :class="isMeshRegistryCurrent(node) ? 'bg-blue-50 border-l-2 border-blue-600 text-slate-900 font-medium' : 'text-slate-700 border-l-2 border-transparent'">
          <WorkspaceIcon :name="node.id" /><span>{{ labelById('project', 'navigation_' + node.id, node.label) }}</span>
        </button>
      </div>
    </div>

    <!-- ========== PHYSICS ========== -->
    <div class="tree-section relative order-4">
      <button :aria-label="uiText('physics.title')" :aria-description="sectionStatus('physics').detail" data-testid="physics-section" :aria-current="physicsSelected ? 'page' : undefined" class="tree-group-header w-full flex items-center gap-2 px-2 py-1.5 text-left transition-colors"
              :class="sectionCls('physics')"
              :title="`${registryPhysics.length} models; double-click to inspect physical-model dictionaries`"
              @dblclick.stop.prevent="browse('solver_physics', 'Physics files', 'constant/thermophysicalProperties')"
              :aria-expanded="expanded.physics" data-tree-menu @contextmenu="openSettingsMenu($event, 'physics', 'solver_physics', 'Physics')"
              @click="expanded.physics = !expanded.physics; pick('solver_physics', false)">
        <span class="text-slate-500 w-3 text-xs">{{ expanded.physics ? '▾' : '▸' }}</span>
        <Atom :size="14" class="tree-section-icon text-slate-500" aria-hidden="true" />
        <span class="tree-section-title">{{ uiText('physics.title') }}</span>
        <TreeStatus :status="sectionStatus('physics')" section="physics" />
      </button>
      <div v-show="expanded.physics" data-tree-section="physics" class="pb-1">
        <button v-for="group in physicsGroups()" :key="group.id" :data-testid="group.id" @click="pick(group.id)"
          data-tree-menu @contextmenu="openSettingsMenu($event, 'solver', group.id, group.label)"
          class="w-full pl-7 pr-2 py-1 text-left text-xs hover:bg-gray-50 flex items-center gap-1"
          :aria-current="selected === group.id ? 'page' : undefined"
          :class="selected === group.id ? 'bg-blue-50 border-l-2 border-blue-600 text-slate-900 font-medium' : 'text-slate-700 border-l-2 border-transparent'">
          <WorkspaceIcon :name="group.id" />{{ group.label }}
        </button>
      </div>
    </div>

    <!-- ========== SOLVER ========== -->
    <div class="tree-section relative order-1">
      <div class="relative">
      <button data-testid="workspace-solver" :aria-label="[uiText('physics.solver'), solverApplication].filter(Boolean).join(' ')"
              :aria-description="sectionStatus('solver').detail" class="tree-group-header w-full flex items-center text-left"
              :class="sectionCls('solver')"
              :title="[solverApplication,uiText('project.inspectSolverFiles')].filter(Boolean).join(' · ')"
              @dblclick.stop.prevent="browse('solver', 'Solver files', 'system/controlDict')"
              :aria-expanded="hasSolverChildren ? expanded.solver : undefined"
              :aria-current="selected === 'solver_select' ? 'page' : undefined"
              data-tree-menu @contextmenu="openSettingsMenu($event, 'solver', 'solver', 'Solver')"
              @click="if (selected === 'solver_select' && hasSolverChildren) expanded.solver = !expanded.solver; else pick('solver_select')">
        <span v-if="hasSolverChildren" class="text-slate-500 w-3 text-xs" aria-hidden="true">{{ expanded.solver ? '▾' : '▸' }}</span>
        <Gauge :size="14" class="tree-section-icon text-slate-500" aria-hidden="true" />
        <span v-if="solverApplication" class="min-w-0 truncate font-mono text-xs" data-testid="workspace-solver-name">{{ solverApplication }}</span>
        <span v-else class="tree-section-title">{{ uiText('physics.solver') }}</span>
        <TreeStatus :status="sectionStatus('solver')" section="solver" />

      </button>
      <button type="button" class="tree-add-button" @pointerdown.stop :aria-label="uiText('project.addSolverCapability')" :title="uiText('project.addSolverCapability')" data-testid="solver-add-capability" aria-haspopup="menu" :aria-expanded="solverAddOpen" aria-controls="tree-add-solver" @click="toggleAddMenu('solver', $event)" @keydown.down.prevent="toggleAddMenu('solver', $event)">+</button>
      </div>
      <Teleport to="body">
      <div id="tree-add-solver" data-tree-add-menu="solver" role="menu" :aria-label="uiText('project.addSolverCapability')" :style="addMenuPosition" @keydown="navigateAddMenu" @focusout="dismissAddMenuOnFocusOut" v-if="solverAddOpen" data-testid="solver-add-menu"
           class="fixed z-[90] w-48 max-h-[calc(100vh-16px)] overflow-y-auto rounded border border-slate-300 bg-white py-1 text-[10px] shadow-lg"
           @pointerdown.stop>
        <button type="button" role="menuitem" class="block w-full px-2.5 py-1.5 text-left text-slate-700 hover:bg-blue-50" @click="addSolverNode('solid-pyrolysis')">{{ uiText('project.addSolidPyrolysis') }}</button>
        <button type="button" role="menuitem" class="block w-full border-t border-slate-100 px-2.5 py-1.5 text-left text-slate-500 hover:bg-slate-50" @click="addSolverNode('custom')">{{ uiText('project.addCustomNode') }}</button>
      </div>
      </Teleport>
      <div v-show="expanded.solver && hasSolverChildren" data-tree-section="solver" class="pb-1">
        <button v-for="c in dynamicChildren.solver" :key="c.id" @click="pick(c.id)" data-tree-menu @contextmenu="openSettingsMenu($event, 'solver', c.id, c.title)"
          @dblclick.stop.prevent="browse('solver', c.title + ' files', 'system/controlDict')"
          :title="[solverApplication,uiText('project.inspectSolverFiles')].filter(Boolean).join(' · ')"
          class="w-full pl-7 pr-2 py-1 text-left text-xs hover:bg-gray-50"
          :aria-current="selected === c.id ? 'page' : undefined"
          :class="selected === c.id ? 'bg-blue-50 border-l-2 border-blue-600 text-slate-900 font-medium' : 'text-slate-700 border-l-2 border-transparent'">
          <WorkspaceIcon :name="c.id" /><span class="text-amber-600 mr-1">+</span>{{ c.title }}
        </button>
      </div>
    </div>

    <!-- ========== CASE SEMANTIC SECTIONS ========== -->
    <div v-for="node in registryRootSections" :key="node.id"
      :data-testid="`case-section-${node.id}`" class="tree-section order-5">
      <button :aria-label="labelById('project', 'navigation_' + node.id, node.label)" :aria-description="sectionStatus(node.id, [node]).detail" class="tree-group-header w-full flex items-center gap-2 px-2 py-1.5 text-left transition-colors"
        :class="sectionCls(node.id)"
        :aria-expanded="expanded[node.id] !== false"
        :title="node.sectionEvidence?.required ? uiText('project.sectionReason_' + node.sectionEvidence.required)
          : node.description || `${node.label} · ${node.status || 'present'}; double-click to inspect related files`"
        @click="expanded[node.id] = expanded[node.id] === false; pick(node.id, false)"
        data-tree-menu @contextmenu="openSettingsMenu($event, node.id === 'numerics' ? 'solver' : 'geometry', node.id, labelById('project', 'navigation_' + node.id, node.label), { suggestion: false })"
        @dblclick.stop.prevent="openRegistryNode(node)">
        <span class="text-slate-500 w-3 text-xs">{{ expanded[node.id] === false ? '▸' : '▾' }}</span>
        <component :is="sectionIcon(node.id)" :size="14" class="tree-section-icon text-slate-500" aria-hidden="true" />
        <span class="tree-section-title">{{ labelById('project', 'navigation_' + node.id, node.label) }}</span>
        <TreeStatus :status="sectionStatus(node.id, [node])" :section="node.id" :label="labelById('project', 'navigation_' + node.id, node.label)" />
      </button>
      <div v-show="expanded[node.id] !== false" :data-tree-section="node.id" class="pb-1">
        <button type="button"
          class="w-full pl-7 pr-2 py-1 text-left text-xs hover:bg-gray-50 border-l-2"
          :aria-current="(node.id === 'numerics' ? numericsSelected : selected === node.id) ? 'page' : undefined"
          :class="(node.id === 'numerics' ? numericsSelected : selected === node.id) ? 'bg-blue-50 border-blue-600 text-slate-900 font-medium' : 'text-slate-700 border-transparent'"
          @click="pick(node.id)"
          data-tree-menu @contextmenu="openSettingsMenu($event, node.id === 'numerics' ? 'solver' : 'geometry', node.id, setupEntryLabel(node.id))"
          @dblclick.stop.prevent="openRegistryNode(node)">
          <WorkspaceIcon :name="node.id" />{{ setupEntryLabel(node.id) }}
        </button>
      </div>
    </div>

    <!-- ========== INITIAL CONDITIONS ========== -->
    <div class="tree-section relative order-6">
      <div class="relative">
      <button :aria-label="uiText('physics.initialConditions')" :aria-description="sectionStatus('ics').detail" class="tree-group-header w-full flex items-center text-left"
              :class="sectionCls('ics')"
              :title="`${icCounts.defaults} default fields · ${icCounts.regions} regions; double-click to inspect initial fields and source dictionaries`"
              @dblclick.stop.prevent="browse('ics', 'Initial-condition files', '0/T')"
              :aria-expanded="expanded.ics" data-tree-menu @contextmenu="openSettingsMenu($event, 'initial', 'ics', 'Initial Conditions')"
              @click="expanded.ics = !expanded.ics; pick('ic_defaults', false)">
        <span class="text-slate-500 w-3 text-xs">{{ expanded.ics ? '▾' : '▸' }}</span>
        <Layers3 :size="14" class="tree-section-icon text-slate-500" aria-hidden="true" />
        <span class="tree-section-title">{{ uiText('physics.initialConditions') }}</span>
        <TreeStatus :status="sectionStatus('ics')" section="ics" />

      </button>
      <button type="button" class="tree-add-button" @pointerdown.stop :aria-label="uiText('project.addInitialConditionCapability')" :title="uiText('project.addInitialConditionCapability')" data-testid="ic-add-capability" aria-haspopup="menu" :aria-expanded="icAddOpen" aria-controls="tree-add-ics" @click="toggleAddMenu('ics', $event)" @keydown.down.prevent="toggleAddMenu('ics', $event)">+</button>
      </div>
      <Teleport to="body">
      <div id="tree-add-ics" data-tree-add-menu="ics" role="menu" :aria-label="uiText('project.addInitialConditionCapability')" :style="addMenuPosition" @keydown="navigateAddMenu" @focusout="dismissAddMenuOnFocusOut" v-if="icAddOpen" data-testid="ic-add-menu"
           class="fixed z-[90] w-48 max-h-[calc(100vh-16px)] overflow-y-auto rounded border border-slate-300 bg-white py-1 text-[10px] shadow-lg"
           @pointerdown.stop>
        <button type="button" role="menuitem" class="block w-full px-2.5 py-1.5 text-left text-slate-700 hover:bg-blue-50" @click="addIcNode('regions')">{{ uiText('project.addLocalizedRegions') }}</button>
        <button type="button" role="menuitem" class="block w-full border-t border-slate-100 px-2.5 py-1.5 text-left text-slate-500 hover:bg-slate-50" @click="addIcNode('custom')">{{ uiText('project.addCustomNode') }}</button>
      </div>
      </Teleport>
      <div v-show="expanded.ics" data-tree-section="ics" class="pb-1">
        <button @click="pick('ic_defaults')"
          @dblclick.stop.prevent="browse('ic_defaults', 'Uniform initial fields', '0/T')"
          :title="`${icCounts.defaults} default fields; double-click to choose an initial field under 0/`"
          class="w-full flex items-center pl-7 pr-2 py-1 text-left text-xs hover:bg-gray-50"
          :aria-current="selected === 'ic_defaults' ? 'page' : undefined"
          :class="selected === 'ic_defaults' ? 'bg-blue-50 border-l-2 border-blue-600 text-slate-900 font-medium' : 'text-slate-700 border-l-2 border-transparent'" data-tree-menu @contextmenu="openSettingsMenu($event, 'initial', 'ic_defaults', 'Uniform initial fields')">
          <WorkspaceIcon name="ic_defaults" />{{ setupEntryLabel('initial') }}
        </button>
        <button v-if="showIcRegions" data-testid="ic-regions-node" @click="pick('ic_regions')"
          @dblclick.stop.prevent="browse('ic_regions', 'Localized-region files', 'system/setFieldsDict')"
          :title="`${icCounts.regions} localized regions; double-click to inspect setFields dictionaries`"
          class="w-full flex items-center pl-7 pr-2 py-1 text-left text-xs hover:bg-gray-50"
          :aria-current="selected === 'ic_regions' ? 'page' : undefined"
          :class="selected === 'ic_regions' ? 'bg-blue-50 border-l-2 border-blue-600 text-slate-900 font-medium' : 'text-slate-700 border-l-2 border-transparent'" data-tree-menu @contextmenu="openSettingsMenu($event, 'initial', 'ic_regions', 'Localized initial regions')">
          <WorkspaceIcon name="ic_regions" />{{ uiText('physics.localized') }}
        </button>
        <button v-for="c in dynamicChildren.ics" :key="c.id" @click="pick(c.id)" data-tree-menu @contextmenu="openSettingsMenu($event, 'initial', c.id, c.title)"
          @dblclick.stop.prevent="browse('ics', c.title + ' files', '0/T')"
          :title="uiText('project.inspectInitialConditionFiles')"
          class="w-full pl-7 pr-2 py-1 text-left text-xs hover:bg-gray-50"
          :aria-current="selected === c.id ? 'page' : undefined"
          :class="selected === c.id ? 'bg-blue-50 border-l-2 border-blue-600 text-slate-900 font-medium' : 'text-slate-700 border-l-2 border-transparent'">
          <WorkspaceIcon :name="c.id" /><span class="text-amber-600 mr-1">+</span>{{ c.title }}
        </button>
      </div>
    </div>

    <!-- ========== MONITOR ========== -->
    <div class="tree-section relative order-7">
      <div class="relative">
      <button :aria-label="uiText('results.monitor')" :aria-description="sectionStatus('monitor').detail" class="tree-group-header w-full flex items-center text-left"
              :class="sectionCls('monitor')"
              :title="`${stepGeometry ? `${stepMonitorNames.length} owned definitions` : `${nativeMonitorCount} generated · ${draftMonitorCount} saved intents`}; double-click to inspect monitor configuration and outputs`"
              @dblclick.stop.prevent="browse('monitor', 'Monitor files', '.prepfoam_monitors.json')"
              :aria-expanded="expanded.monitor" data-tree-menu @contextmenu="openSettingsMenu($event, 'monitor', 'monitor', 'Monitor')"
              @click="expanded.monitor = !expanded.monitor">
        <span class="text-slate-500 w-3 text-xs">{{ expanded.monitor ? '▾' : '▸' }}</span>
        <Settings2 :size="14" class="tree-section-icon text-slate-500" aria-hidden="true" />
        <span class="tree-section-title">{{ uiText('results.monitor') }}</span>
        <TreeStatus :status="sectionStatus('monitor')" section="monitor" />

      </button>
      <button type="button" class="tree-add-button" @pointerdown.stop :aria-label="uiText('project.addMonitor')" :title="uiText('project.addMonitor')" data-testid="monitor-add-capability" aria-haspopup="menu" :aria-expanded="monitorAddOpen" aria-controls="tree-add-monitor" @click="toggleAddMenu('monitor', $event)" @keydown.down.prevent="toggleAddMenu('monitor', $event)">+</button>
      </div>
      <Teleport to="body">
      <div id="tree-add-monitor" data-tree-add-menu="monitor" role="menu" :aria-label="uiText('project.addMonitor')" :style="addMenuPosition" @keydown="navigateAddMenu" @focusout="dismissAddMenuOnFocusOut" v-if="monitorAddOpen" data-testid="monitor-add-menu"
           class="fixed z-[90] w-48 max-h-[calc(100vh-16px)] overflow-y-auto rounded border border-slate-300 bg-white py-1 text-[10px] shadow-lg"
           @pointerdown.stop>
        <button type="button" role="menuitem" class="block w-full px-2.5 py-1.5 text-left text-slate-700 hover:bg-blue-50" @click="addMonitorNode('probes')">{{ uiText('project.addProbes') }}</button>
        <button type="button" role="menuitem" class="block w-full px-2.5 py-1.5 text-left text-slate-700 hover:bg-blue-50" @click="addMonitorNode('patches')">{{ uiText('project.addPatchMonitors') }}</button>
        <button type="button" role="menuitem" class="block w-full px-2.5 py-1.5 text-left text-slate-700 hover:bg-blue-50" @click="addMonitorNode('xsections')">{{ uiText('project.addCrossSections') }}</button>
        <button type="button" role="menuitem" class="block w-full px-2.5 py-1.5 text-left text-slate-700 hover:bg-blue-50" @click="addMonitorNode('volumes')">{{ uiText('project.addVolumeIntegrals') }}</button>
        <button type="button" role="menuitem" class="block w-full px-2.5 py-1.5 text-left text-slate-700 hover:bg-blue-50" @click="addMonitorNode('clouds')">{{ uiText('project.addParticleClouds') }}</button>
        <button type="button" role="menuitem" class="block w-full px-2.5 py-1.5 text-left text-slate-700 hover:bg-blue-50" @click="addMonitorNode('isos')">{{ uiText('project.addIsoSurfaces') }}</button>
        <button type="button" role="menuitem" class="block w-full border-t border-slate-100 px-2.5 py-1.5 text-left text-slate-700 hover:bg-blue-50" @click="addMonitorNode('snapshots')">{{ uiText('project.addVolumeSnapshots') }}</button>
      </div>
      </Teleport>
      <div v-show="expanded.monitor" data-tree-section="monitor" class="pb-1">
        <button data-testid="monitor-overview-node" @click="pick('monitor_overview')"
          @dblclick.stop.prevent="browse('monitor_overview', 'Monitor files', '.prepfoam_monitors.json')"
          :title="uiText('project.inspectMonitorConfigurationAndOutputs')"
          class="w-full pl-7 pr-2 py-1 text-left text-xs hover:bg-gray-50"
          :aria-current="selected === 'monitor_overview' ? 'page' : undefined"
          :class="selected === 'monitor_overview' ? 'bg-blue-50 border-l-2 border-blue-600 text-slate-900 font-medium' : 'text-slate-700 border-l-2 border-transparent'" data-tree-menu @contextmenu="openSettingsMenu($event, 'monitor', 'monitor_overview', 'Monitor overview')">
          <WorkspaceIcon name="monitor_overview" />{{ uiText('common.overview') }}
        </button>
        <button v-if="draftMonitorCount" type="button" data-testid="draft-monitors-node"
          data-tree-menu @contextmenu="openSettingsMenu($event,'monitor','monitor_overview',uiText('results.savedMonitors'),{suggestion:false})"
          class="w-full pl-7 pr-2 py-1 text-left text-xs hover:bg-gray-50 flex items-center gap-1"
          :aria-expanded="expandedDevices.monitors"
          @click="expandedDevices.monitors = !expandedDevices.monitors">
          <component :is="expandedDevices.monitors ? ChevronDown : ChevronRight" :size="12" class="mr-1 shrink-0" />
          {{ uiText('results.savedMonitors') }}
        </button>
        <div v-if="expandedDevices.monitors" class="max-h-36 overflow-y-auto">
          <button v-for="item in workflow.configurationDraft?.monitors || []" :key="item.object_id || item.name"
            type="button" data-testid="draft-monitor-row"
            class="block w-full min-w-0 truncate whitespace-nowrap py-0.5 pl-11 pr-2 text-left text-[10px] text-slate-600 hover:bg-blue-50"
            :aria-current="selected === monitorNodeId(item) ? 'page' : undefined"
          :class="selected === monitorNodeId(item) ? 'bg-blue-50 text-blue-800' : ''"
            :title="`${item.name} · ${nativeTrial?.monitors?.generated?.includes(item.name) ? 'generated functionObject; short-run output may be incomplete' : 'saved intent, not a generated functionObject'}`"
            @click="pick(monitorNodeId(item))" data-tree-menu @contextmenu="openSettingsMenu($event, 'monitor', monitorNodeId(item), item.name)"><WorkspaceIcon name="monitor" />{{ item.name }}</button>
        </div>
        <button v-if="showMonitorXsections" data-testid="monitor-xsections-node" @click="pick('monitor_xsections')"
          @dblclick.stop.prevent="browse('monitor_xsections', 'Cross-section monitor files', '.prepfoam_monitors.json')"
          :title="uiText('project.inspectCrossSectionSettingsAndOutputs')"
          class="w-full pl-7 pr-2 py-1 text-left text-xs hover:bg-gray-50 flex items-center gap-1"
          :aria-current="selected === 'monitor_xsections' ? 'page' : undefined"
          :class="selected === 'monitor_xsections' ? 'bg-blue-50 border-l-2 border-blue-600 text-slate-900 font-medium' : 'text-slate-700 border-l-2 border-transparent'" data-tree-menu @contextmenu="openSettingsMenu($event, 'monitor', 'monitor_xsections', 'Monitor xsections')">
          <WorkspaceIcon name="monitor_xsections" />{{ uiText('results.crossSections') }}
        </button>
        <button v-if="showMonitorPatches" data-testid="monitor-patches-node" @click="pick('monitor_patches')"
          @dblclick.stop.prevent="browse('monitor_patches', 'Patch-monitor files', '.prepfoam_monitors.json')"
          :title="uiText('project.inspectPatchMonitorSettingsAndOutputs')"
          class="w-full pl-7 pr-2 py-1 text-left text-xs hover:bg-gray-50 flex items-center gap-1"
          :aria-current="selected === 'monitor_patches' ? 'page' : undefined"
          :class="selected === 'monitor_patches' ? 'bg-blue-50 border-l-2 border-blue-600 text-slate-900 font-medium' : 'text-slate-700 border-l-2 border-transparent'" data-tree-menu @contextmenu="openSettingsMenu($event, 'monitor', 'monitor_patches', 'Monitor patches')">
          <WorkspaceIcon name="monitor_patches" />{{ uiText('results.patchMonitors') }}
        </button>
        <button v-if="showMonitorProbes" data-testid="monitor-probes-node" @click="pick('monitor_probes')"
          @dblclick.stop.prevent="browse('monitor_probes', 'Probe files', '.prepfoam_monitors.json')"
          :title="uiText('project.inspectProbeSettingsAndOutputs')"
          class="w-full pl-7 pr-2 py-1 text-left text-xs hover:bg-gray-50 flex items-center gap-1"
          :aria-current="selected === 'monitor_probes' ? 'page' : undefined"
          :class="selected === 'monitor_probes' ? 'bg-blue-50 border-l-2 border-blue-600 text-slate-900 font-medium' : 'text-slate-700 border-l-2 border-transparent'" data-tree-menu @contextmenu="openSettingsMenu($event, 'monitor', 'monitor_probes', 'Monitor probes')">
          <WorkspaceIcon name="monitor_probes" />{{ uiText('results.probes') }}
        </button>
        <button v-if="showMonitorVolumes" data-testid="monitor-volumes-node" @click="pick('monitor_volumes')"
          @dblclick.stop.prevent="browse('monitor_volumes', 'Volume-monitor files', '.prepfoam_monitors.json')"
          :title="uiText('project.inspectVolumeMonitorSettingsAndOutputs')"
          class="w-full pl-7 pr-2 py-1 text-left text-xs hover:bg-gray-50 flex items-center gap-1"
          :aria-current="selected === 'monitor_volumes' ? 'page' : undefined"
          :class="selected === 'monitor_volumes' ? 'bg-blue-50 border-l-2 border-blue-600 text-slate-900 font-medium' : 'text-slate-700 border-l-2 border-transparent'" data-tree-menu @contextmenu="openSettingsMenu($event, 'monitor', 'monitor_volumes', 'Monitor volumes')">
          <WorkspaceIcon name="monitor_volumes" />{{ uiText('results.integrals') }}
        </button>
        <button v-if="showMonitorClouds" data-testid="monitor-clouds-node" @click="pick('monitor_clouds')"
          @dblclick.stop.prevent="browse('monitor_clouds', 'Cloud-monitor files', '.prepfoam_monitors.json')"
          :title="uiText('project.inspectCloudMonitorSettingsAndOutputs')"
          class="w-full pl-7 pr-2 py-1 text-left text-xs hover:bg-gray-50 flex items-center gap-1"
          :aria-current="selected === 'monitor_clouds' ? 'page' : undefined"
          :class="selected === 'monitor_clouds' ? 'bg-blue-50 border-l-2 border-blue-600 text-slate-900 font-medium' : 'text-slate-700 border-l-2 border-transparent'" data-tree-menu @contextmenu="openSettingsMenu($event, 'monitor', 'monitor_clouds', 'Monitor clouds')">
          <WorkspaceIcon name="monitor_clouds" />{{ uiText('results.clouds') }}
        </button>
        <button v-if="showMonitorIsos" data-testid="monitor-isos-node" @click="pick('monitor_isos')"
          @dblclick.stop.prevent="browse('monitor_isos', 'Iso-surface files', '.prepfoam_monitors.json')"
          :title="uiText('project.inspectIsoSurfaceSettingsAndOutputs')"
          class="w-full pl-7 pr-2 py-1 text-left text-xs hover:bg-gray-50 flex items-center gap-1"
          :aria-current="selected === 'monitor_isos' ? 'page' : undefined"
          :class="selected === 'monitor_isos' ? 'bg-blue-50 border-l-2 border-blue-600 text-slate-900 font-medium' : 'text-slate-700 border-l-2 border-transparent'" data-tree-menu @contextmenu="openSettingsMenu($event, 'monitor', 'monitor_isos', 'Monitor isos')">
          <WorkspaceIcon name="monitor_isos" />{{ uiText('results.iso') }}
        </button>
        <button v-if="showMonitorSnapshots" data-testid="monitor-snapshots-node" @click="pick('monitor_snapshots')"
          @dblclick.stop.prevent="browse('monitor_snapshots', 'Volume-snapshot files', 'system/controlDict')"
          :title="`${workflow.snapshots?.enabled ? `Every ${workflow.snapshots?.interval || 100}` : 'Off'}; double-click to inspect snapshot settings and outputs`"
          class="w-full pl-7 pr-2 py-1 text-left text-xs hover:bg-gray-50 flex items-center gap-1"
          :aria-current="selected === 'monitor_snapshots' ? 'page' : undefined"
          :class="selected === 'monitor_snapshots' ? 'bg-blue-50 border-l-2 border-blue-600 text-slate-900 font-medium' : 'text-slate-700 border-l-2 border-transparent'" data-tree-menu @contextmenu="openSettingsMenu($event, 'monitor', 'monitor_snapshots', 'Monitor snapshots')">
          <WorkspaceIcon name="monitor_snapshots" />{{ uiText('results.snapshots') }}
        </button>
        <button @click="pick('monitor_annotate')"
          @dblclick.stop.prevent="browse('monitor_annotate', 'Annotation-derived monitor files', '.prepfoam_monitors.json')"
          :title="uiText('project.inspectAnnotationDerivedMonitorSettings')"
          class="w-full pl-7 pr-2 py-1 text-left text-xs hover:bg-gray-50"
          :aria-current="selected === 'monitor_annotate' ? 'page' : undefined"
          :class="selected === 'monitor_annotate' ? 'bg-blue-50 border-l-2 border-blue-600 text-slate-900 font-medium' : 'text-slate-700 border-l-2 border-transparent'" data-tree-menu @contextmenu="openSettingsMenu($event, 'monitor', 'monitor_annotate', 'Viewport annotations')">
          <WorkspaceIcon name="monitor_annotate" />{{ uiText('results.annotation') }}
        </button>
        <button v-for="c in dynamicChildren.monitor" :key="c.id" @click="pick(c.id)" data-tree-menu @contextmenu="openSettingsMenu($event, 'monitor', c.id, c.title)"
          @dblclick.stop.prevent="browse('monitor', c.title + ' files', '.prepfoam_monitors.json')"
          :title="uiText('project.inspectMonitorFiles')"
          class="w-full pl-7 pr-2 py-1 text-left text-xs hover:bg-gray-50"
          :aria-current="selected === c.id ? 'page' : undefined"
          :class="selected === c.id ? 'bg-blue-50 border-l-2 border-blue-600 text-slate-900 font-medium' : 'text-slate-700 border-l-2 border-transparent'">
          <WorkspaceIcon :name="c.id" /><span class="text-amber-600 mr-1">+</span>{{ c.title }}
        </button>
      </div>
    </div>

    <!-- ========== RESULTS ========== -->
    <div class="tree-section order-8">
      <div class="relative">
        <button :aria-label="uiText('results.title')" :aria-description="sectionStatus('results').detail" class="tree-group-header w-full flex items-center text-left" :class="sectionCls('results')" :aria-expanded="expanded.results" @click="expanded.results=!expanded.results"
          data-tree-menu @contextmenu="openSettingsMenu($event, 'results', 'results_fields', uiText('results.title'), { suggestion: false })">
          <span class="text-slate-500 w-3 text-xs">{{expanded.results?'▾':'▸'}}</span><BarChart3 :size="14" class="tree-section-icon text-slate-500" aria-hidden="true"/><span class="tree-section-title">{{ uiText('results.title') }}</span><TreeStatus :status="sectionStatus('results')" section="results"/>
        </button>
        <button type="button" class="tree-add-button" :aria-label="uiText('project.addCustomResultNode')" :title="uiText('project.addCustomResultNode')" @click="add('results')">+</button>
      </div>
      <div v-show="expanded.results" data-tree-section="results" class="pb-1">
        <div v-for="{id,label} in resultRows" :key="id" class="result-tree-row" :class="{ 'bg-blue-50':selected===id }">
          <button type="button" class="result-row-label" :title="label" :aria-current="selected===id?'page':undefined"
            @click="pick(id)" @dblclick.stop.prevent="emit('results-properties',id)"
            data-tree-menu @contextmenu="openSettingsMenu($event,'results',id,label)"><WorkspaceIcon :name="id" />{{ label }}</button>
          <RowMore :label="label" />
        </div>
        <div class="result-tree-row" data-testid="scene-tree-header" @keydown.esc="sceneMenu=null">
          <button type="button" class="min-w-0 flex-1 pl-5 py-1 text-left text-xs" :aria-expanded="scenesExpanded" @click="scenesExpanded=!scenesExpanded;pick('results_scenes')" data-tree-menu @contextmenu="openSceneMenu($event)"><WorkspaceIcon name="results_scenes" /><span aria-hidden="true">{{scenesExpanded?'▾':'▸'}}</span> {{ uiText('results.scenes') }}</button>
          <RowMore :label="uiText('results.scenes')" />
          <button type="button" :aria-label="uiText('results.newScene')" :title="uiText('results.newScene')" class="px-2 text-slate-600" @click="openSceneMenu($event)">+</button>
        </div>
        <div v-show="scenesExpanded" data-testid="scene-tree-children">
          <div v-for="scene in scenes" :key="scene.id" class="result-tree-row">
            <button type="button" class="min-w-0 flex-1 pl-10 pr-2 py-1 text-left text-xs flex items-center gap-2 hover:bg-gray-50" :class="selected===sceneNode(scene.id)?'bg-blue-50 text-blue-800':'text-slate-700'" :aria-current="selected===sceneNode(scene.id)?'page':undefined" @click="pick(sceneNode(scene.id))" data-tree-menu @contextmenu="openSceneMenu($event,scene.id)"><Layers3 :size="12" aria-hidden="true"/><span class="tree-scene-name">{{scene.name}}</span></button>
            <RowMore :label="scene.name" />
          </div>
        </div>
        <div class="result-tree-row">
          <button type="button" class="result-row-label" :aria-current="selected==='results_vtk'?'page':undefined"
            @click="pick('results_vtk')" data-tree-menu @contextmenu="openSettingsMenu($event,'results','results_vtk',uiText('common.export'),{suggestion:false})"><WorkspaceIcon name="results_vtk" />{{ uiText('common.export') }}</button>
          <RowMore :label="uiText('common.export')" />
        </div>
        <button v-for="c in dynamicChildren.results" :key="c.id" type="button" class="w-full pl-7 pr-2 py-1 text-left text-xs hover:bg-gray-50" @click="pick(c.id)" @dblclick.stop.prevent="browse('results',c.title+' files')"
          data-tree-menu @contextmenu="openSettingsMenu($event, 'results', c.id, c.title, { suggestion: false })"><WorkspaceIcon :name="c.id" />{{c.title}}</button>
      </div>
    </div>

    <!-- ========== RUN EXECUTION ========== -->
    <div class="tree-section order-10">
      <button :aria-label="uiText('run.title')" :aria-description="sectionStatus('run').detail" data-testid="run-execution-section" class="tree-group-header w-full flex items-center gap-2 px-2 py-1.5 text-left transition-colors"
              data-tree-menu @contextmenu="openSettingsMenu($event, 'solver', 'run_execution', uiText('run.execution'), { suggestion: false })"
              :class="sectionCls('run')" :title="`${workflow.runExecution?.target || 'local'} · ${workflow.runExecution?.cpu_processes || 1} CPU`" :aria-expanded="expanded.run" @click="expanded.run = !expanded.run">
        <span class="text-slate-500 w-3 text-xs">{{ expanded.run ? '▾' : '▸' }}</span>
        <PlayCircle :size="14" class="tree-section-icon text-slate-500" aria-hidden="true" />
        <span class="tree-section-title">{{ uiText('run.execution') }}</span>
        <TreeStatus :status="sectionStatus('run')" section="run" />
      </button>
      <div v-show="expanded.run" data-tree-section="run" class="pb-1">
        <button type="button" class="w-full pl-7 pr-2 py-1 text-left text-xs hover:bg-gray-50" @click="pick('results_logs')" @dblclick.stop.prevent="pick('results_sources')"><WorkspaceIcon name="results_logs" />{{ uiText('results.historyLogs') }}</button>
        <button v-if="workflow.jobId" @click="pick('solver_log')" @dblclick.stop.prevent="browse('solver_log', 'Solver logs', 'log.solver')"
          class="w-full pl-7 pr-2 py-1 text-left text-xs hover:bg-gray-50"
          :aria-current="selected === 'solver_log' ? 'page' : undefined"
          :class="selected === 'solver_log' ? 'bg-blue-50 border-l-2 border-blue-600 text-slate-900 font-medium' : 'text-slate-700 border-l-2 border-transparent'"><WorkspaceIcon name="solver_log" />{{ uiText('run.liveLog') }}</button>
        <button data-testid="run-execution-node" @click="pick('run_execution')" :title="`${workflow.runExecution?.target || 'local'} · ${workflow.runExecution?.cpu_processes || 1} CPU; configure execution target and resources`"
          data-tree-menu @contextmenu="openSettingsMenu($event, 'solver', 'run_execution', uiText('run.runSolver'), { suggestion: false })"
          class="w-full pl-7 pr-2 py-1 text-left text-xs hover:bg-gray-50"
          :aria-current="selected === 'run_execution' ? 'page' : undefined"
          :class="selected === 'run_execution' ? 'bg-blue-50 border-l-2 border-blue-600 text-slate-900 font-medium' : 'text-slate-700 border-l-2 border-transparent'">
          <WorkspaceIcon name="run_execution" />{{ uiText('run.runSolver') }}
        </button>
      </div>
    </div>

    <Teleport to="body">
      <button v-if="more" type="button" class="tree-row-more floating" tabindex="-1" aria-haspopup="menu"
        :aria-label="uiText('project.targetActions')" :style="{left:more.left+'px', top:more.top+'px'}"
        @pointerleave="more=null" @click="requestRowMenu(more.row)">⋯</button>
      <div v-if="sceneMenu" class="fixed inset-0 z-[95]" @pointerdown="sceneMenu=null" @keydown.esc="sceneMenu=null">
        <div data-row-popup role="menu" :aria-label="uiText('results.sceneActions')" class="fixed w-56 rounded border border-slate-300 bg-white p-1 text-xs shadow-lg" :style="{left:sceneMenu.x+'px',top:sceneMenu.y+'px'}" @pointerdown.stop>
          <template v-if="!sceneMenu.id"><button v-for="[mode,label] in createSceneActions" :key="mode" type="button" role="menuitem" class="block w-full px-3 py-2 text-left hover:bg-blue-50" @click="sceneAction('create',mode)">{{ label }}</button></template>
          <template v-else><button v-for="[action,label] in sceneActions" :key="action" type="button" role="menuitem" class="block w-full px-3 py-2 text-left hover:bg-blue-50" @click="sceneAction(action)">{{ label }}</button></template>
          <ReferenceActions v-if="sceneMenu.id" node-reference :suggestion="false" @choose="referenceScene" />
        </div>
      </div>
      <div v-if="settingsContext" data-row-popup data-testid="settings-target-menu" role="menu" :aria-label="uiText('project.targetActions')"
        class="fixed z-[90] w-56 rounded border border-slate-300 bg-white p-1 text-xs shadow-xl"
        :style="{ left: `${settingsContext.x}px`, top: `${settingsContext.y}px` }" @pointerdown.stop @keydown.esc.stop.prevent="closeSettingsMenu">
        <p class="px-3 py-1 font-semibold">{{ settingsContext.label }}</p>
        <button v-if="settingsContext.kind==='results' && settingsContext.suggestion" type="button" role="menuitem" class="w-full px-3 py-2 text-left hover:bg-blue-50"
          @click="openResultsProperties('overview')">{{ uiText('results.properties') }}</button>
        <button v-if="settingsContext.kind==='results' && settingsContext.suggestion && settingsContext.hasSources!==false"
          :disabled="!settingsContext.hasSources" type="button" role="menuitem" class="w-full px-3 py-2 text-left hover:bg-blue-50 disabled:text-slate-400"
          @click="openResultsProperties('sources')">{{ uiText('project.navigation_results_sources') }}</button>
        <button v-if="settingsContext.kind==='geometry' && settingsContext.id==='geometry_authoring'" type="button" role="menuitem" class="w-full px-3 py-2 text-left hover:bg-blue-50"
          @click="openGeometryAuthoring">{{ tr('Open','打开') }} {{ authoringLabel }}</button>
        <button v-if="settingsContext.kind==='results' && settingsContext.id==='results_vtk'" type="button" role="menuitem" class="w-full px-3 py-2 text-left hover:bg-blue-50"
          @click="closeSettingsMenu(); pick('results_vtk')"><WorkspaceIcon name="results_vtk" />{{ uiText('common.export') }}</button>
        <ReferenceActions node-reference :suggestion="settingsContext.suggestion" @choose="referenceSettingsTarget" />
        <button v-if="surfaceBoundarySupported && settingsContext.kind==='geometry' && settingsContext.id==='geometry'" type="button" role="menuitem" class="w-full px-3 py-2 text-left hover:bg-blue-50"
          @click="editSurfaceBoundaries({...settingsContext,kind:'all',stableId:'all'})">{{ uiText('project.allBoundaryRoles') }}</button>
      </div>
      <div v-if="geometryBoundaryContext" data-row-popup data-testid="geometry-tree-boundary-menu"
        role="menu" :aria-label="uiText('project.geometryActions')" @keydown.esc.stop.prevent="geometryBoundaryContext=null"
        class="fixed z-[90] max-h-[calc(100vh-16px)] w-56 overflow-auto rounded border border-slate-300 bg-white p-1 text-[10px] shadow-xl"
        :style="{ left: `${geometryBoundaryContext.x}px`, top: `${geometryBoundaryContext.y}px` }"
        @pointerdown.stop>
        <div class="border-b border-slate-100 px-2 py-1.5">
          <div class="text-[8px] font-semibold uppercase tracking-widest text-slate-400">{{ geometryBoundaryContext.kind === 'group' ? 'Surface group' : geometryBoundaryContext.kind === 'body' ? 'Body' : 'Face / Boundary condition' }}</div>
          <div class="mt-0.5 truncate font-mono text-slate-700" :title="geometryBoundaryContext.stableId">{{ geometryBoundaryContext.displayName }}</div>
        </div>
        <ReferenceActions node-reference :suggestion="!geometryBoundaryContext.boundaryScope" @choose="referenceGeometryTarget" />
        <button v-if="surfaceBoundarySupported && ['body','face','group'].includes(geometryBoundaryContext.kind)" type="button" role="menuitem" class="w-full rounded px-2 py-2 text-left text-blue-700 hover:bg-blue-50"
          @click="editSurfaceBoundaries()">{{ uiText('project.boundaryRoles') }}</button>
        <button v-if="geometryBoundaryContext.kind === 'body'" type="button" class="w-full rounded px-2 py-1.5 text-left text-blue-700 hover:bg-blue-50" @click="openGeometryAuthoring(geometryBoundaryContext)">{{ uiText('geometry.bodyEdit') }}</button>
        <template v-if="surfaceBoundarySupported && geometryBoundaryContext.kind === 'body'">
          <button v-for="region in regionModel?.regions || []" :key="region.name" type="button" role="menuitem" class="w-full rounded px-2 py-1.5 text-left hover:bg-blue-50" @click="assignRegion(region.name)">{{uiText('project.assignRegion', {name:region.name})}} <span class="text-slate-500">· {{ region.kind }}</span></button>
          <button type="button" role="menuitem" class="w-full rounded px-2 py-1.5 text-left text-blue-700 hover:bg-blue-50" @click="pick('regions_interfaces'); geometryBoundaryContext = null"><WorkspaceIcon name="regions_interfaces" />{{ uiText('project.setupRegions') }}</button>
        </template>
        <button v-if="['body', 'face'].includes(geometryBoundaryContext.kind)" type="button" class="w-full rounded px-2 py-1.5 text-left hover:bg-blue-50" @click="createGeometryGroupFromTree">Create {{ geometryBoundaryContext.kind === 'body' ? 'Body' : 'Face' }} Group...</button>
        <template v-if="geometryBoundaryContext.kind !== 'body' && geometryBoundaryContext.kind !== 'group' && !surfaceBoundarySupported">
        <button v-for="option in [
          ['inlet', 'Inlet'], ['outlet', 'Outlet'], ['wall', 'Wall'],
          ['symmetry', 'Symmetry'], ['movingWall', 'Moving wall'],
        ]" :key="option[0]" type="button"
          class="flex w-full items-center justify-between rounded px-2 py-1.5 text-left hover:bg-blue-50 disabled:opacity-40"
          :disabled="geometryBoundaryBusy || (geometryBoundaryContext.kind === 'face' && !canEditCadFaceBoundaries)" @click="assignGeometryBoundary(option[0])">
          <span>{{ option[1] }}</span>
          <span v-if="geometryBoundaryContext.cfdRole === option[0]" class="text-blue-700">✓</span>
        </button>
        <div v-if="geometryBoundaryContext.kind === 'face' && !canEditCadFaceBoundaries" class="border-t border-slate-100 px-2 py-1.5 text-[9px] leading-snug text-amber-700">
          {{ uiText('geometry.viewOnly') }}
        </div>
        <button type="button" class="mt-0.5 w-full border-t border-slate-100 px-2 py-1.5 text-left text-slate-500 hover:bg-slate-50"
          @click="editGeometryBoundaryInProperties">
          {{ uiText('project.editProperties') }}
        </button>
        </template>
      </div>
    </Teleport>
  </nav>
</template>

<style>
.tree-nav [data-tree-menu] { user-select:none; -webkit-touch-callout:none; touch-action:pan-y pinch-zoom }
[data-row-popup] { max-height:calc(100dvh - 16px); overflow:auto; overflow-wrap:anywhere }
.result-tree-row { display:flex; align-items:center; min-width:0; padding-right:4px }
.result-row-label { flex:1; min-width:0; padding:4px 2px 4px 24px; text-align:left; white-space:nowrap; overflow:hidden; text-overflow:ellipsis }
.tree-row-more { color:#506279; border-radius:3px; width:25px; height:25px; flex:none }
.tree-row-more.floating { position:fixed; z-index:20; background:#f5f7fa }
.tree-row-more:hover,.tree-row-more:focus-visible { background:#dbeafe; color:#1e40af }
.tree-scene-name { min-width:0; overflow-wrap:anywhere; white-space:normal }

.tree-nav {
  --tree-paper:#fff;
  --tree-wash:#fff;
  --tree-muted:#506279;
  --tree-path:#184eb5;
  --tree-hover:#f0f6ff;
  --tree-selected:#e4f1ff;
  --tree-target:27px;
  --tree-heading:31px;
  --tree-key:25px;
  background:var(--tree-wash);
  color:var(--tree-muted);
  font:13px/1.35 system-ui,-apple-system,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif;
  container:simulation-tree / inline-size;
}
.tree-nav > header { background:var(--tree-wash); min-height:30px }
.tree-nav > header :is(button,summary) { min-height:25px; font-size:12px }
.tree-nav > .tree-section {
  flex-shrink:0;
  margin-top:2px;
  border-block:1px solid transparent;
}
.tree-nav .tree-group-header {
  min-width:0; min-height:var(--tree-heading); line-height:1.25;
  padding:2px 5px 2px 3px; gap:6px; background:transparent;
  font-size:13px; font-weight:500; color:inherit; transition:none;
}
.tree-group-header:has(+ .tree-add-button) { padding-right:calc(var(--tree-key) + 5px) }
.tree-group-header > span.w-3 { flex:0 0 19px; text-align:center; color:inherit }
.tree-group-header > .tree-section-icon { flex:none; width:15px; height:15px; color:inherit }
.tree-section-title { min-width:0; flex:1; overflow:hidden; text-overflow:ellipsis; white-space:nowrap }
.tree-nav .tree-add-button {
  position:absolute; right:4px; top:calc((var(--tree-heading) - var(--tree-key))/2);
  width:var(--tree-key); height:var(--tree-key); border-radius:3px;
  color:var(--tree-muted); font-size:16px; line-height:1;
}
.tree-nav .tree-status-help { min-width:var(--tree-key); min-height:var(--tree-key) }
.tree-nav .tree-section [data-tree-section] { padding-bottom:0 }
.tree-nav [data-tree-section] :is(button.w-full,.result-row-label) {
  font:inherit; min-height:var(--tree-target); padding-block:3px;
  line-height:1.35; border-left:0; color:inherit;
}
.tree-nav [data-tree-section] > button.w-full { padding-left:27px }
.tree-nav [data-patch-name] > .font-mono { font-family:inherit }
.tree-nav [data-testid="geometry-source-node"] { background:transparent; border:0 }
.tree-nav .tree-section-title { text-align:left }
.tree-nav [data-testid="geometry-source-node"] button { color:inherit; font-size:12px }
.tree-nav .tree-section:has([aria-current="page"],.surface-list[data-focused=true]) {
  color:#182638; background:var(--tree-paper); padding-bottom:2px;
}
.tree-nav .tree-section:has([aria-current="page"],.surface-list[data-focused=true]) .tree-group-header {
  color:var(--tree-path); font-weight:650;
}
.tree-nav .tree-assisted { box-shadow:inset 3px 0 #087448 }
.tree-nav :is(.tree-add-button,.tree-group-header,[data-tree-section] button.w-full):is(:hover,:focus-visible),
.tree-nav .result-tree-row:is(:hover,:focus-within) { background:var(--tree-hover) }
.tree-nav :is(button,summary,[tabindex="0"]):focus-visible, [data-tree-add-menu] button:focus-visible {
  outline:2px solid #255ed9; outline-offset:-2px;
}
.tree-nav [data-tree-section] :is(button.w-full,[data-patch-name]:not([data-region]))[aria-current=page],
.tree-nav .result-tree-row:has([aria-current=page]) {
  background:var(--tree-selected); color:var(--tree-path); font-weight:600;
}
.tree-nav [data-tree-section] [aria-current=page] .field-summary,
.tree-nav .result-tree-row:has([aria-current=page]) button { color:inherit }
.tree-nav .result-tree-row:has([aria-current=page]) .result-row-label { background:transparent; font-weight:600 }
.tree-nav [aria-current=page]:not(.tree-group-header):focus-visible { outline-color:var(--tree-path); outline-offset:-3px }
@container simulation-tree (max-width:225px) {
  .tree-nav > header { gap:4px; padding-inline:4px }
  .tree-nav .tree-group-header { gap:3px }
  .tree-nav .tree-group-header > span.w-3 { flex-basis:15px }
  .tree-nav [data-tree-section] > button.w-full { padding-left:17px }
  .tree-nav .tree-section-title { font-size:12px }
}
@media (pointer:coarse) {
  .tree-nav { --tree-target:44px; --tree-heading:48px; --tree-key:44px }
}
.tree-status{display:inline-flex;align-items:center;justify-content:center;flex:none;margin-left:auto;width:20px;color:#64748b}
.tree-status--complete{color:#087448}.tree-status--stale,.tree-status--warning{color:#925900}.tree-status--conflict{color:#b4233b}.tree-status--running{color:#225bd0}
.mesh-group-header>.tree-group-header{padding-right:4px}
.mesh-group-header{container-type:inline-size}
.mesh-generate{display:inline-flex;align-items:center;gap:5px;flex:none;margin-right:8px;padding:3px 7px;min-height:25px;border:1px solid #2563eb;border-radius:3px;background:#fff;color:#1d4ed8;font-size:11px;font-weight:400}
.mesh-generate:hover:enabled{background:#eff6ff}.mesh-generate:disabled{border-color:#cbd5e1;color:#64748b;background:#f8fafc;opacity:.65}
.mesh-generate-icon{display:inline-flex;position:relative;width:17px;height:16px;align-items:center}
.mesh-generate-icon>:last-child{position:absolute;right:0;bottom:0;background:#fff;border-radius:50%}
@container(max-width:220px){.mesh-group-header>.tree-group-header{gap:4px;padding-right:4px}.mesh-group-header .tree-section-icon{display:none}.mesh-group-header .tree-status{width:16px}.mesh-generate{gap:4px;margin-right:5px;padding-inline:5px}}
</style>

<style scoped>
.field-summary{font-size:11px;color:#425875;white-space:nowrap;max-width:57%;overflow:hidden;text-overflow:ellipsis}
.direction-suffix{direction:rtl;text-align:left;unicode-bidi:isolate}
.uncertain{opacity:.68}
@container (max-width:225px){.direction-suffix{unicode-bidi:normal}.direction-suffix + .uncertain{display:none}}
</style>
