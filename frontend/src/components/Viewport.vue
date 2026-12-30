<script setup>
import SettingsPage from './SettingsPage.vue'
import { uiText, labelById, formatCount } from '../i18n/index.js'
import { nextVisibleFrame } from '../utils/renderReadiness'
import ReferenceActions from './ReferenceActions.vue'
import { meshStatistics } from '../utils/meshStatistics'
import {samplingPreview} from '../utils/postProcessingObjects.js'
import { monitorLocation, selectedSavedMonitor } from '../utils/savedMonitor'
import ViewportSelectionModes from './ViewportSelectionModes.vue'
import { computed, nextTick, ref, shallowRef, watch, onMounted, onBeforeUnmount } from 'vue'
import axios from 'axios'
import { BarChart3, Eye, EyeOff, FileUp, Focus, FolderOpen, Grid3X3, LoaderCircle, Pencil, Plus, RotateCcw, ScanSearch, Settings2, Sparkles, X } from "@lucide/vue"
import { isVsCodeMode, postHostMessage } from "../lib/apiTransport"
import { sceneValidationMessage } from "../lib/sceneGeneration"

import { flowKey } from '../lib/externalFlow'
import { defineAsyncComponent, inject } from 'vue'
const KonvaAnnotator = defineAsyncComponent(() => import('./KonvaAnnotator.vue'))
import {domainBlocks,sectionPieces,sectionOutline} from '../utils/samplingPicking.js'
import SamplingPicker from './SamplingPicker.vue'
import BlockDomain from './BlockDomain.vue'
import BlockMeshStep from './BlockMeshStep.vue'
import { plannedDomain } from '../lib/blockDomain'
import { workflowMeshAvailable } from '../utils/caseScope'
import { setupText as tr } from '../utils/guidedSetup'
import ThreeViewport from './ThreeViewport.vue'
import StlPreviewCanvas from './StlPreviewCanvas.vue'
const BoundaryRegions = defineAsyncComponent(() => import('./BoundaryRegions.vue'))
import OrientationGizmo from './OrientationGizmo.vue'
import RegionalSurfaces from './RegionalSurfaces.vue'
import { useSurfaces } from '../lib/surfaceSelection'
import GeometryGroupPanel from './GeometryGroupPanel.vue'
import PoolFireTutorial from './PoolFireTutorial.vue'
import { patchColor } from '../utils/patchColors'
import { importedGeometryParameters } from '../utils/geometryParameterHints'
import { hasOnlyRegionalMeshes } from '../utils/propertiesGeometryModel.js'
import { scadParameterHint } from '../lib/scadParameterHints'
import { savedBoxPreviewModules } from '../utils/draftGeometryPreview'
import { getCachedPolyData, getGeometryMeshData, getMeshPreview, invalidateCaseAssets } from '../stores/caseAssets'
import { getNativeGeometryPreview } from '../lib/nativeGeometryPreview'
import { combinePatchSurfaces, declaredPatchSurface, meshPatchSurface } from '../utils/meshPatchSurface'
import { canonicalCasePath } from '../utils/caseScope'
import { ENGINEERING_MARKER_DEFAULTS, markerStyleStorageKey, normalizeMarkerStyles } from '../utils/engineeringMarkerStyle'
import {
  axisCameraState,
  fitCameraState,
  geometryPreviewBounds,
  interpolateCameraState,
  normalizeCameraState,
  workflowGeometryBounds,
} from '../utils/cameraViewState'
import {
  formatMeasurementValue,
  measurementSummary,
  normalizeMeasurementState,
  pointDistance,
  polylineLengths,
} from '../utils/geometryMeasurements'
import {
  buildGeometryTargets,
  selectionForTarget,
  showAllTargets,
  toggleTargetVisibility,
  visibilityForTargets,
} from '../utils/geometrySelection'
import {
  applyGeometryVisibilityCommand,
  buildGeometryBrowser,
  effectiveFaceVisibility,
  geometryCfdPatchGroups,
  geometryGroupAppearance,
  geometryPreviewColors,
  geometryGroupMembers,
  saveGeometryGroup,
  geometryVisibilitySummary,
  hasGeometryInspectionFaces,
  reconcileGeometryVisibility,
} from '../utils/geometryBrowser'

import { useVtkViewer } from '../lib/vtkViewer.js'

function retryScene() {
  if (props.currentNode?.startsWith('results_scene:')) emit('set-node', props.currentNode)
}
const VtkResultViewer = useVtkViewer('VtkResultViewer', () => import('./VtkResultViewer.vue'), import.meta.url, retryScene)
const VtkMeshViewer = useVtkViewer('VtkMeshViewer', () => import('./VtkMeshViewer.vue'), import.meta.url, retryScene)

const props = defineProps({
  workflow: { type: Object, required: true },
  active: { type: Boolean, default: true },
  highlightPatch: { type: String, default: '' },
  currentNode: { type: String, default: '' },
  meshGeneration: Object,
  configurationEditor: Object,
  nativeTrial: Array,
  hoverParam: { type: String, default: '' },
  pickable: { type: Boolean, default: true },
  caseLoading: { type: Boolean, default: false },
  caseGeneration: { type: Number, default: 0 },
  caseScopeKey: { type: String, default: '' },
  interaction: { type: Object, default: null },
  postProcessingPreview:{type:Object,default:null},
  engineeringMarkers: { type: Array, default: () => [] },
  engineeringVisibility: { type: Object, default: () => ({ hiddenIds: [], hiddenKinds: [] }) },
})
const emit = defineEmits([
  'sampling-visibility', 'managed-generate', 'mesh-environment',
  'update', 'pick-patch', 'annotation-task',
  'reset-workflow', 'set-node',
  'open-source', 'focus-param', 'load-case', 'home-load-case', 'home-import-cad',
  'external-guidance', 'geometry-ui-state', 'tutorial-draft', 'tutorial-focus', 'reference',
  'engineering-visibility', 'open-templates',
  'saved-input', 'edit-geometry-source',
])

const referenceParam = ref(props.hoverParam)
watch(() => props.hoverParam, value => { if (value) referenceParam.value = value })
watch(() => props.workflow.geometry?.case_path, () => { referenceParam.value = '' })
function onReference(request) {
  emit('reference', { ...request, casePath: props.workflow.geometry?.case_path })
}
function referenceGeometrySelection(target) {
  const hit = geometrySelectionContext.value
  if (!hit || hit.targetKind === 'empty') return
  const body = hit.targetKind === 'body'
  const id = body ? hit.bodyId : hit.patchId
  const node = body ? browserBody(id) : browserFace(id)
  onReference({ target, sourceElement: hit.element, reference: { kind: body ? 'body' : node ? 'face' : 'patch', id,
    label: node?.displayName || id, details: { body_id: hit.bodyId || null,
      selected_face_ids: [...selectedPatchIds.value], selection_mode: selectionMode.value } } })
  geometrySelectionContext.value = null
}
function referenceMeasurementTarget(target) {
  const hit = measurementContext.value
  if (!hit?.targetName) return
  onReference({ target, sourceElement: hit.element, reference: { kind: 'surface_sample', id: hit.targetName, label: hit.targetName,
    details: { point_m: hit.point, representation: hit.volumeRepresentation } } })
  measurementContext.value = null
}

const regionPreview = ref(null)
const regionEditor = ref(null)
const boundaryRegionsOpen = ref(false)
const boundaryRegionBodies = computed(() => (props.workflow.geometry?.params?.modules || []).filter(body => !body.faces?.length && !body.display_only && body.enabled !== false && !body.name?.startsWith('Visual_')))
watch(() => props.caseScopeKey, () => { boundaryRegionsOpen.value = false })
const viewerMode = ref('auto')   // 'auto' | 'geometry' | 'mesh' | 'results'
const sharedCamera = ref(null)
let pendingCameraState = null
let cameraSyncFrame = 0
let cameraAnimationFrame = 0
let meshLoadGeneration = 0
let geometryLoadController
let blockMeshGenerationSequence = 0
const patchLegendScale = ref(1)
const flow = inject(flowKey, null)
const regional = useSurfaces()
const FlowPreview = defineAsyncComponent(() => import('./FlowPreview.vue'))
const showPlan = computed(() => flow?.box && effectiveMode.value !== 'results' && (
  props.currentNode === 'external_flow' || flow.stale && (effectiveMode.value === 'mesh' ||
    props.currentNode.startsWith('bc_') && ['inlet','outlet','farfield',flow.body.body_id].includes(props.highlightPatch))))
watch(() => props.currentNode, node => {
  if (node.startsWith('bc_') && regional?.inventory.index.has(node.slice(3))) showBoundaryView()
  else if (node === 'external_flow' || flow?.box && flow.stale && node.startsWith('bc_')) showGeometry()
  else if (props.workflow.caseStatus?.boundary_review?.adapter === 'ventola-v1' && node.startsWith('mesh_')) showMesh()
})
const blockMeshGenerationState = ref('idle')
const blockMeshGenerationError = ref('')
const geometryPreviewRequired = ref(false)
const geometryDataMissing = ref(false)
const nativeMeshOverview = computed(() => ['native-mesh', 'imported-polyMesh', 'native-blockMesh'].includes(props.workflow.geometry?.params?.source))
const nativeColorMode = ref('uniform')
const NATIVE_SURFACE_COLOR = [0.36, 0.51, 0.63]
const nativeSurfaceColor = computed(() => nativeMeshOverview.value && nativeColorMode.value === 'uniform' ? NATIVE_SURFACE_COLOR : null)
const nativePreviewProgress = ref(null)
const nativePreviewBuilding = ref(false)
const nativePreviewFailed = ref(false)
const regionalMeshOnly = computed(() => hasOnlyRegionalMeshes(props.workflow))
const regionalMeshMessage = computed(() => uiText(props.workflow.caseStatus?.has_results
  ? 'geometry.regionalMeshResults' : 'geometry.regionalMeshOnly'))
const meshOnlySource = computed(() =>
  ['blockmesh', 'openfoam-blockmesh'].includes(props.workflow.geometry?.params?.source),
)
const blockPreview=ref(null), gridOverride=ref(null)
const domain=computed(()=>plannedDomain(props.workflow, props.configurationEditor?.boundaryContext, props.nativeTrial))
const managedBlock=computed(()=>['manual_box_v1','backward_step_v1'].includes(props.workflow.configurationDraft?.editor_origin))
const hasPolyMesh=computed(()=>workflowMeshAvailable(props.workflow))
const pendingThermalTemplate = computed(() => {
  const params = props.workflow.geometry?.params
  return params?.source === 'cht-two-layer' && params.topology === 'cht-two-layer-v1'
    && params.mesh_pending === true && props.workflow.caseStatus?.has_mesh === false && !hasPolyMesh.value
})
const draftBlock=computed(()=>managedBlock.value && props.configurationEditor?.boundaryContext?.dirty)
const oldBlock=computed(()=>hasPolyMesh.value && (props.workflow.geometry?.params?.mesh_pending ||
  props.workflow.geometry?.params?.mesh_freshness==='possibly-stale' ||
  ['stale','stale_or_pending'].includes(props.workflow.caseStatus?.mesh_synchronization)))
const showBlock=computed(()=>meshOnlySource.value && effectiveMode.value!=='results' &&
  (effectiveMode.value==='geometry' || !hasPolyMesh.value))
const gridVisible=computed(()=>gridOverride.value ?? (effectiveMode.value==='mesh' || props.currentNode==='mesh_controls'))
watch([()=>props.caseScopeKey,()=>props.currentNode,()=>viewerMode.value],()=>{gridOverride.value=null})
watch(()=>props.currentNode,node=>{
  if(!meshOnlySource.value)return
  if(node==='mesh_controls' || node==='geom_params')viewerMode.value='geometry'
  if(node==='mesh_overview')viewerMode.value='mesh'
})
const linkedCaseSyncPending = computed(() =>
  props.interaction?.binding
  && props.interaction?.saved?.case_path
  && canonicalCasePath(props.interaction.saved.case_path) === canonicalCasePath(props.workflow.geometry?.case_path)
  && props.interaction.status === 'pending',
)
const effectiveMode = computed(() => {
  if (viewerMode.value !== 'auto') {
    if (viewerMode.value==='geometry' && meshOnlySource.value && !managedBlock.value && !domain.value) return 'mesh'
    return viewerMode.value
  }
  if (props.currentNode === 'results_vtk') return 'results'
  if (meshOnlySource.value && !managedBlock.value && !domain.value) return 'mesh'
  if (props.currentNode?.startsWith('mesh_')) return 'mesh'
  return 'geometry'
})
const resultViewerOpened = ref(false)
const meshViewerOpened = ref(false)
const namedSceneMode=ref(false),namedSceneError=ref('')
let namedSceneSequence=0
watch(()=>props.currentNode,node=>{if(!node?.startsWith('results_scene:')){namedSceneMode.value=false;namedSceneError.value='';namedSceneSequence++}})
watch(()=>props.caseScopeKey,()=>{namedSceneMode.value=false;namedSceneError.value='';namedSceneSequence++},{flush:'sync'})
watch(() => [props.caseScopeKey, props.caseGeneration, effectiveMode.value], ([scope, generation, mode], [oldScope, oldGeneration] = []) => {
  const sameCase = scope === oldScope && generation === oldGeneration
  meshViewerOpened.value = mode === 'mesh' || (sameCase && meshViewerOpened.value)
  resultViewerOpened.value = mode === 'results' || (sameCase && resultViewerOpened.value)
}, { immediate: true })

function showGeometry() {
  viewerMode.value = 'geometry'
}

function showMesh() {
  viewerMode.value = 'mesh'
}

function showBoundaryView() {
  if (isFreeformPreview.value && (!regional.mapped || effectiveMode.value === 'geometry')) showGeometry()
  else if (regional.mapped) showMesh()
}

function showWorkspaceStage(cell) {
  if (cell === 'Results' || cell === 'Results view') {
    void showPostProcessing('results')
  } else if (cell === 'Mesh' || cell === 'Geometry') {
    viewerMode.value = cell === 'Mesh' ? 'mesh' : 'geometry'
  }
}

const annotatorOpen = ref(false)
const screenshot = ref('')
const annotatorViewMode = ref('geometry')
const annotationViewContext = ref({})
const annotationScope = ref(null)
const annotationPreset = ref({ text: '', tool: 'pencil' })
const annotationCaptureBusy = ref(false)
const annotationCaptureError = ref('')
const measurementMenuOpen = ref(false)
const measurementMode = ref('')
const measurementPoints = ref([])
const measurementError = ref('')
const selectedMeasurement = ref('')
const measurementContext = ref(null)
const geometryStage = ref(null)
const viewportStage = ref(null)
let lastFit = null
const selectionMenuOpen = ref(false)
const selectionMode = ref('pointer')
const geometrySelection = ref(null)
const geometrySelectionContext = ref(null)
const geometrySelectionContextMenu = ref(null)
const geometryPatchPanelOpen = ref(false)
const engineeringPanelOpen = ref(false)
const displayMenu = ref(null)
const displayMenuOpen = ref(false)

const hiddenGeometryBodyIds = ref([])
const hiddenGeometrySourceIds = ref([])
const isolatedGeometryBodyId = ref('')
const hiddenDisplayGroupIds = ref([])
const isolatedDisplayGroupId = ref('')
const openEnclosure = ref(false)
const geometryClip = ref({ enabled: false, axis: 'x', keep: 'negative', position: 0 })
const namedGroupEditor = ref(null)
const namedGroupError = ref('')
const namedGroupSearch = ref('')
const cadInspectTarget = ref(null)

const selectionModeMeta = computed(() => ({
  pointer: { icon: '↖', label: 'Pointer', title: 'Pointer / Navigation' },
  face: { icon: '▱', label: 'Face', title: 'Select Face / Patch' },
  body: { icon: '⬡', label: 'Body', title: 'Select Body' },
}[selectionMode.value]))

// A completed native run can share its reviewed input geometry. Its VTK
// results still have their own source identity and cannot be substituted.
const samplingPick=shallowRef(null), samplingCandidate=ref(null)
const samplingDisplay=computed(()=>{
  const payload=samplingPick.value && samplingCandidate.value ?
    {...props.postProcessingPreview,location:samplingCandidate.value,visible:true,draft:true,spatialIssue:''} : props.postProcessingPreview
  const location=payload?.location
  if (location?.kind!=='plane' || payload.visible===false || showBlock.value) return payload
  const blocks=domain.value && !draftBlock.value ? domainBlocks(domain.value) : props.workflow.caseStatus?.boundary_review?.blocks
  if (!blocks?.length) return payload
  const pieces=sectionPieces(location,blocks)
  return {...payload,location:{...location,sectionPieces:pieces,sectionOutline:sectionOutline(pieces)}}
})
const samplingReference=computed(()=>samplingPreview(samplingDisplay.value,props.workflow.geometry?.case_path,
  samplingDisplay.value?.sameInputs ? samplingDisplay.value.location?.source_id : 'case'))
function closeSamplingPick(){
  samplingCandidate.value=null
  samplingPick.value=null
}
function readSamplingFrame(){
  if (showPlan.value || !props.active || props.caseLoading) return null
  if (!showBlock.value && effectiveMode.value==='mesh' && oldBlock.value)
    return {error:tr('This mesh is outdated. Review Geometry first.','网格已过期，请先核对几何。')}
  const viewer=showBlock.value?blockPreview.value:activeAnnotationViewer()
  const frame=viewer?.samplingFrame?.()
  if (!frame) return null
  const params=props.workflow.geometry?.params || {}
  if (frame.mode==='domain' && draftBlock.value) return {error:tr('Review unsaved domain dimensions first.','请先核对尚未保存的计算域尺寸。')}
  frame.blocks ??= domain.value && !draftBlock.value ? domainBlocks(domain.value) : props.workflow.caseStatus?.boundary_review?.blocks || []
  frame.revision={geometry:params.studio_revision || params.cad_revision_id,mesh:params.mesh_fingerprint,inputs:props.workflow.pluginRevision}
  frame.selection={body:selectedBodyId.value,patches:selectedPatchIds.value.slice(0,8)}
  return frame
}
watch([()=>props.caseScopeKey,()=>props.caseGeneration,()=>props.currentNode,effectiveMode],closeSamplingPick,{flush:'sync'})
async function showPostProcessing(mode,pick){
  closeSamplingPick()
  if (mode==='results') viewerMode.value='results'
  else if (effectiveMode.value!=='mesh' || !hasPolyMesh.value) viewerMode.value='geometry'
  await nextTick()
  if (pick && pick.current()) samplingPick.value=pick
}
const selectedPatchIds = computed(() => geometrySelection.value?.patchIds || [])
const savedMonitorLocation = computed(() => monitorLocation(
  selectedSavedMonitor(props.workflow, props.currentNode),
  props.workflow.caseStatus?.mesh_boundary_patches || [],
))
const selectedBodyId = computed(() => geometrySelection.value?.kind === 'body'
  ? geometrySelection.value.bodyId
  : '')
const mappedBoundaryFaces = computed(() => {
  const params = props.workflow.geometry?.params
  if (!props.highlightPatch || params?.mesh_pending || params?.mesh_freshness === 'possibly-stale' ||
      ['stale', 'stale_or_pending'].includes(props.workflow.caseStatus?.mesh_synchronization)) return []
  const ids = params?.rotor37_faces?.[props.highlightPatch]
  return Array.isArray(ids) && ids.every(id => targetForPatch(id)) ? ids : []
})
const viewerHighlightPatchIds = computed(() => samplingReference.value.location?.kind==='patch' ? samplingReference.value.location.patches : savedMonitorLocation.value.kind === 'patch'
  ? [savedMonitorLocation.value.patch]
  : selectedPatchIds.value.length ? selectedPatchIds.value
  : mappedBoundaryFaces.value.length ? mappedBoundaryFaces.value
  : (props.highlightPatch ? [props.highlightPatch] : []))
watch(() => props.currentNode, node => {
  if (node?.startsWith('bc_') && node !== 'bc_overview' && geometrySelection.value) clearGeometrySelection()
})

function chooseSelectionMode(mode) {
  selectionMode.value = mode
  selectionMenuOpen.value = false
  geometrySelectionContext.value = null
  measurementMode.value = ''
  measurementPoints.value = []
  measurementContext.value = null
  if (mode === 'pointer') clearGeometrySelection()
}

function chooseContextSelectionMode(mode) {
  const context = geometrySelectionContext.value
  chooseSelectionMode(mode)
  if (context?.patchId && mode !== 'pointer') {
    const target = targetForPatch(context.patchId) || context
    geometrySelection.value = selectionForTarget(target, mode)
  }
  geometrySelectionContext.value = null
}

function clearGeometrySelection() {
  geometrySelection.value = null
  geometrySelectionContext.value = null
}

function onCadSelection(event) {
  if (!canInspectGeometryHierarchy.value) return
  const detail = event.detail || {}
  const ids = [...new Set(detail.ids || [])]
  if (!ids.length) return
  if (detail.kind === 'body') {
    const targets = geometryTargets.value.filter(target => ids.includes(target.bodyId))
    if (!targets.length) return
    selectionMode.value = 'body'
    geometrySelection.value = {
      kind: 'body',
      patchId: targets[0].patchId,
      bodyId: targets.length === 1 ? targets[0].bodyId : '',
      patchIds: [...new Set(targets.map(target => target.patchId))],
    }
    return
  }
  const valid = geometryTargets.value.filter(target => ids.includes(target.patchId))
  if (!valid.length) return
  selectionMode.value = 'face'
  const existing = detail.replace === false && geometrySelection.value?.kind === 'face'
    ? geometrySelection.value.patchIds
    : []
  geometrySelection.value = {
    kind: 'face',
    patchId: valid[0].patchId,
    bodyId: valid[0].bodyId,
    patchIds: [...new Set([...existing, ...valid.map(target => target.patchId)])],
  }
}

function onCadVisibility(event) {
  if (!canInspectGeometryHierarchy.value) return
  const detail = event.detail || {}
  for (const entityId of new Set(detail.entity_ids || [])) {
    applyGeometryTreeCommand({
      type: 'toggle-body', bodyId: entityId, visible: detail.visible !== false,
    })
  }
}

const measurementState = computed(() => normalizeMeasurementState(props.workflow.measurements))
const measurementItems = computed(() => measurementState.value.items)
const measurementUnit = computed(() => measurementState.value.unit)
const measurementItemsForViewer = computed(() => {
  if (!measurementPoints.value.length) return measurementItems.value
  if (measurementMode.value === 'distance') {
    return [...measurementItems.value, {
      id: '__draft__', type: 'point', label: 'First point',
      points: measurementPoints.value, visible: true,
    }]
  }
  if (measurementMode.value === 'polyline') {
    const calculated = polylineLengths(measurementPoints.value)
    return [...measurementItems.value, {
      id: '__draft__', type: 'polyline', label: 'Polyline in progress',
      points: calculated.points, segments: calculated.segments, total: calculated.total,
      visible: true,
    }]
  }
  return measurementItems.value
})

function measurementId() {
  return `measurement-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`
}

function saveMeasurements(items = measurementItems.value, unit = measurementUnit.value) {
  emit('update', {
    measurements: { schema_version: 1, unit, items: JSON.parse(JSON.stringify(items)) },
  })
}

function addMeasurement(item) {
  const next = { visible: true, pinned: false, ...item, id: item.id || measurementId() }
  saveMeasurements([...measurementItems.value, next])
  selectedMeasurement.value = next.id
  measurementError.value = ''
}

function chooseMeasurementMode(mode) {
  selectionMode.value = 'pointer'
  clearGeometrySelection()
  measurementMode.value = measurementMode.value === mode ? '' : mode
  measurementPoints.value = []
  measurementError.value = ''
  measurementContext.value = null
  measurementMenuOpen.value = false
  selectionMenuOpen.value = false
}

function finishPolyline() {
  if (measurementPoints.value.length < 2) {
    measurementError.value = 'Add at least two points before finishing the polyline.'
    return
  }
  const calculated = polylineLengths(measurementPoints.value)
  addMeasurement({
    type: 'polyline',
    points: calculated.points,
    segments: calculated.segments,
    total: calculated.total,
  })
  measurementPoints.value = []
}

function applyMeasurementResult(kind, result, detail = 1) {
  measurementContext.value = null
  if (!result?.supported) {
    measurementError.value = result?.reason || 'The selected geometry cannot be measured in this mode.'
    return
  }
  if (kind === 'distance' || kind === 'point') {
    if (!measurementPoints.value.length) {
      measurementPoints.value = [result.point]
      measurementError.value = 'First point set. Select the second point.'
      measurementMode.value = 'distance'
      return
    }
    const calculated = pointDistance(measurementPoints.value[0], result.point)
    addMeasurement({
      type: 'distance',
      points: [calculated.first, calculated.second],
      distance: calculated.distance,
      delta: calculated.delta,
      first: calculated.first,
      second: calculated.second,
    })
    measurementPoints.value = []
    return
  }
  if (kind === 'polyline') {
    if (detail >= 2) {
      finishPolyline()
      return
    }
    const previous = measurementPoints.value.at(-1)
    if (!previous || pointDistance(previous, result.point).distance > 1e-10) {
      measurementPoints.value = [...measurementPoints.value, result.point]
    }
    measurementError.value = `${measurementPoints.value.length} point${measurementPoints.value.length === 1 ? '' : 's'} · double-click or use Finish.`
    return
  }
  if (kind === 'edge') {
    addMeasurement({
      type: 'edge', points: result.points, length: result.length,
      semantics: result.semantics, targetName: result.targetName,
    })
    return
  }
  if (kind === 'triangle-area') {
    addMeasurement({
      type: 'triangle-area', area: result.area, point: result.point,
      points: [result.point], targetName: result.targetName,
    })
    return
  }
  if (kind === 'patch-area') {
    addMeasurement({
      type: 'patch-area', area: result.area, point: result.point,
      points: [result.point], targetName: result.targetName, targetKind: result.targetKind,
      centroid: result.centroid, normal: result.normal,
    })
    return
  }
  if (kind === 'body') {
    addMeasurement({
      type: 'body', point: result.point, points: [result.point],
      targetName: result.targetName, volume: result.analysis.volume,
      surfaceArea: result.analysis.surfaceArea,
      centroid: result.analysis.volumeCentroid,
      bounds: result.analysis.bounds,
      topology: result.analysis.topology,
    })
    return
  }
  if (kind === 'bbox') {
    addMeasurement({
      type: 'bbox', point: result.point, targetName: result.targetName,
      bounds: result.bounds, size: result.bounds.size, centroid: result.bounds.centroid,
    })
  }
}

function onMeasurementHit(payload) {
  applyMeasurementResult(payload.kind, payload.result, payload.detail)
}

function onMeasurementContext(payload) {
  const rect = geometryStage.value?.getBoundingClientRect()
  if (!rect) return
  measurementContext.value = {
    ...payload, element: geometryStage.value,
    x: Math.max(8, Math.min(rect.width - 230, payload.clientX - rect.left)),
    y: Math.max(8, Math.min(rect.height - 300, payload.clientY - rect.top)),
  }
}

function applyContextMeasurement(kind) {
  const context = measurementContext.value
  if (!context) return
  if (kind === 'point') {
    applyMeasurementResult('point', { supported: true, point: context.point })
    return
  }
  const result = threeRef.value?.measureAtClient?.(context.clientX, context.clientY, kind)
  applyMeasurementResult(kind, result)
}

function updateMeasurement(id, patch) {
  saveMeasurements(measurementItems.value.map(item => item.id === id ? { ...item, ...patch } : item))
}

function deleteMeasurement(id) {
  saveMeasurements(measurementItems.value.filter(item => item.id !== id))
  if (selectedMeasurement.value === id) selectedMeasurement.value = ''
}

function clearMeasurements() {
  saveMeasurements([])
  selectedMeasurement.value = ''
  measurementPoints.value = []
  measurementError.value = ''
}

async function copyMeasurement(item) {
  const detail = item.type === 'distance'
    ? `${measurementSummary(item, measurementUnit.value)}; Δ=(${item.delta.map(value => formatMeasurementValue(value, 1, measurementUnit.value)).join(', ')}); P1=(${item.first.map(value => formatMeasurementValue(value, 1, measurementUnit.value)).join(', ')}); P2=(${item.second.map(value => formatMeasurementValue(value, 1, measurementUnit.value)).join(', ')})`
    : measurementSummary(item, measurementUnit.value)
  try {
    await navigator.clipboard.writeText(detail)
    measurementError.value = 'Measurement copied.'
  } catch {
    measurementError.value = 'Clipboard access is unavailable in this browser context.'
  }
}

function setMeasurementUnit(unit) {
  saveMeasurements(measurementItems.value, unit)
}

function activeAnnotationViewer(mode = effectiveMode.value) {
  if (mode === 'mesh') return meshRef.value
  if (mode === 'results') return resultRef.value
  return threeRef.value
}

async function captureCodexContext(includeImage = true) {
  const casePath = props.workflow.geometry?.case_path
  const mode = effectiveMode.value
  const viewer = activeAnnotationViewer(mode)
  if (includeImage && !viewer?.captureScreenshot) throw new Error('The viewport is not ready; saved Case access is still available.')
  const image = includeImage ? await Promise.resolve(viewer.captureScreenshot()) : null
  if (casePath !== props.workflow.geometry?.case_path || mode !== effectiveMode.value) throw new Error('The viewport changed while capturing. Please retry.')
  if (includeImage && !image) throw new Error('The viewport returned no screenshot.')
  return { image_data_url: image, view: { mode, selection_mode: selectionMode.value,
    selected_body_id: selectedBodyId.value, selected_face_ids: [...selectedPatchIds.value],
    annotation_context: viewer?.getAnnotationContext?.() || null } }
}

async function captureDocumentFigures(spec) {
  const scope = props.caseScopeKey, path = props.workflow.geometry?.case_path
  if (spec.casePath !== path) throw new Error('Open this Case in the workspace before capturing its figures.')
  const viewer = spec.source === 'mesh' ? meshRef.value : threeRef.value
  if (!viewer?.captureDocumentFigures) throw new Error(`Open the ${spec.source === 'mesh' ? 'Mesh' : 'Geometry'} view and wait for its surfaces to load, then retry.`)
  const figures = await viewer.captureDocumentFigures(spec)
  if (scope !== props.caseScopeKey || path !== props.workflow.geometry?.case_path) throw new Error('The Case changed during capture; no figures were saved.')
  return figures
}

async function openAnnotator(preset = {}) {
  if (annotationCaptureBusy.value) return
  const casePath = props.workflow.geometry?.case_path
  if (preset.casePath && preset.casePath !== casePath) return
  const mode = effectiveMode.value
  const scopeKey = props.caseScopeKey
  annotationCaptureBusy.value = true
  annotationCaptureError.value = ''
  error.value = ''
  try {
    // Vue's async viewer can still be mounting after Case metadata is visible.
    let viewer = activeAnnotationViewer(mode)
    for (let attempt = 0; attempt < 100 && !viewer?.captureScreenshot; attempt++) {
      await new Promise(resolve => setTimeout(resolve, 100))
      if (props.workflow.geometry?.case_path !== casePath || props.caseScopeKey !== scopeKey || effectiveMode.value !== mode) return
      viewer = activeAnnotationViewer(mode)
    }
    if (!viewer?.captureScreenshot) throw new Error(`The ${mode} viewport is not ready for Screenshot + AI.`)
    const captured = await Promise.resolve(viewer.captureScreenshot())
    if (props.workflow.geometry?.case_path !== casePath || props.caseScopeKey !== scopeKey || effectiveMode.value !== mode) return
    if (!captured) throw new Error('The viewport returned an empty screenshot.')
    annotatorViewMode.value = mode
    annotationViewContext.value = viewer.getAnnotationContext?.() || {}
    annotationScope.value = {
      casePath, scopeKey, mode,
      camera: JSON.parse(JSON.stringify(sharedCamera.value)),
      geometryContext: JSON.parse(JSON.stringify({ ...annotationGeometryContext.value, input_revision: props.workflow.pluginRevision || null })),
      viewerContext: JSON.stringify(annotationViewContext.value),
    }
    screenshot.value = captured
    annotationPreset.value = { text: typeof preset.text === 'string' ? preset.text : '', tool: preset.tool || 'pencil' }
    annotatorOpen.value = true
  } catch (captureError) {
    annotationCaptureError.value = pickError(captureError)
    error.value = annotationCaptureError.value
  } finally {
    annotationCaptureBusy.value = false
  }
}
function resolveAnnotationMarks(marks) {
  const captured = annotationScope.value
  const viewer = activeAnnotationViewer(annotatorViewMode.value)
  if (!captured || props.caseScopeKey !== captured.scopeKey || effectiveMode.value !== captured.mode
      || JSON.stringify(sharedCamera.value) !== JSON.stringify(captured.camera)
      || JSON.stringify(viewer?.getAnnotationContext?.() || {}) !== captured.viewerContext) {
    return marks.map(mark => ({ ...mark, unresolved_reason: 'view_changed_since_capture' }))
  }
  return activeAnnotationViewer(annotatorViewMode.value)?.resolveAnnotationMarks?.(marks) || marks
}
function onAnnotationSubmit(payload) {
  annotatorOpen.value = false
  if (payload.request?.case_path !== props.workflow.geometry?.case_path || annotationScope.value?.scopeKey !== props.caseScopeKey) return
  emit('annotation-task', payload)
}
watch(() => props.caseScopeKey, () => { annotatorOpen.value = false; annotationScope.value = null })

// ---------- 3-D mesh data (Three.js path) ----------------------------------

const busy = ref(false)
const error = ref('')
const meshData = shallowRef(null)
const geomVisibility = ref({})    // patch name -> boolean
const showIgnitionOverlay = ref(true)
const showSprinklerOverlay = ref(true)
const showProbeOverlay = ref(true)
const showCrossSectionOverlay = ref(true)
const showEngineeringLabels = ref(false)
const engineeringNotice = ref('')
const engineeringMarkerStyles = ref(normalizeMarkerStyles())
const engineeringStyleMenu = ref(null)
watch(() => props.caseScopeKey, caseKey => {
  engineeringStyleMenu.value = null
  const key = markerStyleStorageKey(caseKey)
  try { engineeringMarkerStyles.value = normalizeMarkerStyles(key ? JSON.parse(localStorage.getItem(key) || 'null') : null) }
  catch { engineeringMarkerStyles.value = normalizeMarkerStyles() }
}, { immediate: true })
function updateEngineeringMarkerStyle(kind, field, value) {
  engineeringMarkerStyles.value = normalizeMarkerStyles({
    ...engineeringMarkerStyles.value,
    [kind]: { ...engineeringMarkerStyles.value[kind], [field]: value },
  })
  const key = markerStyleStorageKey(props.caseScopeKey)
  try { if (key) localStorage.setItem(key, JSON.stringify(engineeringMarkerStyles.value)) } catch {}
}
function resetEngineeringMarkerStyle(kind) {
  for (const [field, value] of Object.entries(ENGINEERING_MARKER_DEFAULTS[kind])) updateEngineeringMarkerStyle(kind, field, value)
}
function openEngineeringStyleMenu(event, kind) {
  const anchor = event.currentTarget.closest('[data-testid="engineering-marker-controls"]')?.getBoundingClientRect()
  const width = Math.min(224, window.innerWidth - 16)
  let x = anchor ? anchor.right + 8 : event.clientX
  let y = event.clientY
  if (x + width > window.innerWidth - 8) x = anchor ? anchor.left - width - 8 : window.innerWidth - width - 8
  if (x < 8) {
    x = Math.max(8, Math.min(event.clientX, window.innerWidth - width - 8))
    if (anchor) y = anchor.bottom + 8
  }
  engineeringStyleMenu.value = {
    kind,
    x,
    y: Math.max(8, Math.min(y, window.innerHeight - 190)),
  }
}
function closeEngineeringStyleMenuOnOutsidePointer(event) {
  if (engineeringStyleMenu.value && !event.target?.closest?.('[data-engineering-style-menu]')) engineeringStyleMenu.value = null
}
function closeEngineeringStyleMenu() { engineeringStyleMenu.value = null }
const selectedEngineeringId = computed(() => props.currentNode.startsWith('draft_')
  ? props.currentNode.split(':').slice(1).join(':') : '')
const visibleEngineeringMarkers = computed(() => props.engineeringMarkers.filter(marker =>
  !props.engineeringVisibility.hiddenIds?.includes(marker.id)
  && !props.engineeringVisibility.hiddenKinds?.includes(marker.kind)))
const engineeringCounts = computed(() => ({
  sprinklers: props.engineeringMarkers.filter(marker => marker.kind === 'sprinklers'),
  ignitors: props.engineeringMarkers.filter(marker => marker.kind === 'ignitors'),
}))
function toggleEngineeringKind(kind) {
  emit('engineering-visibility', { kind, visible: props.engineeringVisibility.hiddenKinds?.includes(kind) })
}
function onEngineeringSelect(id) {
  const marker = props.engineeringMarkers.find(item => item.id === id)
  if (marker) emit('set-node', `draft_${marker.kind === 'sprinklers' ? 'sprinkler' : 'ignitor'}:${id}`)
}
async function focusEngineeringObject(id) {
  const marker = props.engineeringMarkers.find(item => item.id === id)
  if (!marker?.position) {
    engineeringNotice.value = 'Pending location: no saved position in metres.'
    return { status: 'unavailable', detail: engineeringNotice.value }
  }
  engineeringNotice.value = ''
  showGeometry()
  await nextTick()
  return threeRef.value?.focusEngineeringMarker?.(id)
    ? { status: 'ready' } : { status: 'unavailable', detail: 'Geometry view unavailable.' }
}
const visibleIcRegions = computed(() =>
  [
    ...(props.workflow.initial?.regions || []),
    ...(props.workflow.sources || []).filter(source =>
      source.enabled !== false && source.delivery_mode !== 'surface_patch'
    ).map(source => ({
      name: source.name,
      role: 'ignition',
      shape: source.shape || 'sphere',
      sphere_center: source.position,
      sphere_radius: source.radius,
      box_min: source.box_min,
      box_max: source.box_max,
    })),
  ].filter(region => region.role !== 'ignition' || showIgnitionOverlay.value),
)
const visibleSprinklers = computed(() => !props.workflow.configurationDraft && showSprinklerOverlay.value
  ? (props.workflow.suppression?.sprinklers || []).filter(head => head.enabled !== false)
  : [],
)
const visibleFuelInlets = computed(() => !props.workflow.configurationDraft && showIgnitionOverlay.value
  ? (props.workflow.sources || []).filter(source =>
      source.enabled !== false && source.delivery_mode === 'surface_patch'
    )
  : [],
)
const visibleProbes = computed(() => showProbeOverlay.value ? (props.workflow.monitors?.probes || []) : [])
const visibleCrossSections = computed(() => showCrossSectionOverlay.value
  ? (props.workflow.monitors?.cross_sections || [])
  : [],
)
const annotationGeometryContext = computed(() => {
  const geometry = props.workflow.geometry || {}
  const params = geometry.params || {}
  return {
    geometry: {
      source: params.source || '',
      source_file: params.source_file || '',
      blockmesh_summary: params.blockmesh_summary || {},
      dimensionality: params.dimensionality || {},
      domain: geometry.domain || [],
      stack: geometry.stack || [],
      patches: geometry.patches || [],
      preview_bounds: params.preview_bounds || null,
      geometry_parameters: params.geometry_parameters || [],
      modules: (params.modules || []).map(module => ({
        name: module.name,
        role: module.role,
        material: module.material,
        bbox_min: module.bbox_min,
        bbox_max: module.bbox_max,
      })),
    },
    existing_sprinklers: props.workflow.suppression?.sprinklers || [],
    existing_ignitors: props.workflow.sources || [],
    existing_initial_regions: props.workflow.initial?.regions || [],
    existing_probes: props.workflow.monitors?.probes || [],
    harness: params.harness || {},
    view: {
      mode: annotatorViewMode.value,
      ...annotationViewContext.value,
    },
  }
})
const isFreeformPreview = computed(() =>
  ['openscad', 'room_capture', 'freecad', 'hybrid_imported_cad_openscad', 'geometry-studio'].includes(props.workflow.geometry?.params?.source)
  && (props.workflow.geometry?.params?.modules?.length > 0 || draftBoxModules.value.length > 0),
)
const selectedBoundarySurface = shallowRef(null)
const boundarySurfaceNotice = ref('')
let boundarySurfaceGeneration = 0
const isFreeCadGeometry = computed(() => props.workflow.geometry?.params?.source === 'freecad')
const canInspectGeometryFaces = computed(() => hasGeometryInspectionFaces(props.workflow))
const canInspectGeometryHierarchy = computed(() => isFreeformPreview.value)
const geometryInspection = computed(() => props.workflow.geometry?.params?.geometry_inspection || {})
const cadPatchGroups = computed(() => geometryCfdPatchGroups(props.workflow))
const groupAppearance = computed(() => geometryGroupAppearance(props.workflow))
const appearanceOverride = ref('')
watch(() => props.caseScopeKey, () => { appearanceOverride.value = '' })
const hasSourceColors = computed(() => (props.workflow.geometry?.params?.modules || []).some(module => module.display_color || module.faces?.some(face => face.display_color)))
const geometryColorMode = computed({
  get: () => appearanceOverride.value || props.workflow.geometry?.params?.appearance_mode || 'groups',
  set: value => { appearanceOverride.value = value },
})
const geometryFaceColors = computed(() => geometryPreviewColors(props.workflow, geometryColorMode.value))
const contextFaceGroups = computed(() => groupAppearance.value.groups.filter(group =>
  geometrySelectionContext.value?.targetKind === 'body'
    ? group.entity_kind === 'body' && group.member_ids.includes(geometrySelectionContext.value.bodyId)
    : geometrySelectionContext.value?.targetKind === 'face' && group.entity_kind === 'face'
      && group.face_ids.includes(geometrySelectionContext.value.patchId)))
const groupFaceNames = computed(() => Object.fromEntries(geometryGroupMembers(props.workflow, 'face').map(member => [member.id, member.name])))
const groupBodyNames = computed(() => Object.fromEntries(geometryGroupMembers(props.workflow, 'body').map(member => [member.id, member.name])))
const groupMemberOptions = computed(() => geometryGroupMembers(props.workflow, namedGroupEditor.value?.entity_kind || 'face')
  .filter(member => `${member.name} ${member.bodyName || ''}`.toLowerCase().includes(namedGroupSearch.value.toLowerCase())))

function openNamedGroupEditor(kind, group = null, memberIds = null) {
  namedGroupError.value = ''
  namedGroupSearch.value = ''
  const selected = kind === 'body'
    ? geometrySelection.value?.bodyIds || (selectedBodyId.value ? [selectedBodyId.value] : [])
    : selectedPatchIds.value.filter(id => groupFaceNames.value[id])
  namedGroupEditor.value = { group_id: group?.group_id, entity_kind: kind,
    name: group?.name || '', member_ids: [...(group?.member_ids || memberIds || selected)] }
  geometrySelectionContext.value = null
  geometryPatchPanelOpen.value = true
}

function saveNamedGroup() {
  try {
    emit('update', { geometryGroups: saveGeometryGroup(props.workflow, namedGroupEditor.value) })
    namedGroupEditor.value = null
  } catch (error) { namedGroupError.value = error.message }
}

function deleteNamedGroup(group) {
  if (!window.confirm(`Delete group "${group.name}"? Geometry and boundary conditions will remain unchanged.`)) return
  emit('update', { geometryGroups: (props.workflow.geometryGroups || []).filter(item => item.group_id !== group.group_id) })
}
const cadPatchDiagnostics = computed(() => {
  if (isFreeCadGeometry.value) return props.workflow.geometry?.params?.cad_patch_diagnostics || {}
  const diagnostics = geometryInspection.value.diagnostics?.FluidDomain || geometryInspection.value.diagnostics || {}
  return {
    unassigned_face_ids: diagnostics.unclassified_face_ids || [],
    conflicts: [],
    unresolved_assignments: [
      ...(diagnostics.unresolved_selectors || []),
      ...(diagnostics.ambiguous_selectors || []),
    ],
  }
})
const isTutorialGeometryPreview = computed(() =>
  props.workflow.geometry?.params?.source === 'openfoam_tutorial'
  && props.workflow.geometry?.params?.mesh_pending === true,
)
const isBlockMeshCase = computed(() =>
  props.workflow.geometry?.params?.source === 'openfoam-blockmesh'
)

const regionalTargets = computed(() => {
  if (!regional?.available || !isFreeformPreview.value || effectiveMode.value !== 'geometry') return []
  if (regional.preview) return regional.preview
  const id = props.highlightPatch
  if (!regional.inventory.index.has(id)) return []
  return regional.shown.includes(id) ? regional.shown : [id]
})

async function regionalSurface(id, inventory, casePath) {
  const row = inventory.index.get(id)
  if (!row) return null
  if (inventory.source === 'plan') return declaredPatchSurface(props.workflow.caseStatus.boundary_review, row)
  const url = inventory.surfaces.get(id)?.static_url
  if (!casePath || !url || inventory.source !== 'mesh') return null
  const { polydata, stale } = await getCachedPolyData(`/api${url}`, casePath)
  if (stale || polydata?.getPolys()?.getNumberOfCells() !== row.mesh_face_count) return null
  return meshPatchSurface(polydata, id)
}

async function loadSelectedBoundarySurface({ patch: requestedPatch, freeform, mode, targets, inventory }) {
  const generation = ++boundarySurfaceGeneration
  selectedBoundarySurface.value = null
  boundarySurfaceNotice.value = ''
  if (targets.length) {
    const casePath = canonicalCasePath(props.workflow.geometry?.case_path)
    if (inventory.source === 'review') {
      boundarySurfaceNotice.value = tr('Surface mapping needs review. Check the regional mesh.', '边界面映射待核对，请检查分区网格。')
      return
    }
    try {
      const surfaces = await Promise.all(targets.map(id => regionalSurface(id, inventory, casePath)))
      if (generation !== boundarySurfaceGeneration) return
      selectedBoundarySurface.value = combinePatchSurfaces(surfaces, inventory.source)
      if (selectedBoundarySurface.value) return
    } catch {
      if (generation !== boundarySurfaceGeneration) return
    }
    boundarySurfaceNotice.value = tr('Could not locate the selected surface. Review the boundary source.', '未能定位所选面，请核对边界来源。')
    return
  }
  if (mappedBoundaryFaces.value.length || !requestedPatch || !freeform || mode !== 'geometry' || props.workflow.geometry?.params?.mesh_pending) return
  const casePath = canonicalCasePath(props.workflow.geometry?.case_path)
  const boundaryPatches = props.workflow.caseStatus?.mesh_boundary_patches
  const recorded = Array.isArray(boundaryPatches) && boundaryPatches.some(patch => patch.name === requestedPatch)
  if (!casePath || !recorded) {
    boundarySurfaceNotice.value = `No generated mesh surface is recorded for ${requestedPatch}.`
    return
  }
  boundarySurfaceNotice.value = `Locating ${requestedPatch} on the mesh boundary...`
  try {
    const preview = await getMeshPreview(casePath)
    if (generation !== boundarySurfaceGeneration || casePath !== canonicalCasePath(props.workflow.geometry?.case_path)) return
    const patch = preview.patches?.find(item => item.name === requestedPatch)
    if (!patch?.static_url || !patch.preview_points) throw new Error('No non-empty boundary preview is available')
    const { polydata, stale } = await getCachedPolyData(`/api${patch.static_url}`, casePath)
    if (generation !== boundarySurfaceGeneration || casePath !== canonicalCasePath(props.workflow.geometry?.case_path)) return
    if (stale) throw new Error('The boundary preview changed while loading')
    const surface = meshPatchSurface(polydata, requestedPatch)
    if (!surface) throw new Error('The boundary preview has no valid surface cells')
    selectedBoundarySurface.value = surface
    boundarySurfaceNotice.value = ''
  } catch {
    if (generation === boundarySurfaceGeneration) boundarySurfaceNotice.value = `Mesh surface for ${requestedPatch} could not be located in Geometry.`
  }
}

function onMeshPatchAction(payload) {
  if (!payload?.patch) return
  if (payload.action === 'boundary') {
    emit('set-node', `bc_${payload.patch}`)
    return
  }
  if (payload.action === 'parameters') {
    const patchParameter = {
      inlet: 'inlet_height',
      outlet: 'outlet_height',
      upperWall: 'overall_length',
      lowerWall: 'step_depth',
      frontAndBack: 'extrusion_thickness',
    }[payload.patch]
    emit('set-node', 'geom_params')
    if (patchParameter) emit('focus-param', patchParameter)
  }
}

async function refreshBlockMeshWorkflow(casePath = props.workflow.geometry?.case_path) {
  const { data } = await axios.post('/api/case/load', { case_path: casePath })
  if (canonicalCasePath(casePath) !== canonicalCasePath(props.workflow.geometry?.case_path)) return null
  emit('update', data.workflow_patch || {})
  return data
}

function openBlockMeshSource() {
  if (isVsCodeMode) {
    postHostMessage({ type: 'prepfoam:open-file', relativePath: 'system/blockMeshDict' })
    return
  }
  emit('open-source', {
    context: 'geometry',
    initialPath: 'system/blockMeshDict',
    title: 'Mesh › blockMeshDict',
  })
}

async function previewBlockMesh() {
  busy.value = true
  error.value = ''
  try {
    const { data } = await axios.post('/api/blockmesh/mesh-preview', {
      case_path: props.workflow.geometry?.case_path,
      force: false,
    }, { timeout: 300_000 })
    emit('update', {
      geometry: {
        ...props.workflow.geometry,
        params: {
          ...(props.workflow.geometry?.params || {}),
          temporary_mesh_preview: data,
          preview_mesh_stale: false,
        },
      },
    })
  } catch (e) {
    error.value = pickError(e)
  } finally {
    busy.value = false
  }
}

async function generateBlockMesh() {
  const requestedCase = canonicalCasePath(props.workflow.geometry?.case_path)
  if (!requestedCase || !isBlockMeshCase.value) return false
  if (blockMeshGenerationState.value === 'generating') return false
  const hasMesh = props.workflow.caseStatus?.has_mesh === true
  const message = hasMesh
    ? 'Replace constant/polyMesh? PrepFOAM will keep a recoverable backup and only swap after staging passes checkMesh.'
    : 'Generate constant/polyMesh in this case? Staging must pass blockMesh and checkMesh before installation.'
  if (!window.confirm(message)) return false
  const sequence = ++blockMeshGenerationSequence
  viewerMode.value = 'mesh'
  emit('set-node', 'mesh_overview')
  busy.value = true
  error.value = ''
  blockMeshGenerationState.value = 'generating'
  blockMeshGenerationError.value = ''
  try {
    await axios.post('/api/blockmesh/generate', {
      case_path: requestedCase,
      force: false,
      confirm: true,
    }, { timeout: 300_000 })
    if (
      sequence !== blockMeshGenerationSequence
      || requestedCase !== canonicalCasePath(props.workflow.geometry?.case_path)
    ) return false
    invalidateCaseAssets(requestedCase)
    await refreshBlockMeshWorkflow(requestedCase)
    if (
      sequence !== blockMeshGenerationSequence
      || requestedCase !== canonicalCasePath(props.workflow.geometry?.case_path)
    ) return false
    viewerMode.value = 'mesh'
    blockMeshGenerationState.value = 'succeeded'
    return true
  } catch (e) {
    if (
      sequence !== blockMeshGenerationSequence
      || requestedCase !== canonicalCasePath(props.workflow.geometry?.case_path)
    ) return false
    blockMeshGenerationError.value = pickError(e)
    blockMeshGenerationState.value = 'failed'
    return false
  } finally {
    if (sequence === blockMeshGenerationSequence) busy.value = false
  }
}
const draftBoxModules = computed(() => savedBoxPreviewModules(props.workflow))
watch(
  () => ({ generation: props.caseGeneration, scope: props.caseScopeKey,
    patch: props.highlightPatch, freeform: isFreeformPreview.value, mode: effectiveMode.value,
    targets: regionalTargets.value, inventory: regionalTargets.value.length ? regional.inventory : null,
    recorded: Array.isArray(props.workflow.caseStatus?.mesh_boundary_patches)
      ? props.workflow.caseStatus.mesh_boundary_patches.map(patch => patch.name).join('|') : '' }),
  loadSelectedBoundarySurface,
  { immediate: true },
)
const provisionalBoxPreview = computed(() => draftBoxModules.value.length > 0)
const freeformPreviewModules = computed(() => {
  const geom = props.workflow.geometry
  const caseName = geom?.case_path?.split('/').pop()
  const modules = geom?.params?.freecad_boolean_preview_modules?.length
    ? geom.params.freecad_boolean_preview_modules
    : geom?.params?.modules?.length ? geom.params.modules : draftBoxModules.value
  if (!geom || !caseName || !Array.isArray(modules)) return []
  return modules.map((m) => ({
    ...m,
    stl_url: m.stl_url || `/results/static/${caseName}/${m.name}.stl`,
  }))
})
const freeCadPreviewTransforms = computed(() => props.workflow.geometry?.params?.freecad_preview_transforms || {})
const freeformPreviewBounds = computed(() => geometryPreviewBounds(props.workflow.geometry, freeformPreviewModules.value))
const freeformDomainBounds = computed(() => {
  const geometry = props.workflow.geometry || {}
  const params = geometry.params || {}
  const stored = params.domain_bounds
  if (stored?.min?.length === 3 && stored?.max?.length === 3) {
    return { min: stored.min.map(Number), max: stored.max.map(Number) }
  }
  // Studio's legacy domain field contains body spans, not a declared CFD domain.
  if (params.source === 'geometry-studio') return { min: null, max: null }
  const preview = freeformPreviewBounds.value
  const domain = Array.isArray(geometry.domain) ? geometry.domain.map(Number) : []
  if (domain.length === 3 && domain.every(value => Number.isFinite(value) && value > 0)) {
    const centerX = (preview.min[0] + preview.max[0]) * 0.5
    const centerY = (preview.min[1] + preview.max[1]) * 0.5
    const zMin = preview.min[2] - Number(params.pad_z_bottom || 0)
    return {
      min: [centerX - domain[0] * 0.5, centerY - domain[1] * 0.5, zMin],
      max: [centerX + domain[0] * 0.5, centerY + domain[1] * 0.5, zMin + domain[2]],
    }
  }
  const padXY = Number(params.pad_xy || 0)
  return {
    min: [
      preview.min[0] - padXY,
      preview.min[1] - padXY,
      preview.min[2] - Number(params.pad_z_bottom || 0),
    ],
    max: [
      preview.max[0] + padXY,
      preview.max[1] + padXY,
      preview.max[2] + Number(params.pad_z_top || 0),
    ],
  }
})
const geometryPatchSources = computed(() => {
  const modules = [...freeformPreviewModules.value]
  if (canInspectGeometryFaces.value) {
    return modules.flatMap(module => module.faces?.length
      ? module.faces.map(face => ({
        name: face.face_id,
        patch_id: face.face_id,
        body_id: module.entity_id || module.body_id || module.name,
        color: geometryFaceColors.value[face.face_id] || patchColor(face.face_id),
        surface_type: face.surface_type,
      }))
      : [{
        name: module.name,
        patch_id: module.patch_id || module.name,
        body_id: module.entity_id || module.body_id || module.name,
        color: geometryFaceColors.value[module.patch_id || module.name] || module.color || patchColor(module.name),
      }])
  }
  if (!isFreeformPreview.value) return meshData.value?.patches || []
  if (!modules.some(module => module.name === 'Atmosphere_Open')) {
    modules.unshift({ name: 'Atmosphere_Open', role: 'Boundary', material: 'Atmosphere' })
  }
  return modules.map(module => ({
    name: module.name,
    patch_id: module.patch_id || module.name,
    body_id: module.body_id || module.name,
    color: geometryFaceColors.value[module.patch_id || module.name] || module.color || patchColor(module.name),
  }))
})
const geometryTargets = computed(() => buildGeometryTargets(
  geometryPatchSources.value,
  freeformPreviewModules.value,
))
const patchCounts = computed(() => geometryTargets.value)
const geometryBrowserSources = computed(() => buildGeometryBrowser(props.workflow))
const geometryVisibilityState = computed(() => ({
  faceVisibility: geomVisibility.value,
  hiddenBodyIds: hiddenGeometryBodyIds.value,
  hiddenSourceIds: hiddenGeometrySourceIds.value,
  isolatedBodyId: isolatedGeometryBodyId.value,
  hiddenDisplayGroupIds: hiddenDisplayGroupIds.value,
  isolatedDisplayGroupId: isolatedDisplayGroupId.value,
  openEnclosure: openEnclosure.value,
}))
const geometryVisibilityInfo = computed(() => geometryVisibilitySummary(
  geometryBrowserSources.value,
  geometryVisibilityState.value,
))
const effectiveGeomVisibility = computed(() => canInspectGeometryHierarchy.value
  ? { ...geomVisibility.value, ...effectiveFaceVisibility(geometryBrowserSources.value, geometryVisibilityState.value) }
  : geomVisibility.value)

const cadFaceBody = computed(() => Object.fromEntries(
  geometryBrowserSources.value.flatMap(source => source.bodies.flatMap(body => (
    body.faces.map(face => [face.stableId, body.stableId])
  ))),
))
const displayGroupStates = computed(() => geometryVisibilityInfo.value.displayGroupStates || {})
const geometryClipConfig = computed(() => ({
  enabled: geometryClip.value.enabled,
  axis: geometryClip.value.axis,
  keep: geometryClip.value.keep,
  position: Number(geometryClip.value.position),
}))
const geometryClipRange = computed(() => {
  const axis = { x: 0, y: 1, z: 2 }[geometryClip.value.axis]
  const min = Number(freeformPreviewBounds.value.min[axis])
  const max = Number(freeformPreviewBounds.value.max[axis])
  return { min, max, step: Math.max((max - min) / 100, 0.001) }
})

function currentHierarchyVisibility() {
  return {
    faceVisibility: geomVisibility.value,
    hiddenBodyIds: hiddenGeometryBodyIds.value,
    hiddenSourceIds: hiddenGeometrySourceIds.value,
    isolatedBodyId: isolatedGeometryBodyId.value,
    hiddenDisplayGroupIds: hiddenDisplayGroupIds.value,
    isolatedDisplayGroupId: isolatedDisplayGroupId.value,
    openEnclosure: openEnclosure.value,
  }
}

function setHierarchyVisibility(next) {
  geomVisibility.value = next.faceVisibility
  hiddenGeometryBodyIds.value = next.hiddenBodyIds
  hiddenGeometrySourceIds.value = next.hiddenSourceIds
  isolatedGeometryBodyId.value = next.isolatedBodyId
  hiddenDisplayGroupIds.value = next.hiddenDisplayGroupIds
  isolatedDisplayGroupId.value = next.isolatedDisplayGroupId
  openEnclosure.value = next.openEnclosure
}

function applyGeometryTreeCommand(command = {}) {
  if (!canInspectGeometryHierarchy.value) return
  if (command.type === 'select-display-group') {
    const group = groupAppearance.value.groups.find(item => item.group_id === command.groupId)
    if (!group?.face_ids?.length) return
    selectionMode.value = 'body'
    geometrySelection.value = { kind: 'body', bodyId: '', bodyIds: group.member_ids,
      patchId: group.face_ids[0], patchIds: group.face_ids }
    return
  }
  if (command.type === 'create-group') {
    openNamedGroupEditor(command.kind, null, [command.kind === 'body' ? command.bodyId : command.faceId])
    return
  }
  if (command.type === 'select') {
    if (command.kind === 'source') {
      const source = geometryBrowserSources.value.find(item => item.sourceId === command.sourceId)
      if (!source) return
      const bodyIds = source.bodies.map(body => body.stableId)
      const targets = geometryTargets.value.filter(target => bodyIds.includes(target.bodyId))
      if (!targets.length) return
      selectionMode.value = 'body'
      geometrySelection.value = { kind: 'body', bodyId: '', bodyIds,
        patchId: targets[0].patchId, patchIds: targets.map(target => target.patchId) }
    } else if (command.kind === 'body') {
      const targets = geometryTargets.value.filter(target => target.bodyId === command.bodyId)
      if (!targets.length) return
      selectionMode.value = 'body'
      geometrySelection.value = {
        kind: 'body', patchId: targets[0].patchId, bodyId: command.bodyId,
        patchIds: targets.map(target => target.patchId),
      }
    } else {
      const target = targetForPatch(command.faceId)
      if (!target) return
      selectionMode.value = 'face'
      geometrySelection.value = selectionForTarget(target, 'face')
    }
    return
  }
  const type = command.type?.replace(/^toggle-/, '')
  if (['face', 'body', 'source'].includes(type)) {
    setHierarchyVisibility(applyGeometryVisibilityCommand(
      currentHierarchyVisibility(), geometryBrowserSources.value,
      {
        type,
        faceId: command.faceId,
        bodyId: command.bodyId,
        sourceId: command.sourceId,
        visible: command.visible,
      },
    ))
    return
  }
  if (command.type === 'isolate') {
    setHierarchyVisibility(applyGeometryVisibilityCommand(
      currentHierarchyVisibility(), geometryBrowserSources.value,
      { type: 'isolate', bodyId: command.bodyId },
    ))
    return
  }
  if (command.type === 'toggle-display-group') {
    setHierarchyVisibility(applyGeometryVisibilityCommand(
      currentHierarchyVisibility(), geometryBrowserSources.value,
      { type: 'display-group', groupId: command.groupId, visible: command.visible },
    ))
    return
  }
  if (command.type === 'isolate-display-group') {
    setHierarchyVisibility(applyGeometryVisibilityCommand(
      currentHierarchyVisibility(), geometryBrowserSources.value,
      { type: 'isolate-display-group', groupId: command.groupId },
    ))
    return
  }
  if (command.type === 'open-enclosure') {
    setHierarchyVisibility(applyGeometryVisibilityCommand(
      currentHierarchyVisibility(), geometryBrowserSources.value,
      { type: 'open-enclosure', enabled: command.enabled },
    ))
    return
  }
  if (command.type === 'show-all') showAllGeomPatches()
}

function publishGeometryUiState() {
  emit('geometry-ui-state', {
    selection: geometrySelection.value ? { ...geometrySelection.value } : null,
    effectiveFaceVisibility: geometryVisibilityInfo.value.effectiveFaceVisibility,
    bodyStates: geometryVisibilityInfo.value.bodyStates,
    sourceStates: geometryVisibilityInfo.value.sourceStates,
    displayGroupStates: geometryVisibilityInfo.value.displayGroupStates,
    isolatedBodyId: isolatedGeometryBodyId.value,
    isolatedDisplayGroupId: isolatedDisplayGroupId.value,
    openEnclosure: openEnclosure.value,
  })
}

function targetForPatch(patchId) {
  return geometryTargets.value.find(target => target.patchId === patchId) || null
}

function highlightComponent(name) {
  const ids = props.workflow.geometry?.params?.rotor37_faces?.[name]
  if (Array.isArray(ids)) return highlightFaces(ids)
  const target = targetForPatch(name) || geometryTargets.value.find(item => item.bodyId === name)
  if (!target) return { status: 'failed', detail: 'The saved component has no selectable preview target.' }
  const body = target.bodyId === name
  const targets = body ? geometryTargets.value.filter(item => item.bodyId === name) : [target]
  if (!targets.some(item => effectiveGeomVisibility.value[item.patchId] !== false)) {
    return { status: 'failed', detail: 'The requested component is hidden. Show it before highlighting.' }
  }
  showGeometry()
  selectionMode.value = body ? 'body' : 'face'
  geometrySelection.value = selectionForTarget(target, selectionMode.value)
  geometrySelectionContext.value = null
  return { status: 'ready' }
}

function onGeometrySelect(payload) {
  if (!payload) {
    clearGeometrySelection()
    return
  }
  const target = targetForPatch(payload.patchId) || payload
  if (payload.toggle && selectionMode.value === 'face') {
    const selected = new Set(geometrySelection.value?.kind === 'face' ? geometrySelection.value.patchIds : [])
    if (selected.has(target.patchId)) selected.delete(target.patchId)
    else selected.add(target.patchId)
    geometrySelection.value = selected.size ? {
      kind: 'face',
      patchId: target.patchId,
      bodyId: target.bodyId,
      patchIds: [...selected],
    } : null
    return
  }
  geometrySelection.value = selectionForTarget(target, selectionMode.value)
}

function selectPatchFromLegend(target) {
  if (!target) return
  const mode = selectionMode.value === 'body' ? 'body' : 'face'
  if (selectionMode.value === 'pointer') selectionMode.value = 'face'
  geometrySelection.value = selectionForTarget(target, mode)
}

function selectCadPatchGroup(group) {
  const faceIds = (group.face_ids || []).filter(faceId => targetForPatch(faceId))
  if (!faceIds.length) return
  selectionMode.value = group.entity_kind === 'body' ? 'body' : 'face'
  geometrySelection.value = {
    kind: selectionMode.value, patchId: faceIds[0], bodyId: group.entity_kind === 'body' ? '' : cadFaceBody.value[faceIds[0]] || '', patchIds: faceIds,
    bodyIds: group.entity_kind === 'body' ? group.member_ids : [],
  }
}

function toggleDisplayGroup(group) {
  applyGeometryTreeCommand({
    type: 'toggle-display-group',
    groupId: group.group_id,
    visible: displayGroupStates.value[group.group_id] === 'hidden',
  })
}

function isolateDisplayGroup(group) {
  const active = isolatedDisplayGroupId.value === group.group_id
  if (active) {
    setHierarchyVisibility(applyGeometryVisibilityCommand(
      currentHierarchyVisibility(), geometryBrowserSources.value,
      { type: 'clear-display-group-isolate' },
    ))
    return
  }
  applyGeometryTreeCommand({ type: 'isolate-display-group', groupId: group.group_id })
}

function toggleOpenEnclosure() {
  applyGeometryTreeCommand({ type: 'open-enclosure', enabled: !openEnclosure.value })
}

function resetClipPosition() {
  const axis = { x: 0, y: 1, z: 2 }[geometryClip.value.axis]
  geometryClip.value.position = (
    Number(freeformPreviewBounds.value.min[axis]) + Number(freeformPreviewBounds.value.max[axis])
  ) / 2
}

function onGeometrySelectionContext(payload) {
  if (!payload) return
  const targetKind = payload.entityKind === 'body'
    ? 'body'
    : payload.bodyId && selectionMode.value === 'body'
    ? 'body'
    : payload.patchId ? 'face' : payload.bodyId ? 'body' : 'empty'
  if (targetKind === 'face') {
    const alreadySelected = geometrySelection.value?.kind === 'face'
      && geometrySelection.value.patchIds.includes(payload.patchId)
    if (!alreadySelected) {
      selectionMode.value = 'face'
      onGeometrySelect(payload)
    }
  } else if (targetKind === 'body') {
    const alreadySelected = geometrySelection.value?.kind === 'body'
      && (geometrySelection.value.bodyId === payload.bodyId || geometrySelection.value.bodyIds?.includes(payload.bodyId))
    if (!alreadySelected) applyGeometryTreeCommand({ type: 'select', kind: 'body', bodyId: payload.bodyId })
  }
  const rect = geometryStage.value?.getBoundingClientRect()
  if (!rect) return
  const patchId = payload.patchId || ''
  geometrySelectionContext.value = {
    ...payload, element: geometryStage.value,
    targetKind,
    patchId,
    assigned: Boolean(patchId) && (canInspectGeometryFaces.value
      ? cadPatchGroups.value.some(group => group.face_ids.includes(patchId))
      : (props.workflow.labels || []).some(label => label.patch === patchId)),
    x: Math.max(8, Math.min(rect.width - 252, payload.clientX - rect.left)),
    y: Math.max(8, Math.min(rect.height - 320, payload.clientY - rect.top)),
  }
}

function browserBody(bodyId) {
  return geometryBrowserSources.value.flatMap(source => source.bodies)
    .find(body => body.stableId === bodyId) || null
}

function browserFace(faceId) {
  return geometryBrowserSources.value.flatMap(source => source.bodies.flatMap(body => body.faces))
    .find(face => face.stableId === faceId) || null
}

function inspectCadContextTarget() {
  const context = geometrySelectionContext.value
  if (!context) return
  cadInspectTarget.value = context.targetKind === 'face'
    ? browserFace(context.patchId)
    : browserBody(context.bodyId)
}

async function runGeometryContextCommand(command, groupId) {
  const context = geometrySelectionContext.value
  if (!context) return
  if (command === 'create-group') {
    openNamedGroupEditor(context.targetKind)
    return
  } else if (command === 'hide-face' && context.patchId) {
    applyGeometryTreeCommand({ type: 'toggle-face', faceId: context.patchId, visible: false })
  } else if (command === 'hide-group' && contextFaceGroups.value.some(group => group.group_id === groupId)) {
    applyGeometryTreeCommand({ type: 'toggle-display-group', groupId, visible: false })
  } else if (command === 'hide-body' && context.bodyId) {
    applyGeometryTreeCommand({ type: 'toggle-body', bodyId: context.bodyId, visible: false })
  } else if (command === 'isolate' && context.bodyId) {
    applyGeometryTreeCommand({ type: 'isolate', bodyId: context.bodyId })
  } else if (command === 'show-all') {
    showAllGeomPatches()
  } else if (command === 'move-body' || command === 'rotate-body') {
    editSelectedInStudio()
    return
  } else if (command === 'assign') {
    openCadPatchEditor()
    return
  } else if (command === 'rename') {
    editSelectedInStudio()
  } else if (command === 'inspect') {
    inspectCadContextTarget()
  }
  geometrySelectionContext.value = null
}

function openBoundaryEditor(assign = false) {
  const context = geometrySelectionContext.value
  if (!context?.patchId) return
  if (assign && !context.assigned) {
    const target = targetForPatch(context.patchId)
    emit('update', {
      labels: [
        ...(props.workflow.labels || []),
        {
          patch: context.patchId,
          color: target?.color || [0.55, 0.55, 0.55],
          bc_type: '',
          role: '',
          confidence: 0,
          assignment_source: 'manual',
        },
      ],
    })
  }
  emit('set-node', `bc_${context.patchId}`)
  geometrySelectionContext.value = null
}

function editSelectedInStudio() {
  emit('edit-geometry-source', selectedBodyId.value || '')
  geometrySelectionContext.value = null
}
function openCadPatchEditor() { editSelectedInStudio() }

function toggleGeomPatch(name) {
  geomVisibility.value = toggleTargetVisibility(geomVisibility.value, name)
}

function showAllGeomPatches() {
  if (canInspectGeometryHierarchy.value) {
    setHierarchyVisibility(applyGeometryVisibilityCommand(
      currentHierarchyVisibility(), geometryBrowserSources.value, { type: 'show-all' },
    ))
  } else {
    geomVisibility.value = showAllTargets(geometryTargets.value)
  }
  geometryClip.value.enabled = false
}

function syncCamera(state) {
  if (!state?.position?.length || !state?.focalPoint?.length) return
  const distance = Math.hypot(
    ...state.position.map((value, index) => Number(value) - Number(state.focalPoint[index])),
  )
  if (!Number.isFinite(distance) || distance <= 1e-9) return
  pendingCameraState = normalizeCameraState(state)
  if (cameraSyncFrame) return
  cameraSyncFrame = requestAnimationFrame(() => {
    cameraSyncFrame = 0
    const next = pendingCameraState
    pendingCameraState = null
    if (next && !sameCameraState(sharedCamera.value, next)) sharedCamera.value = next
  })
}

function sameCameraState(a, b) {
  if (!a || !b || a.parallelProjection !== b.parallelProjection) return false
  const close = (x, y) => Math.abs(Number(x) - Number(y)) <= 1e-7 * Math.max(1, Math.abs(Number(x)), Math.abs(Number(y)))
  return ['position', 'focalPoint', 'viewUp'].every((key) =>
    a[key]?.length === b[key]?.length && a[key].every((value, index) => close(value, b[key][index])),
  ) && close(a.parallelScale, b.parallelScale) && close(a.viewAngle, b.viewAngle)
}

function clearPendingCameraSync() {
  if (cameraSyncFrame) cancelAnimationFrame(cameraSyncFrame)
  cameraSyncFrame = 0
  pendingCameraState = null
  if (cameraAnimationFrame) cancelAnimationFrame(cameraAnimationFrame)
  cameraAnimationFrame = 0
}

function initializeCaseCamera() {
  const bounds = workflowGeometryBounds(props.workflow.geometry)
  const width = viewportStage.value?.clientWidth || window.innerWidth
  const height = viewportStage.value?.clientHeight || window.innerHeight
  const fitted = fitCameraState(bounds, width / Math.max(height, 1))
  const dimensionality = props.workflow.geometry?.params?.dimensionality
  if (fitted && dimensionality?.dimensionality === 2 && dimensionality.empty_axis) {
    const axis = `+${String(dimensionality.empty_axis).toUpperCase()}`
    sharedCamera.value = { ...axisCameraState(fitted, axis), parallelProjection: true }
  } else {
    sharedCamera.value = fitted
  }
  lastFit = sharedCamera.value
}

// The geometry layer is hidden on Mesh and Results. Only refit untouched cameras.
watch(viewportStage, (stage, _, cleanup) => {
  if (!stage) return
  const observer = new ResizeObserver(() => {
    if (stage.clientWidth && stage.clientHeight && !pendingCameraState && !cameraAnimationFrame &&
        sameCameraState(sharedCamera.value, lastFit)) initializeCaseCamera()
  })
  observer.observe(stage)
  cleanup(() => observer.disconnect())
}, { flush:'post' })

function viewAlongAxis(axis) {
  if (!sharedCamera.value) initializeCaseCamera()
  const from = normalizeCameraState(sharedCamera.value)
  const to = axisCameraState(from, axis)
  if (!from || !to) return
  if (cameraAnimationFrame) cancelAnimationFrame(cameraAnimationFrame)
  const started = performance.now()
  const duration = 280
  const tick = (now) => {
    const raw = Math.min(1, (now - started) / duration)
    const eased = 1 - Math.pow(1 - raw, 3)
    sharedCamera.value = interpolateCameraState(from, to, eased)
    if (raw < 1) cameraAnimationFrame = requestAnimationFrame(tick)
    else cameraAnimationFrame = 0
  }
  cameraAnimationFrame = requestAnimationFrame(tick)
}

function resizePatchLegend(delta) {
  patchLegendScale.value = Math.min(1.6, Math.max(0.75, patchLegendScale.value + delta))
}

function geometrySwatch(patch) {
  const color = nativeSurfaceColor.value || patch.color
  return `rgb(${color.map(channel => (channel * 255) | 0).join(', ')})`
}

const threeRef = ref(null)
const meshRef = ref(null)
const resultRef = ref(null)

function cancelGeometryLoad() {
  meshLoadGeneration += 1
  geometryLoadController?.abort()
  geometryLoadController = undefined
  busy.value = false
}

async function loadMeshData(retry = false) {
  const requestedCase = canonicalCasePath(props.workflow.geometry?.case_path)
  if (!requestedCase || !props.active || effectiveMode.value !== 'geometry' || meshOnlySource.value) return
  if (pendingThermalTemplate.value) {
    geometryDataMissing.value = true
    return
  }
  if (isTutorialGeometryPreview.value) {
    meshData.value = tutorialPreviewMeshData()
    return
  }
  if (geometryLoadController) return
  const requestGeneration = ++meshLoadGeneration
  const controller = new AbortController()
  geometryLoadController = controller
  busy.value = true
  nativePreviewProgress.value = null
  nativePreviewBuilding.value = false
  nativePreviewFailed.value = false
  error.value = ''
  geometryPreviewRequired.value = false
  geometryDataMissing.value = false
  try {
    const data = nativeMeshOverview.value
      ? await getNativeGeometryPreview(requestedCase, controller.signal, {
        retry: retry === true,
        onBuilding(active) {
          if (geometryLoadController === controller) nativePreviewBuilding.value = active
        },
        onDownloadProgress({ loaded, total }) {
          if (geometryLoadController === controller && total > 0)
            nativePreviewProgress.value = Math.min(100, Math.floor(100 * loaded / total))
        },
      })
      : await getGeometryMeshData(requestedCase, 'smooth', controller.signal)
    if (
      requestGeneration !== meshLoadGeneration
      || requestedCase !== canonicalCasePath(props.workflow.geometry?.case_path)
    ) return
    meshData.value = data
  } catch (e) {
    if (requestGeneration !== meshLoadGeneration) return
    if (e.response?.data?.detail?.code === 'preview_required') geometryPreviewRequired.value = true
    else if (e.response?.data?.detail?.code === 'geometry_data_missing'
      || (nativeMeshOverview.value && e.response?.status === 404)) geometryDataMissing.value = true
    else if (nativeMeshOverview.value && e.response?.status === 422) {
      nativePreviewFailed.value = true
      geometryDataMissing.value = true
    }
    else error.value = pickError(e)
  } finally {
    if (requestGeneration === meshLoadGeneration) {
      geometryLoadController = undefined
      busy.value = false
    }
  }
}

watch(
  () => [props.caseGeneration, props.caseScopeKey, props.workflow.geometry?.case_path || ''],
  ([generation, scopeKey, casePath], previous = []) => {
    const [previousGeneration, previousScopeKey, previousCasePath = ''] = previous
    const caseIdentityUnchanged = previous.length > 0
      && generation === previousGeneration
      && scopeKey === previousScopeKey
      && canonicalCasePath(casePath) === canonicalCasePath(previousCasePath)
    if (caseIdentityUnchanged) return

    cancelGeometryLoad()
    blockMeshGenerationSequence += 1
    blockMeshGenerationState.value = 'idle'
    blockMeshGenerationError.value = ''
    geometryPreviewRequired.value = false
    geometryDataMissing.value = false
    viewerMode.value = 'auto'
    nativeColorMode.value = 'uniform'
    meshData.value = null
    geomVisibility.value = {}
    hiddenGeometryBodyIds.value = []
    hiddenGeometrySourceIds.value = []
    isolatedGeometryBodyId.value = ''
    hiddenDisplayGroupIds.value = []
    isolatedDisplayGroupId.value = ''
    openEnclosure.value = false
    geometryClip.value = { enabled: false, axis: 'x', keep: 'negative', position: 0 }
    namedGroupEditor.value = null
    cadInspectTarget.value = null
    selectionMode.value = 'pointer'
    selectionMenuOpen.value = false
    geometryPatchPanelOpen.value = false
    clearGeometrySelection()
    busy.value = false
    error.value = ''
    measurementMode.value = ''
    measurementPoints.value = []
    selectedMeasurement.value = ''
    measurementContext.value = null
    measurementError.value = ''
    clearPendingCameraSync()
    sharedCamera.value = null
    if (props.workflow.geometry?.case_path) initializeCaseCamera()
  },
  { immediate: true },
)

watch(
  [geometrySelection, geometryVisibilityInfo, () => props.workflow.geometry?.params?.cad_revision_id],
  publishGeometryUiState,
  { deep: true, immediate: true },
)

watch(
  () => geometryBrowserSources.value.map(source => [
    source.sourceId,
    ...(source.displayGroups || []).map(group => group.group_id),
    ...source.bodies.flatMap(body => [body.stableId, ...body.faces.map(face => face.stableId)]),
  ]).flat().join('|'),
  () => setHierarchyVisibility(reconcileGeometryVisibility(
    currentHierarchyVisibility(), geometryBrowserSources.value,
  )),
)

watch(
  () => [
    geometryClip.value.axis,
    freeformPreviewBounds.value.min.join(','),
    freeformPreviewBounds.value.max.join(','),
  ],
  resetClipPosition,
  { immediate: true },
)

watch(
  () => [
    props.workflow.geometry?.case_path || '',
    isFreeformPreview.value,
    isTutorialGeometryPreview.value,
    props.workflow.geometry?.domain?.join('|') || '',
    meshOnlySource.value,
    props.workflow.geometry?.params?.mesh_fingerprint,
    pendingThermalTemplate.value,
  ],
  ([v, isFreeform, isTutorialPreview, domainKey, meshOnly, meshFingerprint, pendingThermal], previous = []) => {
    const [previousPath = '', previousFreeform, previousTutorialPreview, previousDomainKey = '', previousMeshOnly, previousFingerprint, previousThermal] = previous
    const renderInputsUnchanged = previous.length > 0
      && canonicalCasePath(v) === canonicalCasePath(previousPath)
      && isFreeform === previousFreeform
      && isTutorialPreview === previousTutorialPreview
      && domainKey === previousDomainKey
      && meshOnly === previousMeshOnly && meshFingerprint === previousFingerprint && pendingThermal === previousThermal
    if (renderInputsUnchanged) return

    cancelGeometryLoad()
    meshData.value = null
    geometryDataMissing.value = false
    geomVisibility.value = {}
    if (v && (!sharedCamera.value || canonicalCasePath(v) !== canonicalCasePath(previousPath))) {
      initializeCaseCamera()
    }
    if (v && !isFreeform && !meshOnlySource.value) {
      void loadMeshData()
    }
  },
  { immediate: true },
)

// Geometry owns only the smooth/preview Three.js payload. Mesh and Results
// viewers fetch their own cached VTK payloads, so switching away from Geometry
// must not force the hidden Three.js scene to load heavy mesh-mode data.
watch([effectiveMode, () => props.active], ([mode, active]) => {
  if (mode !== 'geometry' || !active) cancelGeometryLoad()
  else if (!isFreeformPreview.value && !meshData.value) void loadMeshData()
})

function tutorialPreviewMeshData() {
  const geom = props.workflow.geometry || {}
  const [lx = 1, ly = 1, lz = 1] = geom.domain || [1, 1, 1]
  const key = geom.params?.template_key
  const planar = Math.min(lx, ly, lz) / Math.max(lx, ly, lz, 1e-6) <= 0.12
  const facesByPatch = key === 'icofoam_cavity'
    ? {
        movingWall: [quad('ymax', lx, ly, lz)],
        fixedWalls: [quad('xmin', lx, ly, lz), quad('xmax', lx, ly, lz), quad('ymin', lx, ly, lz)],
        frontAndBack: [quad('zmin', lx, ly, lz), quad('zmax', lx, ly, lz)],
      }
    : key === 'buoyant_cavity'
      ? {
          hot: [quad('ymax', lx, ly, lz)],
          cold: [quad('ymin', lx, ly, lz)],
          topAndBottom: [quad('zmin', lx, ly, lz), quad('zmax', lx, ly, lz)],
          frontAndBack: [quad('xmin', lx, ly, lz), quad('xmax', lx, ly, lz)],
        }
      : {
          xmin: [quad('xmin', lx, ly, lz)],
          xmax: [quad('xmax', lx, ly, lz)],
          ymin: [quad('ymin', lx, ly, lz)],
          ymax: [quad('ymax', lx, ly, lz)],
          zmin: [quad('zmin', lx, ly, lz)],
          zmax: [quad('zmax', lx, ly, lz)],
        }
  if (planar) {
    facesByPatch.internal = [quad('zmid', lx, ly, lz)]
  }
  const patches = Object.entries(facesByPatch).map(([name, quads], i) => patchFromQuads(name, quads, previewColor(name, i)))
  return {
    source: 'tutorial_preview',
    bounds: { min: [0, 0, 0], max: [lx, ly, lz] },
    n_nodes: 8,
    n_tets: 0,
    patches,
  }
}

function quad(face, lx, ly, lz) {
  const zMid = lz * 0.52
  const quads = {
    xmin: [[0, 0, 0], [0, 0, lz], [0, ly, lz], [0, ly, 0]],
    xmax: [[lx, 0, 0], [lx, ly, 0], [lx, ly, lz], [lx, 0, lz]],
    ymin: [[0, 0, 0], [lx, 0, 0], [lx, 0, lz], [0, 0, lz]],
    ymax: [[0, ly, 0], [0, ly, lz], [lx, ly, lz], [lx, ly, 0]],
    zmin: [[0, 0, 0], [0, ly, 0], [lx, ly, 0], [lx, 0, 0]],
    zmax: [[0, 0, lz], [lx, 0, lz], [lx, ly, lz], [0, ly, lz]],
    zmid: [[0, 0, zMid], [lx, 0, zMid], [lx, ly, zMid], [0, ly, zMid]],
  }
  return quads[face]
}

function patchFromQuads(name, quads, color) {
  const vertices = []
  const indices = []
  for (const pts of quads) {
    const base = vertices.length / 3
    vertices.push(...pts.flat())
    indices.push(base, base + 1, base + 2, base, base + 2, base + 3)
  }
  return { name, patch_id: name, body_id: name, color, vertices, indices }
}

function previewColor(name, i) {
  const colors = {
    movingWall: [0.78, 0.32, 0.15],
    fixedWalls: [0.62, 0.62, 0.62],
    frontAndBack: [0.55, 0.65, 0.75],
    topAndBottom: [0.60, 0.60, 0.60],
    hot: [0.90, 0.25, 0.18],
    cold: [0.20, 0.45, 0.90],
    internal: [0.82, 0.88, 0.94],
  }
  return colors[name] || [[0.55, 0.55, 0.55], [0.70, 0.55, 0.40], [0.40, 0.60, 0.70]][i % 3]
}

// Initialise visibility when mesh data arrives. The atmospheric envelope is
// visible in Geometry so the computational-domain extent is apparent; users
// can still hide it from the patch legend when inspecting internal objects.
watch(meshData, (m) => {
  if (!m?.patches) return
  const defaults = visibilityForTargets(buildGeometryTargets(m.patches), geomVisibility.value)
  geomVisibility.value = Object.fromEntries(Object.entries(defaults).map(([name, visible]) => [
    name,
    name === 'Ceiling' && !(name in geomVisibility.value) ? false : visible,
  ]))
})

function loadCaseThroughWorkspace(casePath) {
  return new Promise((resolve, reject) => emit('load-case', { casePath, resolve, reject }))
}

async function openPracticeCase(request) {
  try { await loadCaseThroughWorkspace(request.casePath); request.resolve() }
  catch (error) { request.reject(error) }
}

async function annotatePracticeStep(request) {
  if (request.casePath !== props.workflow.geometry?.case_path) return
  viewerMode.value = 'mesh'
  await nextTick()
  await openAnnotator(request)
}

const homeAiStarting = ref(false)
async function startAiFromHomepage() {
  if (homeAiStarting.value) return
  homeAiStarting.value = true
  try { emit('external-guidance') }
  finally { homeAiStarting.value = false }
}

// ---------- AI Freeform (OpenSCAD) draft session --------------------------

const previewFullscreen = ref(false)

const simulationScadParameterHint = computed(() => {
  if (props.workflow.geometry?.params?.source === 'hybrid_imported_cad_openscad') {
    return importedGeometryParameters(props.workflow.geometry)
      .find(item => item.name === referenceParam.value) || null
  }
  if (props.workflow.geometry?.params?.source !== 'openscad' || !referenceParam.value) return null
  const parameter = (props.workflow.geometry.params.geometry_parameters || [])
    .find(item => item.name === referenceParam.value)
  return scadParameterHint(parameter)
})

function invalidateCaseScope() {
  annotatorOpen.value = false
  screenshot.value = ''
  previewFullscreen.value = false
  cancelGeometryLoad()
}

function onPreviewKeydown(event) {
  if (!props.active) return
  if (namedGroupEditor.value) {
    if (event.key === 'Escape') namedGroupEditor.value = null
    return
  }
  const tag = event.target?.tagName?.toLowerCase()
  const editingText = tag === 'input' || tag === 'textarea' || event.target?.isContentEditable

  if (event.key === 'Escape') {
    engineeringStyleMenu.value = null

    if (previewFullscreen.value) previewFullscreen.value = false
    if (measurementContext.value) measurementContext.value = null
    if (geometrySelection.value || geometrySelectionContext.value) clearGeometrySelection()
    if (measurementMode.value || measurementPoints.value.length) {
      measurementMode.value = ''
      measurementPoints.value = []
      measurementError.value = ''
    }
  }
  if (!editingText && event.key === 'Delete' && selectedMeasurement.value) {
    event.preventDefault()
    deleteMeasurement(selectedMeasurement.value)
  }
}

function closeGeometryContextOnOutsidePointer(event) {
  if (!geometrySelectionContext.value) return
  if (geometrySelectionContextMenu.value?.contains(event.target)) return
  geometrySelectionContext.value = null
}

function backToGallery() { emit('open-templates') }

const flowView = ref(null)
function resetView() {
  if (showBlock.value) return blockPreview.value?.reset()
  if (showPlan.value) return flowView.value?.reset()
  initializeCaseCamera()
}

function pickError(e) {
  const detail = e?.response?.data?.detail
  const sceneMessage = sceneValidationMessage(detail || e?.sceneDetail)
  if (sceneMessage) return sceneMessage
  if (typeof detail === 'string') return detail
  if (detail && typeof detail === 'object') {
    const actions = Array.isArray(detail.actions) ? detail.actions.join(' ') : ''
    return [detail.msg, actions].filter(Boolean).join(' ') || JSON.stringify(detail)
  }
  return e?.message || String(e)
}

watch(() => props.workflow.geometry?.case_path, () => {
  measurementMode.value = ''
  measurementPoints.value = []
  selectedMeasurement.value = ''
  measurementContext.value = null
  measurementError.value = ''
  selectionMode.value = 'pointer'
  selectionMenuOpen.value = false
  clearGeometrySelection()
})

onMounted(() => {
  window.addEventListener('keydown', onPreviewKeydown)
  window.addEventListener('pointerdown', closeGeometryContextOnOutsidePointer)
  window.addEventListener('pointerdown', closeEngineeringStyleMenuOnOutsidePointer)
  window.addEventListener('resize', closeEngineeringStyleMenu)
  window.addEventListener('prepfoam:cad-selection', onCadSelection)
  window.addEventListener('prepfoam:cad-visibility', onCadVisibility)
})
onBeforeUnmount(() => {
  cancelGeometryLoad()
  window.removeEventListener('keydown', onPreviewKeydown)
  window.removeEventListener('pointerdown', closeGeometryContextOnOutsidePointer)
  window.removeEventListener('pointerdown', closeEngineeringStyleMenuOnOutsidePointer)
  window.removeEventListener('resize', closeEngineeringStyleMenu)
  window.removeEventListener('prepfoam:cad-selection', onCadSelection)
  window.removeEventListener('prepfoam:cad-visibility', onCadVisibility)
  clearPendingCameraSync()
})

function highlightFaces(ids) {
  if (!ids.length || ids.some(id => !targetForPatch(id) || effectiveGeomVisibility.value[id] === false))
    return { status: 'failed', detail: tr('A requested face is hidden or missing.', '目标面被隐藏或缺失。') }
  showGeometry()
  selectionMode.value = 'face'
  geometrySelection.value = { kind: 'face', patchId: ids[0], bodyId: targetForPatch(ids[0]).bodyId, patchIds: [...ids] }
  geometrySelectionContext.value = null
  return { status: 'ready' }
}

async function presentTarget(command, casePath, valid) {
  const { expected, target } = command
  const faces = expected.face_ids || []
  const params = props.workflow.geometry?.params || {}
  const meshPatch = expected.patch && !faces.length
  if ((expected.patch || params.rotor37_faces?.[target]) && (params.mesh_pending || params.mesh_freshness === 'possibly-stale'
    || ['stale', 'stale_or_pending'].includes(props.workflow.caseStatus?.mesh_synchronization)))
    return { status: 'failed', detail: tr('Mesh mapping is stale.', '网格映射已过期。') }
  if (faces.length) {
    if (geometryClip.value.enabled) return { status: 'failed', detail: tr('Disable clipping first.', '请先关闭剖切。') }
    showGeometry()
    await nextTick()
    if (!valid()) return { status: 'pending' }
    const selected = highlightFaces(faces)
    if (selected.status !== 'ready') return selected
  } else if (meshPatch || expected.node === 'mesh_overview') showMesh()
  else if (expected.node === 'geom_params') showGeometry()
  await nextTick()
  if (!valid()) return { status: 'pending' }
  const rendered = await confirmDisplayed(casePath)
  if (!valid() || rendered.status !== 'ready') return rendered
  const view = effectiveMode.value
  const selection = { view, face_ids: [] }
  if (meshPatch || faces.length) {
    const actual = [...new Set(activeAnnotationViewer()?.renderedHighlights?.() || [])].sort()
    const wanted = meshPatch ? [expected.patch] : faces
    if (view !== (meshPatch ? 'mesh' : 'geometry') || actual.length !== wanted.length ||
        !actual.every((name, i) => name === wanted[i]) || (expected.patch && expected.patch !== props.highlightPatch))
      return { status: 'failed', detail: tr('Visible faces differ from the requested selection.', '视口高亮与请求的面不一致。') }
    if (faces.length) selection.face_ids = actual
    if (expected.patch) selection.patch = props.highlightPatch
  }
  return { status: 'ready', selection }
}

async function confirmDisplayed(casePath) {
  await nextTick()
  if (props.caseLoading || props.workflow.geometry?.case_path !== casePath) return { status: 'pending' }
  const mode = effectiveMode.value
  if (mode === 'mesh' || mode === 'results') {
    const viewer = mode === 'mesh' ? meshRef.value : resultRef.value
    const result = await viewer?.confirmDisplayed?.(casePath) || { status: 'pending' }
    return mode === effectiveMode.value && props.workflow.geometry?.case_path === casePath
      ? result : { status: 'pending' }
  }
  if (isFreeformPreview.value || meshData.value) {
    return await threeRef.value?.confirmDisplayed?.() || { status: 'pending' }
  }
  if (props.workflow.configurationDraft && !props.workflow.configurationDraft.geometry?.boxes?.length) {
    const displayed = await nextVisibleFrame()
    return { status: displayed ? 'ready' : 'pending', geometry: 'not_requested' }
  }
  return { status: 'failed', detail: 'Saved geometry has no available preview. Inputs remain saved.' }
}
async function captureSceneView(){
  const mode=effectiveMode.value
  let settings
  if(mode==='geometry'){
    if(!isFreeformPreview.value && !meshData.value)throw new Error('No geometry preview is available to capture. Create a Geometry scene or load geometry first.')
    settings={visibility:JSON.parse(JSON.stringify(currentHierarchyVisibility())),clip:{...geometryClip.value}}
  }else{
    const viewer=activeAnnotationViewer(mode)
    if(!viewer?.captureSceneSettings)throw new Error('The current view is still loading.')
    settings=viewer.captureSceneSettings()
  }
  return {mode,camera:sharedCamera.value?JSON.parse(JSON.stringify(sharedCamera.value)):null,settings,input_revision:props.workflow.pluginRevision || ''}
}
async function applySceneView(view){
  const scope=props.caseScopeKey,sequence=++namedSceneSequence
  namedSceneError.value='';namedSceneMode.value=true
  try{
    if(!['geometry','mesh','results'].includes(view.mode))throw new Error('This scene type is not supported by the current viewer.')
    const settings=view.settings || {}
    viewerMode.value=view.mode
    await nextTick()
    if(effectiveMode.value!==view.mode)throw new Error('This Case has a mesh source only. Use a Mesh scene rather than a Geometry scene.')
    if(view.mode==='geometry'){
      if(!isFreeformPreview.value && !meshData.value)throw new Error('No geometry preview is available for this scene.')
      if(settings.visibility)setHierarchyVisibility({...currentHierarchyVisibility(),...settings.visibility})
      geometryClip.value=settings.clip?{...settings.clip}:{enabled:false,axis:'x',keep:'negative',position:0}
    }else{
      let viewer=activeAnnotationViewer(view.mode)
      for(let attempt=0;attempt<60 && !viewer?.applySceneSettings;attempt++){
        await new Promise(resolve=>setTimeout(resolve,50))
        if(scope!==props.caseScopeKey || sequence!==namedSceneSequence)return
        viewer=activeAnnotationViewer(view.mode)
      }
      if(!viewer?.applySceneSettings)throw new Error('The scene viewport could not be opened.')
      await viewer.applySceneSettings(settings,()=>scope===props.caseScopeKey && sequence===namedSceneSequence)
    }
    if(scope!==props.caseScopeKey || sequence!==namedSceneSequence)return
    clearPendingCameraSync()
    if(view.camera)sharedCamera.value=normalizeCameraState(view.camera)
    else initializeCaseCamera()
    await nextTick()
  }catch(error){if(scope===props.caseScopeKey && sequence===namedSceneSequence)namedSceneError.value=error.message;throw error}
}
defineExpose({
  showWorkspaceStage,
  showPostProcessing,
  resetView,
  captureDocumentFigures,
  captureSceneView,applySceneView,
  confirmDisplayed,
  highlightComponent, presentTarget,
  captureCodexContext,
  showGeometry,
  showBoundaryView,
  showMesh,
  invalidateCaseScope,
  applyGeometryTreeCommand,
  focusEngineeringObject,
})
</script>

<template>
  <section aria-label="Viewport" class="relative h-full flex flex-col bg-gray-50 min-w-0" :class="{ 'region-inspection': regionEditor?.active }">
  <div ref="regionPreview" class="region-preview-target absolute inset-0 z-[60] pointer-events-none"></div>
  <BoundaryRegions ref="regionEditor" :preview-target="regionPreview" v-if="boundaryRegionsOpen && workflow.geometry?.case_path" :case-path="workflow.geometry.case_path" :bodies="boundaryRegionBodies" :initial-body="selectedBodyId" @close="boundaryRegionsOpen = false" @saved="value => emit('saved-input', value)" />

    <header class="px-3 py-1 min-h-9 border-b border-slate-200 flex flex-wrap items-center justify-between gap-2 shrink-0 bg-white">
      <div class="flex items-center gap-2 text-xs">
        <button v-if="regional?.mapped && effectiveMode === 'geometry'" class="text-xs text-blue-800"
          data-regional-layer @click="showMesh">{{ tr('Show matched mesh surfaces','显示核对过的网格表面') }}</button>
        <span v-if="!props.workflow.geometry" class="text-slate-500 italic">{{ uiText('project.templates') }}</span>
      </div>
      <div class="flex min-w-0 max-w-full flex-wrap items-center justify-end gap-2 [&>button]:whitespace-nowrap [&>button]:shrink-0 [&>div]:shrink-0">
        <button v-if="boundaryRegionBodies.length && active && effectiveMode === 'geometry' && workflow.geometry?.case_path" type="button" class="rounded border border-blue-300 bg-white px-3 py-1 text-blue-800" data-testid="boundary-regions-open" @click="boundaryRegionsOpen ? regionEditor?.show() : boundaryRegionsOpen = true">{{ uiText('geometry.boundaryRegions_title') }}</button>
        <select v-if="hasSourceColors && effectiveMode === 'geometry'" v-model="geometryColorMode" :aria-label="uiText('geometry.colors')" class="max-w-28 rounded border border-slate-300 bg-white text-[11px]">
          <option value="source">{{ uiText('geometry.sourceColors') }}</option>
          <option value="groups">{{ uiText('geometry.groupColors') }}</option>
        </select>
        <span v-if="annotationCaptureError" data-testid="annotation-capture-error" class="max-w-72 truncate text-[10px] text-rose-700" :title="annotationCaptureError">
          {{ annotationCaptureError }}
        </span>
        <button
          v-if="props.workflow.geometry"
          @click="backToGallery"
          class="text-[11px] px-2 py-0.5 rounded border border-slate-300 hover:border-blue-500 hover:text-blue-700 text-slate-700 bg-white"
          title="Keep the current case on disk and return to the template gallery"
        >
          {{ uiText('geometry.templatesBack') }}
        </button>
        <!-- Geometry / Mesh / Results mode toggle (only when geometry exists) -->
        <div v-if="props.workflow.geometry" class="viewport-modes inline-flex">
          <button
            v-if="!meshOnlySource || domain || managedBlock"
            @click="showGeometry"
            :aria-pressed="effectiveMode === 'geometry'"
            class="inline-flex items-center gap-1 px-2 py-0.5 text-[11px]"
            :class="effectiveMode === 'geometry' ? 'bg-blue-600 text-white' : 'bg-white text-slate-700 hover:text-blue-700'"
            title="Show source geometry"
          >
            <FolderOpen :size="12" aria-hidden="true" /> {{ uiText('geometry.view_geometry') }}
          </button>
          <button
            @click="viewerMode = 'mesh'"
            :aria-pressed="effectiveMode === 'mesh'"
            class="inline-flex items-center gap-1 px-2 py-0.5 text-[11px] border-l border-slate-300"
            :class="effectiveMode === 'mesh' ? 'bg-blue-600 text-white' : 'bg-white text-slate-700 hover:text-blue-700'"
            title="Show opaque polyMesh cell faces with grid edges"
          >
            <Grid3X3 :size="12" aria-hidden="true" /> {{ uiText('geometry.view_mesh') }}
          </button>
          <button
            @click="showPostProcessing('results')"
            :aria-pressed="effectiveMode === 'results'"
            class="inline-flex items-center gap-1 px-2 py-0.5 text-[11px] border-l border-slate-300"
            :class="effectiveMode === 'results' ? 'bg-blue-600 text-white' : 'bg-white text-slate-700 hover:text-blue-700'"
            title="Show solved fields via VTK.js (requires a solver run)"
          >
            <BarChart3 :size="12" aria-hidden="true" /> {{ uiText('geometry.view_results') }}
          </button>
        </div>
        <button v-if="isBlockMeshCase && !managedBlock && effectiveMode === 'mesh' && hasPolyMesh" type="button"
                class="inline-flex items-center gap-1 rounded border border-slate-300 bg-white px-2 py-0.5 text-[11px] text-slate-700 hover:border-blue-500 hover:text-blue-700"
                @click="openBlockMeshSource" title="Inspect or edit system/blockMeshDict; regenerate the mesh after changes">
          <Pencil :size="12" aria-hidden="true" /> blockMeshDict
        </button>
        <div
          v-if="props.workflow.geometry && effectiveMode === 'geometry' && (meshData || isFreeformPreview)"
          class="relative"
        >
          <button
            type="button"
            class="inline-flex items-center gap-1 text-[11px] px-2 py-0.5 rounded border bg-white"
            :class="selectionMode !== 'pointer' || measurementMode ? 'border-blue-600 text-blue-700 ring-1 ring-blue-200' : 'border-slate-300 text-slate-700 hover:border-blue-600 hover:text-blue-700'"
            :title="selectionModeMeta.title"
            :aria-label="`Geometry selection mode: ${selectionModeMeta.title}`"
            @click="selectionMenuOpen = !selectionMenuOpen"
          >
            <span aria-hidden="true" class="text-sm leading-none">{{ measurementMode ? '⟷' : selectionModeMeta.icon }}</span>
            <span>{{ measurementMode ? 'Measure' : selectionModeMeta.label }}</span>
            <span aria-hidden="true">▾</span>
          </button>
          <div
            v-if="selectionMenuOpen"
            class="absolute right-0 top-full mt-1 z-50 w-64 rounded border border-slate-300 bg-white p-1 shadow-xl text-[11px]"
          >
            <button type="button" class="flex w-full items-center gap-2 rounded px-2 py-1.5 text-left hover:bg-blue-50" :class="selectionMode === 'pointer' && !measurementMode ? 'bg-blue-50 text-blue-800' : ''" @click="chooseSelectionMode('pointer')">
              <span class="w-4 text-center text-sm">↖</span><span><strong>{{ uiText('geometry.pointer') }}</strong><span class="block text-[10px] text-slate-500">Navigate without selecting geometry</span></span>
            </button>
            <button type="button" class="flex w-full items-center gap-2 rounded px-2 py-1.5 text-left hover:bg-blue-50" :class="selectionMode === 'face' ? 'bg-blue-50 text-blue-800' : ''" @click="chooseSelectionMode('face')">
              <span class="w-4 text-center text-sm">▱</span><span><strong>Select Face</strong><span class="block text-[10px] text-slate-500">Select the stable patch/module surface</span></span>
            </button>
            <button type="button" class="flex w-full items-center gap-2 rounded px-2 py-1.5 text-left hover:bg-blue-50" :class="selectionMode === 'body' ? 'bg-blue-50 text-blue-800' : ''" @click="chooseSelectionMode('body')">
              <span class="w-4 text-center text-sm">⬡</span><span><strong>Select Body</strong><span class="block text-[10px] text-slate-500">Select the solid and all related patches</span></span>
            </button>
            <div class="my-1 border-t border-slate-200"></div>
            <div class="px-2 py-1 text-[9px] font-semibold uppercase tracking-widest text-slate-400">Measurements</div>
            <button type="button" class="w-full rounded px-2 py-1.5 text-left hover:bg-cyan-50" @click="chooseMeasurementMode('distance')">
              Point-to-point distance
            </button>
            <button type="button" class="w-full rounded px-2 py-1.5 text-left hover:bg-cyan-50" @click="chooseMeasurementMode('polyline')">
              Polyline length
            </button>
            <button type="button" class="w-full rounded px-2 py-1.5 text-left hover:bg-cyan-50" @click="chooseMeasurementMode('edge')">
              Triangulation edge length
            </button>
            <button type="button" class="w-full rounded px-2 py-1.5 text-left hover:bg-cyan-50" @click="chooseMeasurementMode('patch-area')">
              Face / patch area
            </button>
            <button type="button" class="w-full rounded px-2 py-1.5 text-left hover:bg-cyan-50" @click="chooseMeasurementMode('body')">
              Body volume + surface
            </button>
            <button type="button" class="w-full rounded px-2 py-1.5 text-left hover:bg-cyan-50" @click="chooseMeasurementMode('bbox')">
              Bounding box
            </button>
            <div class="my-1 border-t border-slate-200"></div>
            <button type="button" class="w-full rounded px-2 py-1.5 text-left text-rose-700 hover:bg-rose-50 disabled:opacity-40"
                    :disabled="!measurementItems.length" @click="clearMeasurements(); selectionMenuOpen = false">
              Clear all measurements
            </button>
            <div class="px-2 py-1 text-[10px] leading-snug text-slate-500">
              STL and boundary views are triangulated. Edges are mesh edges, not CAD feature edges.
            </div>
          </div>
        </div>
        <button
          v-if="props.workflow.geometry && effectiveMode === 'geometry' && (meshData || isFreeformPreview)"
          @click="resetView"
          class="text-[11px] px-2 py-0.5 rounded border border-slate-300 hover:border-blue-500 hover:text-blue-700 text-slate-700 bg-white"
          :title="uiText('geometry.fitCamera')"
        >
          {{ uiText('geometry.resetView') }}
        </button>

        <details v-if="props.workflow.geometry" ref="displayMenu" class="relative"
          @toggle="displayMenuOpen = $event.target.open" @keydown.esc.stop.prevent="displayMenu.open = false; displayMenu.querySelector('summary').focus()">
          <summary :aria-expanded="displayMenuOpen" class="cursor-pointer rounded border border-slate-300 bg-white px-2 py-0.5 text-[11px] text-slate-700">{{ uiText('geometry.display') }}</summary>
          <div data-testid="viewport-display-menu" class="absolute right-0 top-full z-50 mt-1 max-h-[70vh] w-64 max-w-[calc(100vw-2rem)] space-y-3 overflow-y-auto rounded border border-slate-300 bg-white p-3 shadow-lg">
        <fieldset v-if="nativeMeshOverview && effectiveMode === 'geometry' && meshData"
          class="space-y-1 text-[11px] text-slate-700">
          <legend class="mb-1 font-medium">{{ uiText('geometry.surfaceColors') }}</legend>
          <label class="flex items-center gap-2">
            <input v-model="nativeColorMode" type="radio" value="uniform" />
            {{ uiText('geometry.uniformSurfaceColor') }}
          </label>
          <label class="flex items-center gap-2">
            <input v-model="nativeColorMode" type="radio" value="patch" />
            {{ uiText('geometry.colorByPatch') }}
          </label>
        </fieldset>
        <button
          v-if="props.workflow.geometry && (
            (effectiveMode === 'geometry' && (meshData || isFreeformPreview))
            || effectiveMode === 'mesh'
            || effectiveMode === 'results'
          )"
          :disabled="annotationCaptureBusy"
          data-testid="screenshot-ai"
          :data-view-mode="effectiveMode"
          @click="displayMenu.open = false; openAnnotator()"
          class="text-[11px] px-2 py-0.5 rounded border border-blue-500 text-blue-700 hover:bg-blue-50 bg-white disabled:opacity-50"
          title="Capture the current Geometry, Mesh, or Results viewport and annotate it for AI"
        >
          {{ annotationCaptureBusy ? 'capturing…' : '✎ screenshot + AI' }}
        </button>
        <div
          v-if="isFreeformPreview && effectiveMode === 'geometry'"
          class="border-t border-slate-200 pt-2 text-[11px]"
          data-testid="geometry-section-controls"
        >
          <div class="flex items-center justify-between gap-2">
            <span class="font-semibold uppercase tracking-widest text-slate-500">Section</span>
            <label class="flex items-center gap-1 text-slate-600"><input v-model="geometryClip.enabled" type="checkbox" />Clip geometry</label>
          </div>
          <div v-if="geometryClip.enabled" class="mt-1.5 grid grid-cols-[48px_1fr] items-center gap-x-2 gap-y-1">
            <span class="text-slate-400">{{ uiText('geometry.axis') }}</span>
            <div class="flex gap-1">
              <button v-for="axis in ['x', 'y', 'z']" :key="axis" type="button" class="flex-1 border px-1 py-0.5 uppercase" :class="geometryClip.axis === axis ? 'border-blue-500 bg-blue-50 text-blue-700' : 'border-slate-200 text-slate-500'" @click="geometryClip.axis = axis">{{ axis }}</button>
            </div>
            <span class="text-slate-400">Keep</span>
            <select v-model="geometryClip.keep" class="border border-slate-200 bg-white px-1 py-0.5 text-slate-600">
              <option value="negative">Lower side</option><option value="positive">Upper side</option>
            </select>
            <span class="text-slate-400">{{ uiText('results.position') }}</span>
            <div class="flex items-center gap-1">
              <input v-model.number="geometryClip.position" type="range" class="min-w-0 flex-1" :min="geometryClipRange.min" :max="geometryClipRange.max" :step="geometryClipRange.step" />
              <span class="w-14 text-right font-mono text-slate-600">{{ Number(geometryClip.position).toFixed(3) }} m</span>
            </div>
          </div>
        </div>

        <!-- Saved mesh statistics -->
        <div v-if="props.workflow.geometry" class="border-t border-slate-200 pt-2 text-[11px] space-y-0.5">
          <div class="font-medium text-slate-700">Mesh statistics</div>
          <div v-for="stat in meshStatistics(props.workflow).rows" :key="stat.label">
            <span class="text-slate-500">{{ stat.label }} </span>
            <span class="text-slate-900 font-mono">{{ formatCount(stat.value) }}</span>
          </div>
          <div class="text-slate-500 font-mono">
            {{ props.workflow.geometry.domain.map(v => v.toFixed(2)).join(' × ') }} m
          </div>
        </div>

          </div>
        </details>
        <button
          v-if="props.workflow.geometry && effectiveMode === 'geometry' && !isFreeformPreview"
          :disabled="busy"
          @click="loadMeshData(true)"
          class="text-[11px] px-2 py-0.5 rounded border border-slate-300 hover:border-blue-500 hover:text-blue-700 disabled:opacity-50 text-slate-700 bg-white"
        >
          {{ busy ? '…' : 'reload' }}
        </button>
      </div>
    </header>

    <PoolFireTutorial v-if="props.workflow.geometry?.params?.learning_lesson && !props.caseLoading"
      :workflow="props.workflow" :busy="annotationCaptureBusy"
      @open-case="openPracticeCase" @focus-step="emit('tutorial-focus', $event)"
      @annotate="annotatePracticeStep" @draft-request="emit('tutorial-draft', $event)" />

    <!-- ============ AI FREEFORM (OpenSCAD prompt / image → editor → preview → mesh) ============ -->

    <div v-else-if="props.caseLoading" data-testid="case-loading-state"
         class="flex-1 grid place-items-center bg-white text-center">
      <div class="rounded-lg border border-slate-200 bg-white px-6 py-5 shadow-sm">
        <div class="mx-auto mb-3 h-6 w-6 animate-spin rounded-full border-2 border-blue-200 border-t-blue-600"></div>
        <div class="text-sm font-semibold text-slate-800">Loading case…</div>
        <div class="mt-1 text-[11px] text-slate-500">Previous case data has been released.</div>
      </div>
    </div>

    <!-- ============ TEMPLATE GALLERY (empty state) ============ -->
    <div v-else-if="!props.workflow.geometry" class="flex-1 overflow-y-auto p-5 lg:p-6">
      <div class="max-w-5xl mx-auto">
        <div v-if="props.interaction?.binding && !props.interaction?.saved" data-testid="codex-case-pending"
             class="mb-4 flex items-center gap-2 border-l-2 border-blue-500 bg-blue-50 px-3 py-2 text-xs text-blue-800" role="status">
          <span class="h-3 w-3 animate-pulse rounded-full bg-blue-500" aria-hidden="true"></span>
          Codex task connected · waiting for a saved Case
        </div>
        <div class="space-y-2">
          <h2 class="text-lg font-semibold text-slate-900">Get started</h2>
          <div class="flex flex-wrap items-center gap-2" data-testid="home-actions">
            <button type="button" data-testid="home-create-with-ai" :disabled="homeAiStarting" :aria-busy="homeAiStarting"
              class="inline-flex items-center gap-1.5 rounded bg-blue-600 px-3 py-2 text-sm font-semibold whitespace-nowrap text-white transition-colors hover:bg-blue-500 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 focus-visible:ring-offset-2 disabled:cursor-wait disabled:opacity-60"
              @click="startAiFromHomepage">
              <LoaderCircle v-if="homeAiStarting" :size="15" class="animate-spin" aria-hidden="true" />
              <Sparkles v-else :size="15" aria-hidden="true" />
              {{ homeAiStarting ? 'Opening…' : 'Create with Codex' }}
            </button>
            <button type="button" data-testid="workspace-load-case" :disabled="props.caseLoading"
              class="inline-flex items-center gap-1.5 rounded border border-slate-300 bg-white px-3 py-2 text-sm font-semibold whitespace-nowrap text-slate-700 transition-colors hover:border-blue-500 hover:text-blue-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 focus-visible:ring-offset-2 disabled:cursor-wait disabled:opacity-60"
              @click="emit('home-load-case')">
              <FolderOpen :size="15" aria-hidden="true" />
              {{ uiText('project.loadCaseLower') }}
            </button>
            <button type="button" data-testid="workspace-import-cad" :disabled="props.caseLoading"
              class="inline-flex items-center gap-1.5 rounded border border-slate-300 bg-white px-3 py-2 text-sm font-semibold whitespace-nowrap text-slate-700 transition-colors hover:border-blue-500 hover:text-blue-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 focus-visible:ring-offset-2 disabled:cursor-wait disabled:opacity-60"
              @click="emit('home-import-cad')">
              <FileUp :size="15" aria-hidden="true" />
              {{ uiText('geometry.importCAD') }}
            </button>
          </div>
        </div>
        <button type="button" class="mt-4 rounded border border-blue-300 bg-blue-50 px-4 py-2 text-sm font-semibold text-blue-700" @click="emit('open-templates')">Browse templates</button>
        <PoolFireTutorial :workflow="props.workflow" :busy="false"
          @open-case="openPracticeCase" @focus-step="emit('tutorial-focus', $event)"
          @annotate="annotatePracticeStep" @draft-request="emit('tutorial-draft', $event)" />
      </div>
    </div>

    <BlockMeshStep v-if="meshOnlySource && effectiveMode!=='results' && active" :workflow="workflow"
      :editor="configurationEditor" :generation="meshGeneration" :managed="managedBlock" :draft="draftBlock"
      :stale="oldBlock" :present="hasPolyMesh" :native-error="blockMeshGenerationError"
      @navigate="emit('set-node',$event)" @environment="emit('mesh-environment')"
      @prepare="configurationEditor?.open('preparation')" @generate="emit('managed-generate')"
      @source="openBlockMeshSource" />
    <!-- ============ 3-D VIEWPORT (geometry loaded; retained while AI Freeform is open) ============ -->
    <div v-if="props.workflow.geometry" ref="viewportStage"
         class="flex-1 relative overflow-hidden">
      <div v-if="namedSceneError" data-testid="scene-display-error" role="status" class="absolute inset-0 z-30 flex items-center justify-center bg-slate-50/95 p-8 text-center text-sm text-slate-600">{{namedSceneError}}</div>
      <SamplingPicker v-if="samplingPick" :key="samplingPick.row.id" :request="samplingPick" :read-frame="readSamplingFrame"
        @candidate="samplingCandidate=$event" @close="closeSamplingPick" @reference="onReference"/>
      <div v-if="!samplingPick && props.postProcessingPreview?.location && props.postProcessingPreview.visible !== false && effectiveMode==='geometry'" data-testid="post-location-preview" class="pointer-events-none absolute left-3 top-3 z-[44] max-w-[calc(100%-1.5rem)] rounded bg-white/95 px-3 py-2 text-xs text-slate-700 shadow-sm" role="status">
        {{props.postProcessingPreview.location.name}} · {{uiText(props.postProcessingPreview.draft?'results.objectDraft':'results.savedDefinitions')}}
        <div>{{uiText('results.'+samplingReference.status)}}</div>
      </div>
      <div v-show="effectiveMode === 'results'" class="absolute inset-0 isolate" :class="{ 'z-40': resultRef?.loadFailed }">
        <VtkResultViewer
          v-if="effectiveMode === 'results' || resultViewerOpened"
          :key="`${props.caseGeneration}:${props.caseScopeKey}:results`"
          ref="resultRef"
          :workflow="props.workflow"
          :active="props.active && effectiveMode === 'results'"
          :camera-state="sharedCamera"
          :scene-mode="namedSceneMode"
          :post-processing-preview="props.postProcessingPreview"
          @sampling-visibility="emit('sampling-visibility', $event)"
          @camera-change="syncCamera"
        />
      </div>

      <BlockDomain v-if="showBlock && domain" ref="blockPreview" :key="caseScopeKey" :model="domain" :patch="highlightPatch"
        :sampling-location="samplingReference.location" :grid="gridVisible" :draft="draftBlock" :stale="oldBlock" :native="!managedBlock"
        @grid="gridOverride=$event" @select="emit('set-node','bc_'+$event)" />
      <div v-else-if="showBlock" data-testid="no-mesh-state" role="status" class="absolute inset-0 z-[43] grid place-items-center bg-white p-6 text-sm text-slate-600">
        {{ managedBlock ? tr('Check the domain dimensions and divisions.','请核对计算域尺寸与分段。') :
          tr('No exact preview. Review blockMeshDict for curves, grading or expressions.','无法精确预览，请核对 blockMeshDict 的曲边、渐变或表达式。') }}
      </div>
      <FlowPreview ref="flowView" v-if="showPlan" class="absolute inset-0 z-[45]" :patch="highlightPatch"
        @select="currentNode !== 'external_flow' && emit('set-node','bc_' + $event)" />
      <div v-show="effectiveMode === 'mesh' && !showPlan && !showBlock" class="absolute inset-0 isolate" :class="{ 'z-40': meshRef?.loadFailed }">
        <div v-if="regionalMeshOnly" role="status" data-testid="regional-mesh-state"
          class="absolute inset-0 grid place-items-center px-6 text-center text-sm text-slate-600">
          {{ regionalMeshMessage }}
        </div>
        <VtkMeshViewer
          v-else-if="!showPlan && !showBlock && (effectiveMode === 'mesh' || meshViewerOpened)" :mesh-generation="meshGeneration"
          :key="`${props.caseGeneration}:${props.caseScopeKey}:mesh`"
          ref="meshRef"
          :workflow="props.workflow"
          :highlight-patch="props.highlightPatch"
          :active="props.active && effectiveMode === 'mesh'"
          :camera-state="sharedCamera"
          :hover-param="props.hoverParam"
          :post-processing-preview="samplingDisplay"
          :block-mesh-generation-state="blockMeshGenerationState"
          :block-mesh-generation-error="blockMeshGenerationError"
          @camera-change="syncCamera"
          @preview-mesh="previewBlockMesh"
          @generate-mesh="workflow.caseStatus?.boundary_review?.adapter === 'ventola-v1' ? emit('managed-generate') : generateBlockMesh()"
          @open-mesh-overview="emit('set-node', 'mesh_overview')"
          @mesh-environment="emit('mesh-environment')"
          @patch-action="onMeshPatchAction"
          @reference="onReference"
        />
      </div>

      <div ref="geometryStage" v-show="effectiveMode === 'geometry' && !showBlock" class="absolute inset-0">
        <div v-if="nativeMeshOverview && meshData" data-testid="native-geometry-overview"
          :data-geometry-source="meshData.source"
          class="pointer-events-none absolute left-3 top-3 z-20 rounded bg-white/90 px-3 py-2 text-xs text-slate-600">
          {{ uiText(meshData.source === 'mesher-input' ? 'geometry.mesherInputSurface' : 'geometry.nativeMeshOverview') }}
        </div>
        <div v-if="provisionalBoxPreview"
             class="pointer-events-none absolute left-3 top-3 z-20 max-w-[min(30rem,calc(100%-1.5rem))] rounded bg-white/90 px-2 py-1 text-xs text-slate-700 shadow-sm"
             role="status" data-testid="draft-geometry-preview">
          {{ linkedCaseSyncPending ? 'Synchronizing saved geometry' : 'Draft geometry' }} · not validated or meshed
          <div v-if="linkedCaseSyncPending" class="mt-1 h-1 w-full overflow-hidden rounded bg-slate-200"
               role="progressbar" aria-label="Synchronizing saved geometry">
            <div class="h-full w-1/2 animate-pulse rounded bg-blue-600"></div>
          </div>
        </div>
        <StlPreviewCanvas
          v-if="isFreeformPreview"
          :key="`${props.caseGeneration}:${props.caseScopeKey}:geometry-stl`"
          ref="threeRef"
          :modules="freeformPreviewModules"
          :bbox-min="freeformPreviewBounds.min"
          :bbox-max="freeformPreviewBounds.max"
          :domain-min="freeformDomainBounds.min"
          :domain-max="freeformDomainBounds.max"
          :highlight-module="props.highlightPatch"
          :highlight-patch-ids="viewerHighlightPatchIds"
          :selected-body-id="selectedBodyId"
          :selection-mode="selectionMode"
          :patch-visibility="effectiveGeomVisibility"
          :face-colors="geometryFaceColors"
          :parameter-hint="simulationScadParameterHint"
          @reference="onReference"
          :ic-regions="visibleIcRegions"
          :sprinklers="visibleSprinklers"
          :fuel-inlets="visibleFuelInlets"
          :engineering-markers="visibleEngineeringMarkers"
          :sampling-location="samplingReference.location"
          :engineering-marker-styles="engineeringMarkerStyles"
          :boundary-patch-overlay="selectedBoundarySurface"
          :selected-engineering-id="selectedEngineeringId"
          :show-engineering-labels="showEngineeringLabels"
          :probes="visibleProbes"
          :selected-monitor-location="savedMonitorLocation"
          :cross-sections="visibleCrossSections"
          :active="effectiveMode === 'geometry'"
          :camera-state="sharedCamera"
          :measurement-mode="measurementMode"
          :measurement-items="measurementItemsForViewer"
          :measurement-unit="measurementUnit"
          :selected-measurement="selectedMeasurement"
          :module-transforms="freeCadPreviewTransforms"
          :geometry-context-menu="canInspectGeometryHierarchy"
          :clip-plane="geometryClipConfig"
          @geometry-select="onGeometrySelect"
          @engineering-select="onEngineeringSelect"
          @geometry-context="onGeometrySelectionContext"
          @interaction-start="geometrySelectionContext = null"
          @camera-change="syncCamera"
          @measurement-hit="onMeasurementHit"
          @measurement-context="onMeasurementContext"
        />
        <ThreeViewport
          v-else-if="meshData"
          :key="`${props.caseGeneration}:${props.caseScopeKey}:geometry-three`"
          ref="threeRef"
          :mesh-data="meshData"
          :surface-color="nativeSurfaceColor"
          :highlight-patch="props.highlightPatch"
          :highlight-patch-ids="viewerHighlightPatchIds"
          :selected-body-id="selectedBodyId"
          :selection-mode="selectionMode"
          :patch-visibility="effectiveGeomVisibility"
          :param-annotations="props.workflow.geometry?.param_annotations ?? []"
          :hover-param="referenceParam"
          @reference="onReference"
          :pickable="props.pickable && !nativeMeshOverview"
          :ic-regions="visibleIcRegions"
          :sprinklers="visibleSprinklers"
          :fuel-inlets="visibleFuelInlets"
          :engineering-markers="visibleEngineeringMarkers"
          :sampling-location="samplingReference.location"
          :engineering-marker-styles="engineeringMarkerStyles"
          :selected-engineering-id="selectedEngineeringId"
          :show-engineering-labels="showEngineeringLabels"
          :probes="visibleProbes"
          :selected-monitor-location="savedMonitorLocation"
          :cross-sections="visibleCrossSections"
          :active="effectiveMode === 'geometry'"
          :camera-state="sharedCamera"
          :measurement-mode="nativeMeshOverview ? '' : measurementMode"
          :measurement-items="measurementItemsForViewer"
          :measurement-unit="measurementUnit"
          :selected-measurement="selectedMeasurement"
          @geometry-select="onGeometrySelect"
          @engineering-select="onEngineeringSelect"
          @geometry-context="onGeometrySelectionContext"
          @interaction-start="geometrySelectionContext = null"
          @camera-change="syncCamera"
          @measurement-hit="onMeasurementHit"
          @measurement-context="onMeasurementContext"
        />
        <div v-else-if="geometryPreviewRequired" class="absolute inset-0 flex items-center justify-center text-slate-500 text-sm px-6 text-center">
          Geometry preview not built
        </div>
        <div v-else-if="geometryDataMissing && regionalMeshOnly && !linkedCaseSyncPending" role="status"
             data-testid="regional-geometry-state" class="absolute inset-0 grid place-items-center px-6 text-center text-sm text-slate-600">
          {{ regionalMeshMessage }}
        </div>
        <div v-else-if="geometryDataMissing" data-testid="geometry-pending-state"
             class="absolute inset-0 flex flex-col items-center justify-center gap-2 px-6 text-center text-slate-600" role="status">
          <div v-if="linkedCaseSyncPending" class="h-1 w-40 overflow-hidden rounded bg-slate-200"
               role="progressbar" aria-label="Synchronizing saved Case">
            <div class="h-full w-1/2 animate-pulse rounded bg-blue-600"></div>
          </div>
          <span class="text-sm font-medium">{{ nativePreviewFailed ? uiText('geometry.nativePreviewFailed') : linkedCaseSyncPending ? 'Synchronizing saved Case' : 'Geometry preview not available yet' }}</span>
          <span class="text-xs text-slate-500">{{ props.workflow.caseStatus?.has_mesh
            ? 'No separate source preview is available. Select Mesh to inspect the generated grid.'
            : props.interaction?.binding
              ? 'No preview geometry has been saved for this Case yet.'
              : 'The Case is saved. No mesh or preview geometry has been generated.' }}</span>
          <button v-if="nativeMeshOverview" type="button" class="rounded border px-2 py-1 text-xs"
            @click="showMesh(); emit('set-node', 'mesh_overview')">{{ uiText('geometry.openNativeMesh') }}</button>
        </div>
        <div v-else-if="error" class="absolute inset-0 flex items-center justify-center text-rose-600 text-sm font-mono px-6 text-center">
          {{ error }}
        </div>
        <div v-else-if="busy && !nativeMeshOverview" class="absolute inset-0 flex items-center justify-center text-slate-500 text-xs">
          loading geometry…
        </div>
        <div v-if="busy && nativeMeshOverview"
          class="pointer-events-none absolute inset-0 z-20 flex flex-col items-center justify-center gap-2 text-xs text-slate-600">
          <span>{{ uiText(nativePreviewBuilding ? 'geometry.buildingNativePreview' : 'geometry.loadingNativePreview') }}</span>
          <progress data-testid="native-preview-progress" class="h-2 w-40 accent-blue-600"
            :aria-label="uiText('geometry.loadingNativePreview')" :value="nativePreviewProgress ?? undefined" max="100" />
          <span v-if="nativePreviewProgress !== null">{{ nativePreviewProgress }}%</span>
        </div>
        <div v-if="selectedBoundarySurface?.source" data-testid="boundary-surface-source" role="status"
             class="pointer-events-none absolute bottom-3 left-1/2 z-20 max-w-[64%] -translate-x-1/2 truncate rounded border border-slate-200 bg-white/95 px-2 py-1 text-xs text-slate-700">
          {{ selectedBoundarySurface.source === 'plan' ? tr('Planned surface','计划面') : tr('Mesh surface','网格面') }} ·
          {{ regionalTargets.length > 1 ? tr(`${regionalTargets.length} boundaries`, `${regionalTargets.length} 个边界`) : selectedBoundarySurface.name }}
        </div>
        <div v-if="boundarySurfaceNotice && isFreeformPreview && effectiveMode === 'geometry'"
             data-testid="boundary-surface-notice" role="status"
             class="pointer-events-none absolute bottom-14 left-1/2 z-30 max-w-[min(28rem,90%)] -translate-x-1/2 rounded border border-amber-200 bg-white/95 px-2 py-1 text-center text-[10px] text-amber-800 shadow-sm">
          {{ boundarySurfaceNotice }}
        </div>

        <div v-if="props.engineeringMarkers.length" data-testid="engineering-marker-controls"
             class="absolute top-3 left-3 z-30 max-w-56 border border-slate-200 bg-white/95 px-2.5 py-2 text-[10px] text-slate-700 shadow-sm">
          <button type="button" data-testid="engineering-marker-heading" :aria-expanded="engineeringPanelOpen" @click="engineeringPanelOpen = !engineeringPanelOpen" class="flex w-full items-center justify-between gap-2 text-left font-semibold text-slate-700"
               :title="props.workflow.caseStatus?.native_trial?.sprinklers?.generated ? 'Markers show saved positions; RTI injector inputs exist, but spray activation and suppression are untested.' : 'Illustration only; no injector generated.'">Engineering markers <span aria-hidden="true">{{ engineeringPanelOpen ? '▾' : '▸' }}</span></button>
          <div v-show="engineeringPanelOpen">
          <div v-for="kind in ['sprinklers', 'ignitors']" :key="kind" :data-testid="`engineering-marker-row-${kind}`" class="mt-1 flex min-w-0 items-center gap-1" @contextmenu.prevent.stop="openEngineeringStyleMenu($event, kind)">
            <label class="flex min-w-0 flex-1 items-center gap-2 cursor-pointer" :title="`Style ${kind === 'sprinklers' ? 'Sprinklers' : 'Ignition'}`">
              <input type="checkbox" :checked="!engineeringVisibility.hiddenKinds?.includes(kind)" @change="toggleEngineeringKind(kind)" />
              <span class="h-2.5 w-2.5 shrink-0 rounded-full" :style="{ backgroundColor: engineeringMarkerStyles[kind].color }"></span>
              <span class="min-w-0 truncate">{{ kind === 'sprinklers' ? 'Sprinklers' : 'Ignition' }} · {{ engineeringCounts[kind].filter(marker => marker.position).length }}/{{ engineeringCounts[kind].length }} located</span>
            </label>
            <button type="button" class="shrink-0 rounded p-0.5 hover:bg-slate-100" :title="`Style ${kind === 'sprinklers' ? 'Sprinklers' : 'Ignition'} markers`" :aria-label="`Style ${kind === 'sprinklers' ? 'Sprinklers' : 'Ignition'} markers`" @click="openEngineeringStyleMenu($event, kind)"><Settings2 :size="13" /></button>
          </div>
          <label class="mt-1 flex items-center gap-2 cursor-pointer"><input type="checkbox" v-model="showEngineeringLabels" />Labels</label>
          </div>
          <p v-if="engineeringNotice" role="status" class="mt-1 text-amber-700">{{ engineeringNotice }}</p>
        </div>
        <Teleport to="body">
          <div v-if="engineeringStyleMenu" data-engineering-style-menu data-testid="engineering-marker-style-menu"
               class="fixed z-[100] max-h-[calc(100vh-16px)] w-56 max-w-[calc(100vw-16px)] overflow-y-auto rounded border border-slate-300 bg-white p-3 text-xs text-slate-700 shadow-xl"
               :style="{ left: `${engineeringStyleMenu.x}px`, top: `${engineeringStyleMenu.y}px` }"
               @pointerdown.stop @contextmenu.prevent.stop>
            <div class="mb-2 flex items-center justify-between gap-2 font-semibold text-slate-900">
              {{ engineeringStyleMenu.kind === 'sprinklers' ? 'Sprinklers' : 'Ignition' }}
              <button type="button" class="rounded p-1 hover:bg-slate-100" title="Restore default style" aria-label="Restore default style" @click="resetEngineeringMarkerStyle(engineeringStyleMenu.kind)"><RotateCcw :size="14" /></button>
            </div>
            <label class="flex items-center justify-between gap-3">Color
              <input data-testid="engineering-marker-color" type="color" :value="engineeringMarkerStyles[engineeringStyleMenu.kind].color" :aria-label="`${engineeringStyleMenu.kind} marker color`" @input="updateEngineeringMarkerStyle(engineeringStyleMenu.kind, 'color', $event.target.value)" />
            </label>
            <label class="mt-2 block">Size · {{ engineeringMarkerStyles[engineeringStyleMenu.kind].size.toFixed(1) }}×
              <input data-testid="engineering-marker-size" class="mt-1 w-full" type="range" min="0.5" max="2.5" step="0.1" :value="engineeringMarkerStyles[engineeringStyleMenu.kind].size" :aria-label="`${engineeringStyleMenu.kind} marker size`" @input="updateEngineeringMarkerStyle(engineeringStyleMenu.kind, 'size', $event.target.value)" />
            </label>
          </div>
        </Teleport>
        <div v-if="(props.workflow.initial?.regions || []).some(region => region.role === 'ignition') || (!props.workflow.configurationDraft && ((props.workflow.sources || []).length || (props.workflow.suppression?.sprinklers || []).length)) || (props.workflow.monitors?.probes || []).length || (props.workflow.monitors?.cross_sections || []).length"
             class="absolute top-3 left-3 bg-white/95 backdrop-blur border border-slate-200 rounded px-2.5 py-2 space-y-1 shadow-sm text-[10px]"
             :class="isBlockMeshCase ? 'mt-36' : ''">
          <div class="uppercase tracking-widest text-slate-500 text-[9px]">Overlays</div>
          <label v-if="(props.workflow.initial?.regions || []).some(region => region.role === 'ignition') || (props.workflow.sources || []).length"
                 class="flex items-center gap-2 cursor-pointer text-slate-700">
            <input type="checkbox" v-model="showIgnitionOverlay" />
            <span class="inline-block w-2.5 h-2.5 rounded-full bg-rose-600"></span>
            Ignitors / hot spots ({{ (props.workflow.sources || []).length }})
          </label>
          <label v-if="(props.workflow.suppression?.sprinklers || []).length"
                 class="flex items-center gap-2 cursor-pointer text-slate-700">
            <input type="checkbox" v-model="showSprinklerOverlay" />
            <span class="inline-block w-2.5 h-2.5 rounded-full bg-sky-500"></span>
            {{ uiText('physics.sprinklers') }}
          </label>
          <label v-if="(props.workflow.monitors?.probes || []).length"
                 class="flex items-center gap-2 cursor-pointer text-slate-700">
            <input type="checkbox" v-model="showProbeOverlay" />
            <span class="inline-block w-2.5 h-2.5 rounded-full bg-yellow-400 border border-yellow-600"></span>
            Probes ({{ props.workflow.monitors.probes.length }})
          </label>
          <label v-if="(props.workflow.monitors?.cross_sections || []).length"
                 class="flex items-center gap-2 cursor-pointer text-slate-700">
            <input type="checkbox" v-model="showCrossSectionOverlay" />
            <span class="inline-block w-2.5 h-2.5 border border-violet-600 bg-violet-400/30"></span>
            Cross-sections ({{ props.workflow.monitors.cross_sections.length }})
          </label>
        </div>

        <!-- Patch visibility + legend (top-right, geometry mode) -->
        <div
          v-if="(patchCounts.length || regional?.available) && geometryPatchPanelOpen"
          class="absolute top-3 right-3 max-h-[70%] overflow-y-auto bg-white/95 backdrop-blur border border-slate-200 rounded px-3 py-2 space-y-1 shadow-sm"
          :style="{ fontSize: `${11 * patchLegendScale}px` }"
        >
          <div class="flex items-center justify-between gap-3 mb-1">
            <button type="button" :aria-expanded="geometryPatchPanelOpen" @click="geometryPatchPanelOpen = false" class="text-left font-medium text-slate-700">{{ canInspectGeometryHierarchy ? 'Geometry groups' : 'Patches' }} <span aria-hidden="true">▾</span></button>
            <div class="flex items-center gap-1">
              <button
                v-if="patchCounts.some(p => effectiveGeomVisibility[p.patchId] === false)"
                type="button"
                class="rounded border border-slate-300 bg-white px-1.5 h-5 text-[9px] text-blue-700 hover:bg-blue-50"
                title="Restore every hidden patch"
                @click="showAllGeomPatches"
              >Show All</button>
              <div v-if="!canInspectGeometryHierarchy" class="inline-flex rounded border border-slate-300 overflow-hidden bg-white">
              <button
                type="button"
                class="w-5 h-5 leading-none text-slate-600 hover:bg-slate-100 disabled:opacity-35"
                :disabled="patchLegendScale <= 0.75"
                title="Smaller patch legend"
                @click="resizePatchLegend(-0.1)"
              >−</button>
              <button
                type="button"
                class="w-5 h-5 leading-none border-l border-slate-300 text-slate-600 hover:bg-slate-100 disabled:opacity-35"
                :disabled="patchLegendScale >= 1.6"
                title="Larger patch legend"
                @click="resizePatchLegend(0.1)"
              >+</button>
              </div>
              <button type="button" class="h-5 w-5 rounded border border-slate-300 bg-white leading-none text-slate-500 hover:text-slate-900" title="Hide Patches panel" aria-label="Hide Patches panel" @click="geometryPatchPanelOpen = false">×</button>
            </div>
          </div>
          <RegionalSurfaces v-if="regional?.available && !canInspectGeometryHierarchy" place="geometry" />
          <template v-if="!canInspectGeometryHierarchy">
          <div
            v-for="p in patchCounts"
            :key="p.patchId"
            class="flex items-center gap-2 rounded px-1 py-0.5 cursor-pointer whitespace-nowrap"
            :class="[
              selectedPatchIds.includes(p.patchId) ? 'bg-blue-50 text-blue-800' : 'hover:bg-slate-50',
              effectiveGeomVisibility[p.patchId] === false ? 'text-slate-400' : 'text-slate-800',
            ]"
            :title="selectedBodyId && selectedBodyId === p.bodyId ? `Part of selected body: ${p.bodyId}` : p.name"
            @click="selectPatchFromLegend(p)"
          >
            <input
              type="checkbox"
              :checked="effectiveGeomVisibility[p.patchId] ?? true"
              :aria-label="effectiveGeomVisibility[p.patchId] === false ? `Show patch ${p.name}` : `Hide patch ${p.name}`"
              @click.stop
              @change.stop="toggleGeomPatch(p.patchId)"
            />
            <span class="inline-block rounded-sm border border-slate-300 shrink-0"
                  :style="{ width: `${12 * patchLegendScale}px`, height: `${12 * patchLegendScale}px`, background: geometrySwatch(p) }"
            />
            <span class="font-mono text-slate-800">{{ p.name }}</span>
            <span v-if="selectedBodyId && selectedBodyId === p.bodyId" class="ml-auto text-[8px] uppercase tracking-wide text-blue-600">body</span>
          </div>
          </template>
          <template v-if="canInspectGeometryHierarchy">
            <button v-if="geometryInspection.open_enclosure_face_ids?.length" type="button"
              class="border border-slate-200 px-2 py-1 text-[9px] text-blue-700" @click="toggleOpenEnclosure"
            >{{ openEnclosure ? 'Close enclosure' : 'Open enclosure' }}</button>
            <GeometryGroupPanel
              :key="`${props.caseGeneration}:${props.caseScopeKey}`"
              :groups="groupAppearance.groups" :states="displayGroupStates" :has-faces="canInspectGeometryFaces"
              :visibility="effectiveGeomVisibility" :face-names="groupFaceNames" :body-names="groupBodyNames"
              :selected-ids="selectedPatchIds" :selected-body="selectedBodyId" :face-bodies="cadFaceBody"
              :diagnostics="cadPatchDiagnostics" :editable-patches="false"
              @create="openNamedGroupEditor($event)" @edit="openNamedGroupEditor($event.entity_kind, $event)"
              @remove="deleteNamedGroup" @select="selectCadPatchGroup"
              @member="applyGeometryTreeCommand({ type: 'select', kind: $event.kind, faceId: $event.id, bodyId: $event.id })"
              @toggle="toggleDisplayGroup" @isolate="isolateDisplayGroup"
              @edit-patch="openCadPatchEditor"
            />
            <div v-if="cadPatchDiagnostics.unresolved_assignments?.length" class="px-1 py-1 text-[9px] text-rose-700">{{ cadPatchDiagnostics.unresolved_assignments.length }} unresolved face assignment(s)</div>

            <div v-if="cadPatchDiagnostics.unresolved_rematches?.length" class="px-1 py-1 text-[9px] text-rose-700">
              {{ cadPatchDiagnostics.unresolved_rematches.length }} face rematch(es) have no reliable candidate
            </div>

          </template>
        </div>
        <button
          v-else-if="patchCounts.length || regional?.available"
          type="button"
          class="absolute top-3 right-3 z-30 rounded border border-slate-300 bg-white/95 px-2 py-1 text-[10px] font-semibold uppercase tracking-widest text-slate-600 shadow-sm hover:border-blue-400 hover:text-blue-700"
          title="Show geometry visibility and groups" data-open-surfaces
          :aria-expanded="geometryPatchPanelOpen"
          @click="geometryPatchPanelOpen = true"
        >{{ canInspectGeometryHierarchy ? 'Geometry groups' : 'Patches' }} ▸ · {{ regional?.available ? regional.inventory.rows.length : canInspectGeometryHierarchy ? groupAppearance.groups.length : patchCounts.length }}</button>

        <SettingsPage v-if="namedGroupEditor" auto-show panel-role="dialog" aria-label="Geometry group"
          class="geometry-group-page" @close="namedGroupEditor = null">
            <form class="flex max-h-full w-full flex-col bg-white text-xs" @submit.prevent="saveNamedGroup">
              <div class="mb-3 flex items-center justify-between">
                <h2 class="font-semibold">{{ namedGroupEditor.group_id ? 'Edit group' : 'Create group' }}</h2>
                <button type="button" title="Close group editor" @click="namedGroupEditor = null"><X :size="16" /></button>
              </div>
              <label class="mb-2 flex items-center gap-3">{{ uiText('common.name') }}<input v-model="namedGroupEditor.name" aria-label="Group name" maxlength="80" required autofocus class="min-w-0 flex-1 border border-slate-300 px-2 py-1.5" /></label>
              <label class="mb-2 flex items-center gap-3">Members
                <select v-model="namedGroupEditor.entity_kind" aria-label="Group entity kind" :disabled="Boolean(namedGroupEditor.group_id)" class="border border-slate-300 px-2 py-1" @change="namedGroupEditor.member_ids = []">
                  <option value="face" :disabled="!canInspectGeometryFaces">Faces</option><option value="body">Bodies</option>
                </select>
                <span class="ml-auto text-slate-500">{{ namedGroupEditor.member_ids.length }} selected</span>
              </label>
              <input v-model="namedGroupSearch" aria-label="Search group members" placeholder="Search members" class="mb-2 border border-slate-300 px-2 py-1.5" />
              <div class="min-h-20 overflow-y-auto border-y border-slate-100 py-1">
                <label v-for="member in groupMemberOptions" :key="member.id" class="flex items-center gap-2 py-1">
                  <input v-model="namedGroupEditor.member_ids" type="checkbox" :value="member.id" :aria-label="`Member ${member.id}`" />
                  <span class="min-w-0 truncate" :title="member.id">{{ member.name }}<span v-if="member.bodyName" class="ml-2 text-[10px] text-slate-400">{{ member.bodyName }}</span></span>
                </label>
                <div v-for="id in namedGroupEditor.member_ids.filter(id => !(namedGroupEditor.entity_kind === 'body' ? groupBodyNames : groupFaceNames)[id])" :key="id" class="flex items-center gap-2 py-1 text-amber-700">
                  <span class="min-w-0 flex-1 truncate" :title="id">Missing member: {{ id }}</span><button type="button" title="Remove missing member" @click="namedGroupEditor.member_ids = namedGroupEditor.member_ids.filter(value => value !== id)"><X :size="12" /></button>
                </div>
              </div>
              <div v-if="namedGroupError" role="alert" class="mt-2 text-rose-700">{{ namedGroupError }}</div>
              <div class="mt-3 flex justify-end gap-2">
                <button type="button" class="border border-slate-300 px-3 py-1.5" @click="namedGroupEditor = null">{{ uiText('common.cancel') }}</button>
                <button type="submit" class="bg-blue-600 px-3 py-1.5 text-white">Save group</button>
              </div>
            </form>
        </SettingsPage>
        <div
          v-if="geometrySelectionContext"
          ref="geometrySelectionContextMenu"
          data-testid="geometry-selection-context-menu"
          class="absolute z-50 max-h-80 w-60 overflow-y-auto rounded border border-slate-300 bg-white p-1 text-[11px] shadow-xl"
          :style="{ left: `${geometrySelectionContext.x}px`, top: `${geometrySelectionContext.y}px` }"
          @pointerdown.stop
          @contextmenu.prevent.stop
        >
          <ViewportSelectionModes :mode="selectionMode" @choose="chooseContextSelectionMode" />
          <ReferenceActions v-if="geometrySelectionContext.targetKind !== 'empty' && (geometrySelectionContext.patchId || geometrySelectionContext.bodyId)" @choose="referenceGeometrySelection" />
          <template v-if="canInspectGeometryHierarchy">
            <div class="px-2 py-1.5">
              <div class="text-[9px] font-semibold uppercase tracking-widest text-slate-400">{{ geometrySelectionContext.targetKind === 'empty' ? 'Viewport' : geometrySelectionContext.targetKind }}</div>
              <div v-if="geometrySelectionContext.targetKind !== 'empty'" class="mt-0.5 truncate font-mono text-[9px] text-slate-700" :title="geometrySelectionContext.patchId || geometrySelectionContext.bodyId">
                {{ geometrySelectionContext.targetKind === 'face' ? (browserFace(geometrySelectionContext.patchId)?.displayName || geometrySelectionContext.patchId) : (browserBody(geometrySelectionContext.bodyId)?.displayName || geometrySelectionContext.bodyId) }}
              </div>
            </div>
            <div v-if="geometrySelectionContext.targetKind !== 'empty'" class="border-t border-slate-100 pt-1">
              <button type="button" class="flex w-full items-center gap-2 rounded px-2 py-1.5 text-left hover:bg-blue-50" @click="editSelectedInStudio"><Pencil :size="13" />{{ uiText('project.editGeometrySource') }}</button>
              <button v-if="geometrySelectionContext.targetKind === 'face'" type="button" class="flex w-full items-center gap-2 rounded px-2 py-1.5 text-left hover:bg-slate-50" @click="runGeometryContextCommand('hide-face')"><EyeOff :size="13" />Hide Face</button>
              <button v-if="geometrySelectionContext.targetKind === 'body' || canInspectGeometryFaces" type="button" class="flex w-full items-center gap-2 rounded px-2 py-1.5 text-left hover:bg-slate-50" @click="runGeometryContextCommand('create-group')"><Plus :size="13" />Create {{ geometrySelectionContext.targetKind === 'body' ? 'Body' : 'Face' }} Group...</button>
              <button v-for="group in contextFaceGroups" :key="group.group_id" type="button" class="flex w-full items-center gap-2 rounded px-2 py-1.5 text-left hover:bg-slate-50" :title="`Hide ${group.face_ids.length} faces in ${group.name}`" @click="runGeometryContextCommand('hide-group', group.group_id)"><EyeOff :size="13" class="shrink-0" /><span class="min-w-0 break-words">Hide Group · {{ group.name }}</span></button>
              <button type="button" class="flex w-full items-center gap-2 rounded px-2 py-1.5 text-left hover:bg-slate-50" @click="runGeometryContextCommand('hide-body')"><EyeOff :size="13" />Hide Parent Body</button>
              <button type="button" class="flex w-full items-center gap-2 rounded px-2 py-1.5 text-left hover:bg-slate-50" @click="runGeometryContextCommand('isolate')"><Focus :size="13" />Isolate</button>
              <button type="button" class="flex w-full items-center gap-2 rounded px-2 py-1.5 text-left hover:bg-slate-50" @click="runGeometryContextCommand('show-all')"><Eye :size="13" />Show All</button>
              <div class="my-1 border-t border-slate-100"></div>
              <button v-if="geometrySelectionContext.targetKind === 'face' && isFreeCadGeometry" type="button" class="flex w-full items-center gap-2 rounded px-2 py-1.5 text-left hover:bg-blue-50" @click="runGeometryContextCommand('assign')"><Plus :size="13" />Assign to Patch…</button>

              <button type="button" class="flex w-full items-center gap-2 rounded px-2 py-1.5 text-left hover:bg-blue-50" @click="runGeometryContextCommand('inspect')"><ScanSearch :size="13" />Inspect Properties</button>
            </div>
            <button v-else type="button" class="flex w-full items-center gap-2 rounded px-2 py-1.5 text-left hover:bg-slate-50" @click="runGeometryContextCommand('show-all')"><Eye :size="13" />Show All</button>
          </template>
          <template v-else>
          <template v-if="geometrySelectionContext.patchId && selectionMode !== 'pointer'">
            <div class="my-1 border-t border-slate-200"></div>
            <div class="px-2 py-1">
              <div class="truncate font-mono text-[10px] text-slate-700">{{ geometrySelectionContext.patchId }}</div>
              <div class="text-[9px]" :class="geometrySelectionContext.assigned ? 'text-emerald-700' : 'text-amber-700'">{{ geometrySelectionContext.assigned ? 'Boundary condition assigned' : 'Unassigned' }}</div>
            </div>
            <button v-if="isFreeCadGeometry" type="button" class="w-full rounded px-2 py-1.5 text-left hover:bg-blue-50" @click="openCadPatchEditor()">Assign selected face(s) to CFD patch</button>
            <template v-else>
              <button type="button" class="w-full rounded px-2 py-1.5 text-left hover:bg-blue-50" @click="openBoundaryEditor(false)">View Boundary Condition</button>
              <button type="button" class="w-full rounded px-2 py-1.5 text-left hover:bg-blue-50" @click="openBoundaryEditor(true)">Assign/Edit Boundary Condition</button>
            </template>
          </template>
          </template>
        </div>

        <div v-if="cadInspectTarget" class="absolute bottom-3 right-3 z-50 w-80 rounded border border-slate-300 bg-white text-[10px] shadow-xl" data-testid="cad-inspect-properties">
          <div class="flex items-center justify-between border-b border-slate-100 px-3 py-2">
            <div class="min-w-0">
              <div class="truncate font-semibold text-slate-800">{{ cadInspectTarget.displayName }}</div>
              <div class="truncate font-mono text-[8px] text-slate-400" :title="cadInspectTarget.stableId">{{ cadInspectTarget.stableId }}</div>
            </div>
            <button type="button" class="h-6 w-6 text-slate-500" aria-label="Close CAD properties" @click="cadInspectTarget = null">×</button>
          </div>
          <div class="grid grid-cols-[96px_1fr] gap-x-2 gap-y-1 p-3 text-slate-600">
            <span class="text-slate-400">Name origin</span><span>{{ cadInspectTarget.nameOrigin }} · {{ Number(cadInspectTarget.confidence || 0).toFixed(2) }}</span>
            <template v-if="cadInspectTarget.metadata?.surface_type">
              <span class="text-slate-400">Surface</span><span>{{ cadInspectTarget.metadata.surface_type }}</span>
              <span class="text-slate-400">Area</span><span>{{ Number(cadInspectTarget.metadata.area_m2 || 0).toPrecision(6) }} m²</span>
              <span class="text-slate-400">Centroid</span><span class="font-mono">{{ cadInspectTarget.metadata.centroid_m?.map(value => Number(value).toPrecision(5)).join(', ') }}</span>
              <span class="text-slate-400">{{ uiText('results.normal') }}</span><span class="font-mono">{{ cadInspectTarget.metadata.normal?.map(value => Number(value).toPrecision(4)).join(', ') || 'curved' }}</span>
              <span class="text-slate-400">CFD role</span><span>{{ cadInspectTarget.cfdRole || 'Unassigned' }}</span>
            </template>
            <template v-else>
              <span class="text-slate-400">Source label</span><span>{{ cadInspectTarget.sourceLabel || 'none' }}</span>
              <span class="text-slate-400">Faces</span><span>{{ cadInspectTarget.faces?.length || 0 }}</span>
              <span class="text-slate-400">Volume</span><span>{{ Number(cadInspectTarget.metadata?.volume_m3 || 0).toPrecision(6) }} m³</span>
            </template>
          </div>
        </div>

        <div
          v-if="measurementMode || measurementItems.length || measurementError"
          class="absolute bottom-3 left-[108px] z-30 w-[340px] max-h-[48%] overflow-hidden rounded-lg border border-cyan-200 bg-white/95 shadow-lg backdrop-blur"
        >
          <div class="flex items-center justify-between gap-2 border-b border-slate-200 px-2.5 py-2">
            <div>
              <div class="text-[10px] font-semibold uppercase tracking-widest text-cyan-700">Measurements</div>
              <div class="text-[10px] text-slate-500">world coordinates · geometry unchanged</div>
            </div>
            <div class="inline-flex overflow-hidden rounded border border-slate-300">
              <button type="button" class="px-2 py-0.5 text-[10px]" :class="measurementUnit === 'm' ? 'bg-cyan-600 text-white' : 'bg-white text-slate-600'" @click="setMeasurementUnit('m')">m</button>
              <button type="button" class="border-l border-slate-300 px-2 py-0.5 text-[10px]" :class="measurementUnit === 'mm' ? 'bg-cyan-600 text-white' : 'bg-white text-slate-600'" @click="setMeasurementUnit('mm')">mm</button>
            </div>
          </div>
          <div v-if="measurementMode" class="flex items-center justify-between gap-2 bg-cyan-50 px-2.5 py-1.5 text-[10px] text-cyan-900">
            <span>
              {{ measurementMode === 'distance' && measurementPoints.length ? 'Select second point' : measurementMode === 'polyline' ? `${measurementPoints.length} polyline points` : `Select ${measurementMode}` }}
              · Esc cancels
            </span>
            <button v-if="measurementMode === 'polyline'" type="button" class="rounded border border-cyan-400 bg-white px-2 py-0.5 disabled:opacity-40"
                    :disabled="measurementPoints.length < 2" @click="finishPolyline">Finish</button>
          </div>
          <div v-if="measurementError" class="border-b border-slate-200 bg-amber-50 px-2.5 py-1.5 text-[10px] leading-snug text-amber-800">
            {{ measurementError }}
          </div>
          <div v-if="measurementItems.length" class="max-h-56 overflow-y-auto p-1.5 space-y-1">
            <div
              v-for="item in measurementItems"
              :key="item.id"
              class="rounded border px-2 py-1.5 text-[10px]"
              :class="selectedMeasurement === item.id ? 'border-amber-400 bg-amber-50' : 'border-slate-200 bg-white hover:border-cyan-300'"
              @mouseenter="selectedMeasurement = item.id"
              @click="selectedMeasurement = item.id"
            >
              <div class="flex items-start justify-between gap-2">
                <div class="min-w-0">
                  <div class="font-mono font-semibold text-slate-800 break-words">{{ measurementSummary(item, measurementUnit) }}</div>
                  <div v-if="item.type === 'distance'" class="mt-0.5 font-mono text-slate-500">
                    Δx {{ formatMeasurementValue(item.delta[0], 1, measurementUnit) }} · Δy {{ formatMeasurementValue(item.delta[1], 1, measurementUnit) }} · Δz {{ formatMeasurementValue(item.delta[2], 1, measurementUnit) }}
                  </div>
                  <div v-if="item.type === 'distance'" class="font-mono text-slate-400 break-words">
                    P1 ({{ item.first.map(value => formatMeasurementValue(value, 1, measurementUnit)).join(', ') }})<br>
                    P2 ({{ item.second.map(value => formatMeasurementValue(value, 1, measurementUnit)).join(', ') }})
                  </div>
                  <div v-if="item.type === 'polyline'" class="mt-0.5 font-mono text-slate-500">
                    {{ item.segments.length }} segments · {{ item.segments.map(value => formatMeasurementValue(value, 1, measurementUnit)).join(' + ') }}
                  </div>
                  <div v-if="item.type === 'edge'" class="mt-0.5 text-slate-500">{{ item.semantics }} · {{ item.targetName }}</div>
                  <div v-if="item.type === 'body'" class="mt-0.5 text-slate-500">
                    area {{ formatMeasurementValue(item.surfaceArea, 2, measurementUnit) }}<span v-if="item.centroid"> · centroid ({{ item.centroid.map(value => formatMeasurementValue(value, 1, measurementUnit)).join(', ') }})</span>
                  </div>
                  <div v-if="item.type === 'patch-area' && item.centroid" class="mt-0.5 font-mono text-slate-500">
                    centroid ({{ item.centroid.map(value => formatMeasurementValue(value, 1, measurementUnit)).join(', ') }})
                    <span v-if="item.normal"> · normal ({{ item.normal.map(value => Number(value).toFixed(3)).join(', ') }})</span>
                  </div>
                </div>
                <div class="flex shrink-0 items-center gap-0.5">
                  <button type="button" class="rounded px-1 hover:bg-slate-100" :title="item.visible === false ? 'Show' : 'Hide'" @click.stop="updateMeasurement(item.id, { visible: item.visible === false })">{{ item.visible === false ? '◌' : '◉' }}</button>
                  <button type="button" class="rounded px-1 hover:bg-slate-100" :title="item.pinned ? 'Unpin' : 'Pin'" @click.stop="updateMeasurement(item.id, { pinned: !item.pinned })">{{ item.pinned ? '◆' : '◇' }}</button>
                  <button type="button" class="rounded px-1 hover:bg-slate-100" title="Copy value" @click.stop="copyMeasurement(item)">⧉</button>
                  <button type="button" class="rounded px-1 text-rose-600 hover:bg-rose-50" title="Delete measurement" @click.stop="deleteMeasurement(item.id)">×</button>
                </div>
              </div>
            </div>
          </div>
          <div v-else-if="!measurementMode" class="px-3 py-2 text-[10px] italic text-slate-500">No saved measurements.</div>
        </div>

        <div
          v-if="measurementContext"
          class="absolute z-50 w-56 rounded border border-slate-300 bg-white p-1 text-[11px] shadow-xl"
          :style="{ left: `${measurementContext.x}px`, top: `${measurementContext.y}px` }"
        >
          <div class="truncate border-b border-slate-200 px-2 py-1 font-mono text-[10px] text-slate-500" :title="measurementContext.targetName">
            {{ measurementContext.targetName || 'Selected surface' }}
          </div>
          <ReferenceActions v-if="measurementContext.targetName" @choose="referenceMeasurementTarget" />
          <button type="button" class="w-full rounded px-2 py-1.5 text-left hover:bg-cyan-50" @click="applyContextMeasurement('point')">
            {{ measurementPoints.length ? 'Measure to this point' : 'Set as first point' }}
          </button>
          <button type="button" class="w-full rounded px-2 py-1.5 text-left hover:bg-cyan-50" @click="applyContextMeasurement('edge')">Measure triangulation edge</button>
          <button type="button" class="w-full rounded px-2 py-1.5 text-left hover:bg-cyan-50" @click="applyContextMeasurement('triangle-area')">Measure rendered triangle</button>
          <button
            v-if="!isFreeCadGeometry"
            type="button"
            disabled
            class="w-full cursor-not-allowed rounded px-2 py-1.5 text-left text-slate-400"
            title="The current STL/boundary transport has no stable CAD-face identity; a coplanar triangle flood-fill could merge separate intended faces."
          >
            Coplanar CAD face unavailable
          </button>
          <button type="button" class="w-full rounded px-2 py-1.5 text-left hover:bg-cyan-50" @click="applyContextMeasurement('patch-area')">{{ isFreeCadGeometry ? 'Measure exact CAD face area' : 'Measure module / patch area' }}</button>
          <button type="button" class="w-full rounded px-2 py-1.5 text-left hover:bg-cyan-50" @click="applyContextMeasurement('bbox')">Measure bounding box</button>
          <button type="button" class="w-full rounded px-2 py-1.5 text-left hover:bg-cyan-50 disabled:cursor-not-allowed disabled:text-slate-400"
                  :disabled="measurementContext.volumeRepresentation !== 'compiled-solid'"
                  :title="measurementContext.volumeRepresentation === 'compiled-solid' ? 'Validate topology and measure the compiled body' : 'Volume requires an accurate compiled OpenSCAD solid'"
                  @click="applyContextMeasurement('body')">Measure body volume</button>
          <div class="my-1 border-t border-slate-200"></div>
          <button type="button" class="w-full rounded px-2 py-1.5 text-left text-rose-700 hover:bg-rose-50" @click="clearMeasurements(); measurementContext = null">Clear all measurements</button>
        </div>

        <!-- Hint (top-right) -->
        <div v-if="meshData && effectiveMode === 'geometry'" class="absolute top-2 left-2 bg-white/90 backdrop-blur border border-slate-200 rounded px-2 py-1 text-[10px] text-slate-500 pointer-events-none">
          {{ measurementMode ? 'click to measure · Esc exits · camera drag/pan/zoom remains active' : selectionMode === 'pointer' ? 'drag rotate · middle/right-drag pan · scroll zoom' : `click to select ${selectionMode} · drag still navigates · Esc clears` }}
        </div>
      </div>

      <OrientationGizmo
        v-if="sharedCamera && !showPlan && !showBlock"
        :camera-state="sharedCamera"
        @view="viewAlongAxis"
      />
    </div>

    <KonvaAnnotator v-if="annotatorOpen"
      :open="annotatorOpen"
      :screenshot="screenshot"
      :case-path="annotationScope?.casePath || ''"
      :camera-state="annotationScope?.camera"
      :resolve-marks="resolveAnnotationMarks"
      :geometry-context="annotationScope?.geometryContext || {}"
      :initial-intent="annotationPreset.text"
      :initial-tool="annotationPreset.tool"
      @close="annotatorOpen = false"
      @submit="onAnnotationSubmit"
    />
  </section>
</template>

<style>
.region-inspection > :not(.region-preview-target) { visibility:hidden; }
dialog.geometry-group-page { margin:auto; width:min(28rem,94vw); max-height:85vh; border:1px solid #cbd5e1; border-radius:6px; padding:16px; }
dialog.geometry-group-page::backdrop { background:#0003; }
</style>
