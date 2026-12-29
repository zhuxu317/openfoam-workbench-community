<script setup>
import { formatDomainSize } from '../lib/blockDomain'
import ExternalFlowEditor from './ExternalFlowEditor.vue'
import { flowKey } from '../lib/externalFlow'
import { inject } from 'vue'
import { setupText as tr } from '../utils/guidedSetup'
const externalFlow = inject(flowKey, null)
const fitInspector = inject('fitInspector', () => {})
import SectionHelp from './SectionHelp.vue'
import GuidedSetupPanel from './GuidedSetupPanel.vue'
import PhysicsSetup from './PhysicsSetup.vue'
import { setupSectionFor, setupSectionTitle, physicsGroups } from '../utils/guidedSetup.js'
import { uiText, labelById, formatCount, reasonMessage } from '../i18n/index.js'
import { geometryAuthoring } from '../utils/geometryAuthoring.js'
import { geometryMeasure } from '../utils/geometryUnits.js'
import { computed, reactive, ref, watch, onMounted, onUnmounted } from 'vue'
import { buildSprinklerArray } from '../utils/sprinklerPresets.js'
import axios, { isCancel } from 'axios'
import { solverClient } from '../lib/solverClient.js'
import { geometryClient } from '../lib/geometryClient.js'
import { openScadClient } from '../lib/openScadClient.js'
import { visionClient } from '../lib/visionClient.js'
import { benchmarkClient } from '../lib/benchmarkClient.js'
import { paperClient } from '../lib/paperClient.js'
import { suppressionClient } from '../lib/suppressionClient.js'
import { monitorClient } from '../lib/monitorClient.js'
import { caseClient } from '../lib/caseClient.js'
import { initialClient } from '../lib/initialClient.js'
import { buildSolverRequest, normalizeRunExecution } from '../utils/solverExecution.js'
import { useSolverRunController } from '../lib/solverRunController.js'
import { RefreshCw } from '@lucide/vue'

import ParamRow from './ParamRow.vue'
import MeshProperties from './MeshProperties.vue'
import MeshResolution from './MeshResolution.vue'
import RegionProperties from './RegionProperties.vue'
import GeometryMeshPanel from './GeometryMeshPanel.vue'
import ManagedBoxProperties from './ManagedBoxProperties.vue'
import RunControlFields from './RunControlFields.vue'
import PhysicsProperties from './PhysicsProperties.vue'
import { registryNodesFor, registryPhysicsFor } from '../utils/treeNavigationModel.js'
import NativeNumericsProperties from './NativeNumericsProperties.vue'
import PropertyGroup from './PropertyGroup.vue'
import PropertyRow from './PropertyRow.vue'
import PropertyNotice from './PropertyNotice.vue'
import PropertyActions from './PropertyActions.vue'
import { meshAvailability, MESH_PROPERTY_NODES } from '../utils/propertyPanels.js'
import RansStepProperties from './RansStepProperties.vue'
import GeometryEvidence from './GeometryEvidence.vue'
import DraftComponents from './DraftComponents.vue'
import SavedMonitorDetails from './SavedMonitorDetails.vue'
import ResultsProperties from './ResultsProperties.vue'
import SceneProperties from './SceneProperties.vue'
import NativeBoundaryProperties from './NativeBoundaryProperties.vue'
import SurfaceInspector from './SurfaceInspector.vue'
import { useSurfaces } from '../lib/surfaceSelection'
import { SlidersHorizontal } from '@lucide/vue'
import BoundaryReview from './BoundaryReview.vue'
import VentolaMesh from './VentolaMesh.vue'
import { reviewedPatches, twoLayerConfiguration } from '../utils/regionalBoundaries.js'
import ManagedBoundaryProperties from './ManagedBoundaryProperties.vue'
import ResidualChart from './ResidualChart.vue'
import RunExecutionPanel from './RunExecutionPanel.vue'
import ChtVerification from './ChtVerification.vue'
import NativeStartupPanel from './NativeStartupPanel.vue'
import ChannelVerificationPanel from './ChannelVerificationPanel.vue'
import SolverDecisionDialog from './SolverDecisionDialog.vue'
import { invalidateCaseAssets } from '../stores/caseAssets'
import { llmHeaders, llmSelection, loadLlmSelection } from '../stores/llmSelection'
import { workflowMeshAvailable } from '../utils/caseScope'
import { meshPatchTypeMap } from '../utils/blockMeshAgent'
import { editorFromTransform } from "../utils/freecadTransform"
import { buildGeometryBrowser, cadPatchGroupForFace } from '../utils/geometryBrowser'

import { geometryPresentationState } from '../utils/propertiesGeometryModel.js'
import { boundaryAssignmentStatus, boundaryLabelSource, mergeBoundaryLabels, savedBoundaryRole } from '../utils/boundaryLabels'
import { componentIdentity } from '../utils/engineeringMarkers'
import { selectedSavedMonitor } from '../utils/savedMonitor'
import { useSolverSelectionController } from '../lib/solverSelectionController.js'
import { useSourcePropertiesController } from '../lib/sourcePropertiesController.js'
import { useInitialConditionsController } from '../lib/initialConditionsController.js'
import { useMonitorController } from '../lib/monitorController.js'
import { usePhysicsController } from '../lib/physicsController.js'
import { useMaterialController } from '../lib/materialController.js'
import { useResultsController } from '../lib/resultsController.js'

const props = defineProps({
  externalSourceConflict: Boolean,
  workflow: { type: Object, required: true },
  session: { type: Object, default: null },
  selected: { type: String, default: '' },
  dynamicChildren: { type: Object, required: true },
  caseNavigation: { type: Object, default: null },
  focusedParam: { type: String, default: '' },
  geometryBoundaryBusy: { type: Boolean, default: false },
  geometryBoundaryError: { type: String, default: '' },
  engineeringMarkers: { type: Array, default: () => [] },
  configurationEditor: { type: Object, default: null },
  reviewSaved: { type: Object, default: null },
  createReviewRequest: { type: Function, default: null },
  sceneLibrary: Object,
  sceneDisplayStatus: Object,
})
const managedDeviceKind = computed(() => {
  if (!props.workflow.configurationDraft) return ''
  if (props.selected === 'geom_ignitors' || props.selected.startsWith('draft_ignitor:')) return 'ignitors'
  if (props.selected === 'geom_sprinklers' || props.selected.startsWith('draft_sprinkler:')) return 'sprinklers'
  if (props.selected === 'geom_materials') return 'materials'
  return ''
})
const managedDevice = computed(() => {
  const kind = managedDeviceKind.value
  if (!kind || !props.selected.includes(':')) return null
  const id = props.selected.slice(props.selected.indexOf(':') + 1)
  return props.workflow.configurationDraft[kind]?.find(item => componentIdentity(item, kind) === id)
})
const savedMonitor = computed(() => selectedSavedMonitor(props.workflow, props.selected))
const nativePatchFields = computed(() => sessionEvidence.value?.native_boundary_conditions?.[selectedPatch.value] || {})
const selectedSavedBoundaryRole = computed(() => savedBoundaryRole(props.workflow, selectedPatch.value))
const recordedBoundaryRole = computed(() => {
  const label = labelFor(selectedPatch.value)
  return label?.review_status !== 'needs_review' && [undefined, 'existing', 'manual', 'metadata'].includes(label?.label_source)
    ? boundaryAssignmentStatus(label).role : ''
})
const selectedBoundaryRole = computed(() => selectedSavedBoundaryRole.value || recordedBoundaryRole.value)
const displayedPatchFields = computed(() => Object.keys(nativePatchFields.value).length ? nativePatchFields.value
  : Object.fromEntries(Object.entries(labelFor(selectedPatch.value)?.field_boundary_conditions || {})
    .map(([field, type]) => [field, { type, source: `0/${field}` }])))
const boundaryRoleMismatch = computed(() => selectedSavedBoundaryRole.value && recordedBoundaryRole.value
  && selectedSavedBoundaryRole.value !== recordedBoundaryRole.value)
const boundaryBlocked = computed(() => props.externalSourceConflict || props.session?.draft?.dirty || props.session?.draft?.conflict)
const thermalTeaching = computed(() => twoLayerConfiguration(props.workflow.configurationDraft))
const boundaryReview = computed(() => props.workflow.caseStatus?.boundary_review)
const declaredRows = computed(() => reviewedPatches(props.workflow))
const surfaces = useSurfaces()
const editingBoundary = ref(false)
function setBoundaryDraft(value) {
  editingBoundary.value = value
  emit('boundary-draft', value)
}
const compareSurfaces = computed(() => !editingBoundary.value && surfaces?.mapped && surfaces.chosen.length > 1 &&
  surfaces.chosen.includes(selectedPatch.value) && surfaces.chosen.every(id => surfaces.inventory.index.has(id)))
const reviewedPatch = computed(() => declaredRows.value.find(row => row.id === selectedPatch.value))
const ventola = computed(() => boundaryReview.value?.adapter === 'ventola-v1')
const ventolaRef = ref(null)
const thermalBlocked = computed(() => {
  const draft = props.configurationEditor?.boundaryContext
  return !!(props.session?.draft?.dirty || draft?.dirty || draft?.busy || draft?.incoming || draft?.invalid)
})
const sessionEvidence = computed(() => props.session?.evidence.caseStatus || props.workflow.caseStatus || {})
const plannedBoxBoundary = computed(() => props.workflow.configurationDraft?.editor_origin === 'manual_box_v1'
  && !sessionEvidence.value.has_mesh && !sessionEvidence.value.has_blockmesh
  && !Object.keys(nativePatchFields.value).length
  && !sessionEvidence.value.mesh_boundary_patches?.some(patch => patch.name === selectedPatch.value))
const emit = defineEmits(['update', 'hover-param', 'register-client-refs', 'open-source', 'assign-geometry-boundary', 'draft-change', 'saved-input', 'locate-engineering', 'open-configuration', 'edit-geometry-source', 'generate-tutorial-mesh', 'mesh-published', 'open-log','reference','select','scene-action','plan-observed','case-evidence','channel-environment','preview-location','locate-location','open-project','settings-menu', 'boundary-saved', 'boundary-draft', 'physical-model-status'])
const geometryEditing=computed(()=>geometryAuthoring(props.workflow,props.caseNavigation))
const sceneSelected=computed(()=>props.selected==='results_scenes' || props.selected.startsWith('results_scene:'))
const postProcessingSelected=computed(()=>props.selected.startsWith('results_') && props.selected!=='results_vtk' && !sceneSelected.value)
const resultsPropertiesRef=ref(null)
const postProcessingOpened=ref(false)
watch(postProcessingSelected,value=>{if(value)postProcessingOpened.value=true},{immediate:true})
const meshActionLabel = computed(() => {
  const action = workflowMeshAvailable(props.workflow)
  && props.workflow.geometry?.params?.mesh_pending !== true
    ? 'Regenerate mesh'
    : 'Generate mesh'
  return props.workflow.suppression?.surface_film ? `${action} + film` : action
})

// ---------- viewport linking ----------------------------------------------
// When the user hovers a geometry parameter row, broadcast its name so the
// 3D viewport can draw a dimension overlay (or highlight the corresponding
// cells, for count params). A short debounce on the leave avoids flicker
// when the cursor passes between adjacent rows in the grid.
let _hoverClearTimer = null
function hoverParam(name) {
  if (_hoverClearTimer) { clearTimeout(_hoverClearTimer); _hoverClearTimer = null }
  if (name) {
    emit('hover-param', name)
  } else {
    _hoverClearTimer = setTimeout(() => emit('hover-param', ''), 60)
  }
}
watch(() => props.selected, (selected, previous) => {
  if (previous === 'geom_params' && selected !== previous) hoverParam('')
})

// ---------- form state (persists across navigation) ------------------------

const geom = reactive({
  case_name: 'ui_case',
  nx: 2, ny: 2, nz: 3,
  unit: 1.0, flue: 0.15, base_z: 0.33,
  pad_x: 1.5, pad_y: 1.5, pad_top: 1.5,
  shelf_thickness: 0.0, tier_gap: 0.0,
  mesh_size_in: 0.22, mesh_size_out: 0.55,
  mesh_method: 'snappy',     // 'snappy' | 'gmsh'
})
const geomBusy = ref(false)
const geomError = ref('')

// Row config — drives the geom_params <ParamRow> v-for. Param keys here
// match (a) the `geom` reactive state keys (so v-model wiring is uniform)
// and (b) the `param` field in the backend's `param_annotations` payload
// (so hover events route to the correct viewport overlay).
const GEOM_ROWS = [
  { key: 'nz', label: 'Tiers (nz)', integer: true, step: 1, min: 1, max: 8 },
  { key: 'nx', label: 'Cols (nx)',  integer: true, step: 1, min: 1, max: 12 },
  { key: 'ny', label: 'Rows (ny)',  integer: true, step: 1, min: 1, max: 12 },
  { key: 'unit',            label: 'Unit',         step: 0.05, unit: 'm', decimals: 2 },
  { key: 'flue',            label: 'Flue',         step: 0.01, unit: 'm', decimals: 2 },
  { key: 'pad_x',           label: 'Pad x',        step: 0.1,  unit: 'm', decimals: 2 },
  { key: 'pad_y',           label: 'Pad y',        step: 0.1,  unit: 'm', decimals: 2 },
  { key: 'pad_top',         label: 'Headroom',     step: 0.1,  unit: 'm', decimals: 2 },
  { key: 'base_z',          label: 'Base offset',  step: 0.01, unit: 'm', decimals: 2 },
  { key: 'shelf_thickness', label: 'Shelf t',      step: 0.01, unit: 'm', min: 0,
    decimals: 2, dimWhenZero: true,
    hint: 'Steel shelf thickness under each tier (0 = no shelf, boxes stack flush).' },
  { key: 'tier_gap',        label: 'Tier gap',     step: 0.05, unit: 'm', min: 0,
    decimals: 2, dimWhenZero: true,
    hint: 'Air gap between top of box and next shelf above (0 = tiers touch).' },
]
// Mesh-sizing rows — not geometry dimensions, so they don't drive the
// hover overlay. Visually grouped below as a separate panel.
const MESH_ROWS = [
  { key: 'mesh_size_in',  label: 'h_in',  step: 0.01, unit: 'm', decimals: 2 },
  { key: 'mesh_size_out', label: 'h_out', step: 0.05, unit: 'm', decimals: 2 },
]

const geometryPresentation = computed(() => geometryPresentationState(props.workflow))
const geometrySource = computed(() => geometryPresentation.value.source)
const geometryBrowserSources = computed(() => buildGeometryBrowser(props.workflow))
const selectedGeometryFaceId = computed(() => (
  props.selected?.startsWith('geom_face:') ? props.selected.slice('geom_face:'.length) : ''
))
const selectedGeometryFace = computed(() => geometryBrowserSources.value
  .flatMap(source => source.bodies.flatMap(body => body.faces))
  .find(face => face.stableId === selectedGeometryFaceId.value) || null)
const selectedGeometryBody = computed(() => geometryBrowserSources.value
  .flatMap(source => source.bodies)
  .find(body => body.stableId === selectedGeometryFace.value?.bodyId) || null)
const selectedGeometryPatchGroup = computed(() => (
  cadPatchGroupForFace(props.workflow, selectedGeometryFaceId.value)
))
const isOpenFoamTutorial = computed(() => geometryPresentation.value.isOpenFoamTutorial)
const isBlockMeshGeometry = computed(() => geometryPresentation.value.isBlockMeshGeometry)
const nativeTrial = ref(null)
watch([() => props.selected, () => props.workflow.geometry?.case_path,
  () => props.workflow.geometry?.params?.source_fingerprint], () => { nativeTrial.value = null })
const singleBlockCounts = computed(() => {
  const params = props.workflow.geometry?.params
  const summary = params?.blockmesh_summary
  if (params?.source === 'openfoam-blockmesh' && summary?.blocks?.length === 1 && summary.vertex_count === 8)
    return summary.blocks[0].cell_counts
})
const isOpenScadGeometry = computed(() => geometryPresentation.value.isOpenScadGeometry)
const isFreeCadGeometry = computed(() => geometryPresentation.value.isFreeCadGeometry)
const isHybridGeometry = computed(() => geometryPresentation.value.isHybridGeometry)
const isGeometryStudio = computed(() => geometryPresentation.value.isGeometryStudio)
const importedParameters = computed(() => geometryPresentation.value.importedParameters)
const isScadMeshGeometry = computed(() => geometryPresentation.value.isScadMeshGeometry)
const blockMeshDimensions = computed(() => geometryPresentation.value.blockMeshDimensions)
const blockMeshDimensionValues = reactive({})
const blockMeshDimensionBusy = ref(false)
const blockMeshDimensionError = ref('')
let blockMeshDimensionHydrating = false
const openScadParams = computed(() => geometryPresentation.value.openScadParams)
const openScadModules = computed(() => openScadParams.value.modules || [])
const openScadMeshModules = computed(() => openScadModules.value.filter(
  module => module.role !== 'Visual' && !String(module.name || '').startsWith('Visual_'),
))
const availableHarnesses = ref([])
const storedActiveHarness = computed(() => openScadParams.value.harness || {})
const activeHarnessDefinition = computed(() => availableHarnesses.value.find(
  harness => harness.harness_id === storedActiveHarness.value.harness_id,
) || null)
const activeHarness = computed(() => storedActiveHarness.value)
const harnessUpdateAvailable = computed(() => Boolean(activeHarnessDefinition.value && (
  !storedActiveHarness.value.definition_hash
  || activeHarnessDefinition.value.definition_hash !== storedActiveHarness.value.definition_hash
)))
const harnessMeshBackendLocked = computed(() => (
  activeHarness.value.mesh_defaults?.mesh_backend_policy === 'required'
))
const harnessDeviceProfiles = computed(() => (
  activeHarness.value.device_profiles
  || {}
))
const ignitorHarnessProfile = computed(() => harnessDeviceProfiles.value.ignitor || null)
const sprinklerHarnessProfile = computed(() => harnessDeviceProfiles.value.sprinkler || null)
const harnessSelectionBusy = ref(false)
const harnessSelectionError = ref('')
const openScadGeometryParameters = computed(() => openScadParams.value.geometry_parameters || [])
const conformalMeshSummary = computed(() => openScadParams.value.conformal_mesh || {})
const conformalBaseSizeNotice = computed(() => {
  if (openScadMesh.mesh_backend !== 'rack_conformal') return ''
  const requested = Number(conformalMeshSummary.value.base_cell_size)
  const effective = Number(conformalMeshSummary.value.effective_base_cell_size)
  const current = Number(openScadMesh.cell_size)
  const cap = Number(conformalMeshSummary.value.quality_cell_cap)
  if (![requested, effective, current, cap].every(Number.isFinite)) return ''
  if (Math.abs(current - requested) > 1e-9 || effective >= requested - 1e-9) return ''
  const limitingInterval = cap / 10
  return `Last mesh: requested ${requested.toFixed(2)} m -> effective ${effective.toFixed(2)} m; `
    + `capped by a ${limitingInterval.toFixed(3)} m geometry interval.`
})
const openScadGeometryValues = reactive({})
const freeCadTransforms = reactive({})

const freeCadSource = computed(() => openScadParams.value.freecad_source || {})

let openScadGeometryHydrating = false
let openScadGeometryPreviewTimer = null
const openScadMesh = reactive({
  pad_xy: 1.5,
  pad_z_bottom: 0.5,
  pad_z_top: 2.0,
  cell_size: 0.2,
  surf_lo: 2,
  surf_hi: 3,
  nproc: 16,
  mesh_strategy: 'balanced',
  min_refinement_cells: 1000,
  n_cells_between_levels: 2,
  check_mesh_mode: 'full',
  surface_snap: null,
  mesh_backend: 'auto',
  conformal_contact_tolerance: 0.005,
  location_in_mesh: null,
})
const meshSurfaceLevels = reactive({})
const meshRefinementBoxes = ref([])
const finestSurfaceCell = computed(() => {
  const levels = Object.values(meshSurfaceLevels)
    .map(level => Number(level?.max))
    .filter(Number.isFinite)
  const maxLevel = levels.length ? Math.max(...levels) : Number(openScadMesh.surf_hi)
  return Number(openScadMesh.cell_size) / (2 ** Math.max(0, maxLevel))
})
const underResolvedGeometryParameters = computed(() => {
  const threshold = finestSurfaceCell.value * 2
  const dimensionName = /(GAP|THICK|WIDTH|HEIGHT|SIZE|DIAMETER|RADIUS)/i
  return openScadGeometryParameters.value
    .map(parameter => ({
      name: parameter.name,
      value: Number(openScadGeometryValues[parameter.name] ?? parameter.value),
    }))
    .filter(parameter =>
      dimensionName.test(parameter.name)
      && parameter.value > 0
      && parameter.value < threshold,
    )
    .slice(0, 8)
})
const openScadMeshBusy = ref(false)
const openScadMeshError = ref('')
const openScadMeshJob = reactive({
  jobId: '',
  status: '',
  stage: '',
  progress: 0,
  elapsedSeconds: 0,
  nproc: 1,
  log: '',
})
let openScadMeshPollTimer = null

watch(blockMeshDimensions, (dimensions) => {
  blockMeshDimensionHydrating = true
  for (const key of Object.keys(blockMeshDimensionValues)) delete blockMeshDimensionValues[key]
  for (const row of dimensions) blockMeshDimensionValues[row.key] = Number(row.value)
  blockMeshDimensionError.value = ''
  setTimeout(() => { blockMeshDimensionHydrating = false }, 0)
}, { immediate: true, deep: true })

async function applyBlockMeshDimensions() {
  const casePath = props.workflow.geometry?.case_path
  const sourceFingerprint = props.workflow.geometry?.params?.source_fingerprint
  if (!casePath || !sourceFingerprint || blockMeshDimensionBusy.value || blockMeshDimensionHydrating) return
  blockMeshDimensionBusy.value = true
  blockMeshDimensionError.value = ''
  try {
    const values = Object.fromEntries(
      blockMeshDimensions.value.map(row => [row.key, Number(blockMeshDimensionValues[row.key])]),
    )
    await geometryClient.applyBlockMeshDimensions({
      case_path: casePath,
      source_fingerprint: sourceFingerprint,
      values,
    })
    invalidateCaseAssets(casePath)
    const [loaded, meshPreview] = await Promise.all([
      caseClient.load(casePath),
      geometryClient.meshPreview({ case_path: casePath, force: false }),
    ])
    const workflow = loaded.data.workflow_patch || {}
    workflow.geometry = {
      ...workflow.geometry,
      params: {
        ...(workflow.geometry?.params || {}),
        temporary_mesh_preview: meshPreview.data,
        preview_mesh_stale: false,
      },
    }
    emit('update', workflow)
  } catch (e) {
    blockMeshDimensionError.value = pickError(e)
  } finally {
    blockMeshDimensionBusy.value = false
  }
}

function stopOpenScadMeshPoll() {
  if (openScadMeshPollTimer) clearTimeout(openScadMeshPollTimer)
  openScadMeshPollTimer = null
}

function meshElapsed(seconds) {
  const total = Math.max(0, Math.floor(Number(seconds) || 0))
  const minutes = Math.floor(total / 60)
  const remainder = total % 60
  return minutes ? `${minutes}m ${String(remainder).padStart(2, '0')}s` : `${remainder}s`
}

async function pollOpenScadMeshJob() {
  if (!openScadMeshJob.jobId) return
  try {
    const [statusResponse, logResponse] = await Promise.all([
      openScadClient.meshStatus(openScadMeshJob.jobId),
      openScadClient.meshLog(openScadMeshJob.jobId),
    ])
    const status = statusResponse.data
    openScadMeshJob.status = status.status
    openScadMeshJob.stage = status.stage || 'preparing'
    openScadMeshJob.progress = Number(status.progress) || 0
    openScadMeshJob.elapsedSeconds = Number(status.elapsed_seconds) || 0
    openScadMeshJob.nproc = Number(status.nproc) || 1
    openScadMeshJob.log = logResponse.data.log || ''
    if (status.status === 'done') {
      stopOpenScadMeshPoll()
      openScadMeshBusy.value = false
      if (!status.result) {
        openScadMeshError.value = 'Mesh files were created, but the completed workflow state could not be recovered. Reload this case to reconstruct it from constant/polyMesh.'
        return
      }
      const casePath = props.workflow.geometry?.case_path
      if (casePath) invalidateCaseAssets(casePath)
      const meshCells = Number(
        status.result.params?.mesh_quality?.metrics?.n_cells
        || status.result.tets
        || 0,
      )
      emit('update', {
        caseName: status.result.case_path?.split('/').filter(Boolean).at(-1) || props.workflow.caseName,
        geometry: status.result,
        caseStatus: {
          ...(sessionEvidence.value || {}),
          has_geometry: true,
          has_mesh: true,
          ...(meshCells > 0 ? { mesh_cells: meshCells } : {}),
        },
        labels: null,
        labelsViewUrl: null,
        jobId: null,
        suppression: {
          ...(props.workflow.suppression || {}),
          surface_film_revision: Date.now(),
        },
      })
      await loadSuppressionCapabilities()
      return
    }
    if (status.status === 'failed' || status.status === 'not_found') {
      stopOpenScadMeshPoll()
      openScadMeshBusy.value = false
      openScadMeshError.value = status.error || 'The mesh job is no longer available.'
      return
    }
  } catch (e) {
    openScadMeshError.value = pickError(e)
  }
  if (openScadMeshBusy.value) {
    openScadMeshPollTimer = setTimeout(pollOpenScadMeshJob, 1500)
  }
}

watch(
  [() => props.workflow.geometry?.params, availableHarnesses],
  ([params]) => {
    if (!['openscad', 'room_capture', 'freecad', 'hybrid_imported_cad_openscad'].includes(params?.source)) return
    openScadGeometryHydrating = true
    if (openScadGeometryPreviewTimer) clearTimeout(openScadGeometryPreviewTimer)
    for (const key of Object.keys(openScadMesh)) {
      if (key === 'location_in_mesh' || key === 'surface_snap') continue
      const value = Number(params[key])
      if (Number.isFinite(value)) openScadMesh[key] = value
    }
    openScadMesh.location_in_mesh = params.location_in_mesh_mode === 'custom'
      && Array.isArray(params.location_in_mesh)
      ? params.location_in_mesh.map(Number)
      : null
    openScadMesh.surf_lo = Math.max(2, Number(openScadMesh.surf_lo) || 2)
    openScadMesh.surf_hi = Math.max(openScadMesh.surf_lo, Number(openScadMesh.surf_hi) || 3)
    openScadMesh.mesh_strategy = params.mesh_strategy || 'balanced'
    openScadMesh.check_mesh_mode = params.check_mesh_mode || 'full'
    openScadMesh.mesh_backend = harnessMeshBackendLocked.value
      ? activeHarness.value.mesh_defaults.mesh_backend
      : params.mesh_backend || activeHarness.value.mesh_defaults?.mesh_backend || 'auto'
    openScadMesh.surface_snap = typeof params.surface_snap === 'boolean'
      ? params.surface_snap
      : typeof activeHarness.value.mesh_defaults?.surface_snap === 'boolean'
        ? activeHarness.value.mesh_defaults.surface_snap
        : true
    for (const parameter of params.geometry_parameters || []) {
      openScadGeometryValues[parameter.name] = parameter.value
    }
    for (const module of openScadMeshModules.value) {
      const levels = params.surface_levels?.[module.name] || [params.surf_lo ?? 2, params.surf_hi ?? 3]
      const min = Math.max(2, Number(levels[0]) || 2)
      meshSurfaceLevels[module.name] = { min, max: Math.max(min, Number(levels[1]) || min) }
      const preview = params.freecad_preview_transforms?.[module.name]
      freeCadTransforms[module.name] = editorFromTransform(preview || module.transform)
    }
    meshRefinementBoxes.value = (params.refinement_boxes || []).map((box) => ({
      name: box.name,
      min_corner: [...box.min_corner],
      max_corner: [...box.max_corner],
      level: Number(box.level),
    }))
    openScadMeshError.value = ''
    setTimeout(() => { openScadGeometryHydrating = false }, 0)
  },
  { immediate: true, deep: true },
)

async function rebuildOpenScadMesh() {
  if (props.workflow.configurationDraft) return
  const casePath = props.workflow.geometry?.case_path
  if (!casePath || openScadMeshBusy.value) return
  openScadMeshBusy.value = true
  openScadMeshError.value = ''
  try {
    if (Number(openScadMesh.surf_lo) > Number(openScadMesh.surf_hi)) {
      throw new Error('Default surface min must not exceed max.')
    }
    if (Number(openScadMesh.surf_lo) < 2) {
      throw new Error('Default surface refinement must be at least level 2.')
    }
    for (const module of openScadMeshModules.value) {
      const levels = meshSurfaceLevels[module.name]
      if (levels && Number(levels.min) > Number(levels.max)) {
        throw new Error(`${module.name}: surface min must not exceed max.`)
      }
      if (levels && Number(levels.min) < 2) {
        throw new Error(`${module.name}: surface refinement must be at least level 2.`)
      }
    }
    for (const box of meshRefinementBoxes.value) {
      if (!/^[A-Za-z_][A-Za-z0-9_]*$/.test(box.name)) {
        throw new Error(`${box.name || 'Density box'}: use letters, digits, and underscores.`)
      }
      if (box.min_corner.some((value, axis) => Number(value) >= Number(box.max_corner[axis]))) {
        throw new Error(`${box.name}: every min coordinate must be below max.`)
      }
    }
    const caseName = casePath.split('/').filter(Boolean).at(-1)
    const res = await openScadClient.startMesh({
      case_name: caseName,
      expected_revision: props.workflow.pluginRevision || null,
      ...openScadMesh,
      surface_levels: Object.fromEntries(
        openScadMeshModules.value.map((module) => {
          const levels = meshSurfaceLevels[module.name] || { min: openScadMesh.surf_lo, max: openScadMesh.surf_hi }
          return [module.name, [Number(levels.min), Number(levels.max)]]
        }),
      ),
      refinement_boxes: meshRefinementBoxes.value.map((box) => ({
        name: box.name,
        min_corner: box.min_corner.map(Number),
        max_corner: box.max_corner.map(Number),
        level: Number(box.level),
      })),
      harness_id: activeHarness.value.harness_id || null,
      use_harness_defaults: Boolean(activeHarness.value.harness_id),
      solver_profile: activeHarness.value.solver_profile || null,
      surface_film: props.workflow.suppression?.surface_film === true,
      surface_film_profile_id: filmCapability.value?.harness_plan?.profile_id || null,
    })
    stopOpenScadMeshPoll()
    Object.assign(openScadMeshJob, {
      jobId: res.data.job_id,
      status: res.data.status,
      stage: 'queued',
      progress: 1,
      elapsedSeconds: 0,
      nproc: Number(openScadMesh.nproc) || 1,
      log: '',
    })
    markOpenScadMeshPending(casePath)
    pollOpenScadMeshJob()
  } catch (e) {
    const detail = e?.response?.data?.detail
    if (detail?.stage === 'mesh_already_running' && detail.job_id) {
      Object.assign(openScadMeshJob, {
        jobId: detail.job_id,
        status: 'running',
        stage: 'reattaching',
        progress: 1,
        elapsedSeconds: 0,
        nproc: Number(openScadMesh.nproc) || 1,
        log: '',
      })
      markOpenScadMeshPending(casePath)
      pollOpenScadMeshJob()
      return
    }
    openScadMeshError.value = pickError(e)
    openScadMeshBusy.value = false
  }
}

function markOpenScadMeshPending(casePath) {
  invalidateCaseAssets(casePath)
  emit('update', {
    geometry: {
      ...props.workflow.geometry,
      mesh_path: '',
      nodes: 0,
      tets: 0,
      params: {
        ...(props.workflow.geometry?.params || {}),
        mesh_pending: true,
      },
    },
    labels: null,
    labelsViewUrl: null,
    jobId: null,
  })
}

function applyMeshPreset(name) {
  const presets = {
    draft: {
      mesh_strategy: 'draft', cell_size: 0.4, surf_lo: 2, surf_hi: 2,
      min_refinement_cells: 1000, n_cells_between_levels: 1,
      check_mesh_mode: 'basic',
    },
    balanced: {
      mesh_strategy: 'balanced', cell_size: 0.2, surf_lo: 2, surf_hi: 3,
      min_refinement_cells: 1000, n_cells_between_levels: 2,
      check_mesh_mode: 'full',
    },
    fine: {
      mesh_strategy: 'fine', cell_size: 0.1, surf_lo: 3, surf_hi: 5,
      min_refinement_cells: 100, n_cells_between_levels: 3,
      check_mesh_mode: 'full',
    },
  }
  Object.assign(openScadMesh, presets[name])
  for (const module of openScadMeshModules.value) {
    const [min, max] = semanticMeshLevels(module.name, name)
    meshSurfaceLevels[module.name] = { min, max }
  }
}

function toggleCustomMeshLocation(enabled) {
  if (!enabled) {
    openScadMesh.location_in_mesh = null
    return
  }
  const bounds = openScadParams.value.preview_bounds
  const min = bounds?.min || [-1, -1, 0]
  const max = bounds?.max || [1, 1, 2]
  openScadMesh.location_in_mesh = min.map(
    (value, axis) => (Number(value) + Number(max[axis])) * 0.5,
  )
}

function setCustomMeshLocation(axis, value) {
  if (!Array.isArray(openScadMesh.location_in_mesh)) return
  const updated = [...openScadMesh.location_in_mesh]
  updated[axis] = Number(value)
  openScadMesh.location_in_mesh = updated
}

function semanticMeshLevels(moduleName, strategy) {
  const normalized = moduleName.toLowerCase()
  const broad = /(ceiling|roof|floor|atmosphere|domain|concrete|enclosure)/.test(normalized)
  const detailedFuel = /(wood|pallet)/.test(normalized)
  const fuel = /(fuel|cardboard|carton|box)/.test(normalized)
  const steel = /(steel|rack|frame|beam|post)/.test(normalized)
  if (strategy === 'draft') return [2, 2]
  if (strategy === 'fine') {
    if (broad) return [3, 4]
    if (detailedFuel || fuel) return [3, 5]
    if (steel) return [3, 4]
    return [3, 4]
  }
  if (broad) return [2, 2]
  if (detailedFuel) return [2, 3]
  if (fuel || steel) return [2, 3]
  return [2, 3]
}

function addRefinementBox() {
  const bounds = openScadParams.value.preview_bounds
  const min = bounds?.min || [-1, -1, 0]
  const max = bounds?.max || [1, 1, 2]
  const center = min.map((value, index) => (Number(value) + Number(max[index])) * 0.5)
  const half = min.map((value, index) => Math.max((Number(max[index]) - Number(value)) * 0.15, 0.1))
  let index = 1
  while (meshRefinementBoxes.value.some((box) => box.name === `densityBox${index}`)) index += 1
  meshRefinementBoxes.value.push({
    name: `densityBox${index}`,
    min_corner: center.map((value, axis) => Number((value - half[axis]).toFixed(3))),
    max_corner: center.map((value, axis) => Number((value + half[axis]).toFixed(3))),
    level: 3,
  })
}

function removeRefinementBox(index) {
  meshRefinementBoxes.value.splice(index, 1)
}

const tutorialParams = computed(() => props.workflow.geometry?.params || {})
const tutorialStaticBase = computed(() => {
  const path = props.workflow.geometry?.case_path || ''
  const marker = '/data/cases/'
  const i = path.indexOf(marker)
  if (i < 0) return ''
  return `/api/results/static/${path.slice(i + marker.length)}`
})
const tutorialReportUrl = computed(() =>
  tutorialStaticBase.value && tutorialParams.value.report
    ? `${tutorialStaticBase.value}/${tutorialParams.value.report}`
    : '',
)
const tutorialResultUrl = computed(() =>
  tutorialStaticBase.value && tutorialParams.value.result
    ? `${tutorialStaticBase.value}/${tutorialParams.value.result}`
    : '',
)
const tutorialGeom = reactive({
  case_name: '',
  length_x: 0,
  length_y: 0,
  thickness_z: 0,
  cells_x: 1,
  cells_y: 1,
  cells_z: 1,
  import_scale: 0.001,
})
const tutorialGeomBusy = ref(false)
const tutorialGeomError = ref('')
const tutorialGeomRows = computed(() => {
  if (Array.isArray(tutorialParams.value.geometry_control_schema) &&
      tutorialParams.value.geometry_control_schema.length) {
    return tutorialParams.value.geometry_control_schema
  }
  const key = tutorialParams.value.template_key
  if (key === 'laplacian_flange') {
    return [
      { key: 'import_scale', label: 'Import scale', step: 0.0001, min: 0.000001, decimals: 6 },
    ]
  }
  return [
    { key: 'length_x', label: 'Length x', step: 0.01, min: 0.001, unit: 'm', decimals: 3 },
    { key: 'length_y', label: 'Length y', step: 0.01, min: 0.001, unit: 'm', decimals: 3 },
    { key: 'thickness_z', label: 'Thickness z', step: 0.01, min: 0.001, unit: 'm', decimals: 3 },
    { key: 'cells_x', label: 'Cells x', integer: true, step: 1, min: 1 },
    { key: 'cells_y', label: 'Cells y', integer: true, step: 1, min: 1 },
    { key: 'cells_z', label: 'Cells z', integer: true, step: 1, min: 1 },
  ]
})

watch(
  () => props.workflow.geometry?.params?.geometry_controls,
  (controls) => {
    if (!controls) return
    for (const [key, value] of Object.entries(controls)) {
      if (key in tutorialGeom) tutorialGeom[key] = value
    }
    tutorialGeom.case_name = `${tutorialParams.value.template_key || props.workflow.caseName}_geometry`
  },
  { immediate: true, deep: true },
)

async function applyTutorialGeometry() {
  await submitTutorialGeometry(false)
}

async function generateTutorialMesh() {
  await submitTutorialGeometry(true)
}

async function submitTutorialGeometry(buildMesh) {
  if (!props.workflow.geometry?.case_path) return
  if (!props.workflow.solverConfig?.application) {
    tutorialGeomError.value = 'Select a solver profile first; geometry constraints follow the selected solver.'
    emit('update', { _focusNode: 'solver_select' })
    return
  }
  tutorialGeomBusy.value = true
  tutorialGeomError.value = ''
  try {
    const controls = {}
    for (const row of tutorialGeomRows.value) {
      controls[row.key] = tutorialGeom[row.key]
    }
    const res = await geometryClient.applyTutorialGeometry({
      case_path: props.workflow.geometry.case_path,
      case_name: tutorialGeom.case_name,
      geometry_controls: controls,
      build_mesh: buildMesh,
    })
    emit('update', {
      caseName: 'ui_case',
      geometry: null,
      labels: null,
      labelsViewUrl: null,
      jobId: null,
      solverConfig: props.workflow.solverConfig,
      bcOverrides: [],
      monitors: {
        cross_sections: [], patch_monitors: [], volume_monitors: [],
        cloud_monitors: [], derived_fields: [], probes: [], iso_surfaces: [],
      },
      initial: { uniform_defaults: [], regions: [] },
      suppression: { enabled: true, sprinklers: [] },
      snapshots: { enabled: false, interval: 100 },
      ...(res.data.workflow_patch || {}),
    })
  } catch (e) {
    tutorialGeomError.value = pickError(e)
  } finally {
    tutorialGeomBusy.value = false
  }
}

async function generateGeometry() {
  if (!props.workflow.solverConfig?.application) {
    geomError.value = 'Select a solver profile first; geometry constraints follow the selected solver.'
    emit('update', { _focusNode: 'solver_select' })
    return
  }
  geomBusy.value = true
  geomError.value = ''
  try {
    const res = await geometryClient.generate(geom)
    emit('update', { caseName: geom.case_name, geometry: res.data, labels: null })
  } catch (e) {
    geomError.value = pickError(e)
  } finally {
    geomBusy.value = false
  }
}

const editingLabel = ref('')
watch(() => [props.workflow.geometry?.case_path, props.selected], () => { editingLabel.value = '' })
const labelsBusy = ref(false)
const labelsError = ref('')
const labelsView = ref('three_quarter')
const labelsStrategy = ref('auto')
const labelsWarnings = ref([])
let labelsAbort = null

async function autoLabel() {
  if (!props.workflow.geometry) return
  labelsBusy.value = true
  labelsError.value = ''
  labelsWarnings.value = []
  labelsAbort = new AbortController()
  const casePath = props.workflow.geometry.case_path
  const requestedLabels = JSON.parse(JSON.stringify(props.workflow.labels || []))
  try {
    const res = await visionClient.autoLabel({
      case_path: casePath,
      view: labelsView.value,
      strategy: labelsStrategy.value,
      existing_labels: requestedLabels,
    }, {
      signal: labelsAbort.signal,
      headers: llmSelection.provider === 'codex' ? llmHeaders() : {},
    })
    // Cache-bust the view URL so a re-label refreshes the image in the UI.
    const viewUrl = res.data.view_url
      ? `${res.data.view_url}?t=${Date.now()}`
      : null
    if (props.workflow.geometry?.case_path !== casePath) return
    labelsWarnings.value = res.data.warnings || []
    emit('update', {
      labels: mergeBoundaryLabels(res.data.labels, requestedLabels, props.workflow.labels),
      labelsViewUrl: viewUrl,
    })
  } catch (e) {
    if (isCancel?.(e) || e?.name === 'CanceledError' || e?.code === 'ERR_CANCELED') {
      labelsError.value = 'cancelled'
    } else {
      labelsError.value = pickError(e)
    }
  } finally {
    labelsBusy.value = false
    labelsAbort = null
  }
}

function cancelAutoLabel() {
  if (props.workflow.geometry?.case_path) {
    visionClient.cancelAutoLabel(props.workflow.geometry.case_path).catch(() => {})
  }
  if (labelsAbort) labelsAbort.abort()
}

function updatePatchLabel(patch, changes) {
  const labels = (props.workflow.labels || []).map((label) =>
    label.patch === patch ? {
      ...label, ...changes, label_source: 'manual', assignment_source: 'manual', review_status: 'confirmed',
    } : label,
  )
  emit('update', { labels })
}

function effectiveBcType(label) {
  return label?.bc_type || label?.suggested_bc_type || ''
}

function patchTypeMap() {
  return meshPatchTypeMap(
    props.workflow.geometry,
    props.workflow.labels || [],
  )
}

// ---------- solver --------------------------------------------------------

// The selection controller is created after the controlDict form state below.
onMounted(loadLlmSelection)

async function loadHarnesses() {
  try {
    const { data } = await openScadClient.harnesses()
    availableHarnesses.value = data.harnesses || []
    harnessSelectionError.value = (data.diagnostics || []).map(row => `${row.file}: ${row.message}`).join('; ')
  } catch (error) {
    availableHarnesses.value = []
    harnessSelectionError.value = pickError(error)
  }
}

async function selectCaseHarness(harnessId) {
  const casePath = props.workflow.geometry?.case_path
  if (!casePath || harnessSelectionBusy.value) return
  if (harnessId && storedActiveHarness.value.harness_id && !window.confirm(
    'Replace this Case\'s Harness snapshot with the installed version? Existing mesh and results are not regenerated.',
  )) return
  harnessSelectionBusy.value = true
  harnessSelectionError.value = ''
  try {
    const caseName = casePath.split('/').filter(Boolean).at(-1)
    const { data } = await openScadClient.selectHarness({
      case_name: caseName,
      case_path: casePath,
      harness_id: harnessId || null,
      expected_hash: storedActiveHarness.value.definition_hash || null,
      stage: 'mesh',
    })
    const selection = data.selection || {}
    if (selection.mesh_defaults?.mesh_backend) {
      openScadMesh.mesh_backend = selection.mesh_defaults.mesh_backend
    } else if (!harnessId) {
      openScadMesh.mesh_backend = 'auto'
    }
    emit('update', {
      geometry: {
        ...props.workflow.geometry,
        params: {
          ...(props.workflow.geometry?.params || {}),
          harness: selection,
          mesh_backend: openScadMesh.mesh_backend,
        },
      },
    })
  } catch (error) {
    harnessSelectionError.value = pickError(error)
  } finally {
    harnessSelectionBusy.value = false
  }
}

onMounted(loadHarnesses)

const cd = reactive({
  application: 'fireFoam',
  start_from: 'latestTime',
  start_time: 0.0,
  end_time: 0.05,
  delta_t: 0.001,
  write_control: 'adjustable',
  write_interval: 0.05,
  purge_write: 0,
  write_format: 'binary',
  write_precision: 6,
  adjust_time_step: true,
  max_co: 0.6,
  max_di: 0.25,
  max_delta_t: 0.1,
})

watch(
  () => props.workflow.controlDict,
  (value) => {
    if (value && typeof value === 'object') Object.assign(cd, value)
  },
  { immediate: true, deep: true },
)

const solverSelection = useSolverSelectionController({
  workflow: props.workflow,
  solverClient,
  emit,
  controlDict: cd,
  pickError,
})
const {
  solverProfile,
  capabilityBundle,
  firePhase,
  capabilityStatus,
  capabilityBusy,
  capabilityError,
  solverWizardOpen,
  solverWizardDraft,
  solverWizardNotice,
  solverWizardResult,
  selectedWizardProfile,
  currentCapabilityProfile,
  onCapabilityBundleChange,
  openSolverWizard,
  cancelSolverWizard,
  onSolverWizardKeydown,
  setWizardValue,
  toggleWizardModel,
  selectSolverCandidate,
  applySolverWizard: applySolverContext,
  loadSolvers,
  refreshCapabilityStatus,
} = solverSelection

const configuredApplication = computed(() => props.workflow.solverConfig?.application || '')
const editableCapabilityProfile = computed(() => {
  const profile = currentCapabilityProfile.value
  if (!profile?.atomic_bundles?.length) return null
  return (configuredApplication.value ? profile.application === configuredApplication.value
    : profile.key === props.workflow.configurationDraft?.solver_profile) ? profile : null
})
const canApplySolverContext = computed(() => !configuredApplication.value
  || solverWizardResult.value.solver.application === configuredApplication.value)
function applySolverWizard() {
  if (canApplySolverContext.value) applySolverContext()
}

onMounted(loadSolvers)
onMounted(() => window.addEventListener('keydown', onSolverWizardKeydown))
onUnmounted(() => window.removeEventListener('keydown', onSolverWizardKeydown))

const physicsController = usePhysicsController({
  workflow: props.workflow,
  selected: () => props.selected,
  solverClient,
  emit,
  pickError,
})
const {
  physicsStatus,
  physicsBusy,
  physicsError,
  initialTargetRegions,
  solidInitialTargetRegions,
  pyrolysisValidation,
  refreshPhysicsStatus,
  createPyrolysisValidationCase,
} = physicsController

// Parallel decomposition — 1 = serial, anything > 1 triggers
// decomposePar → mpirun → reconstructPar in the backend pipeline.
const nProcs = ref(1)
const executionConfig = computed(() => normalizeRunExecution(props.workflow.runExecution))
watch(() => executionConfig.value.cpu_processes, value => {
  const n = Math.min(128, Math.max(1, Math.round(Number(value) || 1)))
  if (nProcs.value !== n) nProcs.value = n
}, { immediate: true })

const sourceProperties = useSourcePropertiesController({
  workflow: props.workflow,
  solverClient,
  solverProfile,
  controlDict: cd,
  caseGeneration: () => props.session?.identity?.generation || 0,
  emit,
  pickError,
})
const {
  schemes,
  solution,
  sourceWarnings,
  sourceApplyState,
  applySourceProperties,
  applyPropertiesToSource,
} = sourceProperties

const bootstrapTemplate = ref(true)
const solverRun = useSolverRunController({
  workflow: props.workflow,
  session: props.session,
  solverClient,
  buildSolverRequest,
  pickError,
  emit,
  controlDict: cd,
  patchTypeMap,
  solverProfile,
  capabilityBundle,
  firePhase,
  executionConfig,
  nProcs,
  bootstrapTemplate,
})
const {
  job,
  jobTail,
  polling,
  jobKind,
  caseValidation,
  residuals,
  showRawLog,
  residualSeries,
  tMaxSeries,
  latestStep,
  progressPct,
  pausing,
  pauseError,
  resuming,
  isResumable,
  reattaching,
  loadCaseValidation,
  runSolver,
  prepareAndValidate,
  pauseRun,
  resumeRun,
  reattachToCase,
} = solverRun

onUnmounted(() => {
  if (_hoverClearTimer) clearTimeout(_hoverClearTimer)
  emit('hover-param', '')
  stopOpenScadMeshPoll()
  if (openScadGeometryPreviewTimer) clearTimeout(openScadGeometryPreviewTimer)
})

// ---------- initial conditions --------------------------------------------
const initialConditions = useInitialConditionsController({
  workflow: props.workflow,
  emit,
  initialClient,
  solidInitialTargetRegions,
})
const {
  icDefaultsBusy,
  loadIcDefaults,
  icAddDefault,
  icRemoveDefault,
  icUpdateDefault,
  icAddHotSpot,
  icAddCustomRegion,
  icAddSolidPreheat,
  icRemoveRegion,
  icUpdateRegion,
  icAddRegionField,
  icRemoveRegionField,
  icUpdateRegionField,
} = initialConditions

function sourceDefault() {
  const bounds = props.workflow.geometry?.params?.preview_bounds
  const min = bounds?.min || [0, 0, 0]
  const max = bounds?.max || [1, 1, 1]
  const count = (props.workflow.sources || []).length + 1
  const profile = ignitorHarnessProfile.value
  const defaults = profile?.defaults || {}
  return {
    name: `burner_${count}`,
    enabled: true,
    source_mode: 'fuel',
    delivery_mode: 'surface_patch',
    patch_name: null,
    shape: 'sphere',
    position: [(min[0] + max[0]) * 0.5, (min[1] + max[1]) * 0.5, min[2] + 0.15],
    radius: Number(defaults.radius) || 0.0127,
    box_min: null,
    box_max: null,
    start_time: Number(defaults.start_time) || 0,
    duration: Number(defaults.duration) || 30,
    target_hrr: Number(defaults.target_hrr) || 10000,
    fuel_species: defaults.fuel_species || 'CH4',
    heat_of_combustion: Number(defaults.heat_of_combustion) || 50000000,
    fuel_mass_flow_rate: null,
    inlet_temperature: Number(defaults.inlet_temperature) || 300,
    time_series: [],
    profile_storage: 'inline_table',
    pilot_power: 0,
    parameter_status: 'illustrative_default',
    profile_id: profile?.profile_id || 'prepfoam-generic-ignitor-default',
    profile_provenance: profile?.provenance || 'prepFOAM UI placement default; replace before validation',
    note: 'Replace illustrative operating values before validation.',
  }
}

function addBurnerSource() {
  emit('update', { sources: [...(props.workflow.sources || []), sourceDefault()] })
}

function updateBurnerSource(index, patch) {
  emit('update', {
    sources: (props.workflow.sources || []).map((source, idx) =>
      idx === index ? { ...source, ...patch } : source
    ),
  })
}

function updateBurnerSourceMode(index, source, sourceMode) {
  updateBurnerSource(index, {
    source_mode: sourceMode,
    delivery_mode: sourceMode === 'fuel' ? source.delivery_mode : 'volume',
    patch_name: sourceMode === 'fuel' ? source.patch_name : null,
    patch_creation: sourceMode === 'fuel' ? source.patch_creation : null,
  })
}

function updateBurnerDelivery(index, source, deliveryMode) {
  updateBurnerSource(index, {
    delivery_mode: deliveryMode,
    patch_name: deliveryMode === 'surface_patch' ? source.patch_name : null,
    patch_creation: deliveryMode === 'surface_patch' ? source.patch_creation : null,
    pilot_power: deliveryMode === 'surface_patch' ? 0 : source.pilot_power,
  })
}

function enableIgnitorFace(index, source) {
  const patches = props.workflow.geometry?.patches || []
  const currentPatch = patches.includes(source.patch_name) ? source.patch_name : ''
  updateBurnerSource(index, {
    patch_name: `${source.name}_Inlet`,
    patch_creation: {
      parent_patch: currentPatch || '',
      center: [...(source.position || [0, 0, 0.2])],
      normal: [0, 0, 1],
      radius: Number(source.radius) || 0.05,
      half_thickness: 0.01,
    },
  })
}

function useExistingIgnitorPatch(index) {
  updateBurnerSource(index, { patch_name: null, patch_creation: null })
}

function updateIgnitorFace(index, source, patch) {
  updateBurnerSource(index, {
    patch_creation: { ...source.patch_creation, ...patch },
  })
}

function removeBurnerSource(index) {
  emit('update', {
    sources: (props.workflow.sources || []).filter((_, idx) => idx !== index),
  })
}

function addSourceTimePoint(index) {
  const source = props.workflow.sources[index]
  const points = source.time_series || []
  const previous = points.at(-1)
  const basis = sourceProfileBasis(source)
  const next = {
    time: previous ? Number(previous.time) + 1 : 0,
    temperature: previous?.temperature ?? source.inlet_temperature ?? 293.15,
    mass_fractions: previous?.mass_fractions ? { ...previous.mass_fractions } : {},
  }
  if (basis === 'fuel_mass_flow_rate') {
    next.fuel_mass_flow_rate = previous?.fuel_mass_flow_rate ?? source.fuel_mass_flow_rate ?? 0
  } else {
    next.target_hrr = previous?.target_hrr ?? source.target_hrr ?? 0
  }
  updateBurnerSource(index, { time_series: [...points, next] })
}

function sourceProfileBasis(source) {
  const point = source.time_series?.[0]
  if (point?.fuel_mass_flow_rate != null) return 'fuel_mass_flow_rate'
  if (point?.velocity != null) return 'velocity'
  if (point?.target_hrr != null) return 'target_hrr'
  return source.fuel_mass_flow_rate != null ? 'fuel_mass_flow_rate' : 'target_hrr'
}

function sourceSummary(source) {
  if (source.target_hrr != null) return `${(Number(source.target_hrr) / 1000).toFixed(1)} kW`
  const flow = source.fuel_mass_flow_rate ?? source.time_series?.find(point => point.fuel_mass_flow_rate != null)?.fuel_mass_flow_rate
  return flow != null ? `${(Number(flow) * 1000).toFixed(4)} g/s` : 'profile'
}

function sourceMassFlow(source) {
  if (source.fuel_mass_flow_rate != null) return Number(source.fuel_mass_flow_rate)
  if (source.target_hrr != null && source.heat_of_combustion != null) {
    return Number(source.target_hrr) / Number(source.heat_of_combustion)
  }
  return null
}

function patchAirflow(patch) {
  const current = props.workflow.airflow || { forced_boundaries: [], porous_cell_zones: [] }
  emit('update', { airflow: { ...current, ...patch } })
}

function addForcedFlow() {
  const current = props.workflow.airflow?.forced_boundaries || []
  patchAirflow({ forced_boundaries: [...current, {
    name: `airflow_${current.length + 1}`,
    patch_name: props.workflow.geometry?.patches?.[0]?.name || '',
    role: 'inlet',
    volume_flow_rate: 1,
    temperature: 293.15,
    mass_fractions: {},
    provenance: '',
  }] })
}

function updateForcedFlow(index, patch) {
  patchAirflow({
    forced_boundaries: (props.workflow.airflow?.forced_boundaries || []).map((item, itemIndex) =>
      itemIndex === index ? { ...item, ...patch } : item
    ),
  })
}

function removeForcedFlow(index) {
  patchAirflow({
    forced_boundaries: (props.workflow.airflow?.forced_boundaries || []).filter((_, itemIndex) => itemIndex !== index),
  })
}

function updatePorousZone(index, patch) {
  patchAirflow({
    porous_cell_zones: (props.workflow.airflow?.porous_cell_zones || []).map((item, itemIndex) =>
      itemIndex === index ? { ...item, ...patch } : item
    ),
  })
}

function addPorousZone() {
  const current = props.workflow.airflow?.porous_cell_zones || []
  patchAirflow({ porous_cell_zones: [...current, {
    name: `porous_${current.length + 1}`,
    cell_zone: '',
    darcy: [0, 0, 0],
    forchheimer: [0, 0, 0],
    e1: [1, 0, 0],
    e2: [0, 1, 0],
    provenance: '',
  }] })
}

function removePorousZone(index) {
  patchAirflow({
    porous_cell_zones: (props.workflow.airflow?.porous_cell_zones || []).filter((_, itemIndex) => itemIndex !== index),
  })
}

const benchmarkSeeds = ref([])
const benchmarkSeedId = ref('')
const benchmarkSeedBusy = ref(false)
const benchmarkSeedMessage = ref('')
const benchmarkSeedResult = ref(null)
const benchmarkSeedSelections = reactive({
  hrr_kw: 21.7,
  external_flux_kw_m2: 50,
  flow_ach: 78,
  rack_tiers: 3,
})
const benchmarkSeedPatchOverrides = reactive({ burner: '', fan: '' })

async function loadBenchmarkSeeds() {
  if (benchmarkSeeds.value.length) return
  try {
    const { data } = await benchmarkClient.list()
    benchmarkSeeds.value = data.seeds || []
  } catch (error) {
    benchmarkSeedMessage.value = `Benchmark registry unavailable: ${pickError(error)}`
  }
}

async function importBenchmarkSeed() {
  const casePath = props.workflow.geometry?.case_path
  if (!casePath || !benchmarkSeedId.value) return
  benchmarkSeedBusy.value = true
  benchmarkSeedMessage.value = ''
  try {
    const selections = {}
    if (benchmarkSeedId.value === 'mccaffrey_buoyant_plume') selections.hrr_kw = Number(benchmarkSeedSelections.hrr_kw)
    if (benchmarkSeedId.value === 'pmma_solid_pyrolysis') selections.external_flux_kw_m2 = Number(benchmarkSeedSelections.external_flux_kw_m2)
    if (benchmarkSeedId.value === 'fm_datacenter_smoke_transport') selections.flow_ach = Number(benchmarkSeedSelections.flow_ach)
    if (benchmarkSeedId.value === 'fm_global_rack_storage_suppression') selections.rack_tiers = Number(benchmarkSeedSelections.rack_tiers)
    const patch_overrides = Object.fromEntries(
      Object.entries(benchmarkSeedPatchOverrides).filter(([, value]) => value),
    )
    const { data } = await benchmarkClient.import({
      case_path: casePath,
      benchmark_id: benchmarkSeedId.value,
      selections,
      patch_overrides,
      apply: true,
    })
    benchmarkSeedResult.value = data
    emit('update', data.workflow_patch || {})
    benchmarkSeedMessage.value = data.blockers?.length
      ? `Imported with ${data.blockers.length} explicit blocker(s); unsupported inputs were not guessed.`
      : 'Source-backed Benchmark setup imported into editable workflow state.'
  } catch (error) {
    benchmarkSeedMessage.value = `Benchmark import failed: ${pickError(error)}`
  } finally {
    benchmarkSeedBusy.value = false
  }
}

onMounted(loadBenchmarkSeeds)

function updateSourceTimePoint(sourceIndex, pointIndex, patch) {
  const source = props.workflow.sources[sourceIndex]
  updateBurnerSource(sourceIndex, {
    time_series: (source.time_series || []).map((point, index) =>
      index === pointIndex ? { ...point, ...patch } : point
    ),
  })
}

function removeSourceTimePoint(sourceIndex, pointIndex) {
  const source = props.workflow.sources[sourceIndex]
  updateBurnerSource(sourceIndex, {
    time_series: (source.time_series || []).filter((_, index) => index !== pointIndex),
  })
}

const isFireSolver = computed(() => {
  const app = (props.workflow.solverConfig?.application || cd.application || '').toLowerCase()
  return app.includes('fire') || app.includes('reactive')
})

// ---------- fire suppression ---------------------------------------------

const filmCapability = ref(null)
const filmPrepareBusy = ref(false)
const filmPrepareError = ref('')
const filmThickness = ref(0.001)
const filmSelectedPatches = ref([])
const filmPatchCandidates = computed(() => (
  (props.workflow.geometry?.patches || [])
    .map(patch => typeof patch === 'string' ? patch : (patch?.name || patch?.patch || ''))
    .filter(Boolean)
))
const paperSpecBusy = ref(false)
const paperSpecError = ref('')
const paperSpecPrompt = ref('')
const paperValidationProfiles = ref([])
const paperValidationProfile = ref('')
const paperValidationBusy = ref(false)
const paperValidationError = ref('')
const paperValidationReport = ref(null)

async function loadPaperValidationProfiles() {
  try {
    const { data } = await paperClient.validationProfiles()
    paperValidationProfiles.value = data.profiles || []
    if (!paperValidationProfile.value && paperValidationProfiles.value.length) {
      const caseName = (props.workflow.caseName || '').toLowerCase()
      const preferred = paperValidationProfiles.value.find(profile =>
        caseName.includes('water') ? profile.id.includes('water_mist') : profile.id.includes('rack')
      )
      paperValidationProfile.value = (preferred || paperValidationProfiles.value[0]).id
    }
  } catch (error) {
    paperValidationError.value = pickError(error)
  }
}

async function preparePaperValidationProfile() {
  const casePath = props.workflow.geometry?.case_path
  if (!casePath || !paperValidationProfile.value) return
  if (!window.confirm('Apply the selected paper physics profile? Existing solver times and post-processing outputs will be removed because they are no longer physically consistent.')) return
  paperValidationBusy.value = true
  paperValidationError.value = ''
  try {
    await paperClient.prepareQuantitativeProfile({
      case_path: casePath,
      profile_id: paperValidationProfile.value,
      reset_results: true,
    })
    paperValidationReport.value = null
    await refreshPhysicsStatus()
  } catch (error) {
    paperValidationError.value = pickError(error)
  } finally {
    paperValidationBusy.value = false
  }
}

async function comparePaperValidationResults() {
  const casePath = props.workflow.geometry?.case_path
  if (!casePath || !paperValidationProfile.value) return
  paperValidationBusy.value = true
  paperValidationError.value = ''
  try {
    await monitorClient.collect({ case_path: casePath })
    const { data } = await paperClient.compare({
      case_path: casePath,
      profile_id: paperValidationProfile.value,
    })
    paperValidationReport.value = data
  } catch (error) {
    paperValidationError.value = pickError(error)
  } finally {
    paperValidationBusy.value = false
  }
}

async function loadPaperSpecification() {
  const casePath = props.workflow.geometry?.case_path
  if (!casePath) return
  try {
    const { data } = await paperClient.specification(casePath)
    emit('update', { paperSpecification: data })
  } catch (error) {
    if (error?.response?.status !== 404) paperSpecError.value = pickError(error)
  }
}

async function extractPaperSpecification() {
  const casePath = props.workflow.geometry?.case_path
  if (!casePath) return
  paperSpecBusy.value = true
  paperSpecError.value = ''
  try {
    const { data } = await paperClient.extract({
      case_path: casePath,
      prompt: paperSpecPrompt.value,
      title: props.workflow.caseName || '',
    })
    emit('update', { paperSpecification: data })
  } catch (error) {
    paperSpecError.value = pickError(error)
  } finally {
    paperSpecBusy.value = false
  }
}

async function loadSuppressionCapabilities() {
  const casePath = props.workflow.geometry?.case_path
  if (!casePath) {
    filmCapability.value = null
    return
  }
  try {
    const res = await suppressionClient.capabilities(casePath)
    filmCapability.value = res.data.surface_film || null
    const plan = filmCapability.value?.harness_plan
    if (plan?.patches?.length && !filmSelectedPatches.value.length) {
      filmSelectedPatches.value = [...plan.patches]
      filmThickness.value = Number(plan.thickness || 0.001)
    }
  } catch {
    filmCapability.value = null
  }
}

function toggleFilmPatch(patch, checked) {
  filmSelectedPatches.value = checked
    ? [...new Set([...filmSelectedPatches.value, patch])]
    : filmSelectedPatches.value.filter(item => item !== patch)
}

async function prepareSurfaceFilm(useHarnessProfile = false) {
  const casePath = props.workflow.geometry?.case_path
  if (!casePath || (!useHarnessProfile && !filmSelectedPatches.value.length)) return false
  filmPrepareBusy.value = true
  filmPrepareError.value = ''
  try {
    const { data } = await suppressionClient.prepareSurfaceFilm({
      case_path: casePath,
      patches: useHarnessProfile ? [] : filmSelectedPatches.value,
      thickness: Number(filmThickness.value),
      meshing_strategy: useHarnessProfile
        ? (filmCapability.value?.harness_plan?.meshing_strategy || 'axis_split_no_downward')
        : 'single_zone',
      use_harness_profile: useHarnessProfile,
      profile_id: useHarnessProfile ? filmCapability.value?.harness_plan?.profile_id : null,
    })
    filmCapability.value = data.readiness || null
    invalidateCaseAssets(casePath)
    patchSuppression({
      surface_film: true,
      surface_film_revision: Date.now(),
    })
    return true
  } catch (error) {
    filmPrepareError.value = pickError(error)
    await loadSuppressionCapabilities()
    return false
  } finally {
    filmPrepareBusy.value = false
  }
}

async function setSurfaceFilmEnabled(enabled) {
  if (!enabled) {
    patchSuppression({ surface_film: false })
    return
  }
  filmPrepareError.value = ''
  await loadSuppressionCapabilities()
  const plan = filmCapability.value?.harness_plan
  patchSuppression({
    surface_film: true,
    surface_film_profile_id: plan?.profile_id || null,
  })
}

watch(
  () => [
    props.selected,
    props.workflow.geometry?.case_path,
    props.workflow.suppression?.surface_film,
  ],
  ([selected], previous) => {
    if (previous?.[1] !== props.workflow.geometry?.case_path) {
      filmSelectedPatches.value = []
      filmPrepareError.value = ''
    }
    if (selected === 'geom_sprinklers') loadSuppressionCapabilities()
    if (selected === 'geom_paper_spec') {
      loadPaperSpecification()
      loadPaperValidationProfiles()
    }
    if (selected === 'run_execution' && !thermalTeaching.value) loadCaseValidation()
  },
  { immediate: true },
)

function patchSuppression(patch) {
  const current = props.workflow.suppression || { enabled: true, sprinklers: [] }
  emit('update', {
    suppression: {
      ...current,
      enabled: current.enabled !== false,
      sprinklers: [...(current.sprinklers || [])],
      ...patch,
    },
  })
}

function addSprinkler() {
  const current = props.workflow.suppression || { enabled: true, sprinklers: [] }
  const existing = current.sprinklers || []
  let number = existing.length + 1
  let name = `sprinkler_${number}`
  while (existing.some(head => head.name === name)) name = `sprinkler_${++number}`
  const bounds = props.workflow.geometry?.params?.preview_bounds
  const min = bounds?.min || [0, 0, 0]
  const max = bounds?.max || props.workflow.geometry?.domain || [5, 5, 5]
  const position = [
    +((Number(min[0]) + Number(max[0])) / 2).toFixed(3),
    +((Number(min[1]) + Number(max[1])) / 2).toFixed(3),
    +(Number(max[2]) - Math.max(0.1, (Number(max[2]) - Number(min[2])) * 0.03)).toFixed(3),
  ]
  const profile = sprinklerHarnessProfile.value
  const defaults = profile?.defaults || {}
  patchSuppression({
    enabled: true,
    sprinklers: [...existing, {
      name, enabled: true, position, direction: defaults.direction || [0, 0, -1],
      activation_mode: defaults.activation_mode || 'scheduled',
      activation_time: Number(defaults.activation_time) || 0,
      duration: Number(defaults.duration) || 30,
      mass_flow_rate: Number(defaults.mass_flow_rate) || 0.1,
      response_time_index: 50, activation_temperature: 341.15,
      ambient_temperature: 293.15, conduction_factor: 0,
      predicted_activation_time: null, design_gas_temperature: 473.15,
      design_gas_velocity: 2, prediction_horizon: 300,
      feedback_interval: 1, triggered_activation_time: null,
      flow_input_mode: 'mass_flow', operating_pressure_bar: null,
      k_factor_lpm_bar_sqrt: null,
      injection_velocity: Number(defaults.injection_velocity) || 8,
      cone_inner_angle: Number(defaults.cone_inner_angle) || 0,
      cone_outer_angle: Number(defaults.cone_outer_angle) || 55,
      droplet_min_diameter: Number(defaults.droplet_min_diameter) || 0.0002,
      droplet_mean_diameter: Number(defaults.droplet_mean_diameter) || 0.0005,
      droplet_max_diameter: Number(defaults.droplet_max_diameter) || 0.0012,
      volume_median_diameter: null,
      distribution_spread: Number(defaults.distribution_spread) || 2.5,
      parcels_per_injector: Number(defaults.parcels_per_injector) || 4000,
      water_temperature: Number(defaults.water_temperature) || 300,
      parameter_status: 'illustrative_default',
      profile_id: profile?.profile_id || 'prepfoam-generic-sprinkler-default',
      profile_provenance: profile?.provenance || 'prepFOAM UI placement default; replace before validation',
    }],
  })
}

const sprinklerPresets = ref([])
const sprinklerPresetHash = ref('')
const sprinklerPresetError = ref('')
const sprinklerArray = reactive({
  rows: null, columns: null, spacing_x: null, spacing_y: null,
  center_x: 0, center_y: 0, z: null, preset: '',
})
const selectedSprinklerPreset = computed(() => sprinklerPresets.value.find(row => row.id === sprinklerArray.preset))

async function loadSprinklerPresets() {
  try {
    const { data } = await openScadClient.devicePresets()
    sprinklerPresets.value = data.presets
    sprinklerPresetHash.value = data.definition_hash
    const initial = data.presets.find(row => row.id === data.default_preset)
    if (initial && !sprinklerArray.preset) Object.assign(sprinklerArray, initial.layout, { preset: initial.id })
  } catch (error) {
    sprinklerPresetError.value = pickError(error)
  }
}
onMounted(loadSprinklerPresets)

function addSprinklerArray() {
  sprinklerPresetError.value = ''
  const current = props.workflow.suppression || { enabled: true, sprinklers: [] }
  const existing = [...(current.sprinklers || [])]
  const bounds = props.workflow.geometry?.params?.preview_bounds
  const max = bounds?.max || props.workflow.geometry?.domain || [5, 5, 5]
  try {
    const heads = buildSprinklerArray(selectedSprinklerPreset.value, sprinklerArray,
      existing, max[2], sprinklerPresetHash.value)
    patchSuppression({ enabled: true, sprinklers: [...existing, ...heads] })
  } catch (error) {
    sprinklerPresetError.value = error.message
  }
}

function updateSprinkler(index, patch) {
  const current = props.workflow.suppression || { enabled: true, sprinklers: [] }
  if (patch.activation_mode === 'live_temperature') nProcs.value = 1
  const head = current.sprinklers[index] || {}
  const merged = { ...head, ...patch }
  if (
    merged.flow_input_mode === 'k_factor'
    && Number(merged.operating_pressure_bar) > 0
    && Number(merged.k_factor_lpm_bar_sqrt) > 0
  ) {
    merged.mass_flow_rate = (
      Number(merged.k_factor_lpm_bar_sqrt)
      * Math.sqrt(Number(merged.operating_pressure_bar))
      / 60
    )
  }
  if (patch.volume_median_diameter != null && Number(patch.volume_median_diameter) > 0) {
    const diameter = Number(patch.volume_median_diameter)
    merged.droplet_min_diameter = diameter * 0.35
    merged.droplet_mean_diameter = diameter
    merged.droplet_max_diameter = diameter * 3
  }
  patchSuppression({
    sprinklers: current.sprinklers.map((item, i) => i === index ? merged : item),
  })
}

function updateSprinklerVector(index, field, axis, value) {
  const head = props.workflow.suppression.sprinklers[index]
  const fallback = field === 'direction' ? [0, 0, -1] : [0, 0, 0]
  const vector = Array.isArray(head?.[field]) && head[field].length >= 3
    ? [...head[field]]
    : fallback
  vector[axis] = Number(value)
  updateSprinkler(index, { [field]: vector })
}

function sprinklerVectorValue(head, field, axis) {
  const fallback = field === 'direction' ? [0, 0, -1] : [0, 0, 0]
  const value = Number(head?.[field]?.[axis])
  return Number.isFinite(value) ? value : fallback[axis]
}

function removeSprinkler(index) {
  const current = props.workflow.suppression || { enabled: true, sprinklers: [] }
  patchSuppression({ sprinklers: current.sprinklers.filter((_, i) => i !== index) })
}

async function predictSprinklerRTI(index) {
  const head = props.workflow.suppression?.sprinklers?.[index]
  if (!head) return
  const horizon = Math.max(1, Number(head.prediction_horizon) || 300)
  const steps = Math.min(1200, Math.max(20, Math.ceil(horizon)))
  const samples = Array.from({ length: steps + 1 }, (_, sampleIndex) => ({
    time: horizon * sampleIndex / steps,
    gas_temperature: Number(head.design_gas_temperature) || 473.15,
    gas_velocity: Number(head.design_gas_velocity) || 2,
  }))
  try {
    const res = await suppressionClient.predictRti({
      response_time_index: Number(head.response_time_index) || 50,
      activation_temperature: Number(head.activation_temperature) || 341.15,
      ambient_temperature: Number(head.ambient_temperature) || 293.15,
      conduction_factor: Number(head.conduction_factor) || 0,
      samples,
    })
    updateSprinkler(index, {
      activation_mode: 'rti_predicted',
      predicted_activation_time: res.data.activation_time,
      rti_prediction_note: res.data.activated
        ? `Predicted at ${Number(res.data.activation_time).toFixed(2)} s from prescribed design conditions.`
        : `Did not activate within ${horizon} s under prescribed design conditions.`,
    })
  } catch (e) {
    updateSprinkler(index, { rti_prediction_note: `Prediction failed: ${pickError(e)}` })
  }
}

const SPRINKLER_DROPLET_DEFAULTS = {
  droplet_min_diameter: 0.0002,
  droplet_mean_diameter: 0.0005,
  droplet_max_diameter: 0.0012,
}

function sprinklerDropletValue(head, field) {
  const value = Number(head[field])
  return Number.isFinite(value) && value > 0 ? value : SPRINKLER_DROPLET_DEFAULTS[field]
}

const suppressionErrors = computed(() => (props.workflow.suppression?.sprinklers || []).flatMap((head) => {
  const errors = []
  const directionLength = Math.hypot(...(head.direction || [0, 0, 0]))
  if (directionLength < 1e-9) errors.push(`${head.name}: direction must be non-zero`)
  if (Number(head.cone_inner_angle) >= Number(head.cone_outer_angle)) errors.push(`${head.name}: inner angle must be below outer angle`)
  if (head.flow_input_mode === 'k_factor' && (
    !(Number(head.operating_pressure_bar) > 0)
    || !(Number(head.k_factor_lpm_bar_sqrt) > 0)
  )) {
    errors.push(`${head.name}: K-factor flow requires positive pressure and K`)
  }
  const minimum = sprinklerDropletValue(head, 'droplet_min_diameter')
  const mean = sprinklerDropletValue(head, 'droplet_mean_diameter')
  const maximum = sprinklerDropletValue(head, 'droplet_max_diameter')
  if (!(minimum <= mean && mean <= maximum)) {
    errors.push(`${head.name}: droplet size must satisfy min ≤ mean ≤ max`)
  }
  if (head.activation_mode === 'rti_predicted' && (
    head.predicted_activation_time == null || !Number.isFinite(Number(head.predicted_activation_time))
  )) {
    errors.push(`${head.name}: run the RTI predictor or use scheduled activation`)
  }
  return errors
}))
const hasLiveSprinkler = computed(() => (
  (props.workflow.suppression?.sprinklers || []).some(
    head => head.enabled !== false && head.activation_mode === 'live_temperature',
  )
))

// ---------- material library ---------------------------------------------
const materialController = useMaterialController({
  workflow: props.workflow,
  emit,
  axios,
  pickError,
  openScadModules,
})
const {
  materialLibrary,
  materialsBusy,
  materialsMessage,
  materialTargets,
  loadMaterialLibrary,
  suggestedMaterialRecord,
  suggestMaterial,
  suggestRegion,
  addMaterialAssignment,
  updateMaterialAssignment,
  removeMaterialAssignment,
  applyMaterialAssignments,
  buildMaterialRegions,
} = materialController
onMounted(loadMaterialLibrary)

// ---------- monitors -------------------------------------------------------
const monitorController = useMonitorController({
  workflow: props.workflow,
  emit,
  axios,
  pickError,
})
const {
  newXs,
  newPm,
  newVm,
  newCm,
  newDerived,
  newProbe,
  newIso,
  monitorsApplying,
  monitorsMessage,
  monitorResults,
  monitorCollecting,
  probeValidation,
  probeValidationBusy,
  addIso,
  removeIso,
  addXs,
  removeXs,
  addPm,
  removePm,
  addVm,
  removeVm,
  addDerivedField,
  removeDerivedField,
  addCm,
  removeCm,
  addProbe,
  removeProbe,
  validateProbeLocations,
  snapProbeToSuggestedCell,
  applyMonitorsToCase,
  collectMonitorResults,
  downloadMonitorResults,
} = monitorController

// ---------- results --------------------------------------------------------
const resultsController = useResultsController({
  workflow: props.workflow,
  axios,
  pickError,
})
const {
  vtkMeta,
  vtkBusy,
  vtkError,
  convertVtk,
} = resultsController

// ---------- helpers --------------------------------------------------------

function labelFor(patch) {
  return (props.workflow.labels ?? []).find(l => l.patch === patch) ?? null
}

function pickError(e) {
  const detail = e?.response?.data?.detail
  if (typeof detail === 'string') return detail
  if (detail && typeof detail === 'object') {
    const actions = Array.isArray(detail.actions) ? detail.actions.join(' ') : ''
    return [detail.message || detail.msg || detail.code, actions].filter(Boolean).join(' ') || tr('Review the current Case inputs.', '请核对当前算例输入。')
  }
  return e?.message || String(e)
}

// ---------- routing --------------------------------------------------------

const NODE_TITLES = {
  geom_freeform: 'Geometry › AI Freeform',
  geom_freecad_source: 'Geometry › Imported CAD',
  geom_params: 'Geometry › Parameters',
  geom_materials: 'Geometry › Materials',
  geom_paper_spec: 'Geometry › Paper specification',
  bc_overview: 'Geometry › Boundaries',
  mesh_overview: 'Mesh › Overview',
  mesh_method: 'Mesh › Method',
  mesh_controls: 'Mesh › Controls',
  mesh_quality: 'Mesh › Quality',
  mesh_validation: 'Mesh › Validation',
  ic_overview: 'Initial Conditions › Overview',
  ic_defaults: 'Initial Conditions › Uniform defaults',
  ic_regions: 'Initial Conditions › Localized regions',
  geom_ignitors: 'Geometry › Ignitors',
  solver_physics: 'Solver › Solid & Pyrolysis',
  solver_controlDict: 'Numerics › controlDict',
  solver_schemes: 'Numerics › fvSchemes',
  solver_solution: 'Numerics › fvSolution',
  run_execution: 'Run › Execution',
  solver_log: 'Run › Live log',
  monitor_overview: 'Monitor › Overview',
  monitor_xsections: 'Monitor › Cross-sections',
  monitor_patches: 'Monitor › Patch monitors',
  monitor_probes: 'Monitor › Probes',
  monitor_volumes: 'Monitor › Volume integrals',
  monitor_clouds: 'Monitor › Particle clouds',
  monitor_isos: 'Monitor › Iso-surfaces',
  monitor_snapshots: 'Monitor › Volume snapshots',
  monitor_annotate: 'Monitor › From annotation',
  results_vtk: 'Results › VTK export',
}

const selectedPatch = computed(() => {
  if (!props.selected?.startsWith('bc_')) return null
  const name = props.selected.slice(3)
  if (name === 'overview') return null
  return name
})

const solverBoundaryGuidance = computed(() => {
  const app = String(props.workflow.solverConfig?.application || '').toLowerCase()
  const twoDimensional = props.workflow.geometry?.params?.dimensionality?.dimensionality === 2
  return app ? ['wall', 'patch', 'symmetry', ...(twoDimensional ? ['empty'] : [])] : []
})

const dynamicNode = computed(() => {
  const model = registryPhysicsFor(registryNodesFor(props.caseNavigation, props.workflow), props.workflow).find(node => node.id === props.selected)
  if (model) return model
  for (const list of Object.values(props.dynamicChildren)) {
    const hit = list.find(c => c.id === props.selected)
    if (hit) return hit
  }
  return null
})

const physicsGroup = computed(() => physicsGroups().find(row => row.id === props.selected))
const guidedSection = computed(() => Object.hasOwn(setupSectionFor, props.selected) ? setupSectionFor[props.selected] : null)
const guidedProps = computed(() => guidedSection.value ? {
  section: guidedSection.value,
  casePath: props.workflow.geometry?.case_path || '',
  saved: props.reviewSaved,
  workflow: props.workflow,
  navigation: props.caseNavigation,
} : { class: 'contents' })

const resultTitle = computed(() => labelById('project', 'navigation_' + props.selected, ({fields:'Fields & Regions',locations:'Sampling Locations',quantities:'Engineering Quantities',convergence:'Convergence',scenes:'Scenes',compare:'Compare Results',logs:'Execution History & Logs',sources:'Sources'}[props.selected.slice(8)] || 'Overview')))
const title = computed(() => {
  if (props.selected === 'external_flow') return tr('Geometry › External flow','几何 › 外部流场')
  if (physicsGroup.value) return physicsGroup.value.label
  if (guidedSection.value) return setupSectionTitle(guidedSection.value)
  if (props.selected === 'solver_select') return uiText('physics.solver')
  if(sceneSelected.value)return 'Results › Scenes'+(props.selected.startsWith('results_scene:')?' › '+(props.sceneLibrary?.state.items.find(row=>row.id===props.selected.slice(14))?.name || 'Scene'):'')
  if(postProcessingSelected.value)return uiText('results.title')+' › '+resultTitle.value
  if (savedMonitor.value) return uiText('results.namedMonitor', {name:savedMonitor.value.name})
  if (managedDevice.value) return uiText('geometry.named', {name:managedDevice.value.name})
  if (props.selected.startsWith('draft_sprinkler:')) return uiText('physics.sprinklers')
  if (NODE_TITLES[props.selected]) return labelById('project', 'title_' + props.selected, NODE_TITLES[props.selected])
  if (selectedGeometryFace.value) return uiText('geometry.named', {name:selectedGeometryFace.value.displayName})
  if (selectedPatch.value) return uiText('physics.namedBoundary', {name:externalFlow?.bodies.find(b => b.body_id === selectedPatch.value)?.display_name || selectedPatch.value})
  if (dynamicNode.value) return uiText('physics.named', {name:dynamicNode.value.modelLabel || dynamicNode.value.label || dynamicNode.value.title})
  return ''
})
const nativeNumericsName = computed(() => ({ solver_controlDict: 'controlDict', solver_schemes: 'fvSchemes', solver_solution: 'fvSolution' }[props.selected] || ''))
const firePhysics = computed(() => /fire|reacting|combust/i.test(props.workflow.solverConfig?.application || props.workflow.configurationDraft?.solver_profile || '') || physicsStatus.value?.gas_combustion?.enabled || physicsStatus.value?.pyrolysis?.ready)
const geometryMeshActive = computed(() => props.workflow.geometry?.params?.source === 'geometry-studio')
const geometryMeshSelected = computed(() => geometryMeshActive.value && Object.hasOwn(MESH_PROPERTY_NODES, props.selected))
const meshOverview = computed(() => props.selected === 'mesh_overview' && props.workflow.geometry
  ? meshAvailability(props.workflow) : null)
const lightGroups = computed(() => props.selected?.startsWith('bc_') || guidedSection.value === 'physics'
  || dynamicNode.value?.kind === 'physics')
const geometryMeshRef=ref(null)
const meshGeneration = computed(() => {
  if(props.session?.identity?.loading || !props.workflow.geometry?.case_path)
    return {disabled:true,busy:false,...reasonMessage('mesh.selectCase')}
  if(props.session?.draft?.dirty)return {disabled:true,busy:false,...reasonMessage('mesh.saveFirst')}
  if(ventola.value)return ventolaRef.value?.generation || {disabled:true,busy:false,...reasonMessage('mesh.review')}
  if(geometryMeshActive.value)return geometryMeshRef.value?.generationState || {disabled:true,busy:false,...reasonMessage('mesh.review')}
  const config=props.workflow.configurationDraft
  if(config?.editor_origin==='manual_box_v1' || config?.editor_origin==='backward_step_v1'){
    const editor=props.configurationEditor
    const busy=!!(editor?.stepBusy || editor?.meshRefreshing || editor?.meshJob?.status==='running')
    const reason=editor?.meshBlockReason || (!editor ? reasonMessage('mesh.waiting').reason : '')
    return {disabled:busy || !!reason,busy,reason,reasonKey:!editor ? 'mesh.waiting' : undefined}
  }
  return {disabled:true,busy:false,...reasonMessage('mesh.unsupported')}
})
function generateMesh() {
  if(meshGeneration.value.disabled)return
  if(ventola.value){
    emit('select','mesh_overview')
    return ventolaRef.value?.review()
  }
  if(geometryMeshActive.value)return geometryMeshRef.value.generate()
  return props.configurationEditor.generateSmallMesh()
}
const boundaryRef = ref(null)
defineExpose({focusBoundary: target => boundaryRef.value?.focusField(target), meshGeneration,generateMesh,openSolverWizard,nativeTrial,
  controlDraft: () => ({ ...cd }),
  mergeControlDraft: changes => Object.assign(cd, changes),syncScenePlan:plan=>resultsPropertiesRef.value?.syncScenePlan(plan),openResultProperties:page=>resultsPropertiesRef.value?.openProperties(page),
  setSamplingVisibility: visible => resultsPropertiesRef.value?.setLocationVisible(visible)})
const nativeNumericsValues = computed(() => ({ controlDict: cd, fvSchemes: schemes, fvSolution: solution }[nativeNumericsName.value]))

// Expose form refs + action callbacks only after all referenced state and
// controller bindings have been initialized. This keeps the parent
// dispatcher from observing a temporal-dead-zone value during mount.
onMounted(() => {
  emit('register-client-refs', {
    getGeomRef: () => geom,
    getCdRef: () => cd,
    getNProcsRef: () => nProcs,
    getRunSolverFn: () => runSolver,
    getResumeFn: () => resumeRun,
    getResidualsRef: () => residuals,
    applySourceProperties,
  })
})

const sectionHelp = computed(() => {
  const entries = {
    geom_freeform: ['helpGeometry', 'cadAuthoringScope'],
    geom_freecad_source: ['helpGeometry', 'cadAuthoringScope'],
    geom_params: ['helpGeometryEdit', 'helpGeometry', 'helpMeshMethodsDetail'],
    bc_overview: ['helpGeometryGroups', 'helpGeometryGroupsDetail'],
    ic_overview: ['helpInitialFields', 'helpInitialFieldsDetail'],
    ic_defaults: ['helpInitialFields', 'helpInitialSyntax'],
    ic_regions: ['helpInitialFields', 'helpInitialFieldsDetail'],
    monitor_volumes: ['helpVolumeMetrics', 'helpVolumeMetricsDetail', 'helpDerivedFieldsDetail'],
    monitor_isos: ['helpIsoSurfaces', 'helpIsoSurfacesDetail'],
    monitor_snapshots: ['helpSnapshots', 'helpSnapshotsDetail'],
    monitor_annotate: ['helpMonitorAnnotation', 'helpMonitorAnnotationDetail'],
    solver_log: ['helpSolverLog'],
  }
  const keys = selectedGeometryFace.value ? ['helpGeometryGroups', 'helpGeometryGroupsDetail'] : entries[props.selected]
  return keys ? { summary: uiText('project.' + keys[0]), details: keys.slice(1).map(key => uiText('project.' + key)) } : null
})

</script>

<template>
  <section :aria-label="uiText('common.properties')" class="h-full flex flex-col bg-white min-w-0" @input.capture="event => { if (!event.target.closest('[data-workflow-selection], [data-case-configuration], [data-local-plan], [data-native-boundary-editor]')) emit('draft-change', nativeNumericsName && !workflow.configurationDraft ? 'system/' + nativeNumericsName : true) }">
    <SolverDecisionDialog
      :open="solverWizardOpen"
      :can-apply="canApplySolverContext"
      :draft="solverWizardDraft"
      :result="solverWizardResult"
      :selected-profile="selectedWizardProfile"
      :has-geometry="Boolean(props.workflow.geometry)"
      :capability-busy="capabilityBusy"
      :capability-status="capabilityStatus"
      :capability-error="capabilityError"
      :review-saved="props.reviewSaved"
      :prepare-review="props.createReviewRequest"
      :case-path="props.workflow.geometry?.case_path || ''"
      :case-name="props.workflow.caseName || ''"
      @cancel="cancelSolverWizard"
      @set-value="({ key, value }) => setWizardValue(key, value)"
      @toggle-model="toggleWizardModel"
      @select-candidate="selectSolverCandidate"
      @apply="applySolverWizard"
      @audit="refreshCapabilityStatus"
    />
    <header @dblclick="fitInspector" :title="tr('Double-click to fit content','双击适应内容高度')" class="properties-heading"  data-testid="properties-heading">
      <SlidersHorizontal :size="15" aria-hidden="true" />
      <span v-if="compareSurfaces" class="properties-title">{{ tr('Settings','设置') }}</span>
      <span v-else-if="postProcessingSelected" class="properties-title result-title" :title="title"><span>{{ uiText('results.title') }} › </span>{{ resultTitle }}</span>
      <span v-else class="properties-title">{{ title || '—' }}</span>
      <span v-if="meshOverview" role="status" class="mesh-state" :data-state="meshOverview.state" data-testid="mesh-overview-state">{{ meshOverview.status }}</span>
      <SectionHelp v-if="sectionHelp && !guidedSection" :key="selected" :label="title || uiText('common.properties')" :summary="sectionHelp.summary" :details="sectionHelp.details" />
      <span v-if="geometryMeshSelected" class="properties-context" :title="uiText('mesh.runtime')" data-testid="properties-version">stock OpenFOAM 2306</span>
    </header>

    <div class="properties-content flex-1 overflow-y-auto p-3 text-xs"
      :class="{ 'properties-light': lightGroups || meshOverview, 'properties-overview': meshOverview }">
      <GeometryMeshPanel v-if="geometryMeshActive" v-show="geometryMeshSelected" ref="geometryMeshRef"
        :workflow="workflow" :selected="selected" :blocked="session?.draft?.dirty || session?.identity?.loading"
        @mesh-published="emit('mesh-published', $event)" @open-source="emit('open-source', $event)" />
      <VentolaMesh v-if="ventola" ref="ventolaRef" :key="workflow.geometry?.case_path"
        v-show="['mesh_overview','mesh_controls'].includes(selected)" :workflow="workflow"
        :blocked="thermalBlocked || boundaryBlocked || session?.identity?.loading" :revision="reviewSaved?.revision || workflow.pluginRevision"
        @mesh-published="emit('mesh-published',$event)" @environment="emit('channel-environment')" />
      <ExternalFlowEditor v-if="geometryMeshActive && selected === 'external_flow'" />
      <SceneProperties v-if="sceneSelected && sceneLibrary" :library="sceneLibrary" :selected="selected" :display-status="sceneDisplayStatus" @action="emit('scene-action',$event)" @select="emit('select',$event)"/>
      <ResultsProperties v-if="postProcessingOpened" v-show="postProcessingSelected" ref="resultsPropertiesRef" :workflow="workflow"
        :case-path="workflow.geometry?.case_path" :selected="selected"
        :input-revision="reviewSaved?.case_path === workflow.geometry?.case_path ? reviewSaved?.revision : workflow.pluginRevision"
        @reference="emit('reference',$event)" @plan-observed="emit('plan-observed',$event)"
        @preview-location="emit('preview-location',$event)" @locate-location="emit('locate-location',$event)"
        @export-vtk="emit('select','results_vtk')" />
      <PhysicsSetup v-show="physicsGroup" :group="physicsGroup" :editor="configurationEditor" :case-path="workflow.geometry?.case_path"
        :blocked="externalSourceConflict || session?.identity?.loading || session?.draft?.conflict"
        @navigate="emit('select', $event)" @reference="emit('reference', $event)" />
      <component v-if="!physicsGroup && selected !== 'external_flow' && !geometryMeshSelected && !postProcessingSelected && !sceneSelected"
        :is="guidedSection ? GuidedSetupPanel : 'div'" v-bind="guidedProps"
        @reference="emit('reference', $event)" @navigate="emit('select', $event)" @open-source="emit('open-source', $event)"
        @settings-menu="emit('settings-menu', $event)">
      <!-- empty state -->
      <RegionProperties v-if="selected === 'regions_interfaces'" :workflow="workflow" :editor="configurationEditor" @open-source="emit('open-source', $event)" />
      <div v-else-if="!selected" class="h-full flex items-center justify-center text-slate-400 text-[11px] italic px-6 text-center">
        Select a node from the tree above to edit its properties.
      </div>

      <RansStepProperties v-else-if="workflow.configurationDraft?.backward_step && (['geom_params', 'geom_materials', 'ic_overview', 'ic_defaults', 'solver_controlDict', 'solver_schemes', 'solver_solution', 'monitor_overview', ...Object.keys(MESH_PROPERTY_NODES)].includes(selected) || selected.startsWith('bc_'))"
        :configuration="workflow.configurationDraft" :editor="configurationEditor" :selected="selected" :workflow="workflow" :session="session" @open-source="emit('open-source', $event)" />

      <ManagedBoxProperties v-else-if="['pimpleFoam-v2206', 'buoyantPimpleFoam-v2206'].includes(workflow.configurationDraft?.solver_profile) && !workflow.configurationDraft?.backward_step && (['geom_materials', 'bc_overview', 'ic_overview', 'ic_defaults', 'solver_controlDict', 'solver_schemes', 'solver_solution', ...Object.keys(MESH_PROPERTY_NODES)].includes(selected))"
        :workflow="workflow" :selected="selected" :session="session" :editor="configurationEditor" @open-source="emit('open-source', $event)" />

      <MeshProperties v-else-if="['mesh_method', 'mesh_quality', 'mesh_validation'].includes(selected)" :workflow="workflow" :selected="selected" :preparation="session?.evidence?.preparation" @open-source="emit('open-source', $event)" />

      <!-- ========== GEOMETRY › AI FREEFORM ========== -->
      <div v-else-if="selected === 'geom_freeform'" class="space-y-2"><PropertyActions><button data-primary @click="emit('edit-geometry-source', '')">{{ geometryEditing.kind==='blockmesh'?'blockMeshDict':uiText('project.externalCad') }}</button></PropertyActions></div>

      <div v-else-if="selected === 'geom_freecad_source'" class="space-y-2">
 <PropertyGroup :title="uiText('geometry.savedSource')"><PropertyRow :label="uiText('common.name')" :model-value="freeCadSource.file || openScadParams.freecad_source_name" /><PropertyRow label="SHA-256" :model-value="freeCadSource.sha256" /><PropertyRow :label="uiText('mesh.adapter')" :model-value="'FreeCAD ' + (freeCadSource.version || openScadParams.freecad_version || '')" /></PropertyGroup>
 <PropertyActions><button data-primary @click="emit('edit-geometry-source', '')">{{ geometryEditing.kind==='blockmesh'?'blockMeshDict':uiText('project.externalCad') }}</button></PropertyActions></div>

      <div v-else-if="selectedGeometryFace" class="space-y-2" data-testid="geometry-face-properties">
        <PropertyGroup :title="uiText('geometry.face')">
          <PropertyRow :label="uiText('common.name')" :model-value="selectedGeometryFace.displayName" />
          <PropertyRow :label="uiText('geometry.body')" :model-value="selectedGeometryFace.bodyId" />
          <PropertyRow v-if="selectedGeometryPatchGroup" :label="uiText('geometry.savedGroup')" :model-value="selectedGeometryPatchGroup.name" />
          <PropertyRow v-if="selectedGeometryPatchGroup" :label="uiText('geometry.role')" :model-value="selectedGeometryPatchGroup.semantic" />
        </PropertyGroup>
        <PropertyActions><button data-primary @click="emit('edit-geometry-source', selectedGeometryBody?.stableId || '')">{{ geometryEditing.kind==='blockmesh'?'blockMeshDict':uiText('project.externalCad') }}</button></PropertyActions>

      </div>

      <!-- ========== GEOMETRY › PARAMETERS ========== -->
      <div v-else-if="selected === 'geom_params'" class="space-y-2">
        <template v-if="isGeometryStudio">
          <dl class="grid grid-cols-[64px_1fr] gap-2 rounded border border-slate-200 p-2 text-[10px]">
            <dt>{{ uiText('project.revision') }}</dt><dd>{{ workflow.geometry.params.studio_revision }}</dd>
            <dt>{{ uiText('mesh.adapter') }}</dt><dd>{{ workflow.geometry.params.studio_manifest?.adapter || 'Unknown' }}</dd>
            <dt>Units</dt><dd>{{ workflow.geometry.params.studio_manifest?.units || '?' }} → STL m</dd>
            <dt>Topology</dt><dd>{{ workflow.geometry.params.studio_manifest?.solid_count ?? '?' }} solids · {{ workflow.geometry.params.studio_manifest?.face_count ?? '?' }} faces</dd>
            <dt>Groups</dt><dd>{{ workflow.geometry.params.geometry_groups?.length ?? workflow.geometry.params.studio_manifest?.groups?.length ?? 0 }}</dd>
          </dl>
          <div v-if="workflow.geometry.params.geometry_parameters?.length" class="overflow-hidden rounded border border-blue-200 bg-blue-50">
            <div class="border-b border-blue-100 px-2 py-1 text-[9px] font-semibold uppercase tracking-widest text-blue-800">Parametric context</div>
            <button v-for="parameter in workflow.geometry.params.geometry_parameters" :key="parameter.name" type="button" class="flex w-full items-center justify-between gap-2 border-b border-blue-100 px-2 py-1 text-left last:border-b-0 hover:bg-blue-100" :title="uiText('project.editGeometrySource')" @click="emit('edit-geometry-source', parameter.operation_id)">
              <span class="min-w-0 truncate text-[9px] text-slate-600">{{ parameter.label || parameter.name }}</span>
              <span class="shrink-0 font-mono text-[9px] text-slate-800">{{ parameter.value }} {{ parameter.unit }}</span>
            </button>
          </div>
          <div v-if="workflow.geometry.params.geometry_impact" class="rounded border border-indigo-200 bg-indigo-50 p-2 text-[10px] text-indigo-900">
            {{ uiText('mesh.title') }} {{ workflow.geometry.params.geometry_impact.mesh || 'stale' }} · boundary conditions {{ workflow.geometry.params.geometry_impact.boundary_conditions || 'stale' }}
          </div>
          <div v-if="workflow.geometry.params.geometry_validation" class="grid grid-cols-2 gap-1 rounded border border-slate-200 bg-slate-50 p-2 text-[9px] text-slate-700">
            <span>Surface area</span><span class="text-right font-mono">{{ geometryMeasure(workflow.geometry.params.geometry_validation.surface_area, workflow.geometry.params.geometry_validation.units || workflow.geometry.params.studio_manifest?.units, 2) }}</span>
            <span>Volume</span><span class="text-right font-mono">{{ geometryMeasure(workflow.geometry.params.geometry_validation.volume, workflow.geometry.params.geometry_validation.units || workflow.geometry.params.studio_manifest?.units, 3) }}</span>
            <span>Patch coverage</span><span class="text-right font-mono">{{ Math.round(Number(workflow.geometry.params.geometry_validation.patch_coverage || 0) * 100) }}%</span>
            <span>Meshability</span><span class="text-right" :class="workflow.geometry.params.geometry_validation.meshability === 'ready' ? 'text-emerald-700' : 'text-amber-700'">{{ workflow.geometry.params.geometry_validation.meshability || 'review' }}</span>
          </div>
          <div class="rounded border border-amber-200 bg-amber-50 p-2 text-[10px] text-amber-800">Geometry revision imported. Existing mesh is stale; use the exported STL and patch-map for remeshing.</div>
        </template>
        <template v-else-if="workflow.configurationDraft && !workflow.configurationDraft.geometry?.boxes?.length">
          <div class="space-y-2 border-t border-slate-200 pt-2 text-xs">
            <h3 class="font-semibold text-slate-800">{{ tr('Rectangular domain','矩形计算域') }}</h3>
            <p v-if="workflow.geometry?.domain?.length">{{ formatDomainSize(workflow.geometry.domain) }}</p>
            <button type="button" class="rounded border border-blue-300 px-2 py-1 text-blue-700" @click="emit('select','mesh_controls')">{{ tr('Mesh controls','网格控制') }}</button>
            <button class="rounded border border-blue-300 bg-blue-50 px-2 py-1 text-blue-700" @click="emit('open-configuration')">{{ uiText('project.advanced') }}</button>
          </div>
        </template>
        <template v-else-if="isBlockMeshGeometry">
          <div class="flex items-center justify-between gap-2 rounded border border-blue-200 bg-blue-50 px-2 py-1.5 text-[9px] text-blue-900">
            <span class="truncate font-mono">system/blockMeshDict</span>
            <span class="shrink-0 font-mono">
              {{ props.workflow.geometry?.params?.dimensionality?.dimensionality === 2 ? '2D ' + (props.workflow.geometry?.params?.dimensionality?.active_plane || '').toUpperCase() : 'Dimensionality unverified' }} ·
              {{ props.workflow.geometry?.params?.blockmesh_summary?.block_count || 0 }} blocks ·
              {{ props.workflow.geometry?.params?.blockmesh_summary?.patch_count || 0 }} patches
            </span>
          </div>
          <div v-if="blockMeshDimensions.length" data-testid="blockmesh-dimensions"
               class="overflow-hidden rounded border border-slate-200 bg-white">
            <div class="border-b border-slate-100 bg-gray-50 px-2 py-1">
              <div class="text-[9px] uppercase tracking-widest text-slate-500">Editable dimensions</div>
              <div class="text-[9px] text-slate-400">Hover a row to locate it in Mesh View.</div>
            </div>
            <label v-for="row in blockMeshDimensions" :key="row.key"
                   class="grid grid-cols-[1fr_92px] items-center gap-2 border-b border-slate-100 px-2 py-1.5 last:border-b-0 hover:bg-blue-50"
                   :class="props.focusedParam === row.key ? 'bg-amber-50 ring-1 ring-inset ring-amber-400' : ''"
                   @mouseenter="hoverParam(row.key)" @mouseleave="hoverParam('')">
              <span class="min-w-0">
                <span class="block truncate text-[10px] font-medium text-slate-700">{{ row.label }}</span>
                <span class="block text-[8px] leading-tight text-slate-400">{{ row.description }}</span>
              </span>
              <span class="flex items-center gap-1">
                <input v-model.number="blockMeshDimensionValues[row.key]" type="number"
                       :min="row.min" :max="row.max" :step="row.step"
                       class="w-full rounded border border-slate-300 px-1.5 py-1 text-right font-mono text-[10px] outline-none focus:border-blue-500" />
                <span class="text-[9px] text-slate-400">m</span>
              </span>
            </label>
          </div>
          <button v-if="blockMeshDimensions.length" type="button"
                  data-testid="apply-blockmesh-dimensions"
                  :disabled="blockMeshDimensionBusy"
                  class="w-full rounded bg-blue-600 px-2 py-1.5 text-xs font-semibold text-white hover:bg-blue-500 disabled:cursor-wait disabled:opacity-50"
                  @click="applyBlockMeshDimensions">
            {{ blockMeshDimensionBusy ? 'Validating temporary mesh…' : 'Apply dimensions & preview mesh' }}
          </button>
          <div v-if="blockMeshDimensionError" class="rounded border border-rose-200 bg-rose-50 p-2 text-[9px] text-rose-700 break-all">
            {{ blockMeshDimensionError }}
          </div>
          <div class="rounded border border-slate-200 bg-white p-2 text-[10px]">
            <div class="flex justify-between"><span>Geometry Preview</span><span :class="props.workflow.geometry?.params?.geometry_preview_stale ? 'text-amber-700' : 'text-emerald-700'">{{ props.workflow.geometry?.params?.geometry_preview_stale ? 'stale' : 'current' }}</span></div>
            <div class="flex justify-between"><span>Case polyMesh</span><span class="font-mono">{{ props.workflow.geometry?.params?.mesh_freshness || 'absent' }}</span></div>
          </div>
          <button type="button" class="w-full rounded border border-blue-500 px-2 py-1.5 text-xs font-semibold text-blue-700 hover:bg-blue-50"
                  @click="emit('open-source', { context: 'geometry', initialPath: 'system/blockMeshDict', title: 'Geometry › blockMeshDict' })">
            Edit blockMeshDict
          </button>
        </template>
        <template v-else-if="isOpenFoamTutorial">
          <div class="border border-slate-200 rounded bg-white overflow-hidden">
            <div class="px-2 py-1 text-[9px] uppercase tracking-widest text-slate-500 bg-gray-50 border-b border-slate-100">
              Tutorial case
            </div>
            <div class="p-2 space-y-2">
              <div>
                <div class="text-sm font-semibold text-slate-900 leading-snug">
                  {{ tutorialParams.title || props.workflow.caseName }}
                </div>
                <div class="text-[11px] text-slate-500 leading-snug mt-0.5">
                  {{ tutorialParams.description || 'OpenFOAM tutorial template.' }}
                </div>
              </div>
              <div class="grid grid-cols-2 gap-2">
                <div class="rounded border border-slate-200 p-2">
                  <div class="text-[9px] uppercase tracking-widest text-slate-500">{{ uiText('physics.solver') }}</div>
                  <div class="text-[11px] font-mono text-slate-900 truncate">{{ tutorialParams.solver || 'OpenFOAM' }}</div>
                </div>
                <div class="rounded border border-slate-200 p-2">
                  <div class="text-[9px] uppercase tracking-widest text-slate-500">Category</div>
                  <div class="text-[11px] text-slate-900 truncate">{{ tutorialParams.category || 'Tutorial' }}</div>
                </div>
              </div>
              <div class="rounded border border-slate-200 p-2">
                <div class="text-[9px] uppercase tracking-widest text-slate-500 mb-1">{{ uiText('common.source') }}</div>
                <div class="text-[10px] font-mono text-slate-600 break-all">
                  {{ tutorialParams.tutorial_source || props.workflow.geometry?.case_path }}
                </div>
              </div>
            </div>
          </div>

          <div class="border border-slate-200 rounded bg-white overflow-hidden">
            <div class="px-2 py-1 text-[9px] uppercase tracking-widest text-slate-500 bg-gray-50 border-b border-slate-100">
              Geometry controls
            </div>
            <ParamRow
              :label="uiText('project.newCase')" :numeric="false" :hoverable="false"
              :model-value="tutorialGeom.case_name"
              @update:model-value="(v) => tutorialGeom.case_name = v"
            />
            <ParamRow
              v-for="r in tutorialGeomRows"
              :key="r.key"
              :param-key="r.key"
              :label="r.label"
              :integer="r.integer === true"
              :step="r.step"
              :min="r.min"
              :unit-str="r.unit || ''"
              :decimals="r.decimals ?? 3"
              :model-value="tutorialGeom[r.key]"
              @update:model-value="(v) => tutorialGeom[r.key] = v"
              @hover="hoverParam"
            />
          </div>

          <button
            :disabled="tutorialGeomBusy"
            @click="applyTutorialGeometry"
            class="w-full px-3 py-1.5 rounded bg-blue-600 text-white text-xs font-semibold hover:bg-blue-500 disabled:opacity-50"
          >
            {{ tutorialGeomBusy ? 'Applying…' : 'Apply geometry' }}
          </button>
          <button
            :disabled="tutorialGeomBusy"
            @click="generateTutorialMesh"
            class="w-full px-3 py-1.5 rounded border border-blue-500 text-blue-700 text-xs font-semibold hover:bg-blue-50 disabled:opacity-50"
          >
            {{ tutorialGeomBusy ? 'Working…' : meshActionLabel }}
          </button>
          <div v-if="props.workflow.geometry?.params?.mesh_pending" class="text-[10px] text-amber-700 bg-amber-50 border border-amber-200 rounded px-2 py-1 leading-snug">
            Geometry has changed. Generate mesh before opening Mesh or running a solver.
          </div>
          <div v-if="tutorialGeomError" class="text-[10px] text-rose-600 break-all">{{ tutorialGeomError }}</div>

          <div class="border border-slate-200 rounded bg-white overflow-hidden">
            <div class="px-2 py-1 text-[9px] uppercase tracking-widest text-slate-500 bg-gray-50 border-b border-slate-100">
              Current mesh
            </div>
            <div class="grid grid-cols-2 gap-px bg-slate-200">
              <div class="bg-white p-2">
                <div class="text-[9px] uppercase tracking-widest text-slate-500">Mesh kind</div>
                <div class="text-[11px] font-mono text-slate-900">{{ props.workflow.geometry?.mesh_kind || 'polyMesh' }}</div>
              </div>
              <div class="bg-white p-2">
                <div class="text-[9px] uppercase tracking-widest text-slate-500">Points</div>
                <div class="text-[11px] font-mono text-slate-900">{{ formatCount(props.workflow.geometry?.nodes ?? 0) }}</div>
              </div>
              <div class="bg-white p-2 col-span-2">
                <div class="text-[9px] uppercase tracking-widest text-slate-500">{{ uiText('mesh.domain') }}</div>
                <div class="text-[11px] font-mono text-slate-900">
                  {{ (props.workflow.geometry?.domain || [0, 0, 0]).map(v => Number(v).toFixed(3)).join(' × ') }} m
                </div>
              </div>
            </div>
          </div>

          <div v-if="tutorialParams.skills?.length" class="border border-slate-200 rounded bg-white overflow-hidden">
            <div class="px-2 py-1 text-[9px] uppercase tracking-widest text-slate-500 bg-gray-50 border-b border-slate-100">
              Skills covered
            </div>
            <div class="p-2 flex flex-wrap gap-1">
              <span
                v-for="skill in tutorialParams.skills"
                :key="skill"
                class="px-1.5 py-0.5 rounded border border-slate-200 bg-slate-50 text-[10px] text-slate-700"
              >
                {{ skill }}
              </span>
            </div>
          </div>

          <div class="border border-slate-200 rounded bg-white overflow-hidden">
            <div class="px-2 py-1 text-[9px] uppercase tracking-widest text-slate-500 bg-gray-50 border-b border-slate-100">
              Patches ({{ props.workflow.geometry?.patches?.length ?? 0 }})
            </div>
            <div class="p-2 flex flex-wrap gap-1">
              <span
                v-for="p in props.workflow.geometry?.patches || []"
                :key="p"
                class="px-1.5 py-0.5 rounded bg-slate-100 text-[10px] font-mono text-slate-700"
              >
                {{ p }}
              </span>
            </div>
          </div>

          <div class="grid grid-cols-2 gap-2">
            <a
              v-if="tutorialReportUrl"
              :href="tutorialReportUrl"
              target="_blank"
              class="text-center px-3 py-1.5 rounded border border-blue-200 bg-blue-50 text-blue-700 text-xs font-semibold hover:bg-blue-100"
            >
              Open report
            </a>
            <a
              v-if="tutorialResultUrl"
              :href="tutorialResultUrl"
              target="_blank"
              class="text-center px-3 py-1.5 rounded border border-slate-200 bg-white text-slate-700 text-xs font-semibold hover:border-blue-400 hover:text-blue-700"
            >
              Result image
            </a>
          </div>
        </template>

        <template v-else-if="isScadMeshGeometry">
  <PropertyNotice>{{ uiText('project.legacyGeometryReference') }}</PropertyNotice>
  <PropertyActions><button data-primary @click="emit('edit-geometry-source', '')">{{ geometryEditing.kind==='blockmesh'?'blockMeshDict':uiText('project.externalCad') }}</button></PropertyActions>
</template>

        <template v-else-if="isHybridGeometry">
          <GeometryEvidence :records="openScadParams.dimension_evidence || []" />
          <div class="overflow-hidden rounded border border-slate-200 bg-white" data-testid="imported-geometry-parameters">
            <div class="border-b border-slate-100 bg-gray-50 px-2 py-1 text-[9px] uppercase tracking-widest text-slate-500">CAD source dimensions</div>
            <button v-for="parameter in importedParameters" :key="parameter.name" type="button"
                    :data-parameter="parameter.name"
                    class="flex w-full items-center justify-between gap-2 border-b border-slate-100 px-2 py-1.5 text-left last:border-b-0 hover:bg-blue-50 focus:bg-blue-50"
                    :class="props.focusedParam === parameter.name ? 'bg-blue-50' : ''"
                    :title="parameter.description"
                    @mouseenter="hoverParam(parameter.name)" @mouseleave="hoverParam('')"
                    @focus="hoverParam(parameter.name)" @blur="hoverParam('')">
              <span class="min-w-0 text-[11px] text-slate-700">{{ parameter.label }}</span>
              <span class="shrink-0 font-mono text-xs text-slate-700">{{ parameter.value }} <span class="text-[10px] text-slate-400">{{ parameter.unit }}</span></span>
            </button>
            <div v-if="!importedParameters.length" class="p-2 text-[10px] text-slate-500">No source dimensions available.</div>
          </div>
          <div class="text-[10px] leading-relaxed text-slate-500">Read-only imported CAD. Change dimensions in the source CAD project and re-import the rebuilt geometry.</div>
        </template>

        <PropertyRow v-else-if="geometrySource === 'regional-mesh'" data-testid="regional-mesh-summary"
          :label="uiText('project.surfaceLoadCells')" :model-value="workflow.caseStatus.mesh_cells || '—'" />

        <template v-else>
        <!-- Case name (string, separate — not a geometry dimension) -->
        <div class="border border-slate-200 rounded bg-white overflow-hidden">
          <ParamRow
            :label="uiText('project.case')" :numeric="false" :hoverable="false"
            :model-value="geom.case_name"
            @update:model-value="(v) => geom.case_name = v"
          />
        </div>

        <!-- Geometry dimensions (hoverable → triggers viewport overlay) -->
        <div class="border border-slate-200 rounded bg-white overflow-hidden">
          <ParamRow
            v-for="r in GEOM_ROWS" :key="r.key"
            :param-key="r.key"
            :label="r.label"
            :integer="r.integer === true"
            :step="r.step"
            :min="r.min"
            :max="r.max"
            :unit-str="r.unit || ''"
            :decimals="r.decimals ?? 2"
            :hint="r.hint || ''"
            :dim-when-zero="r.dimWhenZero === true"
            :model-value="geom[r.key]"
            @update:model-value="(v) => geom[r.key] = v"
            @hover="hoverParam"
          />
        </div>

        <!-- Mesh-sizing controls (not geometry dimensions, no overlay) -->
        <div class="border border-slate-200 rounded bg-white overflow-hidden">
          <ParamRow
            v-for="r in MESH_ROWS" :key="r.key"
            :label="r.label"
            :hoverable="false"
            :step="r.step"
            :unit-str="r.unit || ''"
            :decimals="r.decimals ?? 2"
            :model-value="geom[r.key]"
            @update:model-value="(v) => geom[r.key] = v"
          />
        </div>

        <!-- Mesh method: snappy (default) | gmsh -->
        <div class="border border-slate-200 rounded bg-white overflow-hidden">
          <div class="px-2 py-1 text-[9px] uppercase tracking-widest text-slate-500 bg-gray-50 border-b border-slate-100">
            Mesh method
          </div>
          <label class="flex items-start gap-2 px-2 py-1.5 cursor-pointer hover:bg-blue-50 border-b border-slate-100">
            <input type="radio" v-model="geom.mesh_method" value="snappy" class="mt-0.5" />
            <span class="flex-1">
              <span class="text-[11px] font-semibold text-slate-800">snappyHexMesh</span>
              <span class="text-[10px] text-slate-500 ml-1">(hex, default)</span>

            </span>
          </label>
          <label class="flex items-start gap-2 px-2 py-1.5 cursor-pointer hover:bg-blue-50">
            <input type="radio" v-model="geom.mesh_method" value="gmsh" class="mt-0.5" />
            <span class="flex-1">
              <span class="text-[11px] font-semibold text-slate-800">gmsh tetra</span>
              <span class="text-[10px] text-slate-500 ml-1">(legacy)</span>

            </span>
          </label>
        </div>


        <button
          :disabled="geomBusy"
          @click="generateGeometry"
          class="w-full px-3 py-1.5 rounded bg-blue-600 text-white text-xs font-semibold hover:bg-blue-500 disabled:opacity-50"
        >
          {{ geomBusy ? (geom.mesh_method === 'snappy' ? 'Meshing (snappy, ~30-90s)…' : 'Generating…') : meshActionLabel }}
        </button>
        <div v-if="geomError" class="text-[10px] text-rose-600 break-all">{{ geomError }}</div>
        </template>
      </div>

      <!-- ========== GEOMETRY AND BC › AUTO-LABEL ========== -->
      <div v-else-if="selected === 'bc_overview'" class="space-y-2">
        <button v-if="externalFlow?.bodies.length" class="text-blue-700" @click="emit('select','external_flow')">{{ tr('Review external flow','查看外部流场') }}</button>
        <BoundaryReview v-if="declaredRows.length || ventola" :review="boundaryReview" :stale="workflow.caseStatus?.mesh_synchronization === 'stale'" />
        <NativeBoundaryProperties v-else-if="workflow.geometry?.case_path && !externalFlow?.bodies.length"  :case-path="workflow.geometry.case_path"
          :revision="reviewSaved?.revision || workflow.pluginRevision" :blocked="boundaryBlocked"
          @open-source="emit('open-source', $event)" @saved="emit('boundary-saved', $event)" @draft-change="setBoundaryDraft" />
        <div v-if="!props.workflow.geometry" class="text-slate-500">Generate geometry first.</div>
        <div v-else-if="props.workflow.configurationDraft && !declaredRows.length && !ventola" class="space-y-2 text-[11px] text-slate-600">
          <p v-if="!sessionEvidence?.mesh_boundary_patches?.length">No mesh patches generated. Surface groups are geometry candidates, not OpenFOAM boundary conditions.</p>
          <template v-else-if="!externalFlow?.bodies.length">
            <div v-for="patch in sessionEvidence.mesh_boundary_patches"  :key="patch.name" class="flex justify-between border-b border-slate-200 py-1">
              <span class="font-mono">{{ patch.name }}</span><span>{{ patch.mesh_patch_type }}</span>
            </div>
          </template>
        </div>
        <template v-else-if="!declaredRows.length && !ventola">
          <label class="flex flex-col text-[10px] text-slate-600">
            Labeling method
            <select v-model="labelsStrategy" :disabled="labelsBusy" class="rounded border border-slate-300 bg-white px-1.5 py-0.5 text-xs text-slate-900">
              <option value="auto">Automatic</option>
              <option value="metadata">Metadata only</option>
              <option value="visual">With image</option>
            </select>
          </label>
          <label v-if="labelsStrategy !== 'metadata'" class="text-[10px] text-slate-600 flex flex-col">
            {{ labelsStrategy === 'auto' ? 'Fallback view' : 'Image view' }}
            <select v-model="labelsView" :disabled="labelsBusy" class="bg-white border border-slate-300 rounded px-1.5 py-0.5 text-xs text-slate-900 disabled:opacity-50">
              <option value="three_quarter">three_quarter (default)</option>
              <option value="top">top</option>
              <option value="side">side</option>
            </select>
          </label>
          <div class="flex gap-2">
            <button
              v-if="!labelsBusy"
              @click="autoLabel"
              class="flex-1 px-3 py-1.5 rounded bg-blue-600 text-white text-xs font-semibold hover:bg-blue-500"
            >
              {{ props.workflow.labels ? 'Label unresolved' : 'Auto-label all' }}
            </button>
            <template v-else>
              <button
                disabled
                class="flex-1 px-3 py-1.5 rounded bg-blue-600/60 text-white text-xs font-semibold cursor-wait inline-flex items-center justify-center gap-2"
              >
                <span class="w-2 h-2 rounded-full bg-white/80 animate-pulse"></span>
                Reviewing boundaries…
              </button>
              <button
                @click="cancelAutoLabel"
                class="px-3 py-1.5 rounded bg-rose-600 text-white text-xs font-semibold hover:bg-rose-500"
                title="Abort the request"
              >
                {{ uiText('common.cancel') }}
              </button>
            </template>
          </div>
          <div v-if="labelsError" class="text-[10px]"
               :class="labelsError === 'cancelled' ? 'text-amber-600' : 'text-rose-600'">
            {{ labelsError === 'cancelled' ? 'Cancelled by user.' : labelsError }}
          </div>
          <div v-for="warning in labelsWarnings" :key="warning" role="status" class="rounded border border-amber-200 bg-amber-50 px-2 py-1 text-[10px] text-amber-800">{{ warning }}</div>
        </template>
        <div v-if="workflow.labels?.length" class="max-h-48 space-y-1 overflow-y-auto" data-testid="boundary-label-summary">
          <div v-for="label in workflow.labels" :key="label.patch" class="border-b border-slate-100 py-1 text-[10px]">
            <div class="flex flex-wrap items-center gap-1">
              <span class="min-w-0 break-all font-mono text-slate-700">{{ label.patch }}</span>
              <span class="text-slate-500">{{ boundaryLabelSource(label) }}</span>
              <span v-if="label.review_status === 'needs_review'" class="text-amber-700">Needs review</span>
              <span v-else-if="label.preserved" class="text-slate-500">Preserved</span>
              <button type="button" class="ml-auto text-blue-700" :aria-expanded="editingLabel === label.patch"
                @click="editingLabel = editingLabel === label.patch ? '' : label.patch">
                {{ editingLabel === label.patch ? uiText('common.close') : uiText('boundary.editLabel') }}
              </button>
            </div>
            <div v-if="editingLabel === label.patch" class="grid gap-1 py-1 text-xs">
              <label v-if="workflow.geometry?.params?.source !== 'openfoam-blockmesh'" class="grid gap-1">
                {{ uiText('boundary.meshType') }}
                <select class="rounded border p-1" :value="effectiveBcType(label)" :disabled="!solverBoundaryGuidance.length"
                  @change="updatePatchLabel(label.patch, { bc_type: $event.target.value })">
                  <option value="" disabled>{{ uiText('boundary.unknown') }}</option>
                  <option v-for="option in solverBoundaryGuidance" :key="option" :value="option">{{ option }}</option>
                </select>
              </label>
              <label class="grid gap-1">{{ uiText('geometry.role') }}
                <input type="text" class="rounded border p-1" :value="label.role ?? label.semantic_role ?? ''"
                  @change="updatePatchLabel(label.patch, { role: $event.target.value })" />
              </label>
            </div>
          </div>
        </div>
      </div>

      <!-- ========== GEOMETRY AND BC › <patch> ========== -->
      <SurfaceInspector v-else-if="compareSurfaces" :key="workflow.geometry.case_path" :review="boundaryReview" />
      <div v-else-if="selectedPatch" class="space-y-1.5">
        <p v-if="boundaryRoleMismatch" role="alert" class="text-[11px] text-amber-700">
          {{ uiText('boundary.roleMismatch', { saved: selectedSavedBoundaryRole, label: recordedBoundaryRole }) }}
        </p>
        <BoundaryReview v-if="reviewedPatch" :review="boundaryReview" :row="reviewedPatch" :stale="workflow.caseStatus?.mesh_synchronization === 'stale'" />
        <p v-if="plannedBoxBoundary" class="text-xs text-slate-600">{{ tr('Planned boundary','计划边界') }}</p>
        <NativeBoundaryProperties v-else-if="!reviewedPatch?.planned && !boundaryReview?.historical_root" ref="boundaryRef" :case-path="workflow.geometry?.case_path" :patch="reviewedPatch?.name || selectedPatch"
          :initial-region="reviewedPatch?.region"
          :role="selectedBoundaryRole" :revision="reviewSaved?.revision || workflow.pluginRevision" :blocked="boundaryBlocked"
          :fallback-fields="displayedPatchFields" @open-source="emit('open-source', $event)"
          @saved="emit('boundary-saved', $event)" @draft-change="setBoundaryDraft" />
        <ManagedBoundaryProperties v-if="!reviewedPatch?.region && !reviewedPatch?.planned && !boundaryReview?.historical_root" :workflow="workflow" :patch="selectedPatch" :editor="configurationEditor" />
      </div>

      <!-- ========== MESH › OVERVIEW ========== -->
      <div v-else-if="['mesh_overview', 'mesh_controls'].includes(selected)" class="space-y-2">
        <PropertyNotice v-if="!props.workflow.geometry">Load or create a Case first.</PropertyNotice>
        <template v-else-if="!ventola">
          <MeshProperties v-if="selected === 'mesh_overview'" :workflow="workflow" :preparation="session?.evidence?.preparation" @open-source="emit('open-source', $event)" />
          <PropertyActions v-if="isOpenFoamTutorial && workflow.geometry.params?.mesh_pending">
            <button type="button" data-primary @click="emit('generate-tutorial-mesh')">Generate tutorial mesh</button>
          </PropertyActions>
          <PropertyGroup :title="uiText('mesh.controlsTitle')" :open="selected === 'mesh_controls'">
          <PropertyNotice v-if="isScadMeshGeometry && workflow.configurationDraft">{{ meshGeneration.reasonKey ? uiText(meshGeneration.reasonKey) : meshGeneration.reason }}</PropertyNotice>
          <template v-else-if="isScadMeshGeometry">
            <div class="rounded border px-2 py-1.5 text-[9px] leading-snug"
                 :class="activeHarness.harness_id
                   ? 'border-emerald-200 bg-emerald-50 text-emerald-900'
                   : 'border-slate-200 bg-slate-50 text-slate-700'">
              <div class="flex items-center justify-between gap-2">
                <div class="font-semibold">
                  {{ activeHarness.harness_id ? `Active harness · ${activeHarness.title || activeHarness.harness_id}` : 'Engineering harness · none' }}
                </div>
                <select :value="activeHarness.harness_id || ''"
                        :disabled="harnessSelectionBusy"
                        title="Select the stage-specific engineering harness for this Case"
                        class="max-w-[9rem] rounded border border-slate-300 bg-white px-1 py-0.5 text-[9px] text-slate-800"
                        @change="selectCaseHarness($event.target.value)">
                  <option value="">None</option>
                  <option v-for="harness in availableHarnesses" :key="harness.harness_id" :value="harness.harness_id">
                    {{ harness.title }}
                  </option>
                </select>
              </div>
              <div v-if="activeHarness.harness_id" class="flex items-center gap-1">
                <span><template v-if="activeHarness.solver_profile">{{ activeHarness.solver_profile }} · </template>{{ activeHarness.version ? `v${activeHarness.version}` : 'Unversioned selection' }}</span>
                <button v-if="harnessUpdateAvailable" type="button" :disabled="harnessSelectionBusy"
                        title="Review and adopt the installed Harness version"
                        class="shrink-0 p-1 hover:bg-emerald-100 rounded"
                        @click="selectCaseHarness(activeHarness.harness_id)">
                  <RefreshCw :size="12" />
                </button>
              </div>
              <div v-if="openScadModules.length !== openScadMeshModules.length" class="mt-1">
                {{ openScadModules.length - openScadMeshModules.length }} Visual module(s) remain in Geometry and are excluded from OpenFOAM patches.
              </div>
              <div v-if="harnessSelectionError" class="mt-1 text-rose-700">{{ harnessSelectionError }}</div>
            </div>
            <div class="border border-slate-200 rounded bg-white overflow-hidden">
              <div class="flex items-center justify-between gap-2 px-2 py-1 bg-gray-50 border-b border-slate-100">
                <span class="text-[9px] uppercase tracking-widest text-slate-500">Mesh strategy</span>
                <div class="flex gap-1">
                  <button @click="applyMeshPreset('draft')"
                    :class="openScadMesh.mesh_strategy === 'draft' ? 'border-blue-300 bg-blue-50 text-blue-700' : 'border-slate-300 hover:border-blue-500'"
                    class="px-1.5 py-0.5 rounded border text-[9px]">{{ uiText('common.draft') }}</button>
                  <button @click="applyMeshPreset('balanced')"
                    :class="openScadMesh.mesh_strategy === 'balanced' ? 'border-blue-300 bg-blue-50 text-blue-700' : 'border-slate-300 hover:border-blue-500'"
                    class="px-1.5 py-0.5 rounded border text-[9px]">Balanced</button>
                  <button @click="applyMeshPreset('fine')"
                    :class="openScadMesh.mesh_strategy === 'fine' ? 'border-blue-300 bg-blue-50 text-blue-700' : 'border-slate-300 hover:border-blue-500'"
                    class="px-1.5 py-0.5 rounded border text-[9px]">Fine</button>
                </div>
              </div>
              <div class="px-2 py-1 text-[9px] text-slate-500 border-b border-slate-100 leading-snug">
                The rack harness uses blockMesh for the outer carrier domain and snappyHexMesh for the final commodity surfaces.
              </div>
              <label class="flex items-center justify-between gap-2 px-2 py-1 border-b border-slate-100 text-[10px] text-slate-600">
                <span>Mesh backend</span>
                <select v-model="openScadMesh.mesh_backend"
                  :disabled="harnessMeshBackendLocked"
                  class="rounded border border-slate-300 bg-white px-1 py-0.5 text-[10px] text-slate-800">
                  <option value="auto">auto</option>
                  <option value="rack_conformal">rack conformal</option>
                  <option value="snappy">snappyHexMesh</option>
                </select>
              </label>
              <div v-if="harnessMeshBackendLocked"
                   class="border-b border-blue-100 bg-blue-50 px-2 py-1 text-[9px] leading-snug text-blue-800">
                Harness target: one snappy solidFuel surface shared by solidFuelRegion and filmRegion.
              </div>
              <ParamRow v-if="openScadMesh.mesh_backend === 'rack_conformal'"
                :label="uiText('mesh.contactTolerance')" :hoverable="false" :step="0.001" :min="0" unit-str="m" :decimals="3"
                :model-value="openScadMesh.conformal_contact_tolerance"
                @update:model-value="(v) => openScadMesh.conformal_contact_tolerance = v" />
              <div v-if="geometrySource === 'room_capture' && openScadMesh.mesh_backend !== 'rack_conformal'"
                   class="px-2 py-1.5 text-[9px] leading-snug border-b"
                   :class="Array.isArray(openScadMesh.location_in_mesh)
                     ? 'border-emerald-200 bg-emerald-50 text-emerald-800'
                     : 'border-amber-200 bg-amber-50 text-amber-900'">
                <template v-if="Array.isArray(openScadMesh.location_in_mesh)">
                  RoomPlan interior seed: ({{ openScadMesh.location_in_mesh.map(value => Number(value).toFixed(3)).join(', ') }}) m.
                  snappyHexMesh will retain the enclosed room fluid region.
                </template>
                <template v-else>
                  No safe interior seed was inferred. Enable “Keep enclosed fluid region” and choose a point inside the room before meshing.
                </template>
              </div>
              <ParamRow :label="uiText('mesh.baseCell')" :hoverable="false" :step="0.02" :min="0.02" unit-str="m" :decimals="2"
                :model-value="openScadMesh.cell_size" @update:model-value="(v) => openScadMesh.cell_size = v" />
              <div v-if="conformalBaseSizeNotice"
                   class="px-2 py-1 text-[9px] leading-snug border-b border-amber-200 bg-amber-50 text-amber-900">
                {{ conformalBaseSizeNotice }}
              </div>
              <ParamRow :label="uiText('mesh.paddingXY')" :hoverable="false" :step="0.1" :min="0.1" unit-str="m" :decimals="2"
                :model-value="openScadMesh.pad_xy" @update:model-value="(v) => openScadMesh.pad_xy = v" />
              <ParamRow :label="uiText('mesh.paddingBottom')" :hoverable="false" :step="0.1" :min="0" unit-str="m" :decimals="2"
                :model-value="openScadMesh.pad_z_bottom" @update:model-value="(v) => openScadMesh.pad_z_bottom = v" />
              <ParamRow :label="uiText('mesh.paddingTop')" :hoverable="false" :step="0.1" :min="0.1" unit-str="m" :decimals="2"
                :model-value="openScadMesh.pad_z_top" @update:model-value="(v) => openScadMesh.pad_z_top = v" />
              <label v-if="openScadMesh.mesh_backend !== 'rack_conformal'"
                     class="flex items-center justify-between gap-2 px-2 py-1 border-t border-slate-100 text-[10px] text-slate-600">
                <span>Keep enclosed fluid region</span>
                <input type="checkbox" :checked="Array.isArray(openScadMesh.location_in_mesh)"
                  @change="toggleCustomMeshLocation($event.target.checked)" />
              </label>
              <div v-if="openScadMesh.mesh_backend !== 'rack_conformal' && Array.isArray(openScadMesh.location_in_mesh)" class="border-t border-slate-100">
                <div class="px-2 py-1 text-[9px] leading-snug text-amber-800 bg-amber-50">
                  Pick a point inside the fluid volume, not inside a wall or object. This decides which disconnected region snappyHexMesh keeps.
                </div>
                <ParamRow :label="uiText('mesh.fluidX')" :hoverable="false" :step="0.1" unit-str="m" :decimals="3"
                  :model-value="openScadMesh.location_in_mesh[0]" @update:model-value="(v) => setCustomMeshLocation(0, v)" />
                <ParamRow :label="uiText('mesh.fluidY')" :hoverable="false" :step="0.1" unit-str="m" :decimals="3"
                  :model-value="openScadMesh.location_in_mesh[1]" @update:model-value="(v) => setCustomMeshLocation(1, v)" />
                <ParamRow :label="uiText('mesh.fluidZ')" :hoverable="false" :step="0.1" unit-str="m" :decimals="3"
                  :model-value="openScadMesh.location_in_mesh[2]" @update:model-value="(v) => setCustomMeshLocation(2, v)" />
              </div>
              <template v-if="openScadMesh.mesh_backend !== 'rack_conformal'">
                <ParamRow :label="uiText('mesh.defaultMin')" :integer="true" :hoverable="false" :step="1" :min="2" :max="6"
                  :model-value="openScadMesh.surf_lo" @update:model-value="(v) => openScadMesh.surf_lo = v" />
                <ParamRow :label="uiText('mesh.defaultMax')" :integer="true" :hoverable="false" :step="1" :min="2" :max="6"
                  :model-value="openScadMesh.surf_hi" @update:model-value="(v) => openScadMesh.surf_hi = v" />
                <ParamRow :label="uiText('run.ranks')" :integer="true" :hoverable="false" :step="1" :min="1" :max="128"
                  :model-value="openScadMesh.nproc" @update:model-value="(v) => openScadMesh.nproc = v" />
                <ParamRow :label="uiText('mesh.stopCells')" :integer="true" :hoverable="false" :step="100" :min="0" :max="1000000"
                  :model-value="openScadMesh.min_refinement_cells" @update:model-value="(v) => openScadMesh.min_refinement_cells = v" />
                <ParamRow :label="uiText('mesh.transition')" :integer="true" :hoverable="false" :step="1" :min="1" :max="10"
                  :model-value="openScadMesh.n_cells_between_levels" @update:model-value="(v) => openScadMesh.n_cells_between_levels = v" />
                <label class="flex items-center justify-between gap-2 px-2 py-1 border-t border-slate-100 text-[10px] text-slate-600">
                  <span>Surface snapping</span>
                  <input type="checkbox" :checked="openScadMesh.surface_snap !== false"
                    @change="openScadMesh.surface_snap = $event.target.checked" />
                </label>
                <div v-if="openScadMesh.surface_snap === false"
                     class="border-t border-slate-100 bg-amber-50 px-2 py-1 text-[9px] leading-snug text-amber-800">
                  Axis-aligned castellated boundary; reduces concave cells but does not conform exactly to angled surfaces.
                </div>
              </template>
              <label class="flex items-center justify-between gap-2 px-2 py-1 border-t border-slate-100 text-[10px] text-slate-600">
                <span>Quality audit</span>
                <select v-model="openScadMesh.check_mesh_mode"
                  class="rounded border border-slate-300 bg-white px-1 py-0.5 text-[10px] text-slate-800">
                  <option value="basic">basic · faster</option>
                  <option value="full">full topology + geometry</option>
                </select>
              </label>
            </div>

            <div v-if="openScadMesh.mesh_backend !== 'rack_conformal'" class="border border-slate-200 rounded bg-white overflow-hidden">
              <div class="px-2 py-1 text-[9px] uppercase tracking-widest text-slate-500 bg-gray-50 border-b border-slate-100">
                Per-surface refinement
              </div>
              <div v-for="module in openScadMeshModules" :key="module.name"
                class="grid grid-cols-[1fr_3rem_3rem] items-center gap-1 px-2 py-1 border-b border-slate-100 last:border-b-0">
                <span class="font-mono text-[9px] text-slate-700 truncate" :title="module.name">{{ module.name }}</span>
                <input v-model.number="meshSurfaceLevels[module.name].min" type="number" min="2" max="6" step="1"
                  :title="uiText('mesh.levelMin')"
                  class="w-full rounded border border-slate-300 px-1 py-0.5 text-[10px] font-mono" />
                <input v-model.number="meshSurfaceLevels[module.name].max" type="number" min="2" max="6" step="1"
                  :title="uiText('mesh.levelMax')"
                  class="w-full rounded border border-slate-300 px-1 py-0.5 text-[10px] font-mono" />
              </div>
              <div v-if="underResolvedGeometryParameters.length"
                   class="border-t border-amber-200 bg-amber-50 px-2 py-1.5 text-[9px] text-amber-900 leading-snug">
                <div class="font-semibold">
                  {{ underResolvedGeometryParameters.length }} feature controls are below
                  2× the finest surface cell ({{ finestSurfaceCell.toFixed(4) }} m).
                </div>
                <div class="font-mono break-words">
                  {{ underResolvedGeometryParameters.map(parameter => `${parameter.name}=${parameter.value}`).join(' · ') }}
                </div>
                These details may be visually present but cannot be reliably resolved by this mesh.
              </div>
            </div>

            <div v-if="openScadMesh.mesh_backend !== 'rack_conformal'" class="border border-slate-200 rounded bg-white overflow-hidden">
              <div class="flex items-center justify-between px-2 py-1 bg-gray-50 border-b border-slate-100">
                <span class="text-[9px] uppercase tracking-widest text-slate-500">Mesh density boxes</span>
                <button @click="addRefinementBox" class="text-[10px] text-blue-700 hover:text-blue-500">+ add box</button>
              </div>
              <div v-if="!meshRefinementBoxes.length" class="px-2 py-2 text-[10px] text-slate-500">
                Optional local volume refinement around ignition, plume, or narrow passages.
              </div>
              <div v-for="(box, boxIndex) in meshRefinementBoxes" :key="boxIndex" class="p-2 space-y-1 border-b border-slate-100 last:border-b-0">
                <div class="flex items-center gap-1">
                  <input v-model="box.name" class="min-w-0 flex-1 rounded border border-slate-300 px-1 py-0.5 text-[10px] font-mono" />
                  <label class="text-[9px] text-slate-500">level</label>
                  <input v-model.number="box.level" type="number" min="0" max="6" step="1" class="w-10 rounded border border-slate-300 px-1 py-0.5 text-[10px] font-mono" />
                  <button @click="removeRefinementBox(boxIndex)" class="text-[10px] text-rose-600 hover:text-rose-500">remove</button>
                </div>
                <div v-for="(label, axis) in ['x', 'y', 'z']" :key="label" class="grid grid-cols-[1rem_1fr_1fr] items-center gap-1">
                  <span class="text-[9px] text-slate-500">{{ label }}</span>
                  <input v-model.number="box.min_corner[axis]" type="number" step="0.1" :title="`${label} min`" class="w-full rounded border border-slate-300 px-1 py-0.5 text-[10px] font-mono" />
                  <input v-model.number="box.max_corner[axis]" type="number" step="0.1" :title="`${label} max`" class="w-full rounded border border-slate-300 px-1 py-0.5 text-[10px] font-mono" />
                </div>
              </div>
            </div>

            <button :disabled="openScadMeshBusy" @click="rebuildOpenScadMesh"
              class="w-full px-3 py-1.5 rounded bg-blue-600 text-white text-xs font-semibold hover:bg-blue-500 disabled:opacity-50">
              {{ openScadMeshBusy ? 'Generating in background…' : meshActionLabel }}
            </button>
            <div v-if="openScadMeshJob.jobId"
                 class="rounded border border-slate-200 bg-slate-950 text-slate-100 overflow-hidden">
              <div class="flex items-center gap-2 border-b border-slate-700 bg-slate-900 px-2 py-1.5 text-[10px]">
                <span class="relative flex h-2 w-2">
                  <span v-if="openScadMeshBusy" class="animate-ping absolute inline-flex h-full w-full rounded-full bg-emerald-400 opacity-75"></span>
                  <span class="relative inline-flex rounded-full h-2 w-2"
                        :class="openScadMeshJob.status === 'failed' ? 'bg-rose-500' : openScadMeshJob.status === 'done' ? 'bg-emerald-500' : 'bg-blue-500'"></span>
                </span>
                <span class="font-semibold">{{ openScadMeshJob.stage || 'queued' }}</span>
                <span class="ml-auto font-mono text-slate-400">
                  {{ openScadMeshJob.progress }}% · {{ openScadMeshJob.nproc === 1 ? 'serial' : `${openScadMeshJob.nproc} ranks` }} · {{ meshElapsed(openScadMeshJob.elapsedSeconds) }}
                </span>
              </div>
              <div class="h-1 bg-slate-800">
                <div class="h-full bg-blue-500 transition-all duration-500"
                     :style="{ width: `${openScadMeshJob.progress}%` }"></div>
              </div>
              <pre class="max-h-64 overflow-auto whitespace-pre-wrap break-words p-2 text-[9px] leading-4 font-mono text-slate-300">{{ openScadMeshJob.log || 'Waiting for mesh logs…' }}</pre>
            </div>
            <div v-if="openScadMeshError" class="text-[10px] text-rose-600 break-all">{{ openScadMeshError }}</div>
          </template>
          <template v-else>
          <MeshResolution v-if="singleBlockCounts" kind="native" :base="singleBlockCounts" @change="nativeTrial=$event"
            :key="workflow.geometry.case_path+'@'+workflow.geometry.params.source_fingerprint" />
          <PropertyActions>
            <button v-if="!singleBlockCounts" type="button" @click="configurationEditor ? configurationEditor.open() : emit('open-configuration')">{{ uiText('mesh.controls') }}</button>
            <button type="button" @click="emit('open-source', { context: 'mesh', initialPath: 'system/blockMeshDict', title: 'Mesh files', preferEditor: true })">{{ uiText('mesh.openInEditor') }}</button>
          </PropertyActions>
          </template>
          </PropertyGroup>
        </template>
      </div>

      <!-- ========== IC › OVERVIEW ========== -->
      <div v-else-if="selected === 'ic_overview'" class="space-y-2">
        <div v-if="!props.workflow.geometry" class="text-slate-500">Generate geometry first.</div>
        <template v-else>
          <div class="grid grid-cols-2 gap-2 text-center text-xs">
            <div class="p-2 bg-gray-50 rounded border border-slate-200">
              <div class="text-[9px] uppercase text-slate-500 tracking-widest">{{ uiText('physics.uniform') }}</div>
              <div class="text-blue-700 text-lg font-semibold">{{ props.workflow.initial?.uniform_defaults?.length ?? 0 }}</div>
            </div>
            <div class="p-2 bg-gray-50 rounded border border-slate-200">
              <div class="text-[9px] uppercase text-slate-500 tracking-widest">{{ uiText('results.regions') }}</div>
              <div class="text-blue-700 text-lg font-semibold">{{ props.workflow.initial?.regions?.length ?? 0 }}</div>
            </div>
          </div>

          <p v-if="props.workflow.initial?.regions?.length" class="text-[10px] text-emerald-700">
            ✓ Solver Run will call <span class="font-mono">setFields</span> automatically.
          </p>
        </template>
      </div>

      <!-- ========== IC › UNIFORM DEFAULTS ========== -->
      <div v-else-if="selected === 'ic_defaults'" class="space-y-2">
        <div v-if="!props.workflow.initial?.uniform_defaults?.length" class="p-3 bg-gray-50 border border-dashed border-slate-300 rounded text-center text-[11px] text-slate-500">
          No uniform defaults yet — load the solver-appropriate suggestions or add rows by hand.
        </div>
        <div v-else class="border border-slate-200 rounded overflow-hidden">
          <div v-for="(row, i) in props.workflow.initial.uniform_defaults" :key="i"
               class="flex items-center gap-1.5 px-2 py-1 border-b border-slate-100 last:border-b-0 group hover:bg-blue-50">
            <input type="text" :value="row.field"
                   @input="(e) => icUpdateDefault(i, { field: e.target.value })"
                   placeholder="field"
                   class="w-16 bg-white border border-slate-300 rounded px-1 py-0.5 text-xs font-mono" />
            <span class="text-slate-400 text-[10px]">=</span>
            <input type="text" :value="row.value"
                   @input="(e) => icUpdateDefault(i, { value: e.target.value })"
                   placeholder="value"
                   class="flex-1 bg-white border border-slate-300 rounded px-1.5 py-0.5 text-xs font-mono" />
            <button @click="icRemoveDefault(i)"
                    class="text-rose-500 hover:text-rose-700 text-[10px] opacity-0 group-hover:opacity-100">
              remove
            </button>
          </div>
        </div>
        <div class="flex gap-2">
          <button @click="loadIcDefaults" :disabled="icDefaultsBusy"
                  class="flex-1 px-2 py-1 rounded border border-slate-300 text-slate-700 text-[11px] hover:border-blue-500 hover:text-blue-700 disabled:opacity-50">
            {{ icDefaultsBusy ? '…' : 'Load solver defaults' }}
          </button>
          <button @click="icAddDefault"
                  class="px-2 py-1 rounded border border-slate-300 text-slate-700 text-[11px] hover:border-blue-500 hover:text-blue-700">
            + Add row
          </button>
        </div>

      </div>

      <!-- ========== IC › LOCALIZED REGIONS ========== -->
      <div v-else-if="selected === 'ic_regions'" class="space-y-2">
        <div v-if="!props.workflow.initial?.regions?.length" class="p-3 bg-gray-50 border border-dashed border-slate-300 rounded text-center text-[11px] text-slate-500">
          No localized field regions. Physical fuel ignitors belong under <strong>Burner &amp; ignitor sources</strong>.
        </div>

        <div v-for="(r, i) in (props.workflow.initial?.regions || [])" :key="i"
             class="border border-slate-200 rounded bg-white overflow-hidden">
          <!-- header -->
          <div class="flex items-center gap-2 px-2 py-1.5 bg-gray-50 border-b border-slate-200">
            <span :title="r.role" class="inline-block w-2 h-2 rounded-full"
                  :class="r.role === 'ignition' ? 'bg-rose-500'
                        : r.role === 'hot_spot' ? 'bg-amber-500'
                        : r.role === 'cold_pocket' ? 'bg-cyan-500'
                        : r.role === 'tracer' ? 'bg-emerald-500'
                        : 'bg-slate-400'" />
            <input :value="r.name" @input="(e) => icUpdateRegion(i, { name: e.target.value })"
                   class="flex-1 bg-transparent text-xs font-mono text-slate-900 border-0 px-0 py-0 focus:outline-none focus:ring-0" />
            <select :value="r.target_region || 'region0'"
                    @change="(e) => icUpdateRegion(i, { target_region: e.target.value })"
                    class="max-w-36 bg-white border border-slate-300 rounded px-1 py-0.5 text-[10px]"
                    title="OpenFOAM mesh region that receives these field overrides">
              <option v-for="target in initialTargetRegions" :key="target.value" :value="target.value">
                {{ target.label }}
              </option>
            </select>
            <select :value="r.shape" @change="(e) => icUpdateRegion(i, { shape: e.target.value })"
                    class="bg-white border border-slate-300 rounded px-1 py-0.5 text-[10px]">
              <option value="box">box</option>
              <option value="sphere">sphere</option>
            </select>
            <button @click="icRemoveRegion(i)" class="text-rose-500 hover:text-rose-700 text-[10px]">remove</button>
          </div>
          <!-- geometry: box or sphere -->
          <div class="px-2 py-1.5 space-y-1 border-b border-slate-100">
            <template v-if="r.shape === 'box'">
              <div class="text-[9px] uppercase tracking-widest text-slate-500">Box (min → max)</div>
              <div class="grid grid-cols-3 gap-1">
                <input v-for="(_, k) in 3" :key="`bmin${k}`" type="number" step="0.05"
                  :value="r.box_min?.[k] ?? 0"
                  @input="(e) => { const v=[...(r.box_min||[0,0,0])]; v[k]=Number(e.target.value); icUpdateRegion(i, { box_min: v }) }"
                  :placeholder="['xmin','ymin','zmin'][k]"
                  class="bg-white border border-slate-300 rounded px-1 py-0.5 text-[11px] font-mono" />
              </div>
              <div class="grid grid-cols-3 gap-1">
                <input v-for="(_, k) in 3" :key="`bmax${k}`" type="number" step="0.05"
                  :value="r.box_max?.[k] ?? 0"
                  @input="(e) => { const v=[...(r.box_max||[0,0,0])]; v[k]=Number(e.target.value); icUpdateRegion(i, { box_max: v }) }"
                  :placeholder="['xmax','ymax','zmax'][k]"
                  class="bg-white border border-slate-300 rounded px-1 py-0.5 text-[11px] font-mono" />
              </div>
            </template>
            <template v-else>
              <div class="text-[9px] uppercase tracking-widest text-slate-500">Sphere (centre, radius)</div>
              <div class="grid grid-cols-3 gap-1">
                <input v-for="(_, k) in 3" :key="`sc${k}`" type="number" step="0.05"
                  :value="r.sphere_center?.[k] ?? 0"
                  @input="(e) => { const v=[...(r.sphere_center||[0,0,0])]; v[k]=Number(e.target.value); icUpdateRegion(i, { sphere_center: v }) }"
                  :placeholder="['cx','cy','cz'][k]"
                  class="bg-white border border-slate-300 rounded px-1 py-0.5 text-[11px] font-mono" />
              </div>
              <div class="grid grid-cols-3 gap-1">
                <input type="number" step="0.05" :value="r.sphere_radius ?? 0"
                  @input="(e) => icUpdateRegion(i, { sphere_radius: Number(e.target.value) })"
                  placeholder="radius"
                  class="bg-white border border-slate-300 rounded px-1 py-0.5 text-[11px] font-mono" />
              </div>
            </template>
          </div>
          <!-- field overrides inside region -->
          <div class="px-2 py-1.5 space-y-1">
            <div class="text-[9px] uppercase tracking-widest text-slate-500">Field overrides</div>
            <div v-for="(fv, j) in r.field_values" :key="j" class="flex items-center gap-1.5 group">
              <input type="text" :value="fv.field"
                     @input="(e) => icUpdateRegionField(i, j, { field: e.target.value })"
                     placeholder="field"
                     class="w-16 bg-white border border-slate-300 rounded px-1 py-0.5 text-xs font-mono" />
              <span class="text-slate-400 text-[10px]">=</span>
              <input type="text" :value="fv.value"
                     @input="(e) => icUpdateRegionField(i, j, { value: e.target.value })"
                     placeholder="value"
                     class="flex-1 bg-white border border-slate-300 rounded px-1 py-0.5 text-xs font-mono" />
              <button @click="icRemoveRegionField(i, j)"
                      class="text-rose-500 hover:text-rose-700 text-[10px] opacity-0 group-hover:opacity-100">
                ×
              </button>
            </div>
            <button @click="icAddRegionField(i)"
                    class="text-[10px] text-blue-700 hover:underline">+ Add field</button>
          </div>
        </div>

        <div class="flex gap-2">
          <button v-if="isFireSolver" @click="icAddHotSpot"
                  class="flex-1 px-2 py-1 rounded border border-amber-300 bg-amber-50 text-amber-800 text-[11px] font-semibold hover:border-amber-500"
                  title="Add only a localized initial-temperature field. This is a numerical hot spot, not a physical fuel inlet.">
            + Add numerical hot spot
          </button>
          <button @click="icAddCustomRegion"
                  class="flex-1 px-2 py-1 rounded border border-slate-300 text-slate-700 text-[11px] hover:border-blue-500 hover:text-blue-700">
            + Add generic region
          </button>
          <button v-if="solidInitialTargetRegions.length" @click="icAddSolidPreheat"
                  class="flex-1 px-2 py-1 rounded border border-amber-300 bg-amber-50 text-amber-800 text-[11px] hover:border-amber-500"
                  title="Add a localized T=450 K box in a generated solid region; adjust its region, coordinates, and temperature before running.">
            + Add solid preheat
          </button>
        </div>

      </div>

      <!-- ========== GEOMETRY › IGNITORS ========== -->
      <DraftComponents v-else-if="managedDeviceKind" :kind="managedDeviceKind"
        :items="props.workflow.configurationDraft?.[managedDeviceKind] || []"
        :selected-id="managedDevice ? componentIdentity(managedDevice, managedDeviceKind) : ''" :markers="engineeringMarkers"
        :native-status="sessionEvidence?.native_trial?.[managedDeviceKind] || null"
        :solver-profile="props.workflow.configurationDraft?.solver_profile || ''"
        @edit-position="configurationEditor?.open('sprinklers', $event)"
        @locate="emit('locate-engineering', $event)" />
      <div v-else-if="selected === 'geom_ignitors'" class="space-y-2">
        <details class="rounded border border-amber-200 bg-amber-50 px-2 py-1.5 text-[10px] text-amber-900">
          <summary class="cursor-pointer font-semibold">Ignitor setup guidance</summary>
          <p class="mt-1 leading-snug">
            Physical gaseous ignitors use a resolved surface mass-flow inlet and close after the configured duration. Volume mode is retained only as an explicit sensitivity surrogate; it does not impose an inlet jet. The selected fuel must exist in the case chemistry files.
          </p>
        </details>
        <details v-if="ignitorHarnessProfile" class="rounded border border-cyan-200 bg-cyan-50 px-2 py-1.5 text-[9px] text-cyan-900">
          <summary class="cursor-pointer font-semibold">Harness defaults · {{ ignitorHarnessProfile.label }}</summary>
          <div class="mt-1 leading-snug">
            <div>Screenshot requires: {{ ignitorHarnessProfile.required_geometry.join(', ') }}.</div>
            <div class="font-mono">Default: {{ ignitorHarnessProfile.defaults.target_hrr / 1000 }} kW {{ ignitorHarnessProfile.defaults.fuel_species }} · {{ ignitorHarnessProfile.defaults.duration }} s · r={{ ignitorHarnessProfile.defaults.radius }} m</div>
            <div class="text-amber-800">Illustrative only; replace before validation.</div>
          </div>
        </details>
        <div v-if="!(props.workflow.sources || []).length"
             class="rounded border border-dashed border-slate-300 bg-gray-50 p-3 text-center text-[11px] text-slate-500">
          No burner or ignitor sources.
        </div>
        <details v-for="(source, index) in (props.workflow.sources || [])" :key="source.name"
                 open class="rounded border border-slate-200 bg-white p-2">
          <summary class="flex cursor-pointer list-none items-center gap-2">
            <input type="checkbox" :checked="source.enabled !== false" @click.stop
                   @change="event => updateBurnerSource(index, { enabled: event.target.checked })" />
            <span class="font-mono text-[11px] font-semibold text-slate-800">{{ source.name }}</span>
            <span v-if="source.parameter_status === 'illustrative_default'" class="rounded bg-amber-100 px-1 text-[8px] text-amber-800">illustrative</span>
            <span class="ml-auto font-mono text-[9px] text-rose-700">{{ sourceSummary(source) }}</span>
            <button type="button" @click.stop="removeBurnerSource(index)" class="text-rose-500">×</button>
          </summary>
          <div class="mt-2 space-y-1.5">
            <div class="grid grid-cols-3 gap-1">
              <input :value="source.name" @input="event => updateBurnerSource(index, { name: event.target.value })"
                     class="rounded border border-slate-300 px-1 py-0.5 text-[10px] font-mono" />
              <select :value="source.source_mode" @change="event => updateBurnerSourceMode(index, source, event.target.value)"
                      class="rounded border border-slate-300 px-1 py-0.5 text-[10px]">
                <option value="fuel">fuel / chemical HRR</option>
                <option value="prescribed_heat">prescribed heat</option>
              </select>
              <select :value="source.fuel_species || 'CH4'" :disabled="source.source_mode !== 'fuel'"
                      @change="event => updateBurnerSource(index, { fuel_species: event.target.value })"
                      class="rounded border border-slate-300 px-1 py-0.5 text-[10px] disabled:opacity-50">
                <option value="CH4">CH₄</option>
                <option value="C3H8">C₃H₈</option>
              </select>
            </div>
            <div class="grid grid-cols-2 gap-1">
              <label class="text-[9px] text-slate-500">delivery
                <select :value="source.delivery_mode || 'surface_patch'"
                        @change="event => updateBurnerDelivery(index, source, event.target.value)"
                        class="w-full rounded border border-slate-300 px-1 py-0.5 text-[10px]">
                  <option value="surface_patch">temporary fuel-inlet patch</option>
                  <option value="volume">volume surrogate (sensitivity)</option>
                </select>
              </label>
              <label v-if="source.delivery_mode === 'surface_patch'" class="text-[9px] text-slate-500">inlet patch
                <input v-if="source.patch_creation" :value="source.patch_name || ''"
                       @input="event => updateBurnerSource(index, { patch_name: event.target.value || null })"
                       class="w-full rounded border border-slate-300 px-1 py-0.5 text-[10px] font-mono" />
                <select v-else :value="source.patch_name || ''"
                        @change="event => updateBurnerSource(index, { patch_name: event.target.value || null })"
                        class="w-full rounded border border-slate-300 px-1 py-0.5 text-[10px]">
                  <option value="">select patch…</option>
                  <option v-if="source.patch_name && !(props.workflow.geometry?.patches || []).includes(source.patch_name)"
                          :value="source.patch_name">{{ source.patch_name }} (planned)</option>
                  <option v-for="patch in (props.workflow.geometry?.patches || [])" :key="patch" :value="patch">{{ patch }}</option>
                </select>
              </label>
              <label v-else class="text-[9px] text-slate-500">shape
                <select :value="source.shape || 'sphere'" @change="event => updateBurnerSource(index, { shape: event.target.value })"
                        class="w-full rounded border border-slate-300 px-1 py-0.5 text-[10px]">
                  <option value="sphere">sphere</option>
                  <option value="box">box</option>
                </select>
              </label>
            </div>
            <div v-if="source.delivery_mode === 'surface_patch'" class="border-t border-slate-100 pt-1.5">
              <div class="flex items-center gap-1">
                <button v-if="!source.patch_creation" type="button"
                        @click="enableIgnitorFace(index, source)"
                        class="rounded border border-rose-300 bg-rose-50 px-1.5 py-0.5 text-[9px] text-rose-700">
                  Define inlet face
                </button>
                <button v-else type="button" @click="useExistingIgnitorPatch(index)"
                        class="rounded border border-slate-300 px-1.5 py-0.5 text-[9px] text-slate-600">
                  Use existing patch
                </button>
              </div>
              <template v-if="source.patch_creation">
                <label class="mt-1 block text-[9px] text-slate-500">parent wall patch
                  <select :value="source.patch_creation.parent_patch || ''"
                          @change="event => updateIgnitorFace(index, source, { parent_patch: event.target.value })"
                          class="w-full rounded border border-slate-300 px-1 py-0.5 text-[10px]">
                    <option value="">select wall patch…</option>
                    <option v-for="patch in (props.workflow.geometry?.patches || [])" :key="patch" :value="patch">{{ patch }}</option>
                  </select>
                </label>
                <div class="mt-1 grid grid-cols-3 gap-1">
                  <label v-for="(axis, axisIndex) in ['X','Y','Z']" :key="`face-center-${axis}`" class="text-[8px] text-slate-500">center {{ axis }} [m]
                    <input type="number" step="0.01" :value="source.patch_creation.center?.[axisIndex] ?? 0"
                           @input="event => { const value=[...(source.patch_creation.center || [0,0,0])]; value[axisIndex]=Number(event.target.value); updateIgnitorFace(index, source, { center: value }) }"
                           class="w-full rounded border border-slate-300 px-1 py-0.5 text-[9px] font-mono" />
                  </label>
                </div>
                <div class="mt-1 grid grid-cols-3 gap-1">
                  <label v-for="(axis, axisIndex) in ['X','Y','Z']" :key="`face-normal-${axis}`" class="text-[8px] text-slate-500">jet {{ axis }}
                    <input type="number" step="0.1" :value="source.patch_creation.normal?.[axisIndex] ?? 0"
                           @input="event => { const value=[...(source.patch_creation.normal || [0,0,1])]; value[axisIndex]=Number(event.target.value); updateIgnitorFace(index, source, { normal: value }) }"
                           class="w-full rounded border border-slate-300 px-1 py-0.5 text-[9px] font-mono" />
                  </label>
                </div>
                <div class="mt-1 grid grid-cols-2 gap-1">
                  <label class="text-[8px] text-slate-500">face radius [m]
                    <input type="number" min="0.0001" step="0.005" :value="source.patch_creation.radius"
                           @input="event => updateIgnitorFace(index, source, { radius: Number(event.target.value) })"
                           class="w-full rounded border border-slate-300 px-1 py-0.5 text-[9px]" />
                  </label>
                  <label class="text-[8px] text-slate-500">selection half-depth [m]
                    <input type="number" min="0.0001" step="0.001" :value="source.patch_creation.half_thickness"
                           @input="event => updateIgnitorFace(index, source, { half_thickness: Number(event.target.value) })"
                           class="w-full rounded border border-slate-300 px-1 py-0.5 text-[9px]" />
                  </label>
                </div>
              </template>
            </div>
            <div v-if="source.delivery_mode !== 'surface_patch'" class="grid grid-cols-3 gap-1">
              <label v-for="(axis, axisIndex) in ['X','Y','Z']" :key="axis" class="text-[9px] text-slate-500">{{ axis }} [m]
                <input type="number" step="0.01" :value="source.position[axisIndex]"
                       @input="event => { const value=[...source.position]; value[axisIndex]=Number(event.target.value); updateBurnerSource(index, { position: value }) }"
                       class="w-full rounded border border-slate-300 px-1 py-0.5 text-[10px] font-mono" />
              </label>
            </div>
            <div class="grid grid-cols-3 gap-1">
              <label class="text-[9px] text-slate-500">radius [m]
                <input type="number" min="0.001" step="0.01" :value="source.radius" :disabled="source.delivery_mode === 'surface_patch'"
                       @input="event => updateBurnerSource(index, { radius: Number(event.target.value) })"
                       class="w-full rounded border border-slate-300 px-1 py-0.5 text-[10px]" />
              </label>
              <label class="text-[9px] text-slate-500">start [s]
                <input type="number" min="0" step="0.1" :value="source.start_time"
                       @input="event => updateBurnerSource(index, { start_time: Number(event.target.value) })"
                       class="w-full rounded border border-slate-300 px-1 py-0.5 text-[10px]" />
              </label>
              <label class="text-[9px] text-slate-500">duration [s]
                <input type="number" min="0.001" step="1" :value="source.duration"
                       @input="event => updateBurnerSource(index, { duration: Number(event.target.value) })"
                       class="w-full rounded border border-slate-300 px-1 py-0.5 text-[10px]" />
              </label>
            </div>
            <div class="grid grid-cols-2 gap-1">
              <label class="text-[9px] text-slate-500">target HRR [W]
                <input type="number" min="1" step="1000" :value="source.target_hrr"
                       @input="event => updateBurnerSource(index, { target_hrr: Number(event.target.value) })"
                       class="w-full rounded border border-slate-300 px-1 py-0.5 text-[10px]" />
              </label>
              <label v-if="source.delivery_mode !== 'surface_patch'" class="text-[9px] text-slate-500">pilot power [W]
                <input type="number" min="0" step="100" :value="source.pilot_power"
                       @input="event => updateBurnerSource(index, { pilot_power: Number(event.target.value) })"
                       class="w-full rounded border border-slate-300 px-1 py-0.5 text-[10px]" />
              </label>
              <label v-else class="text-[9px] text-slate-500">inlet T [K]
                <input type="number" min="200" max="4000" step="1" :value="source.inlet_temperature || 293.15"
                       @input="event => updateBurnerSource(index, { inlet_temperature: Number(event.target.value) })"
                       class="w-full rounded border border-slate-300 px-1 py-0.5 text-[10px]" />
              </label>
            </div>
            <div v-if="source.source_mode === 'fuel'" class="rounded bg-gray-50 p-1.5 text-[9px] text-slate-600">
              {{ source.fuel_species || 'CH4' }} flow:
              <span v-if="sourceMassFlow(source) != null" class="font-mono text-blue-700">
                {{ (sourceMassFlow(source) * 1000).toFixed(4) }} g/s
              </span>
              <span v-else class="text-amber-700">defined by time profile</span>
            </div>
            <div v-if="source.delivery_mode === 'surface_patch'" class="rounded border border-slate-200 bg-slate-50 p-1.5">
              <div class="flex items-center gap-1 text-[9px] font-semibold text-slate-600">
                Time profile
                <select :value="source.profile_storage || 'inline_table'"
                        @change="event => updateBurnerSource(index, { profile_storage: event.target.value })"
                        class="ml-auto rounded border border-slate-300 bg-white px-1 py-0.5 font-normal">
                  <option value="inline_table">inline table</option>
                  <option value="csv_file">CSV file</option>
                </select>
                <button type="button" @click="addSourceTimePoint(index)" class="rounded border border-slate-300 bg-white px-1">+</button>
              </div>
              <div v-if="!(source.time_series || []).length" class="mt-1 text-[9px] text-slate-400">
                Automatic on/off schedule from start and duration. Add at least two points to replace it with an absolute-time ramp.
              </div>
              <div v-for="(point, pointIndex) in (source.time_series || [])" :key="pointIndex"
                   class="mt-1 grid grid-cols-[1fr_1.3fr_1fr_auto] items-end gap-1">
                <label class="text-[8px] text-slate-500">time [s]
                  <input type="number" min="0" step="0.1" :value="point.time"
                         @input="event => updateSourceTimePoint(index, pointIndex, { time: Number(event.target.value) })"
                         class="w-full rounded border border-slate-300 bg-white px-1 py-0.5 text-[9px]" />
                </label>
                <label v-if="sourceProfileBasis(source) === 'fuel_mass_flow_rate'" class="text-[8px] text-slate-500">mass flow [kg/s]
                  <input type="number" min="0" step="0.0001" :value="point.fuel_mass_flow_rate ?? 0"
                         @input="event => updateSourceTimePoint(index, pointIndex, { fuel_mass_flow_rate: Number(event.target.value), target_hrr: undefined, velocity: undefined })"
                         class="w-full rounded border border-slate-300 bg-white px-1 py-0.5 text-[9px]" />
                </label>
                <label v-else-if="sourceProfileBasis(source) === 'target_hrr'" class="text-[8px] text-slate-500">HRR [W]
                  <input type="number" min="0" step="1000" :value="point.target_hrr ?? 0"
                         @input="event => updateSourceTimePoint(index, pointIndex, { target_hrr: Number(event.target.value), fuel_mass_flow_rate: undefined, velocity: undefined })"
                         class="w-full rounded border border-slate-300 bg-white px-1 py-0.5 text-[9px]" />
                </label>
                <div v-else class="text-[8px] text-amber-700">vector velocity profile · edit through source JSON</div>
                <label class="text-[8px] text-slate-500">T [K]
                  <input type="number" min="200" max="4000" step="1" :value="point.temperature ?? source.inlet_temperature ?? 293.15"
                         @input="event => updateSourceTimePoint(index, pointIndex, { temperature: Number(event.target.value) })"
                         class="w-full rounded border border-slate-300 bg-white px-1 py-0.5 text-[9px]" />
                </label>
                <button type="button" @click="removeSourceTimePoint(index, pointIndex)" class="mb-0.5 text-rose-500">×</button>
              </div>
            </div>
            <div class="grid grid-cols-2 gap-1">
              <label class="text-[9px] text-slate-500">parameter status
                <select :value="source.parameter_status || 'unknown'"
                        @change="event => updateBurnerSource(index, { parameter_status: event.target.value })"
                        class="w-full rounded border border-slate-300 bg-white px-1 py-0.5 text-[9px]">
                  <option value="illustrative_default">illustrative default</option>
                  <option value="user_supplied">user supplied</option>
                  <option value="source_backed">source backed</option>
                  <option value="unknown">{{ uiText('common.unknown') }}</option>
                </select>
              </label>
              <label class="text-[9px] text-slate-500">profile id
                <input :value="source.profile_id || ''" readonly
                       class="w-full rounded border border-slate-200 bg-slate-50 px-1 py-0.5 text-[9px] font-mono" />
              </label>
            </div>
            <input :value="source.profile_provenance || ''"
                   @input="event => updateBurnerSource(index, { profile_provenance: event.target.value })"
                   placeholder="Pilot parameter source or calibration reference"
                   class="w-full rounded border border-slate-300 px-1 py-0.5 text-[9px]" />
            <textarea :value="source.note" rows="2" @input="event => updateBurnerSource(index, { note: event.target.value })"
                      placeholder="Source/provenance or equivalence note"
                      class="w-full resize-y rounded border border-slate-300 px-1 py-0.5 text-[9px]" />
          </div>
        </details>
        <button type="button" @click="addBurnerSource"
                class="w-full rounded border border-rose-300 bg-rose-50 px-2 py-1.5 text-[11px] font-semibold text-rose-700 hover:bg-rose-100">
          + Add temporary fuel inlet
        </button>
      </div>

      <!-- ========== SOLVER › SELECTION ========== -->
      <div v-else-if="selected === 'solver_select'" data-workflow-selection class="space-y-2">
        <PropertyGroup :title="uiText('common.definition')">
          <PropertyRow :label="uiText('run.application')" :model-value="configuredApplication || uiText('physics.solverUnassigned')" />
          <PropertyRow v-if="workflow.solverConfig?.profile" :label="geometryMeshActive ? tr('Profile template','配置模板') : uiText('run.profile')" :model-value="workflow.solverConfig.profile" />
          <PropertyRow v-if="geometryMeshActive" :label="tr('CAD mesh target','CAD 网格目标')" model-value="OpenFOAM v2306" />
          <PropertyNotice v-if="geometryMeshActive" tone="warning">{{ tr('The template does not select an installation. Verify the bound OpenFOAM version before preparing inputs.', '模板不决定实际运行版本。准备输入前，请核对已绑定的 OpenFOAM 版本。') }}</PropertyNotice>
        </PropertyGroup>
        <PropertyNotice v-if="solverWizardNotice" tone="warning">{{ solverWizardNotice }}</PropertyNotice>
        <button type="button" class="text-blue-700 underline underline-offset-2" @click="emit('open-project')">{{ uiText('project.openProjectForSolver') }}</button>
        <div v-if="editableCapabilityProfile" class="space-y-2 rounded border border-slate-200 p-2 text-[10px] text-slate-600">
          <label class="flex flex-col gap-1">Atomic physics package
            <select v-model="capabilityBundle" class="rounded border border-slate-300 bg-white px-1.5 py-1 text-xs" @change="onCapabilityBundleChange">
              <option value="">Base fireFoam only</option>
              <option v-for="bundle in editableCapabilityProfile.atomic_bundles" :key="bundle" :value="bundle">{{ bundle }}</option>
            </select>
          </label>
          <label v-if="capabilityBundle" class="flex flex-col gap-1">Fire validation stage
            <select v-model="firePhase" class="rounded border border-slate-300 bg-white px-1.5 py-1 text-xs" @change="onCapabilityBundleChange">
              <option value="startup">Startup gate</option>
              <option value="free_burn">Source-off free burn</option>
              <option value="suppression">Suppression</option>
              <option value="regression">Pinned tutorial regression</option>
            </select>
          </label>
          <p v-if="capabilityBundle && firePhase === 'suppression'" class="text-amber-700">Requires a passed, matched source-off free-burn gate.</p>
        </div>
      </div>

      <!-- ========== SOLVER › SOLID & PYROLYSIS ========== -->
      <div v-else-if="selected === 'solver_physics'" class="space-y-2">
        <div v-if="!props.workflow.geometry" class="text-slate-500">
          Load or generate a case before inspecting physical models.
        </div>
        <template v-else>
          <PropertyGroup :title="uiText('physics.savedModels')">
            <template #summary>
              <button type="button" class="rounded border px-2 py-0.5" :disabled="physicsBusy"
                @click.stop.prevent="refreshPhysicsStatus">
                {{ physicsBusy ? uiText('physics.checking') : uiText('common.refresh') }}
              </button>
            </template>
            <p v-if="!firePhysics">{{ configuredApplication }} · {{ tr('See Current for saved models and fields.','在「当前」查看已保存的模型和场。') }}</p>
            <template v-else-if="physicsStatus">
              <PropertyRow :label="uiText('physics.node_physics_combustion')"
                :model-value="physicsStatus.gas_combustion?.enabled ? physicsStatus.gas_combustion.model : uiText('common.off')" />
              <PropertyRow :label="uiText('physics.node_physics_radiation')"
                :model-value="physicsStatus.radiation?.enabled ? physicsStatus.radiation.model : uiText('common.off')" />
              <PropertyRow :label="uiText('physics.node_physics_pyrolysis')"
                :model-value="physicsStatus.pyrolysis?.ready ? uiText('physics.ready') : uiText('physics.notConfigured')" />
            </template>
          </PropertyGroup>

          <div v-for="zone in physicsStatus?.pyrolysis?.zones || []" :key="zone.name"
               class="rounded border border-slate-200 bg-white p-2 space-y-1 text-[10px]">
            <div class="flex items-center gap-2">
              <span class="font-semibold text-slate-800">{{ zone.name }}</span>
              <span class="font-mono text-blue-700">{{ zone.model }}</span>
              <span class="ml-auto font-mono" :class="zone.active ? 'text-emerald-700' : 'text-slate-400'">
                {{ zone.active ? 'active' : 'inactive' }}
              </span>
            </div>
            <div class="text-slate-600">
              region <span class="font-mono">{{ zone.region || '—' }}</span> ·
              mesh {{ zone.region_mesh ? '✓' : '✗' }} · thermo {{ zone.thermophysical_properties ? '✓' : '✗' }} ·
              chemistry {{ zone.chemistry_properties && zone.reactions ? '✓' : '✗' }}
            </div>
            <div v-if="zone.material" class="grid grid-cols-3 gap-1 font-mono text-slate-600">
              <span>ρ {{ zone.material.rho }}</span>
              <span>Cp {{ zone.material.cp }}</span>
              <span>k {{ zone.material.kappa }}</span>
              <span>Tcrit {{ zone.material.critical_temperature }} K</span>
              <span>t {{ zone.material.thickness }} m</span>
              <span>{{ zone.material.layers }} layers</span>
            </div>
          </div>

          <div v-if="physicsStatus?.runtime?.validated"
               class="rounded border border-emerald-300 bg-emerald-50 p-2 text-[10px] text-emerald-900 space-y-0.5">
            <div class="font-semibold">✓ Runtime pyrolysis evidence</div>
            <div class="font-mono">
              {{ physicsStatus.runtime.evolution_steps }} evolution steps ·
              Tmax {{ physicsStatus.runtime.max_solid_temperature?.toFixed?.(1) }} K
            </div>
            <div class="font-mono">
              gas {{ physicsStatus.runtime.max_added_gas_mass?.toExponential?.(3) }} kg ·
              solid loss {{ physicsStatus.runtime.max_solid_mass_loss?.toExponential?.(3) }} kg
            </div>
          </div>

          <div v-for="warning in physicsStatus?.warnings || []" :key="warning"
               class="rounded border border-amber-200 bg-amber-50 p-2 text-[10px] text-amber-800">
            ⚠ {{ warning }}
          </div>
          <div v-if="physicsError" class="rounded border border-rose-200 bg-rose-50 p-2 text-[10px] text-rose-700">
            {{ physicsError }}
          </div>

          <PropertyGroup v-if="firePhysics" :title="uiText('physics.createPmmaCase')" :open="false">
            <div class="mt-2 space-y-2">
              <label class="text-[10px] text-slate-600 flex flex-col">
                Case name
                <input v-model="pyrolysisValidation.case_name"
                       class="bg-white border border-slate-300 rounded px-1.5 py-0.5 text-xs font-mono" />
              </label>
              <label class="text-[10px] text-slate-600 flex flex-col">
                Solid species
                <input v-model="pyrolysisValidation.material.name"
                       class="bg-white border border-slate-300 rounded px-1.5 py-0.5 text-xs font-mono" />
              </label>
              <div class="grid grid-cols-3 gap-1.5">
                <label class="text-[9px] text-slate-600">ρ [kg/m³]
                  <input v-model.number="pyrolysisValidation.material.rho" type="number" class="w-full bg-white border border-slate-300 rounded px-1 py-0.5 text-[10px]" />
                </label>
                <label class="text-[9px] text-slate-600">Cp [J/kgK]
                  <input v-model.number="pyrolysisValidation.material.cp" type="number" class="w-full bg-white border border-slate-300 rounded px-1 py-0.5 text-[10px]" />
                </label>
                <label class="text-[9px] text-slate-600">k [W/mK]
                  <input v-model.number="pyrolysisValidation.material.kappa" type="number" step="0.001" class="w-full bg-white border border-slate-300 rounded px-1 py-0.5 text-[10px]" />
                </label>
                <label class="text-[9px] text-slate-600">Tcrit [K]
                  <input v-model.number="pyrolysisValidation.material.critical_temperature" type="number" class="w-full bg-white border border-slate-300 rounded px-1 py-0.5 text-[10px]" />
                </label>
                <label class="text-[9px] text-slate-600">Thickness [m]
                  <input v-model.number="pyrolysisValidation.material.thickness" type="number" step="0.001" class="w-full bg-white border border-slate-300 rounded px-1 py-0.5 text-[10px]" />
                </label>
                <label class="text-[9px] text-slate-600">Layers
                  <input v-model.number="pyrolysisValidation.material.layers" type="number" min="2" max="40" class="w-full bg-white border border-slate-300 rounded px-1 py-0.5 text-[10px]" />
                </label>
                <label class="text-[9px] text-slate-600">A [1/s]
                  <input v-model.number="pyrolysisValidation.material.pre_exponential_factor" type="number" class="w-full bg-white border border-slate-300 rounded px-1 py-0.5 text-[10px]" />
                </label>
                <label class="text-[9px] text-slate-600">Ta [K]
                  <input v-model.number="pyrolysisValidation.material.activation_temperature" type="number" class="w-full bg-white border border-slate-300 rounded px-1 py-0.5 text-[10px]" />
                </label>
                <label class="text-[9px] text-slate-600">q incident [W/m²]
                  <input v-model.number="pyrolysisValidation.material.incident_heat_flux" type="number" class="w-full bg-white border border-slate-300 rounded px-1 py-0.5 text-[10px]" />
                </label>
              </div>
              <div class="grid grid-cols-3 gap-1.5">
                <label class="text-[9px] text-slate-600">{{ uiText('run.endTime') }}
                  <input v-model.number="pyrolysisValidation.end_time" type="number" class="w-full bg-white border border-slate-300 rounded px-1 py-0.5 text-[10px]" />
                </label>
                <label class="text-[9px] text-slate-600">{{ uiText('run.deltaT') }}
                  <input v-model.number="pyrolysisValidation.delta_t" type="number" step="0.1" class="w-full bg-white border border-slate-300 rounded px-1 py-0.5 text-[10px]" />
                </label>
                <label class="text-[9px] text-slate-600">{{ uiText('run.writeInterval') }}
                  <input v-model.number="pyrolysisValidation.write_interval" type="number" class="w-full bg-white border border-slate-300 rounded px-1 py-0.5 text-[10px]" />
                </label>
              </div>
              <button @click="createPyrolysisValidationCase" :disabled="physicsBusy"
                      class="w-full px-2 py-1.5 rounded bg-rose-600 hover:bg-rose-500 text-white text-[11px] font-semibold disabled:opacity-50">
                {{ physicsBusy ? 'Building region meshes…' : 'Create & switch to validation case' }}
              </button>
              <div class="text-[9px] text-slate-500 leading-snug">
                Values default to the OpenFOAM-v2206 simplePMMApanel tutorial. This prepares the active solid region; run fireFoam from Solver › Run.
              </div>
            </div>
          </PropertyGroup>
        </template>
      </div>

      <!-- ========== GEOMETRY › PAPER SPECIFICATION ========== -->
      <div v-else-if="selected === 'geom_paper_spec'" class="space-y-2">
        <div class="rounded border border-blue-200 bg-blue-50 p-2 text-[10px] text-blue-900 leading-snug">
          Extract a reviewable numerical specification from the PDF, figures and instructions saved with this AI Freeform case.
          Values retain their source and confidence; unsupported physics stays visible instead of being silently approximated.
        </div>
        <textarea v-model="paperSpecPrompt" rows="3"
                  placeholder="Optional: choose the target variant, e.g. full-scale 685 kW or 2×6×5 suppression."
                  class="w-full resize-y rounded border border-slate-300 bg-white px-2 py-1 text-[10px]" />
        <button type="button" :disabled="paperSpecBusy" @click="extractPaperSpecification"
                class="w-full rounded bg-blue-600 px-2 py-1.5 text-[11px] font-semibold text-white hover:bg-blue-500 disabled:opacity-50">
          {{ paperSpecBusy ? 'Reading paper and figures…' : (props.workflow.paperSpecification ? 'Re-extract specification' : 'Extract numerical setup') }}
        </button>
        <div v-if="paperSpecError" class="rounded border border-rose-200 bg-rose-50 p-2 text-[10px] text-rose-700">
          {{ paperSpecError }}
        </div>
        <div class="space-y-1.5 rounded border border-indigo-200 bg-indigo-50 p-2">
          <div class="text-[10px] font-semibold text-indigo-900">Quantitative reproduction</div>
          <select v-model="paperValidationProfile"
                  class="w-full rounded border border-indigo-200 bg-white px-1.5 py-1 text-[10px]">
            <option v-for="profile in paperValidationProfiles" :key="profile.id" :value="profile.id">
              {{ profile.title }}
            </option>
          </select>
          <div v-if="paperValidationProfiles.find(row => row.id === paperValidationProfile)" class="text-[9px] text-indigo-800">
            {{ paperValidationProfiles.find(row => row.id === paperValidationProfile).series_count }} curves ·
            {{ paperValidationProfiles.find(row => row.id === paperValidationProfile).event_count }} events ·
            {{ paperValidationProfiles.find(row => row.id === paperValidationProfile).required_models.length }} required models
          </div>
          <div class="grid grid-cols-2 gap-1">
            <button type="button" :disabled="paperValidationBusy || !paperValidationProfile"
                    @click="preparePaperValidationProfile"
                    class="rounded border border-indigo-300 bg-white px-2 py-1 text-[10px] font-semibold text-indigo-700 hover:bg-indigo-100 disabled:opacity-50">
              Apply paper physics
            </button>
            <button type="button" :disabled="paperValidationBusy || !paperValidationProfile"
                    @click="comparePaperValidationResults"
                    class="rounded bg-indigo-600 px-2 py-1 text-[10px] font-semibold text-white hover:bg-indigo-500 disabled:opacity-50">
              Compare outputs
            </button>
          </div>
          <div v-if="paperValidationError" class="rounded border border-rose-200 bg-rose-50 p-1.5 text-[9px] text-rose-700">
            {{ paperValidationError }}
          </div>
          <div v-if="paperValidationReport" class="rounded border border-indigo-200 bg-white p-2 text-[9px] text-slate-700">
            <div class="flex items-center gap-2 font-semibold">
              <span>{{ paperValidationReport.summary.series_available }}/{{ paperValidationReport.summary.series_total }} curves available</span>
              <span class="ml-auto font-mono text-indigo-700">{{ paperValidationReport.summary.claim_level }}</span>
            </div>
            <div class="mt-1">Mean coverage {{ (100 * paperValidationReport.summary.mean_coverage).toFixed(0) }}% · normalized RMSE {{ paperValidationReport.summary.mean_normalized_rmse.toFixed(3) }}</div>
            <div v-if="paperValidationReport.unsupported_required_models.length" class="mt-1 text-amber-700">
              ⚠ {{ paperValidationReport.unsupported_required_models.length }} required model(s) unavailable in this OpenFOAM build.
            </div>
            <div class="mt-2 space-y-1 border-t border-indigo-100 pt-1.5">
              <div v-for="series in paperValidationReport.series" :key="series.id"
                   class="grid grid-cols-[1fr_auto] gap-x-2 rounded bg-indigo-50 px-1.5 py-1">
                <span class="truncate" :title="series.label">{{ series.label }}</span>
                <span class="font-mono text-indigo-800">
                  {{ series.compared_points }}/{{ series.target_points }} · {{ (100 * series.coverage).toFixed(0) }}%
                </span>
                <span class="text-[8px] text-slate-500">{{ series.source }}</span>
                <span class="font-mono text-[8px] text-slate-600">
                  nRMSE {{ series.normalized_rmse == null ? '—' : Number(series.normalized_rmse).toFixed(3) }}
                </span>
              </div>
            </div>
            <div v-if="paperValidationReport.events?.length" class="mt-1 space-y-1 border-t border-indigo-100 pt-1.5">
              <div v-for="event in paperValidationReport.events" :key="event.id" class="flex items-center gap-2">
                <span class="truncate">{{ event.label }}</span>
                <span class="ml-auto font-mono">
                  {{ event.actual == null ? 'pending' : Number(event.actual).toPrecision(4) }} / {{ event.target }} {{ event.unit }}
                </span>
              </div>
            </div>
          </div>
        </div>
        <template v-if="props.workflow.paperSpecification">
          <div class="rounded border border-slate-200 bg-white p-2">
            <div class="font-semibold text-slate-900">{{ props.workflow.paperSpecification.title }}</div>
            <div v-if="props.workflow.paperSpecification.variant" class="text-[10px] font-mono text-blue-700">
              {{ props.workflow.paperSpecification.variant }}
            </div>
            <p class="mt-1 text-[10px] text-slate-600">{{ props.workflow.paperSpecification.summary }}</p>
          </div>
          <div class="space-y-1">
            <div v-for="item in props.workflow.paperSpecification.fidelity" :key="item.feature"
                 class="rounded border p-2 text-[10px]"
                 :class="item.status === 'exact' ? 'border-emerald-200 bg-emerald-50'
                   : item.status === 'approximate' ? 'border-amber-200 bg-amber-50'
                   : 'border-rose-200 bg-rose-50'">
              <div class="flex items-center gap-2">
                <span class="font-semibold text-slate-800">{{ item.feature }}</span>
                <span class="ml-auto uppercase tracking-wide font-mono"
                      :class="item.status === 'exact' ? 'text-emerald-700' : item.status === 'approximate' ? 'text-amber-700' : 'text-rose-700'">
                  {{ item.status }}
                </span>
              </div>
              <div class="mt-0.5 text-slate-600">{{ item.reason }}</div>
            </div>
          </div>
          <details class="rounded border border-slate-200 bg-white p-2">
            <summary class="cursor-pointer text-[10px] font-semibold text-slate-700">
              {{ props.workflow.paperSpecification.parameters?.length || 0 }} extracted parameters
            </summary>
            <div class="mt-1 divide-y divide-slate-100">
              <div v-for="item in props.workflow.paperSpecification.parameters" :key="`${item.category}-${item.name}`"
                   class="py-1 text-[9px]">
                <div class="flex gap-2">
                  <span class="font-mono text-slate-800">{{ item.name }}</span>
                  <span class="ml-auto font-mono text-blue-700">{{ item.value }} {{ item.unit }}</span>
                </div>
                <div class="text-slate-500">{{ item.category }} · {{ item.status }} · {{ item.source }}</div>
              </div>
            </div>
          </details>
        </template>
      </div>

      <!-- ========== GEOMETRY › MATERIALS ========== -->
      <div v-else-if="selected === 'geom_materials'" class="space-y-2">
        <div class="rounded border border-amber-200 bg-amber-50 p-2 text-[10px] text-amber-900 leading-snug">
          Material names are not physics by themselves. Each assignment records thermal data and, for fuels,
          reactingOneDim kinetics. Entries marked <span class="font-mono">demo baseline</span> must be calibrated
          against the actual product before predictive use.
        </div>
        <div v-if="!(props.workflow.materials?.assignments || []).length"
             class="rounded border border-dashed border-slate-300 bg-gray-50 p-3 text-center text-[11px] text-slate-500">
          No material assignments yet. Add geometry targets, then save them into the case.
        </div>
        <div v-for="(assignment, index) in (props.workflow.materials?.assignments || [])"
             :key="`${assignment.target}-${index}`"
             class="rounded border border-slate-200 bg-white p-2 space-y-1.5">
          <div class="flex items-center gap-2">
            <select :value="assignment.target"
                    @change="event => updateMaterialAssignment(index, { target: event.target.value, region: suggestRegion(event.target.value) })"
                    class="min-w-0 flex-1 border border-slate-300 rounded px-1 py-0.5 text-[10px] font-mono bg-white">
              <option v-for="target in materialTargets" :key="target" :value="target">{{ target }}</option>
              <option v-if="!materialTargets.includes(assignment.target)" :value="assignment.target">{{ assignment.target }}</option>
            </select>
            <button type="button" @click="removeMaterialAssignment(index)"
                    class="text-rose-500 hover:text-rose-700" title="Remove assignment">×</button>
          </div>
          <select :value="assignment.material_id"
                  @change="event => updateMaterialAssignment(index, {
                    material_id: event.target.value,
                    thickness: materialLibrary.find(row => row.id === event.target.value)?.pyrolysis?.default_thickness ?? null,
                    layers: materialLibrary.find(row => row.id === event.target.value)?.pyrolysis?.default_layers ?? null,
                    rho: materialLibrary.find(row => row.id === event.target.value)?.thermal?.rho ?? null,
                    cp: materialLibrary.find(row => row.id === event.target.value)?.thermal?.cp ?? null,
                    kappa: materialLibrary.find(row => row.id === event.target.value)?.thermal?.kappa ?? null,
                    char_rho: materialLibrary.find(row => row.id === event.target.value)?.pyrolysis?.char_rho ?? null,
                    char_cp: materialLibrary.find(row => row.id === event.target.value)?.pyrolysis?.char_cp ?? null,
                    char_kappa: materialLibrary.find(row => row.id === event.target.value)?.pyrolysis?.char_kappa ?? null,
                    pre_exponential_factor: materialLibrary.find(row => row.id === event.target.value)?.pyrolysis?.pre_exponential_factor ?? null,
                    activation_temperature: materialLibrary.find(row => row.id === event.target.value)?.pyrolysis?.activation_temperature ?? null,
                    critical_temperature: materialLibrary.find(row => row.id === event.target.value)?.pyrolysis?.critical_temperature ?? null,
                    absorptivity: materialLibrary.find(row => row.id === event.target.value)?.thermal?.absorptivity ?? null,
                    emissivity: materialLibrary.find(row => row.id === event.target.value)?.thermal?.emissivity ?? null,
                    gas_species: materialLibrary.find(row => row.id === event.target.value)?.pyrolysis?.gas_species || 'CH4',
                    reaction_equation: materialLibrary.find(row => row.id === event.target.value)?.pyrolysis?.reaction_equation || '',
                  })"
                  class="w-full border border-slate-300 rounded px-1 py-0.5 text-[10px] bg-white">
            <option v-for="material in materialLibrary" :key="material.id" :value="material.id">
              {{ material.name }}
            </option>
          </select>
          <label class="block text-[9px] text-slate-500">Solid region
            <input :value="assignment.region || ''"
                   @input="event => updateMaterialAssignment(index, { region: event.target.value })"
                   placeholder="e.g. cardboardRegion"
                   class="w-full border border-slate-300 rounded px-1 py-0.5 text-[10px] font-mono bg-white" />
          </label>
          <div v-if="materialLibrary.find(row => row.id === assignment.material_id)?.behaviour === 'pyrolyzing'"
               class="grid grid-cols-2 gap-1.5">
            <label class="text-[9px] text-slate-500">Thickness [m]
              <input type="number" min="0.0001" step="0.001" :value="assignment.thickness"
                     @input="event => updateMaterialAssignment(index, { thickness: Number(event.target.value) })"
                     class="w-full border border-slate-300 rounded px-1 py-0.5 text-[10px] bg-white" />
            </label>
            <label class="text-[9px] text-slate-500">Layers
              <input type="number" min="1" max="200" :value="assignment.layers"
                     @input="event => updateMaterialAssignment(index, { layers: Number(event.target.value) })"
                     class="w-full border border-slate-300 rounded px-1 py-0.5 text-[10px] bg-white" />
            </label>
          </div>
          <details v-if="materialLibrary.find(row => row.id === assignment.material_id)?.behaviour === 'pyrolyzing'"
                   class="rounded border border-slate-200 bg-gray-50 p-1.5">
            <summary class="cursor-pointer text-[9px] font-semibold text-slate-600">
              Editable thermal & single-step pyrolysis
            </summary>
            <div class="mt-1.5 grid grid-cols-3 gap-1">
              <label v-for="field in [
                ['rho','ρ'], ['cp','Cp'], ['kappa','k'],
                ['char_rho','char ρ'], ['char_cp','char Cp'], ['char_kappa','char k'],
                ['pre_exponential_factor','A'], ['activation_temperature','Ta'],
                ['critical_temperature','Tcrit'], ['absorptivity','α'], ['emissivity','ε'],
              ]" :key="field[0]" class="text-[8px] text-slate-500">
                {{ field[1] }}
                <input type="number" step="any" :value="assignment[field[0]]"
                       @input="event => updateMaterialAssignment(index, { [field[0]]: Number(event.target.value) })"
                       class="w-full border border-slate-300 rounded px-1 py-0.5 text-[9px] bg-white" />
              </label>
              <label class="text-[8px] text-slate-500">gas species
                <select :value="assignment.gas_species || 'CH4'"
                        @change="event => updateMaterialAssignment(index, { gas_species: event.target.value })"
                        class="w-full border border-slate-300 rounded px-1 py-0.5 text-[9px] bg-white">
                  <option value="CH4">CH4</option>
                </select>
              </label>
            </div>
            <label class="mt-1 block text-[8px] text-slate-500">
              Single-step solid reaction
              <input :value="assignment.reaction_equation || ''"
                     @input="event => updateMaterialAssignment(index, { reaction_equation: event.target.value })"
                     class="w-full border border-slate-300 rounded px-1 py-0.5 text-[9px] font-mono bg-white"
                     placeholder="wood^4.86 = woodChar + CH4" />
            </label>
            <label class="mt-1 block text-[8px] text-slate-500">
              Calibration source / product note
              <textarea :value="assignment.calibration_note || ''" rows="2"
                        @input="event => updateMaterialAssignment(index, { calibration_note: event.target.value })"
                        class="w-full resize-y border border-slate-300 rounded px-1 py-0.5 text-[9px] bg-white"
                        placeholder="Experiment, product grade, moisture, fit range, DOI/report…" />
            </label>
            <div class="text-[8px] text-amber-700">
              Values are treated as user-supplied. A provenance note records calibration context; prepFoam does not certify the dataset.
            </div>
          </details>
          <div v-if="assignment.calibration" class="text-[9px] leading-snug"
               :class="assignment.calibration === 'demonstration_baseline' ? 'text-amber-700' : 'text-slate-500'">
            {{ assignment.calibration.replaceAll('_', ' ') }}
            <span v-if="assignment.status"> · {{ assignment.status.replaceAll('_', ' ') }}</span>
          </div>
        </div>
        <button type="button" @click="addMaterialAssignment"
                class="w-full rounded border border-blue-300 bg-blue-50 px-2 py-1.5 text-[11px] font-semibold text-blue-700 hover:bg-blue-100">
          + Assign material
        </button>
        <button type="button" :disabled="materialsBusy || !(props.workflow.materials?.assignments || []).length"
                @click="applyMaterialAssignments"
                class="w-full rounded bg-blue-600 px-2 py-1.5 text-[11px] font-semibold text-white hover:bg-blue-500 disabled:opacity-50">
          {{ materialsBusy ? 'Saving…' : 'Save material setup to case' }}
        </button>
        <button type="button" :disabled="materialsBusy || !(props.workflow.materials?.assignments || []).length"
                @click="buildMaterialRegions"
                class="w-full rounded border border-rose-300 bg-rose-50 px-2 py-1.5 text-[11px] font-semibold text-rose-700 hover:bg-rose-100 disabled:opacity-50">
          {{ materialsBusy ? 'Building…' : 'Build missing pyrolysis regions & apply' }}
        </button>
        <div v-if="materialsMessage" class="rounded border border-slate-200 bg-gray-50 p-2 text-[10px] text-slate-600">
          {{ materialsMessage }}
        </div>
      </div>

      <!-- ========== GEOMETRY › SPRINKLERS ========== -->
      <div v-else-if="selected === 'geom_sprinklers'" class="space-y-2">
        <div v-if="!props.workflow.geometry" class="text-slate-500">Load or generate a case before placing sprinklers.</div>
        <template v-else>
          <details class="rounded border border-blue-200 bg-blue-50 px-2 py-1.5 text-[10px] text-blue-900">
            <summary class="cursor-pointer font-semibold">Sprinkler physics guidance</summary>
            <p class="mt-1 leading-snug">
              Each enabled head becomes a coupled <span class="font-mono">coneInjection</span> in
              <span class="font-mono">reactingCloud1Properties</span>. Water droplets exchange momentum, sensible heat,
              latent heat and H₂O mass with fireFoam. Activation can be scheduled or predicted from an RTI thermal-link model.
            </p>
          </details>
          <details v-if="sprinklerHarnessProfile" class="rounded border border-cyan-200 bg-cyan-50 px-2 py-1.5 text-[9px] text-cyan-900">
            <summary class="cursor-pointer font-semibold">Harness defaults · {{ sprinklerHarnessProfile.label }}</summary>
            <div class="mt-1 leading-snug">
              <div>Screenshot requires: {{ sprinklerHarnessProfile.required_geometry.join(', ') }}.</div>
              <div class="font-mono">Default: {{ sprinklerHarnessProfile.defaults.mass_flow_rate }} kg/s · {{ sprinklerHarnessProfile.defaults.activation_time }} s SOI · {{ sprinklerHarnessProfile.defaults.cone_outer_angle }}° cone</div>
              <div class="text-amber-800">Illustrative only; replace with nozzle and activation data before validation.</div>
            </div>
          </details>
          <label class="inline-flex items-center gap-1.5 text-[11px] text-slate-700">
            <input type="checkbox"
                   :checked="props.workflow.suppression?.enabled !== false"
                   @change="(event) => patchSuppression({ enabled: event.target.checked })" />
            Enable water suppression during Solver Run
          </label>
          <div class="grid grid-cols-2 gap-1.5">
            <label class="text-[9px] text-slate-600">Wall interaction
              <select :value="props.workflow.suppression?.wall_interaction || 'rebound'"
                      @change="event => patchSuppression({ wall_interaction: event.target.value })"
                      class="w-full border border-slate-300 rounded px-1 py-0.5 text-[10px] bg-white">
                <option value="rebound">rebound</option>
                <option value="stick">stick</option>
                <option value="escape">escape</option>
              </select>
            </label>
            <label class="inline-flex items-center gap-1.5 self-end pb-1 text-[9px] text-slate-600">
              <input type="checkbox" :checked="props.workflow.suppression?.surface_film === true"
                     :disabled="filmPrepareBusy"
                     @change="event => setSurfaceFilmEnabled(event.target.checked)" />
              {{ filmPrepareBusy ? 'Preparing surface film…' : 'Thermodynamic surface film' }}
            </label>
          </div>
          <div class="rounded border border-slate-200 bg-slate-50 px-1.5 py-1 text-[9px] text-slate-600">
            Included in the next Generate/Regenerate Mesh job. Carrier and filmRegion logs share the Mesh progress panel.
          </div>
          <div v-if="filmPrepareError && !props.workflow.suppression?.surface_film"
               class="rounded border border-rose-200 bg-rose-50 p-1 text-[9px] text-rose-700">
            {{ filmPrepareError }}
          </div>
          <div v-if="props.workflow.suppression?.surface_film" class="rounded border border-amber-200 bg-amber-50 p-1.5 text-[9px] text-amber-800">
            <template v-if="filmCapability?.ready">
              This case has an active fireFoam filmRegion.
              <span v-if="filmCapability?.solver_profile === 'fm-firefoam-v2306' && !filmCapability?.solver_qualified">
                The full FM gas-solid-film audit remains required before Solver Run.
              </span>
            </template>
            <template v-else-if="filmCapability?.harness_plan">
              Surface film is queued for the next Mesh job and uses the final snappy solidFuel source faces.
            </template>
            <template v-else>
              <div>Prepare a bounded filmRegion from the wall patches that should receive water.</div>
              <span v-if="filmCapability?.missing?.length" class="font-mono">
                Missing: {{ filmCapability.missing.join(', ') }}.
              </span>
              <div class="mt-1 max-h-28 space-y-0.5 overflow-y-auto rounded border border-amber-200 bg-white p-1">
                <label v-for="patch in filmPatchCandidates" :key="patch"
                       class="flex items-center gap-1 font-mono text-[9px] text-slate-700">
                  <input type="checkbox" :checked="filmSelectedPatches.includes(patch)"
                         @change="event => toggleFilmPatch(patch, event.target.checked)" />
                  <span class="truncate" :title="patch">{{ patch }}</span>
                </label>
                <div v-if="!filmPatchCandidates.length" class="text-slate-500">No mesh patches are available.</div>
              </div>
              <div class="mt-1 flex items-end gap-1">
                <label class="min-w-0 flex-1 text-[9px] text-slate-600"
                       title="Numerical thickness of the one-cell filmRegion mesh; physical water-film depth is solved in deltaf.">
                  Film-region extrusion [m]
                  <input v-model.number="filmThickness" type="number" min="0.00001" max="0.02" step="0.0001"
                         class="w-full rounded border border-amber-300 bg-white px-1 py-0.5 font-mono text-[9px]" />
                </label>
                <button type="button" :disabled="filmPrepareBusy || !filmSelectedPatches.length"
                        @click="prepareSurfaceFilm"
                        class="rounded border border-amber-400 bg-white px-2 py-1 text-[9px] font-semibold text-amber-800 hover:bg-amber-100 disabled:opacity-50">
                  {{ filmPrepareBusy ? 'Checking & building…' : 'Prepare film region' }}
                </button>
              </div>
              <div class="mt-1">Only legal wall surfaces with a safe extrusion are accepted. Solver Run stops if preparation is incomplete.</div>
            </template>
            <div v-if="filmPrepareError" class="mt-1 rounded border border-rose-200 bg-rose-50 p-1 text-rose-700">
              {{ filmPrepareError }}
            </div>
          </div>

          <details class="rounded border border-cyan-200 bg-cyan-50 p-2">
            <summary class="cursor-pointer text-[10px] font-semibold text-cyan-900">
              + Engineering sprinkler / mist array
            </summary>
            <div class="mt-2 grid grid-cols-3 gap-1.5">
              <label class="col-span-3 text-[9px] text-slate-600">Preset
                <select v-model="sprinklerArray.preset"
                        class="w-full border border-slate-300 rounded px-1 py-0.5 text-[10px] bg-white">
                  <option v-for="preset in sprinklerPresets" :key="preset.id" :value="preset.id">{{ preset.label }}</option>
                </select>
              </label>
              <label v-for="field in [
                ['rows','Rows'], ['columns','Columns'],
                ['spacing_x','ΔX [m]'], ['spacing_y','ΔY [m]'],
                ['center_x','Center X'], ['center_y','Center Y'],
              ]" :key="field[0]" class="text-[9px] text-slate-600">
                {{ field[1] }}
                <input v-model.number="sprinklerArray[field[0]]" type="number"
                       :min="field[0] === 'rows' || field[0] === 'columns' ? 1 : undefined"
                       step="0.01"
                       class="w-full border border-slate-300 rounded px-1 py-0.5 text-[10px] bg-white" />
              </label>
              <label class="col-span-3 text-[9px] text-slate-600">Z [m] (blank = preset mounting clearance)
                <input v-model.number="sprinklerArray.z" type="number" step="0.01"
                       class="w-full border border-slate-300 rounded px-1 py-0.5 text-[10px] bg-white" />
              </label>
            </div>
            <button type="button" @click="addSprinklerArray"
                    :disabled="!selectedSprinklerPreset"
                    class="mt-2 w-full rounded bg-cyan-700 px-2 py-1 text-[10px] font-semibold text-white hover:bg-cyan-600">
              Add {{ sprinklerArray.rows }} × {{ sprinklerArray.columns }} array
            </button>
            <p v-if="sprinklerPresetError" role="alert" class="mt-1 text-[10px] text-rose-700">{{ sprinklerPresetError }}</p>
          </details>

          <div v-if="!(props.workflow.suppression?.sprinklers || []).length"
               class="rounded border border-dashed border-slate-300 bg-gray-50 p-3 text-center text-[11px] text-slate-500">
            No sprinkler heads yet. Add one, then place it with XYZ coordinates.
          </div>

          <details v-for="(head, i) in (props.workflow.suppression?.sprinklers || [])"
                   :key="head.name" open class="rounded border border-slate-200 bg-white p-2">
            <summary class="cursor-pointer list-none flex items-center gap-2">
              <input type="checkbox" :checked="head.enabled !== false" @click.stop
                     @change="(event) => updateSprinkler(i, { enabled: event.target.checked })" />
              <span class="font-mono text-[11px] font-semibold text-slate-800">{{ head.name }}</span>
              <span v-if="head.parameter_status === 'illustrative_default'" class="rounded bg-amber-100 px-1 text-[8px] text-amber-800">illustrative</span>
              <span class="ml-auto text-[9px] text-blue-700 font-mono">
                {{ head.mass_flow_rate }} kg/s ·
                {{ head.activation_mode === 'rti_predicted'
                  ? `RTI ${head.predicted_activation_time == null ? '—' : Number(head.predicted_activation_time).toFixed(1) + 's'}`
                  : head.activation_mode === 'rti_runtime'
                    ? `RTI runtime ${head.triggered_activation_time == null ? 'armed' : Number(head.triggered_activation_time).toFixed(1) + 's'}`
                  : head.activation_mode === 'live_temperature'
                    ? `live ${head.triggered_activation_time == null ? 'armed' : Number(head.triggered_activation_time).toFixed(1) + 's'}`
                    : `t=${head.activation_time}s` }}
              </span>
              <button type="button" class="text-rose-500 hover:text-rose-700" title="Remove sprinkler"
                      @click.stop="removeSprinkler(i)">×</button>
            </summary>
            <div class="mt-2 space-y-2">
              <label class="text-[9px] text-slate-600 flex flex-col">{{ uiText('common.name') }}
                <input :value="head.name" @input="(event) => updateSprinkler(i, { name: event.target.value })"
                       class="bg-white border border-slate-300 rounded px-1 py-0.5 text-[10px] font-mono" />
              </label>
              <div class="text-[9px] uppercase tracking-wider text-slate-500">Position [m]</div>
              <div class="grid grid-cols-3 gap-1">
                <label v-for="(axis, axisIndex) in ['X','Y','Z']" :key="axis" class="text-[9px] text-slate-500">{{ axis }}
                  <input type="number" step="0.05" :value="sprinklerVectorValue(head, 'position', axisIndex)"
                         @input="(event) => updateSprinklerVector(i, 'position', axisIndex, event.target.value)"
                         class="w-full bg-white border border-slate-300 rounded px-1 py-0.5 text-[10px] font-mono" />
                </label>
              </div>
              <div class="text-[9px] uppercase tracking-wider text-slate-500">Spray direction</div>
              <div class="grid grid-cols-3 gap-1">
                <label v-for="(axis, axisIndex) in ['X','Y','Z']" :key="axis" class="text-[9px] text-slate-500">{{ axis }}
                  <input type="number" step="0.1" :value="sprinklerVectorValue(head, 'direction', axisIndex)"
                         @input="(event) => updateSprinklerVector(i, 'direction', axisIndex, event.target.value)"
                         class="w-full bg-white border border-slate-300 rounded px-1 py-0.5 text-[10px] font-mono" />
                </label>
              </div>
              <div class="grid grid-cols-2 gap-1.5">
                <label class="text-[9px] text-slate-600">Activation model
                  <select :value="head.activation_mode || 'scheduled'"
                          @change="event => updateSprinkler(i, { activation_mode: event.target.value })"
                          class="w-full bg-white border border-slate-300 rounded px-1 py-0.5 text-[10px]">
                    <option value="scheduled">Scheduled SOI</option>
                    <option value="rti_predicted">RTI-predicted SOI</option>
                    <option value="rti_runtime">RTI in-solver trigger</option>
                    <option value="live_temperature">Live temperature feedback</option>
                  </select>
                </label>
                <label v-if="(head.activation_mode || 'scheduled') === 'scheduled'" class="text-[9px] text-slate-600">Activation [s]
                  <input type="number" min="0" step="0.1" :value="head.activation_time"
                         @input="(event) => updateSprinkler(i, { activation_time: Number(event.target.value) })"
                         class="w-full bg-white border border-slate-300 rounded px-1 py-0.5 text-[10px]" />
                </label>
                <label v-else-if="head.activation_mode === 'rti_predicted'" class="text-[9px] text-slate-600">Predicted SOI [s]
                  <input type="number" min="0" step="0.1" :value="head.predicted_activation_time"
                         @input="event => updateSprinkler(i, { predicted_activation_time: event.target.value === '' ? null : Number(event.target.value) })"
                         class="w-full bg-white border border-slate-300 rounded px-1 py-0.5 text-[10px]" />
                </label>
                <label v-else-if="head.activation_mode === 'live_temperature'" class="text-[9px] text-slate-600">Feedback interval [s]
                  <input type="number" min="0.01" max="60" step="0.1" :value="head.feedback_interval ?? 1"
                         @input="event => updateSprinkler(i, { feedback_interval: Number(event.target.value), triggered_activation_time: null })"
                         class="w-full bg-white border border-slate-300 rounded px-1 py-0.5 text-[10px]" />
                </label>
                <label class="text-[9px] text-slate-600">Duration [s]
                  <input type="number" min="0.001" step="1" :value="head.duration"
                         @input="(event) => updateSprinkler(i, { duration: Number(event.target.value) })"
                         class="w-full bg-white border border-slate-300 rounded px-1 py-0.5 text-[10px]" />
                </label>
                <label class="text-[9px] text-slate-600">Flow input
                  <select :value="head.flow_input_mode || 'mass_flow'"
                          @change="event => updateSprinkler(i, { flow_input_mode: event.target.value })"
                          class="w-full bg-white border border-slate-300 rounded px-1 py-0.5 text-[10px]">
                    <option value="mass_flow">Mass flow</option>
                    <option value="k_factor">K-factor + pressure</option>
                  </select>
                </label>
                <label class="text-[9px] text-slate-600">Flow [kg/s]
                  <input type="number" min="0.001" step="0.01" :value="head.mass_flow_rate"
                         :disabled="head.flow_input_mode === 'k_factor'"
                         @input="(event) => updateSprinkler(i, { mass_flow_rate: Number(event.target.value) })"
                         class="w-full bg-white border border-slate-300 rounded px-1 py-0.5 text-[10px]" />
                </label>
                <label v-if="head.flow_input_mode === 'k_factor'" class="text-[9px] text-slate-600">Pressure [bar]
                  <input type="number" min="0.01" step="0.1" :value="head.operating_pressure_bar"
                         @input="event => updateSprinkler(i, { operating_pressure_bar: Number(event.target.value) })"
                         class="w-full bg-white border border-slate-300 rounded px-1 py-0.5 text-[10px]" />
                </label>
                <label v-if="head.flow_input_mode === 'k_factor'" class="text-[9px] text-slate-600">K [L/min/√bar]
                  <input type="number" min="0.01" step="1" :value="head.k_factor_lpm_bar_sqrt"
                         @input="event => updateSprinkler(i, { k_factor_lpm_bar_sqrt: Number(event.target.value) })"
                         class="w-full bg-white border border-slate-300 rounded px-1 py-0.5 text-[10px]" />
                </label>
                <label class="text-[9px] text-slate-600">Velocity [m/s]
                  <input type="number" min="0.1" step="0.5" :value="head.injection_velocity"
                         @input="(event) => updateSprinkler(i, { injection_velocity: Number(event.target.value) })"
                         class="w-full bg-white border border-slate-300 rounded px-1 py-0.5 text-[10px]" />
                </label>
                <label class="text-[9px] text-slate-600">Inner cone [°]
                  <input type="number" min="0" max="88" step="1" :value="head.cone_inner_angle"
                         @input="(event) => updateSprinkler(i, { cone_inner_angle: Number(event.target.value) })"
                         class="w-full bg-white border border-slate-300 rounded px-1 py-0.5 text-[10px]" />
                </label>
                <label class="text-[9px] text-slate-600">Outer cone [°]
                  <input type="number" min="1" max="88" step="1" :value="head.cone_outer_angle"
                         @input="(event) => updateSprinkler(i, { cone_outer_angle: Number(event.target.value) })"
                         class="w-full bg-white border border-slate-300 rounded px-1 py-0.5 text-[10px]" />
                </label>
              </div>
              <div v-if="head.activation_mode === 'rti_runtime'" class="rounded border border-cyan-200 bg-cyan-50 p-2 space-y-1.5">
                <div class="text-[9px] font-semibold text-cyan-900">FireFOAM in-solver RTI trigger</div>
                <div class="grid grid-cols-2 gap-1.5">
                  <label class="text-[9px] text-slate-600">RTI [(m·s)½]
                    <input type="number" min="1" step="1" :value="head.response_time_index ?? 50"
                           @input="event => updateSprinkler(i, { response_time_index: Number(event.target.value), triggered_activation_time: null })"
                           class="w-full border border-slate-300 rounded px-1 py-0.5 text-[10px]" />
                  </label>
                  <label class="text-[9px] text-slate-600">Activation [°C]
                    <input type="number" min="1" step="1" :value="+((head.activation_temperature ?? 341.15) - 273.15).toFixed(2)"
                           @input="event => updateSprinkler(i, { activation_temperature: Number(event.target.value) + 273.15, triggered_activation_time: null })"
                           class="w-full border border-slate-300 rounded px-1 py-0.5 text-[10px]" />
                  </label>
                  <label class="text-[9px] text-slate-600">Ambient [°C]
                    <input type="number" step="1" :value="+((head.ambient_temperature ?? 293.15) - 273.15).toFixed(2)"
                           @input="event => updateSprinkler(i, { ambient_temperature: Number(event.target.value) + 273.15, triggered_activation_time: null })"
                           class="w-full border border-slate-300 rounded px-1 py-0.5 text-[10px]" />
                  </label>
                  <label class="text-[9px] text-slate-600">Conduction C [(m/s)½]
                    <input type="number" min="0" step="0.01" :value="head.conduction_factor ?? 0"
                           @input="event => updateSprinkler(i, { conduction_factor: Number(event.target.value), triggered_activation_time: null })"
                           class="w-full border border-slate-300 rounded px-1 py-0.5 text-[10px]" />
                  </label>
                </div>
                <div class="text-[9px] text-cyan-800 leading-snug">
                  Samples local gas T/U every FireFOAM time step. Requires the bundled prepFoam RTIModel library; activation is not converted to a fixed SOI.
                </div>
              </div>
              <div v-if="head.activation_mode === 'rti_predicted'" class="rounded border border-violet-200 bg-violet-50 p-2 space-y-1.5">
                <div class="text-[9px] font-semibold text-violet-900">RTI thermal-link prediction</div>
                <div class="grid grid-cols-2 gap-1.5">
                  <label class="text-[9px] text-slate-600">RTI [(m·s)½]
                    <input type="number" min="1" step="1" :value="head.response_time_index ?? 50"
                           @input="event => updateSprinkler(i, { response_time_index: Number(event.target.value) })"
                           class="w-full border border-slate-300 rounded px-1 py-0.5 text-[10px]" />
                  </label>
                  <label class="text-[9px] text-slate-600">Activation [°C]
                    <input type="number" min="1" step="1" :value="+((head.activation_temperature ?? 341.15) - 273.15).toFixed(2)"
                           @input="event => updateSprinkler(i, { activation_temperature: Number(event.target.value) + 273.15 })"
                           class="w-full border border-slate-300 rounded px-1 py-0.5 text-[10px]" />
                  </label>
                  <label class="text-[9px] text-slate-600">Design gas T [°C]
                    <input type="number" step="5" :value="+((head.design_gas_temperature ?? 473.15) - 273.15).toFixed(2)"
                           @input="event => updateSprinkler(i, { design_gas_temperature: Number(event.target.value) + 273.15 })"
                           class="w-full border border-slate-300 rounded px-1 py-0.5 text-[10px]" />
                  </label>
                  <label class="text-[9px] text-slate-600">Design velocity [m/s]
                    <input type="number" min="0.01" step="0.1" :value="head.design_gas_velocity ?? 2"
                           @input="event => updateSprinkler(i, { design_gas_velocity: Number(event.target.value) })"
                           class="w-full border border-slate-300 rounded px-1 py-0.5 text-[10px]" />
                  </label>
                  <label class="text-[9px] text-slate-600">Conduction C [(m/s)½]
                    <input type="number" min="0" step="0.01" :value="head.conduction_factor ?? 0"
                           @input="event => updateSprinkler(i, { conduction_factor: Number(event.target.value) })"
                           class="w-full border border-slate-300 rounded px-1 py-0.5 text-[10px]" />
                  </label>
                  <label class="text-[9px] text-slate-600">Prediction horizon [s]
                    <input type="number" min="1" step="10" :value="head.prediction_horizon ?? 300"
                           @input="event => updateSprinkler(i, { prediction_horizon: Number(event.target.value) })"
                           class="w-full border border-slate-300 rounded px-1 py-0.5 text-[10px]" />
                  </label>
                </div>
                <button type="button" @click="predictSprinklerRTI(i)"
                        class="w-full rounded bg-violet-600 px-2 py-1 text-[10px] font-semibold text-white hover:bg-violet-500">
                  Predict activation from design conditions
                </button>
                <div class="text-[9px] text-violet-800 leading-snug">
                  {{ head.rti_prediction_note || 'This computes a pre-run SOI from prescribed gas conditions; it is not a closed-loop in-solver detector.' }}
                </div>
              </div>
              <div v-if="head.activation_mode === 'live_temperature'" class="rounded border border-emerald-200 bg-emerald-50 p-2 space-y-1.5">
                <div class="text-[9px] font-semibold text-emerald-900">Closed-loop thermal-link controller</div>
                <div class="grid grid-cols-2 gap-1.5">
                  <label class="text-[9px] text-slate-600">RTI [(m·s)½]
                    <input type="number" min="1" step="1" :value="head.response_time_index ?? 50"
                           @input="event => updateSprinkler(i, { response_time_index: Number(event.target.value), triggered_activation_time: null })"
                           class="w-full border border-slate-300 rounded px-1 py-0.5 text-[10px]" />
                  </label>
                  <label class="text-[9px] text-slate-600">Activation [°C]
                    <input type="number" min="1" step="1" :value="+((head.activation_temperature ?? 341.15) - 273.15).toFixed(2)"
                           @input="event => updateSprinkler(i, { activation_temperature: Number(event.target.value) + 273.15, triggered_activation_time: null })"
                           class="w-full border border-slate-300 rounded px-1 py-0.5 text-[10px]" />
                  </label>
                  <label class="text-[9px] text-slate-600">Ambient [°C]
                    <input type="number" step="1" :value="+((head.ambient_temperature ?? 293.15) - 273.15).toFixed(2)"
                           @input="event => updateSprinkler(i, { ambient_temperature: Number(event.target.value) + 273.15, triggered_activation_time: null })"
                           class="w-full border border-slate-300 rounded px-1 py-0.5 text-[10px]" />
                  </label>
                  <label class="text-[9px] text-slate-600">Conduction C [(m/s)½]
                    <input type="number" min="0" step="0.01" :value="head.conduction_factor ?? 0"
                           @input="event => updateSprinkler(i, { conduction_factor: Number(event.target.value), triggered_activation_time: null })"
                           class="w-full border border-slate-300 rounded px-1 py-0.5 text-[10px]" />
                  </label>
                </div>
                <div class="text-[9px] text-emerald-800 leading-snug">
                  fireFoam advances in {{ head.feedback_interval ?? 1 }} s segments. The controller samples local gas T/U, integrates the RTI link temperature, and starts water injection only after the link reaches its threshold. Serial runs only.
                </div>
              </div>
              <div class="text-[9px] uppercase tracking-wider text-slate-500">Droplet diameter [mm]</div>
              <label class="text-[9px] text-slate-600 flex flex-col">
                Measured Dv50 [mm] <span class="text-slate-400">(optional; seeds min/mean/max)</span>
                <input type="number" min="0.001" step="0.01"
                       :value="head.volume_median_diameter ? +(head.volume_median_diameter * 1000).toFixed(4) : ''"
                       @input="event => updateSprinkler(i, { volume_median_diameter: event.target.value === '' ? null : Number(event.target.value) / 1000 })"
                       class="bg-white border border-slate-300 rounded px-1 py-0.5 text-[10px]" />
              </label>
              <div class="grid grid-cols-3 gap-1">
                <label v-for="item in [
                  ['min', 'droplet_min_diameter'], ['mean', 'droplet_mean_diameter'], ['max', 'droplet_max_diameter']
                ]" :key="item[1]" class="text-[9px] text-slate-500">{{ item[0] }}
                  <input type="number" min="0.01" step="0.05" :value="+(sprinklerDropletValue(head, item[1]) * 1000).toFixed(4)"
                         @input="(event) => updateSprinkler(i, { [item[1]]: Number(event.target.value) / 1000 })"
                         class="w-full bg-white border border-slate-300 rounded px-1 py-0.5 text-[10px]" />
                </label>
              </div>
              <label class="text-[9px] text-slate-600 flex flex-col">
                Computational parcels / head <span class="text-slate-400">(total over injection duration)</span>
                <input type="number" min="100" max="2000000" step="100"
                       :value="head.parcels_per_injector ?? 4000"
                       @input="event => updateSprinkler(i, { parcels_per_injector: Math.round(Number(event.target.value)) })"
                       class="bg-white border border-slate-300 rounded px-1 py-0.5 text-[10px]" />
                <span class="text-[9px] text-slate-400">
                  ≈ {{ Math.round((head.parcels_per_injector ?? 4000) / Math.max(head.duration ?? 1, 1)) }} parcels/s; increase for smoother, less massive parcel coupling.
                </span>
              </label>
              <label class="text-[9px] text-slate-600 flex flex-col">Nozzle/profile provenance
                <input :value="head.profile_provenance || ''"
                       @input="event => updateSprinkler(i, { profile_provenance: event.target.value })"
                       placeholder="Paper table, manufacturer curve, PDPA measurement…"
                       class="bg-white border border-slate-300 rounded px-1 py-0.5 text-[10px]" />
              </label>
              <div class="grid grid-cols-2 gap-1">
                <label class="text-[9px] text-slate-600">parameter status
                  <select :value="head.parameter_status || 'unknown'"
                          @change="event => updateSprinkler(i, { parameter_status: event.target.value })"
                          class="w-full rounded border border-slate-300 bg-white px-1 py-0.5 text-[9px]">
                    <option value="illustrative_default">illustrative default</option>
                    <option value="user_supplied">user supplied</option>
                    <option value="source_backed">source backed</option>
                    <option value="unknown">{{ uiText('common.unknown') }}</option>
                  </select>
                </label>
                <label class="text-[9px] text-slate-600">profile id
                  <input :value="head.profile_id || ''" readonly
                         class="w-full rounded border border-slate-200 bg-slate-50 px-1 py-0.5 text-[9px] font-mono" />
                </label>
              </div>
            </div>
          </details>

          <div v-for="error in suppressionErrors" :key="error"
               class="rounded border border-rose-200 bg-rose-50 p-1.5 text-[10px] text-rose-700">⚠ {{ error }}</div>
          <button type="button" @click="addSprinkler"
                  class="w-full rounded bg-blue-600 px-2 py-1.5 text-[11px] font-semibold text-white hover:bg-blue-500">
            + Add sprinkler head
          </button>
          <p class="text-[10px] text-slate-500 leading-snug">
            The Geometry overlay shows the head and cone; it does not alter the solid CAD or mesh. The solver writes physical water parcels at Run time.
          </p>
        </template>
      </div>

      <RunControlFields v-else-if="selected === 'solver_controlDict' && workflow.configurationDraft" :workflow="workflow" :editor="configurationEditor" @open-source="emit('open-source',$event)" />
      <NativeNumericsProperties v-else-if="nativeNumericsName" :name="nativeNumericsName" :context="selected" :values="nativeNumericsValues"
        :warnings="sourceWarnings[nativeNumericsName]" :state="sourceApplyState" :external-source-conflict="externalSourceConflict"
        @update="({ key, value }) => nativeNumericsValues[key] = value"
        @apply="applyPropertiesToSource(nativeNumericsName, nativeNumericsValues)" @open-source="emit('open-source', $event)" />

      <!-- ========== RUN / EXECUTION ========== -->
      <div v-else-if="selected === 'run_execution' && ventola" class="space-y-2">
        <PropertyNotice>{{ tr('Ventola supports mesh checks only. Review physics and native inputs separately before any solve.', 'Ventola 仅支持网格生成与检查。求解前需要另行核对物理条件和原生输入。') }}</PropertyNotice>
        <button class="text-blue-700" @click="emit('select','mesh_overview')">{{ tr('Review mesh','核对网格') }}</button>
      </div>
      <ChtVerification v-else-if="selected === 'run_execution' && thermalTeaching" :case-path="workflow.geometry?.case_path" :draft-dirty="thermalBlocked" />
      <div v-else-if="selected === 'run_execution' && sessionEvidence.channel_verification" class="space-y-2">
        <RunControlFields :workflow="workflow" :editor="configurationEditor" @open-source="emit('open-source', $event)" />
        <ChannelVerificationPanel :case-path="workflow.geometry?.case_path" :revision="reviewSaved?.revision"
          :blocked="!!session?.draft?.dirty || !!configurationEditor?.stepDirty || !!externalSourceConflict"
          @environment="emit('channel-environment')" @prepare="configurationEditor?.open('preparation')" @case-evidence="emit('case-evidence', $event)" />
      </div>
      <NativeStartupPanel v-else-if="selected === 'run_execution' && sessionEvidence.native_startup_eligible" :case-path="workflow.geometry?.case_path" :blocked="!!session?.draft?.dirty" @case-evidence="emit('case-evidence',$event)" />
      <RunExecutionPanel v-else-if="selected === 'run_execution'" :workflow="workflow" :busy="polling" :busy-kind="jobKind" :can-run="!!workflow.geometry && suppressionErrors.length === 0"
        :validation="caseValidation" :job="job" :errors="suppressionErrors" @update="emit('update', $event)" @prepare="prepareAndValidate" @run="runSolver" @logs="emit('open-log')">
        <template #summary><div class="text-[11px] font-mono text-slate-900">{{ workflow.solverConfig?.application || 'No solver selected' }}</div></template>
        <template #controls><RunControlFields :workflow="workflow" :editor="configurationEditor" @open-source="emit('open-source',$event)" /></template>
        <template #advanced>
          <template v-if="!workflow.configurationDraft">
            <label class="inline-flex items-center gap-1.5 text-[11px] text-slate-700"><input type="checkbox" v-model="bootstrapTemplate" /> Bootstrap tutorial (first run only)</label>
          <details class="rounded border border-slate-200 bg-white p-2">
            <summary class="cursor-pointer text-[10px] font-semibold uppercase tracking-widest text-slate-700">
              Source-backed Benchmark seed
            </summary>
            <div class="mt-2 space-y-1.5">
              <select v-model="benchmarkSeedId" class="w-full rounded border border-violet-300 bg-white px-1.5 py-1 text-[10px]">
                <option value="">select a registered seed…</option>
                <option v-for="seed in benchmarkSeeds" :key="seed" :value="seed">{{ seed }}</option>
              </select>
              <label v-if="benchmarkSeedId === 'mccaffrey_buoyant_plume'" class="block text-[9px] text-slate-600">HRR variant [kW]
                <input v-model.number="benchmarkSeedSelections.hrr_kw" type="number" step="0.1" class="w-full rounded border border-slate-300 bg-white px-1 py-0.5 font-mono text-[10px]" />
              </label>
              <label v-if="benchmarkSeedId === 'pmma_solid_pyrolysis'" class="block text-[9px] text-slate-600">External flux [kW/m²]
                <input v-model.number="benchmarkSeedSelections.external_flux_kw_m2" type="number" step="1" class="w-full rounded border border-slate-300 bg-white px-1 py-0.5 font-mono text-[10px]" />
              </label>
              <label v-if="benchmarkSeedId === 'fm_datacenter_smoke_transport'" class="block text-[9px] text-slate-600">Flow variant [ACH]
                <select v-model.number="benchmarkSeedSelections.flow_ach" class="w-full rounded border border-slate-300 bg-white px-1 py-0.5 text-[10px]"><option :value="78">78</option><option :value="265">265</option></select>
              </label>
              <label v-if="benchmarkSeedId === 'fm_global_rack_storage_suppression'" class="block text-[9px] text-slate-600">Rack tiers
                <select v-model.number="benchmarkSeedSelections.rack_tiers" class="w-full rounded border border-slate-300 bg-white px-1 py-0.5 text-[10px]"><option :value="3">3</option><option :value="5">5</option></select>
              </label>
              <label v-if="['mccaffrey_buoyant_plume','steckler_compartment_fire','iso_9705_room_corner_fire','nist_parallel_panel_flame_spread'].includes(benchmarkSeedId)" class="block text-[9px] text-slate-600">Explicit burner patch override (optional)
                <select v-model="benchmarkSeedPatchOverrides.burner" class="w-full rounded border border-slate-300 bg-white px-1 py-0.5 text-[10px]">
                  <option value="">use exact registered patch name</option>
                  <option v-for="patch in filmPatchCandidates" :key="patch" :value="patch">{{ patch }}</option>
                </select>
              </label>
              <label v-if="benchmarkSeedId === 'fm_datacenter_smoke_transport'" class="block text-[9px] text-slate-600">Explicit fan patch
                <select v-model="benchmarkSeedPatchOverrides.fan" class="w-full rounded border border-slate-300 bg-white px-1 py-0.5 text-[10px]">
                  <option value="">required before forced-flow mapping</option>
                  <option v-for="patch in filmPatchCandidates" :key="patch" :value="patch">{{ patch }}</option>
                </select>
              </label>
              <button type="button" :disabled="benchmarkSeedBusy || !benchmarkSeedId" @click="importBenchmarkSeed"
                      class="w-full rounded bg-violet-600 px-2 py-1 text-[10px] font-semibold text-white hover:bg-violet-500 disabled:opacity-50">
                {{ benchmarkSeedBusy ? 'Auditing source & importing…' : 'Import into editable workflow' }}
              </button>
              <div v-if="benchmarkSeedMessage" class="text-[9px] text-slate-700">{{ benchmarkSeedMessage }}</div>
              <div v-if="benchmarkSeedResult?.blockers?.length" class="max-h-24 overflow-y-auto rounded border border-amber-200 bg-amber-50 p-1 text-[9px] text-amber-800">
                <div v-for="blocker in benchmarkSeedResult.blockers" :key="blocker">⚠ {{ blocker }}</div>
              </div>
              <p class="text-[9px] leading-snug text-slate-500">Only values with repository provenance are mapped. Missing chemistry, vent histories, nozzle data or topology remain blockers.</p>
            </div>
          </details>
          <details class="rounded border border-slate-200 bg-white p-2">
            <summary class="cursor-pointer text-[10px] font-semibold uppercase tracking-widest text-slate-700">
              Forced airflow & porous losses
            </summary>
            <div class="mt-2 space-y-2">
              <div v-if="!(props.workflow.airflow?.forced_boundaries || []).length"
                   class="text-[10px] text-slate-500">
                No forced-flow patch. Natural/open boundaries remain unchanged.
              </div>
              <div v-for="(flow, index) in (props.workflow.airflow?.forced_boundaries || [])"
                   :key="flow.name" class="rounded border border-sky-200 bg-white p-1.5 space-y-1">
                <div class="grid grid-cols-3 gap-1">
                  <input :value="flow.name" @input="event => updateForcedFlow(index, { name: event.target.value })"
                         class="rounded border border-slate-300 px-1 py-0.5 text-[10px] font-mono" />
                  <select :value="flow.patch_name" @change="event => updateForcedFlow(index, { patch_name: event.target.value })"
                          class="rounded border border-slate-300 px-1 py-0.5 text-[10px]">
                    <option value="">select patch…</option>
                    <option v-for="patch in (props.workflow.geometry?.patches || [])" :key="patch" :value="patch">{{ patch }}</option>
                  </select>
                  <select :value="flow.role" @change="event => updateForcedFlow(index, { role: event.target.value, temperature: event.target.value === 'outlet' ? null : (flow.temperature ?? 293.15), mass_fractions: event.target.value === 'outlet' ? {} : (flow.mass_fractions || {}) })"
                          class="rounded border border-slate-300 px-1 py-0.5 text-[10px]">
                    <option value="inlet">inlet</option><option value="outlet">outlet</option>
                  </select>
                </div>
                <div class="grid grid-cols-2 gap-1">
                  <label class="text-[9px] text-slate-500">volume flow [m³/s]
                    <input type="number" min="0" step="0.01" :value="flow.volume_flow_rate"
                           @input="event => updateForcedFlow(index, { volume_flow_rate: Number(event.target.value) })"
                           class="w-full rounded border border-slate-300 px-1 py-0.5 text-[10px] font-mono" />
                  </label>
                  <label class="text-[9px] text-slate-500">temperature [K]
                    <input type="number" min="200" step="1" :disabled="flow.role === 'outlet'" :value="flow.temperature ?? ''"
                           @input="event => updateForcedFlow(index, { temperature: event.target.value === '' ? null : Number(event.target.value) })"
                           class="w-full rounded border border-slate-300 px-1 py-0.5 text-[10px] font-mono disabled:opacity-40" />
                  </label>
                </div>
                <input :value="flow.provenance" @input="event => updateForcedFlow(index, { provenance: event.target.value })"
                       placeholder="required source / report / measurement"
                       class="w-full rounded border border-slate-300 px-1 py-0.5 text-[10px]" />
                <button type="button" @click="removeForcedFlow(index)" class="text-[9px] text-rose-600 hover:underline">remove flow</button>
              </div>
              <button type="button" @click="addForcedFlow"
                      class="w-full rounded border border-sky-300 bg-white px-2 py-1 text-[10px] font-semibold text-slate-700 hover:bg-sky-100">
                + Add forced-flow patch
              </button>

              <div v-for="(zone, index) in (props.workflow.airflow?.porous_cell_zones || [])"
                   :key="zone.name" class="rounded border border-amber-200 bg-amber-50 p-1.5 space-y-1">
                <div class="grid grid-cols-2 gap-1">
                  <input :value="zone.name" @input="event => updatePorousZone(index, { name: event.target.value })"
                         class="rounded border border-slate-300 px-1 py-0.5 text-[10px] font-mono" />
                  <input :value="zone.cell_zone" @input="event => updatePorousZone(index, { cell_zone: event.target.value })"
                         placeholder="existing fluid cellZone"
                         class="rounded border border-slate-300 px-1 py-0.5 text-[10px] font-mono" />
                </div>
                <div class="text-[9px] text-slate-500">Darcy d [1/m²]</div>
                <div class="grid grid-cols-3 gap-1">
                  <input v-for="(_, axis) in zone.darcy" :key="`d-${index}-${axis}`" type="number" min="0" step="any"
                         :value="zone.darcy[axis]"
                         @input="event => { const value = [...zone.darcy]; value[axis] = Number(event.target.value); updatePorousZone(index, { darcy: value }) }"
                         class="rounded border border-slate-300 px-1 py-0.5 text-[10px] font-mono" />
                </div>
                <div class="text-[9px] text-slate-500">Forchheimer f [1/m]</div>
                <div class="grid grid-cols-3 gap-1">
                  <input v-for="(_, axis) in zone.forchheimer" :key="`f-${index}-${axis}`" type="number" min="0" step="any"
                         :value="zone.forchheimer[axis]"
                         @input="event => { const value = [...zone.forchheimer]; value[axis] = Number(event.target.value); updatePorousZone(index, { forchheimer: value }) }"
                         class="rounded border border-slate-300 px-1 py-0.5 text-[10px] font-mono" />
                </div>
                <input :value="zone.provenance" @input="event => updatePorousZone(index, { provenance: event.target.value })"
                       placeholder="required pressure-loss source / correlation"
                       class="w-full rounded border border-slate-300 px-1 py-0.5 text-[10px]" />
                <button type="button" @click="removePorousZone(index)" class="text-[9px] text-rose-600 hover:underline">remove porous zone</button>
              </div>
              <button type="button" @click="addPorousZone"
                      class="w-full rounded border border-amber-300 bg-white px-2 py-1 text-[10px] font-semibold text-amber-800 hover:bg-amber-100">
                + Add sourced porous cellZone
              </button>
              <p class="text-[9px] leading-snug text-slate-500">
                Porous loss applies only to an existing fluid cellZone. Zero/default coefficients are intentionally rejected; record the source before Prepare.
              </p>
            </div>
          </details>
          </template>
        </template>
      </RunExecutionPanel>

      <!-- ========== MONITOR › OVERVIEW ========== -->
      <SavedMonitorDetails v-else-if="savedMonitor" :monitor="savedMonitor"
        :native-status="sessionEvidence?.native_trial?.monitors || null"
        :mesh-patches="sessionEvidence?.mesh_boundary_patches || []" />
      <div v-else-if="selected === 'monitor_overview'" class="space-y-2">
        <div v-if="!props.workflow.geometry" class="text-slate-500">Generate geometry first.</div>
        <template v-else>
          <div class="grid grid-cols-3 gap-2 text-center text-xs">
            <div class="p-2 bg-gray-50 rounded border border-slate-200">
              <div class="text-[9px] uppercase text-slate-500 tracking-widest">{{ uiText('results.crossSections') }}</div>
              <div class="text-blue-700 text-lg font-semibold">{{ props.workflow.monitors?.cross_sections?.length ?? 0 }}</div>
            </div>
            <div class="p-2 bg-gray-50 rounded border border-slate-200">
              <div class="text-[9px] uppercase text-slate-500 tracking-widest">{{ uiText('results.patchMonitors') }}</div>
              <div class="text-blue-700 text-lg font-semibold">{{ props.workflow.monitors?.patch_monitors?.length ?? 0 }}</div>
            </div>
            <div class="p-2 bg-gray-50 rounded border border-slate-200">
              <div class="text-[9px] uppercase text-slate-500 tracking-widest">{{ uiText('results.probes') }}</div>
              <div class="text-blue-700 text-lg font-semibold">{{ props.workflow.monitors?.probes?.length ?? 0 }}</div>
            </div>
            <div class="p-2 bg-gray-50 rounded border border-slate-200">
              <div class="text-[9px] uppercase text-slate-500 tracking-widest">Volume</div>
              <div class="text-blue-700 text-lg font-semibold">{{ props.workflow.monitors?.volume_monitors?.length ?? 0 }}</div>
            </div>
            <div class="p-2 bg-gray-50 rounded border border-slate-200">
              <div class="text-[9px] uppercase text-slate-500 tracking-widest">Cloud</div>
              <div class="text-blue-700 text-lg font-semibold">{{ props.workflow.monitors?.cloud_monitors?.length ?? 0 }}</div>
            </div>
          </div>
          <button
            :disabled="monitorsApplying"
            @click="applyMonitorsToCase"
            class="w-full px-3 py-1.5 rounded bg-emerald-600 text-white text-xs font-semibold hover:bg-emerald-500 disabled:opacity-50"
          >
            {{ monitorsApplying ? 'Writing…' : 'Apply to controlDict' }}
          </button>
          <div class="grid grid-cols-2 gap-2">
            <button
              :disabled="monitorCollecting"
              @click="collectMonitorResults"
              class="px-3 py-1.5 rounded border border-blue-300 bg-blue-50 text-blue-700 text-xs font-semibold hover:bg-blue-100 disabled:opacity-50"
            >
              {{ monitorCollecting ? 'Collecting…' : 'Collect monitor data' }}
            </button>
            <button
              @click="downloadMonitorResults"
              class="px-3 py-1.5 rounded border border-slate-300 bg-white text-slate-700 text-xs font-semibold hover:border-blue-400"
            >
              Export CSV + JSON
            </button>
          </div>
          <div v-if="monitorsMessage" class="text-[10px] text-slate-600">{{ monitorsMessage }}</div>
          <div v-if="monitorResults?.datasets?.length" class="rounded border border-slate-200 divide-y divide-slate-100">
            <div v-for="dataset in monitorResults.datasets" :key="dataset.name" class="p-1.5">
              <div class="font-mono text-[10px] text-slate-800">{{ dataset.name }}</div>
              <div class="text-[9px] text-slate-500">{{ dataset.rows }} rows · {{ dataset.columns.join(', ') }}</div>
            </div>
          </div>
          <div class="text-[10px] text-slate-500 leading-snug">
            "Apply" writes a <span class="font-mono">functions {...}</span> block (between visioncfd markers) into <span class="font-mono">system/controlDict</span>.
            Running the solver also applies automatically — no separate click needed.
          </div>
        </template>
      </div>

      <!-- ========== MONITOR › CROSS-SECTIONS ========== -->
      <div v-else-if="selected === 'monitor_xsections'" class="space-y-2">
        <div v-if="props.workflow.monitors?.cross_sections?.length" class="divide-y divide-slate-200 border border-slate-200 rounded">
          <div v-for="(cs, i) in props.workflow.monitors.cross_sections" :key="cs.name" class="p-2 space-y-0.5">
            <div class="flex items-center gap-2">
              <span class="font-mono text-slate-900">{{ cs.name }}</span>
              <button @click="removeXs(i)" class="ml-auto text-[10px] text-rose-600 hover:underline">remove</button>
            </div>
            <div class="text-[10px] font-mono text-slate-600">
              origin ({{ cs.origin.map(v => v.toFixed(2)).join(', ') }}) ⟂ ({{ cs.normal.map(v => v.toFixed(2)).join(', ') }}) · {{ cs.fields.join(' ') }}
            </div>
          </div>
        </div>
        <div class="p-2 bg-gray-50 border border-slate-200 rounded space-y-1.5">
          <div class="text-[9px] uppercase tracking-widest text-slate-500">Add cross-section</div>
          <input v-model="newXs.name" placeholder="name (e.g. mid_y)"
            class="w-full bg-white border border-slate-300 rounded px-1.5 py-0.5 text-xs text-slate-900" />
          <div class="grid grid-cols-3 gap-1">
            <input v-model.number="newXs.origin[0]" type="number" step="0.1" placeholder="x" class="bg-white border border-slate-300 rounded px-1 py-0.5 text-xs" />
            <input v-model.number="newXs.origin[1]" type="number" step="0.1" placeholder="y" class="bg-white border border-slate-300 rounded px-1 py-0.5 text-xs" />
            <input v-model.number="newXs.origin[2]" type="number" step="0.1" placeholder="z" class="bg-white border border-slate-300 rounded px-1 py-0.5 text-xs" />
          </div>
          <div class="grid grid-cols-3 gap-1">
            <input v-model.number="newXs.normal[0]" type="number" step="0.1" placeholder="nx" class="bg-white border border-slate-300 rounded px-1 py-0.5 text-xs" />
            <input v-model.number="newXs.normal[1]" type="number" step="0.1" placeholder="ny" class="bg-white border border-slate-300 rounded px-1 py-0.5 text-xs" />
            <input v-model.number="newXs.normal[2]" type="number" step="0.1" placeholder="nz" class="bg-white border border-slate-300 rounded px-1 py-0.5 text-xs" />
          </div>
          <input v-model="newXs.fields" placeholder="fields (space-separated: T U p_rgh)"
            class="w-full bg-white border border-slate-300 rounded px-1.5 py-0.5 text-xs text-slate-900" />
          <button @click="addXs" class="w-full px-3 py-1 rounded bg-blue-600 text-white text-xs font-semibold hover:bg-blue-500">Add</button>
        </div>
      </div>

      <!-- ========== MONITOR › PATCH MONITORS ========== -->
      <div v-else-if="selected === 'monitor_patches'" class="space-y-2">
        <div v-if="props.workflow.monitors?.patch_monitors?.length" class="divide-y divide-slate-200 border border-slate-200 rounded">
          <div v-for="(pm, i) in props.workflow.monitors.patch_monitors" :key="pm.name" class="p-2 space-y-0.5">
            <div class="flex items-center gap-2">
              <span class="font-mono text-slate-900">{{ pm.name }}</span>
              <button @click="removePm(i)" class="ml-auto text-[10px] text-rose-600 hover:underline">remove</button>
            </div>
            <div class="text-[10px] font-mono text-slate-600">
              {{ pm.patch }} · {{ pm.operation }} · {{ pm.fields.join(' ') }}
            </div>
          </div>
        </div>
        <div class="p-2 bg-gray-50 border border-slate-200 rounded space-y-1.5">
          <div class="text-[9px] uppercase tracking-widest text-slate-500">Add patch monitor</div>
          <input v-model="newPm.name" placeholder="name (e.g. atm_T_avg)"
            class="w-full bg-white border border-slate-300 rounded px-1.5 py-0.5 text-xs text-slate-900" />
          <select v-model="newPm.patch"
            class="w-full bg-white border border-slate-300 rounded px-1.5 py-0.5 text-xs text-slate-900">
            <option value="" disabled>select patch…</option>
            <option v-for="p in props.workflow.geometry?.patches ?? []" :key="p" :value="p">{{ p }}</option>
          </select>
          <select v-model="newPm.operation"
            class="w-full bg-white border border-slate-300 rounded px-1.5 py-0.5 text-xs text-slate-900">
            <option>average</option><option>sum</option><option>min</option><option>max</option>
            <option>areaIntegrate</option><option>volumetricFlowRate</option>
          </select>
          <input v-model="newPm.fields" placeholder="fields (e.g. T or U)"
            class="w-full bg-white border border-slate-300 rounded px-1.5 py-0.5 text-xs text-slate-900" />
          <button @click="addPm" class="w-full px-3 py-1 rounded bg-blue-600 text-white text-xs font-semibold hover:bg-blue-500">Add</button>
        </div>
      </div>

      <!-- ========== MONITOR › PROBES ========== -->
      <div v-else-if="selected === 'monitor_probes'" class="space-y-2">
        <div v-if="props.workflow.monitors?.probes?.length" class="divide-y divide-slate-200 border border-slate-200 rounded">
          <div v-for="(p, i) in props.workflow.monitors.probes" :key="p.name" class="p-2 space-y-0.5">
            <div class="flex items-center gap-2">
              <span class="font-mono text-slate-900">{{ p.name }}</span>
              <span v-if="probeValidation?.probes?.[i]?.valid === true" class="text-[9px] font-semibold text-emerald-600">fluid cell ✓</span>
              <span v-else-if="probeValidation?.probes?.[i]?.valid === false" class="text-[9px] font-semibold text-rose-600">outside mesh</span>
              <button @click="removeProbe(i)" class="ml-auto text-[10px] text-rose-600 hover:underline">remove</button>
            </div>
            <div class="text-[10px] font-mono text-slate-600">
              ({{ p.position.map(v => v.toFixed(2)).join(', ') }}) · {{ p.fields.join(' ') }}
            </div>
            <div v-if="probeValidation?.probes?.[i]?.nearest_cell" class="rounded border border-amber-200 bg-amber-50 p-1 text-[9px] text-amber-800">
              Nearest fluid-cell centre:
              <span class="font-mono">({{ probeValidation.probes[i].nearest_cell.position.map(v => Number(v).toPrecision(6)).join(', ') }})</span>
              · Δ={{ Number(probeValidation.probes[i].nearest_cell.distance).toPrecision(4) }} m
              <button type="button" @click="snapProbeToSuggestedCell(i)" class="ml-1 font-semibold underline">snap here</button>
            </div>
          </div>
        </div>
        <button v-if="props.workflow.monitors?.probes?.length" type="button"
                :disabled="probeValidationBusy" @click="validateProbeLocations"
                class="w-full rounded border border-emerald-300 bg-emerald-50 px-2 py-1 text-[10px] font-semibold text-emerald-700 hover:bg-emerald-100 disabled:opacity-50">
          {{ probeValidationBusy ? 'Mapping probes to mesh…' : 'Validate probes against fluid mesh' }}
        </button>
        <div class="rounded border border-blue-200 bg-blue-50 p-1.5 text-[9px] text-blue-800">
          Applying monitors refuses points outside the reconstructed fluid mesh. Snapping is explicit so experimental coordinates are never changed silently.
        </div>
        <div class="p-2 bg-gray-50 border border-slate-200 rounded space-y-1.5">
          <div class="text-[9px] uppercase tracking-widest text-slate-500">Add probe</div>
          <input v-model="newProbe.name" placeholder="name (e.g. centre_T)"
            class="w-full bg-white border border-slate-300 rounded px-1.5 py-0.5 text-xs text-slate-900" />
          <div class="grid grid-cols-3 gap-1">
            <input v-model.number="newProbe.position[0]" type="number" step="0.1" placeholder="x" class="bg-white border border-slate-300 rounded px-1 py-0.5 text-xs" />
            <input v-model.number="newProbe.position[1]" type="number" step="0.1" placeholder="y" class="bg-white border border-slate-300 rounded px-1 py-0.5 text-xs" />
            <input v-model.number="newProbe.position[2]" type="number" step="0.1" placeholder="z" class="bg-white border border-slate-300 rounded px-1 py-0.5 text-xs" />
          </div>
          <input v-model="newProbe.fields" placeholder="fields (e.g. T U)"
            class="w-full bg-white border border-slate-300 rounded px-1.5 py-0.5 text-xs text-slate-900" />
          <button @click="addProbe" class="w-full px-3 py-1 rounded bg-blue-600 text-white text-xs font-semibold hover:bg-blue-500">Add</button>
        </div>
      </div>

      <!-- ========== MONITOR › VOLUME INTEGRALS ========== -->
      <div v-else-if="selected === 'monitor_volumes'" class="space-y-2">
        <div class="rounded border border-violet-200 bg-violet-50 p-2 space-y-1.5">
          <div class="text-[9px] uppercase tracking-widest text-violet-700">Derived solver field</div>
          <div v-for="(field, i) in (props.workflow.monitors?.derived_fields || [])" :key="field.name" class="flex items-center gap-2 text-[10px]">
            <span class="font-mono font-semibold">{{ field.name }}</span>
            <span class="min-w-0 flex-1 truncate font-mono text-slate-500">{{ field.expression }}</span>
            <button @click="removeDerivedField(i)" class="text-rose-600">remove</button>
          </div>
          <div class="grid grid-cols-2 gap-1">
            <input v-model="newDerived.name" placeholder="O2_dry" class="rounded border border-violet-200 bg-white px-1 py-0.5 text-xs font-mono" />
            <input v-model="newDerived.expression" placeholder="O2/(1-H2O)" class="rounded border border-violet-200 bg-white px-1 py-0.5 text-xs font-mono" />
          </div>
          <button @click="addDerivedField" class="w-full rounded border border-violet-300 bg-white px-2 py-1 text-[10px] font-semibold text-violet-700 hover:bg-violet-100">
            Add derived field
          </button>

        </div>
        <div v-if="props.workflow.monitors?.volume_monitors?.length" class="divide-y divide-slate-200 border border-slate-200 rounded">
          <div v-for="(vm, i) in props.workflow.monitors.volume_monitors" :key="vm.name" class="p-2 space-y-0.5">
            <div class="flex items-center gap-2">
              <span class="font-mono text-slate-900">{{ vm.name }}</span>
              <button @click="removeVm(i)" class="ml-auto text-[10px] text-rose-600 hover:underline">remove</button>
            </div>
            <div class="text-[10px] font-mono text-slate-600">
              {{ vm.operation }} · {{ vm.fields.join(' ') }} · {{ vm.region_type }}{{ vm.region_name ? `:${vm.region_name}` : '' }}{{ vm.weight_field ? ` · weight=${vm.weight_field}` : '' }}
            </div>
          </div>
        </div>
        <div class="p-2 bg-gray-50 border border-slate-200 rounded space-y-1.5">
          <div class="text-[9px] uppercase tracking-widest text-slate-500">Add volume monitor</div>
          <input v-model="newVm.name" placeholder="name (e.g. total_HRR)"
            class="w-full bg-white border border-slate-300 rounded px-1.5 py-0.5 text-xs text-slate-900" />
          <div class="grid grid-cols-2 gap-1">
            <select v-model="newVm.operation" class="bg-white border border-slate-300 rounded px-1 py-0.5 text-xs">
              <option value="volIntegrate">volIntegrate</option>
              <option value="weightedVolIntegrate">weightedVolIntegrate</option>
              <option value="volAverage">volAverage</option>
              <option value="sum">sum</option><option value="average">average</option>
              <option value="min">min</option><option value="max">max</option>
            </select>
            <input v-model="newVm.fields" placeholder="Qdot O2 H2O"
              class="bg-white border border-slate-300 rounded px-1 py-0.5 text-xs" />
          </div>
          <input v-if="newVm.operation === 'weightedVolIntegrate'" v-model="newVm.weight_field"
            placeholder="weight field (e.g. rho)"
            class="w-full bg-white border border-slate-300 rounded px-1.5 py-0.5 text-xs text-slate-900" />
          <div class="grid grid-cols-2 gap-1">
            <select v-model="newVm.region_type" class="bg-white border border-slate-300 rounded px-1 py-0.5 text-xs">
              <option value="all">all cells</option><option value="cellZone">cellZone</option><option value="box">box → cellZone</option>
            </select>
            <input v-model="newVm.region_name" :disabled="newVm.region_type !== 'cellZone'" placeholder="cellZone name"
              class="bg-white border border-slate-300 rounded px-1 py-0.5 text-xs disabled:opacity-40" />
          </div>
          <div v-if="newVm.region_type === 'box'" class="space-y-1">
            <div class="grid grid-cols-3 gap-1">
              <input v-for="(_, axis) in newVm.box_min" :key="`vm-min-${axis}`" v-model.number="newVm.box_min[axis]" type="number" step="0.1"
                     :placeholder="`min ${['x','y','z'][axis]}`" class="bg-white border border-slate-300 rounded px-1 py-0.5 text-xs" />
            </div>
            <div class="grid grid-cols-3 gap-1">
              <input v-for="(_, axis) in newVm.box_max" :key="`vm-max-${axis}`" v-model.number="newVm.box_max[axis]" type="number" step="0.1"
                     :placeholder="`max ${['x','y','z'][axis]}`" class="bg-white border border-slate-300 rounded px-1 py-0.5 text-xs" />
            </div>
          </div>
          <button @click="addVm" class="w-full px-3 py-1 rounded bg-blue-600 text-white text-xs font-semibold hover:bg-blue-500">Add</button>

        </div>
      </div>

      <!-- ========== MONITOR › PARTICLE CLOUDS ========== -->
      <div v-else-if="selected === 'monitor_clouds'" class="space-y-2">
        <div v-if="props.workflow.monitors?.cloud_monitors?.length" class="divide-y divide-slate-200 border border-slate-200 rounded">
          <div v-for="(cm, i) in props.workflow.monitors.cloud_monitors" :key="cm.name" class="p-2 flex items-center gap-2">
            <span class="font-mono text-slate-900">{{ cm.name }}</span>
            <span class="text-[10px] text-slate-500">{{ cm.cloud }}</span>
            <button @click="removeCm(i)" class="ml-auto text-[10px] text-rose-600 hover:underline">remove</button>
          </div>
        </div>
        <div class="p-2 bg-gray-50 border border-slate-200 rounded space-y-1.5">
          <div class="text-[9px] uppercase tracking-widest text-slate-500">Add particle-cloud inventory</div>
          <input v-model="newCm.name" placeholder="water_inventory" class="w-full bg-white border border-slate-300 rounded px-1.5 py-0.5 text-xs" />
          <input v-model="newCm.cloud" placeholder="reactingCloud1" class="w-full bg-white border border-slate-300 rounded px-1.5 py-0.5 text-xs font-mono" />
          <button @click="addCm" class="w-full px-3 py-1 rounded bg-blue-600 text-white text-xs font-semibold hover:bg-blue-500">Add</button>
        </div>
      </div>

      <!-- ========== MONITOR › ISO-SURFACES ========== -->
      <div v-else-if="selected === 'monitor_isos'" class="space-y-2">
        <div v-if="props.workflow.monitors?.iso_surfaces?.length" class="divide-y divide-slate-200 border border-slate-200 rounded">
          <div v-for="(iso, i) in props.workflow.monitors.iso_surfaces" :key="iso.name" class="p-2 space-y-0.5">
            <div class="flex items-center gap-2">
              <span class="font-mono text-slate-900">{{ iso.name }}</span>
              <button @click="removeIso(i)" class="ml-auto text-[10px] text-rose-600 hover:underline">remove</button>
            </div>
            <div class="text-[10px] font-mono text-slate-600">
              {{ iso.iso_field }} = {{ iso.iso_value }} · sample {{ iso.fields.join(' ') }}
            </div>
          </div>
        </div>
        <div class="p-2 bg-gray-50 border border-slate-200 rounded space-y-1.5">
          <div class="text-[9px] uppercase tracking-widest text-slate-500">Add iso-surface</div>
          <input v-model="newIso.name" placeholder="name (e.g. iso_T_600)"
            class="w-full bg-white border border-slate-300 rounded px-1.5 py-0.5 text-xs text-slate-900" />
          <div class="grid grid-cols-2 gap-1">
            <input v-model="newIso.iso_field" placeholder="field (T)" class="bg-white border border-slate-300 rounded px-1 py-0.5 text-xs" />
            <input v-model.number="newIso.iso_value" type="number" step="any" placeholder="value" class="bg-white border border-slate-300 rounded px-1 py-0.5 text-xs" />
          </div>
          <input v-model="newIso.fields" placeholder="extra fields to sample (T U)"
            class="w-full bg-white border border-slate-300 rounded px-1.5 py-0.5 text-xs text-slate-900" />
          <button @click="addIso" class="w-full px-3 py-1 rounded bg-blue-600 text-white text-xs font-semibold hover:bg-blue-500">Add</button>

        </div>
      </div>

      <!-- ========== MONITOR › VOLUME SNAPSHOTS ========== -->
      <div v-else-if="selected === 'monitor_snapshots'" data-workflow-selection class="space-y-2">
        <label class="flex items-center gap-2 p-2 bg-gray-50 border border-slate-200 rounded cursor-pointer">
          <input type="checkbox"
                 :checked="props.workflow.snapshots?.enabled ?? false"
                 @change="(e) => emit('update', { snapshots: { ...(props.workflow.snapshots || { interval: 100 }), enabled: e.target.checked } })" />
          <span class="text-xs font-semibold text-slate-800">Save full 3D snapshot every N time-steps</span>
        </label>

        <div class="p-2 bg-gray-50 border border-slate-200 rounded space-y-1.5">
          <div class="text-[9px] uppercase tracking-widest text-slate-500">Interval (time-steps)</div>
          <input aria-label="Snapshot interval (time-steps)" type="number" min="1" step="1"
                 :value="props.workflow.snapshots ? props.workflow.snapshots.interval : 100"
                 @input="(e) => emit('update', { snapshots: { ...(props.workflow.snapshots || { enabled: true }), interval: e.target.value === '' ? null : Number(e.target.value) } })"
                 class="w-full bg-white border border-slate-300 rounded px-1.5 py-0.5 text-xs text-slate-900 font-mono" />
          <p v-if="props.workflow.configurationDraft" class="text-[10px] text-slate-500">Save records the cadence; reviewed preparation updates native files.</p>
          <p v-else class="text-[10px] text-slate-500">Enabled cadence applies at Run/Prepare/Resume.</p>
        </div>
        <details class="text-[10px] text-slate-500 leading-snug">
          <summary>Output details</summary>
          <p>Full native 3D fields in Case time directories; separate from screenshots and monitor sampling.</p>
          <p v-if="props.workflow.configurationDraft">Supported profiles: pimpleFoam v2206 and buoyantPimpleFoam v2206. Disabling retains the saved time-based interval and leaves native files unchanged until reviewed preparation.</p>
          <p v-else>Disabled scheduling keeps the controlDict form cadence. Variable time steps change the spacing of output times.</p>
        </details>

        <p v-if="!Number.isSafeInteger(props.workflow.snapshots?.interval) || props.workflow.snapshots.interval <= 0" class="text-xs text-amber-700">Enter a positive whole number of time-steps.</p>
        <div v-if="!props.workflow.configurationDraft && !cd.adjust_time_step && props.workflow.snapshots?.enabled && Number.isSafeInteger(props.workflow.snapshots.interval) && props.workflow.snapshots.interval > 0" class="p-2 bg-emerald-50 border border-emerald-200 rounded text-[11px] space-y-0.5">
          <div class="text-emerald-800 font-semibold">Estimate</div>
          <div class="text-slate-700">
            With <span class="font-mono">deltaT={{ cd.delta_t }}</span> ·
            <span class="font-mono">endTime={{ cd.end_time }}</span> ·
            <span class="font-mono">interval={{ props.workflow.snapshots.interval }}</span>:
          </div>
          <div class="text-slate-900 font-mono text-[11px]">
            ≈ {{ Math.max(1, Math.floor(cd.end_time / cd.delta_t / props.workflow.snapshots.interval)) }} snapshots
            over {{ cd.end_time }}s simulated time
            (Δt between snapshots ≈ {{ (cd.delta_t * props.workflow.snapshots.interval).toFixed(3) }}s)
          </div>
        </div>

      </div>

      <!-- ========== MONITOR › FROM ANNOTATION ========== -->
      <div v-else-if="selected === 'monitor_annotate'" class="space-y-2 text-slate-700 leading-relaxed"><span>{{ uiText('project.helpMonitorAnnotation') }}</span></div>

      <!-- ========== SOLVER › LOG ========== -->
      <div v-else-if="selected === 'solver_log'" class="space-y-2">
        <div v-if="!job" class="space-y-2">
          <div class="text-slate-500 text-[11px]">No solver job in memory.</div>
          <button v-if="props.workflow.geometry?.case_path"
                  @click="reattachToCase" :disabled="reattaching"
                  class="w-full px-2 py-1 rounded border border-slate-300 hover:border-blue-500 hover:text-blue-700 text-slate-700 text-[11px] disabled:opacity-50">
            {{ reattaching ? 'Reading log…' : '↻ Re-attach to ' + props.workflow.geometry.case_path.split('/').pop() }}
          </button>

        </div>
        <template v-else>
          <div class="flex items-center gap-2 text-[10px]">
            <span class="text-slate-500">job</span>
            <span class="font-mono text-slate-800 truncate">{{ job.job_id.slice(0,12) }}</span>
            <span class="ml-auto px-1.5 py-0.5 rounded text-[10px] font-semibold"
                  :class="job.status === 'done' ? 'bg-emerald-100 text-emerald-700'
                       : job.status === 'failed' ? 'bg-rose-100 text-rose-700'
                       : 'bg-amber-100 text-amber-700'">
              {{ job.status }}
            </span>
          </div>

          <!-- pause/resume controls -->
          <div class="flex gap-2">
            <button v-if="polling || job.status === 'running' || job.status === 'starting'"
                    :disabled="pausing"
                    @click="pauseRun"
                    class="flex-1 px-2 py-1 rounded border border-amber-500 text-amber-700 bg-white hover:bg-amber-50 text-[11px] font-semibold disabled:opacity-50"
                    title="Edit controlDict.stopAt — solver exits cleanly at next outer iteration">
              {{ pausing ? 'pausing…' : '⏸ pause' }}
            </button>
            <button v-if="isResumable"
                    :disabled="resuming"
                    @click="resumeRun"
                    class="flex-1 px-2 py-1 rounded bg-blue-600 hover:bg-blue-500 text-white text-[11px] font-semibold disabled:opacity-50"
                    :title="`Continue from t=${latestStep?.time?.toFixed(3)}s to endTime=${cd.end_time}s`">
              {{ resuming ? 'resuming…' : `▶ resume from t=${latestStep?.time?.toFixed(2)}s` }}
            </button>
          </div>
          <div v-if="pauseError" class="text-[10px] text-rose-600">{{ pauseError }}</div>

          <!-- progress bar -->
          <div class="p-2 bg-gray-50 border border-slate-200 rounded space-y-1">
            <div class="flex justify-between text-[10px] font-mono">
              <span class="text-slate-600">t = {{ (latestStep?.time ?? 0).toFixed(3) }}s</span>
              <span class="text-slate-500">→ {{ cd.end_time }}s</span>
              <span class="text-blue-700 ml-auto">{{ progressPct.toFixed(1) }}%</span>
            </div>
            <div class="h-1.5 bg-slate-200 rounded overflow-hidden">
              <div class="h-full bg-blue-600 transition-all" :style="{ width: progressPct + '%' }"></div>
            </div>
            <div class="flex justify-between text-[10px] text-slate-500 font-mono">
              <span>{{ residuals.length }} steps</span>
              <span v-if="latestStep?.deltaT">dt {{ latestStep.deltaT.toExponential(2) }}</span>
              <span v-if="latestStep?.Co_max">Co {{ latestStep.Co_max.toFixed(2) }}</span>
              <span v-if="latestStep?.exec_time">wall {{ latestStep.exec_time.toFixed(0) }}s</span>
            </div>
          </div>

          <!-- field stats (T is the headline number for fire) -->
          <div v-if="latestStep && (latestStep.max_T !== undefined)"
               class="p-2 bg-gradient-to-r from-amber-50 to-rose-50 border border-rose-200 rounded text-[11px]">
            <div class="flex justify-between items-baseline gap-2">
              <span class="text-rose-700 font-semibold text-[10px] uppercase tracking-widest">Temperature</span>
              <span class="font-mono text-rose-900 text-sm font-bold">
                {{ latestStep.max_T.toFixed(0) }}<span class="text-[9px] ml-0.5">K</span>
              </span>
            </div>
            <div class="text-[10px] text-slate-600 font-mono">
              min {{ latestStep.min_T.toFixed(0) }} · max {{ latestStep.max_T.toFixed(0) }}
              <span v-if="latestStep.max_T > 800" class="text-rose-700 font-semibold ml-1">🔥 burning</span>
              <span v-else-if="latestStep.max_T > 400" class="text-amber-700 font-semibold ml-1">heating</span>
            </div>
          </div>

          <!-- residual chart -->
          <div v-if="residualSeries.length" class="p-2 bg-white border border-slate-200 rounded">
            <div class="text-[9px] uppercase tracking-widest text-slate-500 mb-1">
              Initial residuals (log scale)
            </div>
            <ResidualChart :series="residualSeries" :width="320" :height="160" />
            <div class="flex flex-wrap gap-x-2 gap-y-0.5 mt-1 text-[10px] font-mono">
              <span v-for="s in residualSeries" :key="s.label" class="inline-flex items-center gap-1">
                <span class="inline-block w-2 h-2 rounded-full" :style="{ background: s.color }"></span>
                <span class="text-slate-700">{{ s.label }}</span>
              </span>
            </div>
          </div>

          <!-- max T chart -->
          <div v-if="tMaxSeries.length" class="p-2 bg-white border border-slate-200 rounded">
            <div class="text-[9px] uppercase tracking-widest text-slate-500 mb-1">
              Maximum temperature
            </div>
            <ResidualChart :series="tMaxSeries" :width="320" :height="120" y-label="T (K)" />
          </div>

          <!-- raw log (collapsed) -->
          <div>
            <button @click="showRawLog = !showRawLog"
                    class="text-[10px] text-slate-500 hover:text-blue-700 inline-flex items-center gap-1">
              <span>{{ showRawLog ? '▾' : '▸' }}</span>
              Raw log tail ({{ formatCount(jobTail.length) }} chars)
            </button>
            <div v-if="showRawLog"
                 class="mt-1 p-2 bg-slate-900 border border-slate-700 rounded text-[10px] font-mono text-slate-200 overflow-auto whitespace-pre h-56">
              {{ jobTail || '(no log yet)' }}
            </div>
          </div>
        </template>
      </div>

      <!-- ========== RESULTS › VTK ========== -->
      <div v-else-if="selected === 'results_vtk'" class="space-y-2">
        <div v-if="!props.workflow.geometry" class="text-slate-500">Generate geometry first.</div>
        <template v-else>
          <div class="flex gap-2">
            <button
              :disabled="vtkBusy"
              @click="convertVtk(false)"
              class="flex-1 px-3 py-1.5 rounded bg-blue-600 text-white font-semibold hover:bg-blue-500 disabled:opacity-50"
            >
              {{ vtkBusy ? 'Converting…' : vtkMeta ? 'Refresh' : 'Convert to VTK' }}
            </button>
            <button
              v-if="vtkMeta"
              :disabled="vtkBusy"
              @click="convertVtk(true)"
              class="px-2 py-1.5 rounded border border-slate-300 text-slate-700 hover:border-blue-500 bg-white"
              title="Re-run foamToVTK"
            >↻</button>
          </div>
          <div v-if="vtkError" class="text-[10px] text-rose-600 break-all">{{ vtkError }}</div>
          <div v-if="vtkMeta" class="space-y-1.5">
            <div>
              <div class="text-[9px] uppercase tracking-widest text-slate-500">{{ uiText('results.region') }}</div>
              <div class="font-mono text-blue-700">{{ vtkMeta.region }}</div>
            </div>
            <div>
              <div class="text-[9px] uppercase tracking-widest text-slate-500">Snapshots</div>
              <div class="font-mono text-slate-800">{{ vtkMeta.snapshots.map(s => s.name.split('_').pop()).join(' · ') }}</div>
            </div>
            <div>
              <div class="text-[9px] uppercase tracking-widest text-slate-500">Volume fields</div>
              <div class="text-[11px] text-slate-700 font-mono leading-snug">
                {{ vtkMeta.fields_volume.slice(0, 12).join(', ') }}<span v-if="vtkMeta.fields_volume.length > 12"> +{{ vtkMeta.fields_volume.length - 12 }}…</span>
              </div>
            </div>
            <a v-if="vtkMeta.series_url" :href="`/api${vtkMeta.series_url}`" target="_blank"
               class="block text-blue-700 underline text-[11px] truncate">
              {{ vtkMeta.series_url.split('/').pop() }}
            </a>
          </div>
        </template>
      </div>

      <!-- ========== DYNAMIC / CUSTOM ========== -->
      <PhysicsProperties v-else-if="dynamicNode?.kind === 'physics'" :node="dynamicNode" :workflow="workflow" @open-source="emit('open-source', $event)" />
      <PropertyNotice v-else-if="dynamicNode">{{ dynamicNode.body }}</PropertyNotice>

      <!-- ========== UNKNOWN ========== -->
      <PropertyNotice v-else-if="!guidedSection">This object has no dedicated form. Double-click its tree entry to inspect related files.</PropertyNotice>
      </component>
    </div>
  </section>
</template>

<style scoped>
.properties-heading { display:flex; flex-wrap:wrap; align-items:center; justify-content:space-between; gap:6px; min-height:35px; padding:4px 9px; border-bottom:1px solid var(--wb-line); background:var(--wb-cap); flex-shrink:0; }
.properties-heading:has(.result-title) { container-type:inline-size }
.result-title { white-space:nowrap; overflow:hidden; text-overflow:ellipsis }
@container (max-width:235px) { .result-title span { display:none } }
.properties-title { min-width:0; color:var(--wb-accent); font-size:var(--wb-text-body); font-weight:var(--wb-weight-heading); overflow-wrap:anywhere; }
.mesh-state { display:inline-flex; align-items:center; gap:5px; font-size:12px; color:#364763; }
.mesh-state::before { content:''; width:7px; height:7px; border-radius:50%; background:#098561; }
.mesh-state[data-state=warning]::before { background:#df8b12; }
.properties-context { margin-left:auto; color:#64748b; font-size:11px; }
.properties-content { container-type:inline-size; }
.properties-light { padding:5px 10px 8px; }
.properties-overview { padding-top:8px; }
.properties-light :deep(.guided-task-panel) { gap:6px; }
.properties-light :deep(.guided-actions > button) { gap:4px; padding:3px 6px; }
.properties-light :deep(.guided-advanced-content) { padding-top:4px; }
.properties-light :deep(.property-group) { border:0; border-radius:0; }
.properties-light :deep(.guided-advanced) { border:0; padding-top:0; }
.properties-light :deep(.property-group > summary),
.properties-light :deep(.guided-advanced > summary) {
  display:flex; align-items:center; gap:5px; min-height:26px; padding:4px 7px;
  background:var(--wb-cap); color:#243751; font-size:12px; font-weight:var(--wb-weight-heading);
  list-style:none; overflow-wrap:anywhere;
}
.properties-light :deep(.property-group > summary::before),
.properties-light :deep(.guided-advanced > summary::before) {
  content:''; width:6px; height:6px; flex:none; margin:0 4px 0 2px;
  border:solid #576982; border-width:0 1.5px 1.5px 0; transform:rotate(-45deg);
}
.properties-light :deep(.property-group[open] > summary::before),
.properties-light :deep(.guided-advanced[open] > summary::before) { transform:rotate(45deg) translateY(-2px); }
.properties-light :deep(.property-group > summary:hover),
.properties-light :deep(.guided-advanced > summary:hover) { color:#1d4ed8; }
.properties-light :deep(.property-group-summary:empty) { display:none; }
.properties-light :deep(.property-group-summary) { order:1; }
.properties-light :deep(.property-group-body > .property-row:not([data-property-editor])) {
  min-height:27px; padding:3px 2px; border-bottom:0;
}
.properties-light :deep(.property-group-body > .property-row:not([data-property-editor]) .property-label) {
  color:#526580; font-size:12px; font-weight:var(--wb-weight-body);
}
</style>
