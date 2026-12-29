<script setup>
import {uiText} from '../i18n/index.js'
import {samplingPreview,samplingGeometry} from '../utils/postProcessingObjects.js'
import vtkPolyData from '@kitware/vtk.js/Common/DataModel/PolyData'
import { ref, computed, watch, onMounted, onBeforeUnmount, nextTick } from 'vue'
import axios from 'axios'

import '@kitware/vtk.js/Rendering/Profiles/Geometry'
import vtkGenericRenderWindow from '@kitware/vtk.js/Rendering/Misc/GenericRenderWindow'
import vtkActor from '@kitware/vtk.js/Rendering/Core/Actor'
import vtkMapper from '@kitware/vtk.js/Rendering/Core/Mapper'
import { ScalarMode } from '@kitware/vtk.js/Rendering/Core/Mapper/Constants'
import vtkCellPicker from '@kitware/vtk.js/Rendering/Core/CellPicker'
import vtkPlane from '@kitware/vtk.js/Common/DataModel/Plane'
import vtkCutter from '@kitware/vtk.js/Filters/Core/Cutter'
import vtkColorTransferFunction from '@kitware/vtk.js/Rendering/Core/ColorTransferFunction'
import vtkScalarBarActor from '@kitware/vtk.js/Rendering/Core/ScalarBarActor'
import vtkSphereSource from '@kitware/vtk.js/Filters/Sources/SphereSource'
import vtkCubeSource from '@kitware/vtk.js/Filters/Sources/CubeSource'
import vtkWidgetManager from '@kitware/vtk.js/Widgets/Core/WidgetManager'
import vtkImplicitPlaneWidget from '@kitware/vtk.js/Widgets/Widgets3D/ImplicitPlaneWidget'
import { applyViewportInteractionStyle, installVtkWheelPan } from '../utils/vtkViewportInteraction'
import { activeResultIdentity, getCachedPolyData, getVtkInventory, invalidateResultAssets } from '../stores/caseAssets'
import { patchColorCss } from '../utils/patchColors'
import { canonicalCasePath } from '../utils/caseScope'
import { nextVisibleFrame } from '../utils/renderReadiness'
import {
  hasWrittenSolverResults,
  resultPresentationDefaults,
  solverResultStateSignature,
} from '../utils/resultDefaults'

const props = defineProps({
  workflow: { type: Object, required: true },
  active: { type: Boolean, default: true },
  cameraState: { type: Object, default: null },
  sceneMode: Boolean,
  inspectionOnly:Boolean,
  postProcessingPreview:{type:Object,default:null},
})
const emit = defineEmits(['camera-change', 'sampling-visibility'])

const container = ref(null)

// ---- vtk.js handles (kept outside reactive to skip Vue proxy overhead) ----
let grw = null            // GenericRenderWindow
let renderer = null
let scalarBar = null
let colorTF = vtkColorTransferFunction.newInstance()
let resizeObs = null
// `disposed` is temporary: the renderer is torn down but this component may legitimately
// re-initialise on a view or source change. `unmounted` is permanent, so no async
// continuation that was already in flight can resurrect a detached component.
let disposed = false
let unmounted = false
let loadSeq = 0
let renderSeq = 0
let primeSeq = 0
let resultReads = new AbortController()
function cancelResultReads() {
  renderSeq++
  primeSeq++
  resultReads.abort()
  resultReads = new AbortController()
}
let widgetManager = null
let planeWidget = null
let planeWidgetSub = null
let clipPlane = null
let cameraInitialized = false
let loadedCasePath = ''
let cameraSub = null
let applyingCameraState = false
let interactionStyle = null
let removeResultsWheelPan = null
let annotationPicker = null
// per-patch state
const actorsByPatch = new Map()
const actorsByInternal = new Map()
// per-slice state (cross-section monitors)
const actorsBySlice = new Map()
const interactiveSliceActors = new Map()
// IC region overlays (ignition spark / hot pocket / …) keyed by region name
const icActors = new Map()
// Flame iso-surface overlays — populated lazily when the user toggles flame
// mode. Key = `${snapshot.name}|${level}` so we can swap actors per
// snapshot the same way we swap boundary patches.
const flameActorsByKey = new Map()
// flame inventory from /results/extract_flame: { static_url_prefix,
// snapshots: [{name, files: [{level, file, n_points}]}] }
const flameInventory = ref(null)
const flameMode = ref(false)
const flameBusy = ref(false)
const flameError = ref('')
const flameLevelVisible = ref({ 50000: true, 200000: true, 500000: true })

// Visual style per iso level — outer halo to inner core, increasing
// opacity and shifting from deep orange to white-yellow.
const FLAME_STYLE = [
  { level: 50000,  color: [1.00, 0.45, 0.10], opacity: 0.30 },
  { level: 200000, color: [1.00, 0.70, 0.20], opacity: 0.55 },
  { level: 500000, color: [1.00, 0.92, 0.55], opacity: 0.90 },
]
function flameStyleFor(level) {
  let best = FLAME_STYLE[0]
  let bestD = Math.abs(level - best.level)
  for (const s of FLAME_STYLE) {
    const d = Math.abs(level - s.level)
    if (d < bestD) { best = s; bestD = d }
  }
  return best
}

const IC_ROLE_COLORS_RGB = {
  ignition:    [0.86, 0.15, 0.15],   // red-600
  hot_spot:    [0.96, 0.62, 0.04],   // amber-500
  cold_pocket: [0.02, 0.71, 0.83],   // cyan-500
  tracer:      [0.06, 0.72, 0.51],   // emerald-500
  custom:      [0.39, 0.45, 0.55],   // slate-500
}

// ---- workflow / UI state ----
const inventory = ref(null)        // /api/results/vtk response
const resultSourceKind = ref('active')
const runCatalog = ref([])
const selectedRunId = ref('')
const selectedRunCaseId = ref('')
const selectedRunVariant = ref('')
const runVideos = ref([])
const selectedVideo = ref(null)
const videoBlobUrl = ref('')
const videoPanelOpen = ref(false)
const videoBusy = ref(false)
const videoError = ref('')
const selectedRegion = ref(null)
const busy = ref(false)
const error = ref('')
const selectedSnap = ref(null)     // { name, time, static_url }
const selectedField = ref('T')
const showWire = ref(false)
const fieldComponent = ref(-1)     // -1 = magnitude/scalar, 0/1/2 = component
const patchVisibility = ref({})    // patch name -> bool
const internalSurfaceVisible = ref(false)
const sliceVisibility = ref({})    // monitor_name -> bool
const userRange = ref({ min: null, max: null, auto: true })
const currentRange = ref({ min: 0, max: 1 })
const sliceTool = ref(false)
const patchLegendScale = ref(1)
const runtimeResultsAvailable = ref(false)
const meshPending = computed(() => (
  resultSourceKind.value === 'active'
  && props.workflow.geometry?.params?.mesh_pending === true
))
const noResultsAvailable = computed(() => (
  resultSourceKind.value === 'active'
  && !meshPending.value
  && props.workflow.caseStatus?.has_results === false
  && !runtimeResultsAvailable.value
  && !inventory.value?.snapshots?.length
  && !(inventory.value?.available_regions?.length > 1)
))
const emptyResultsView = computed(() => (
  noResultsAvailable.value || (inventory.value && !inventory.value.snapshots?.length)
))
const chooseRegion = computed(() => inventory.value?.available_regions?.length > 1
  && !inventory.value.available_regions.includes(selectedRegion.value))
const canExport = computed(() => !props.sceneMode && !props.inspectionOnly &&
  !meshPending.value && !noResultsAvailable.value && !chooseRegion.value)
const latestSolverTime = ref(null)
const previewBehind = computed(() => resultSourceKind.value === 'active' &&
  latestSolverTime.value > (inventory.value?.snapshots?.at(-1)?.time ?? Infinity) + 1e-9)
function frameLabel(frame) {
  const initial = frame.time === 0 ? ' · ' + uiText('results.initial') : ''
  return 't=' + frame.time + initial
}
const selectedRun = computed(() => runCatalog.value.find((run) => run.id === selectedRunId.value) || null)
const selectedRunCase = computed(() => selectedRun.value?.cases?.find((item) => item.id === selectedRunCaseId.value) || null)
const selectedRunVariantInfo = computed(() => selectedRunCase.value?.variants?.find((item) => item.id === selectedRunVariant.value) || null)
const resultIdentity = computed(() => resultSourceKind.value === 'active'
  ? activeResultIdentity(props.workflow.geometry?.case_path)
  : `run:${selectedRunId.value}:${selectedRunCaseId.value}:${selectedRunVariant.value}`)
const samplingReference=computed(()=>samplingPreview({...props.postProcessingPreview,visible:true},props.workflow.geometry?.case_path,resultSourceKind.value==='active'?'case':resultIdentity.value,inventory.value?.region || 'region0'))
let samplingActor=null
const samplingOverlayReady=ref(false)
function clearSamplingReference(){
  samplingOverlayReady.value=false
  if(!samplingActor)return
  renderer?.removeActor(samplingActor.actor)
  samplingActor.actor.delete();samplingActor.mapper.delete();samplingActor.data.delete();samplingActor.source?.delete();samplingActor=null
}
function rebuildSamplingReference(){
  clearSamplingReference()
  if(!renderer || disposed)return
  if(props.postProcessingPreview?.visible === false){safeRender();return}
  const bounds=activeDataBounds(),location=samplingReference.value.location
  const geometry=bounds && samplingGeometry(location,{min:[bounds[0],bounds[2],bounds[4]],max:[bounds[1],bounds[3],bounds[5]]})
  if(!geometry){safeRender();return}
  let data,source=null
  if(geometry.kind==='point'){
    const sphere=vtkSphereSource.newInstance({center:geometry.points[0],radius:geometry.scale*.012})
    source=sphere;data=sphere.getOutputData()
  }else{
    data=vtkPolyData.newInstance();data.getPoints().setData(new Float32Array(geometry.points.flat()),3)
    data.getLines().setData(new Uint32Array([geometry.points.length+1,...geometry.points.map((_,i)=>i),0]))
  }
  const mapper=vtkMapper.newInstance();mapper.setInputData(data);mapper.setScalarVisibility(false)
  const actor=vtkActor.newInstance();actor.setMapper(mapper);actor.getProperty().setColor(.15,.35,.8);actor.getProperty().setLineWidth(2);actor.setPickable(false)
  renderer.addActor(actor);samplingActor={actor,mapper,data,source};samplingOverlayReady.value=true;safeRender()
}
watch(()=>[props.postProcessingPreview,resultIdentity.value,inventory.value?.region],rebuildSamplingReference,{deep:true})
const sceneKey = computed(() => JSON.stringify([resultIdentity.value, selectedSnap.value?.static_url,
  selectedField.value, fieldComponent.value, inventory.value?.region]))
let renderedSceneKey = ''

async function loadRunCatalog() {
  try {
    const { data } = await axios.get('/api/results/runs', { timeout: 10_000 })
    runCatalog.value = data.runs || []
    if (!selectedRunId.value && runCatalog.value.length) {
      selectedRunId.value = runCatalog.value[0].id
      const completed = runCatalog.value[0].cases.find((item) =>
        item.variants?.some((variant) => variant.solver_time_count > 1))
      selectedRunCaseId.value = (completed || runCatalog.value[0].cases[0])?.id || ''
      selectedRunVariant.value = (completed || runCatalog.value[0].cases[0])?.variants
        ?.find((variant) => variant.solver_time_count > 1)?.id
        || (completed || runCatalog.value[0].cases[0])?.variants?.[0]?.id
        || ''
    }
  } catch {
    runCatalog.value = []
  }
}

function normalizeRunSelection(level) {
  if (level === 'run') {
    selectedRunCaseId.value = selectedRun.value?.cases?.[0]?.id || ''
  }
  if (level === 'run' || level === 'case') {
    selectedRunVariant.value = selectedRunCase.value?.variants?.[0]?.id || ''
  }
}

async function switchResultSource() {
  stopPlay()
  stopLive()
  clearStaleResultsView()
  await nextTick()
  if (!rendererUsable()) return
  if (!grw) initRenderer()
  await fetchInventory()
  if (!rendererUsable() || disposed) return
  if (props.active && inventory.value) await rebuild()
  if (!rendererUsable() || disposed) return
  if (props.active && resultSourceKind.value === 'active') startLive()
}

function clearVideoBlob() {
  if (videoBlobUrl.value) URL.revokeObjectURL(videoBlobUrl.value)
  videoBlobUrl.value = ''
}

async function fetchRunVideos() {
  runVideos.value = []
  selectedVideo.value = null
  clearVideoBlob()
  if (resultSourceKind.value !== 'benchmark' || !selectedRunVariant.value) return
  try {
    const { data } = await axios.get('/api/results/run/videos', {
      params: {
        run_id: selectedRunId.value,
        case_id: selectedRunCaseId.value,
        variant: selectedRunVariant.value,
      },
      timeout: 10_000,
    })
    runVideos.value = data.videos || []
    if (runVideos.value.length) await selectVideo(runVideos.value[0])
  } catch (e) {
    videoError.value = pickError(e)
  }
}

async function selectVideo(video) {
  selectedVideo.value = video
  clearVideoBlob()
  videoBusy.value = true
  videoError.value = ''
  try {
    const { data } = await axios.get(`/api${video.static_url}`, {
      responseType: 'blob',
      timeout: 120_000,
    })
    videoBlobUrl.value = URL.createObjectURL(data)
  } catch (e) {
    videoError.value = pickError(e)
  } finally {
    videoBusy.value = false
  }
}

async function downloadVideoManifest() {
  if (!selectedVideo.value?.manifest_url) return
  try {
    const { data } = await axios.get(`/api${selectedVideo.value.manifest_url}`, {
      responseType: 'blob', timeout: 30_000,
    })
    const url = URL.createObjectURL(data)
    const link = document.createElement('a')
    link.href = url
    link.download = `${selectedVideo.value.case_id}-${selectedVideo.value.variant}-${selectedVideo.value.region || 'region0'}-${selectedVideo.value.field}-video-manifest.json`
    link.click()
    setTimeout(() => URL.revokeObjectURL(url), 1000)
  } catch (e) {
    videoError.value = pickError(e)
  }
}

function resizePatchLegend(delta) {
  patchLegendScale.value = Math.min(1.6, Math.max(0.75, patchLegendScale.value + delta))
}

// Animation state
const playing = ref(false)
const fps = ref(15)
const loop = ref(true)
const lockRange = ref(false)   // when playing, prevent range jumping every frame
let playTimer = null

// Live inspection follows published exports. A newer solver write alone
// never authorizes generating or replacing display data.
const liveWatching = ref(false)
const livePollSec = 5
let liveTimer = null
let observedSolverSignature = ''
let liveRefreshing = false

// One monitor often emits .vtp at multiple times; for the chosen snapshot
// time we pick the closest match.
function pickSlicesForTime(allSlices, time) {
  const byMonitor = new Map()
  for (const s of allSlices) {
    const cur = byMonitor.get(s.monitor_name)
    if (!cur || Math.abs(s.time - time) < Math.abs(cur.time - time)) {
      byMonitor.set(s.monitor_name, s)
    }
  }
  return [...byMonitor.values()]
}

function internalSurfaceForSnapshot(snap) {
  if (!inventory.value || !snap) return null
  return (inventory.value.internal_surfaces || []).find((surface) => surface.snapshot === snap.name) || null
}

const SCALAR_FIELDS = ['T', 'p_rgh', 'p', 'k', 'nut', 'alphat',
                       'CH4', 'CO2', 'H2O', 'O2', 'N2', 'Qdot']
const VECTOR_FIELDS = ['U']

const availableFields = computed(() => {
  if (!inventory.value?.snapshots?.length) return []
  return [...new Set([
    ...(inventory.value.fields_volume || []),
    ...(inventory.value.fields_boundary || []),
  ])]
})

const isVector = computed(() => VECTOR_FIELDS.includes(selectedField.value))

// ---- preset color maps ---------------------------------------------------
// Each preset = sorted [t, r, g, b] stops with t in [0,1]. Picked from
// matplotlib's published RGB samples so the look matches what people expect.
const COLOR_PRESETS = {
  CoolWarm: [
    [0.00, 0.231, 0.298, 0.752],
    [0.50, 0.865, 0.865, 0.865],
    [1.00, 0.706, 0.016, 0.150],
  ],
  // Black-body radiation — the canonical "fire" gradient (dark → red →
  // orange → yellow → white-hot). Use this when looking at T or Qdot.
  BlackBody: [
    [0.00, 0.000, 0.000, 0.000],
    [0.25, 0.500, 0.000, 0.000],
    [0.50, 1.000, 0.400, 0.000],
    [0.75, 1.000, 1.000, 0.300],
    [1.00, 1.000, 1.000, 1.000],
  ],
  // matplotlib Inferno — perceptually uniform "fire" map, easier on the
  // eye than BlackBody for subtle gradients
  Inferno: [
    [0.00, 0.001, 0.000, 0.014],
    [0.25, 0.258, 0.039, 0.406],
    [0.50, 0.578, 0.149, 0.404],
    [0.75, 0.864, 0.396, 0.155],
    [1.00, 0.988, 0.998, 0.645],
  ],
  // matplotlib Viridis — perceptually uniform, colour-blind-friendly,
  // ideal for non-fire fields (U magnitude, k, p_rgh, …)
  Viridis: [
    [0.00, 0.267, 0.005, 0.329],
    [0.25, 0.229, 0.322, 0.546],
    [0.50, 0.128, 0.566, 0.551],
    [0.75, 0.370, 0.789, 0.382],
    [1.00, 0.993, 0.906, 0.144],
  ],
}

const colormap = ref('BlackBody')   // default → fire-friendly

function buildColorTF(field, lo, hi) {
  colorTF.removeAllPoints()
  const stops = COLOR_PRESETS[colormap.value] ?? COLOR_PRESETS.CoolWarm
  for (const [t, r, g, b] of stops) colorTF.addRGBPoint(lo + t * (hi - lo), r, g, b)
}

// Sensible default range when switching to a fire colormap on T: 300-1500K
// gives the most contrast between "ambient" and "burning" — auto-range
// can still be enabled with the auto checkbox.
function applyFirePresetRange() {
  if (selectedField.value === 'T' &&
      (colormap.value === 'BlackBody' || colormap.value === 'Inferno')) {
    userRange.value.auto = false
    userRange.value.min = 300
    userRange.value.max = 1500
  }
}

// ---- vtk.js bootstrap ----------------------------------------------------
// True only while this component can still own a renderer. Every async continuation
// re-checks it after its awaits, because the container is gone once Vue unmounts us.
function rendererUsable() {
  return !unmounted && Boolean(container.value)
}

function initRenderer() {
  if (!rendererUsable()) return
  disposed = false
  grw = vtkGenericRenderWindow.newInstance({ background: [1, 1, 1] })
  if (props.active) {
    grw.setContainer(container.value)
    grw.resize()
  }
  renderer = grw.getRenderer()
  annotationPicker = vtkCellPicker.newInstance({ tolerance: 0.002 })
  configureMiddleButtonPan()
  if (!props.active) pauseInteractor()
  cameraSub = renderer.getActiveCamera()?.onModified?.(emitCameraState) ?? null
  clipPlane = vtkPlane.newInstance({ normal: [0, 0, 1], origin: [0, 0, 0] })
  widgetManager = vtkWidgetManager.newInstance()
  widgetManager.setRenderer(renderer)
  widgetManager.disablePicking()

  scalarBar = vtkScalarBarActor.newInstance()
  scalarBar.setScalarsToColors(colorTF)
  scalarBar.setAxisLabel(selectedField.value)
  renderer.addActor(scalarBar)

  resizeObs = new ResizeObserver(() => safeResize())
  resizeObs.observe(container.value)
}

function configureMiddleButtonPan() {
  if (!rendererUsable()) return
  const interactor = grw?.getInteractor?.()
  if (!interactor) return
  interactionStyle = applyViewportInteractionStyle(interactor)
  removeResultsWheelPan?.()
  removeResultsWheelPan = installVtkWheelPan(container.value, {
    getInteractor: () => grw?.getInteractor?.(),
    getRenderer: () => renderer,
    isActive: () => props.active && !disposed,
    render: () => safeRender(),
  })
}

function safeResize() {
  if (!props.active || disposed || !grw) return
  try { grw.resize() } catch {}
}

function safeRender() {
  if (!props.active || disposed || !grw) return
  try { grw.getRenderWindow()?.render() } catch {}
}

function pauseInteractor() {
  const interactor = grw?.getInteractor?.()
  if (!interactor) return
  try { interactor.disable?.() } catch {}
  try { interactor.setEnableRender?.(false) } catch {}
}

function resumeInteractor() {
  const interactor = grw?.getInteractor?.()
  if (!interactor) return
  try { interactor.setEnableRender?.(true) } catch {}
  try { interactor.enable?.() } catch {}
}

function disposeRenderer() {
  cancelResultReads()
  clearSamplingReference()
  disposed = true
  loadSeq += 1
  stopPlay()
  stopLive()
  resizeObs?.disconnect()
  resizeObs = null
  removeResultsWheelPan?.()
  removeResultsWheelPan = null
  const interactor = grw?.getInteractor?.()
  pauseInteractor()
  try { grw?.setContainer?.(null) } catch {}
  for (const { actor, mapper, reader } of actorsByPatch.values()) {
    try { actor.delete(); mapper.delete(); reader?.delete?.() } catch {}
  }
  for (const { actor, mapper, reader } of actorsBySlice.values()) {
    try { actor.delete(); mapper.delete(); reader?.delete?.() } catch {}
  }
  clearInteractiveSliceActors()
  for (const { actor, mapper, source } of icActors.values()) {
    try { actor.delete(); mapper.delete(); source.delete() } catch {}
  }
  clearFlameActors()
  try { planeWidgetSub?.unsubscribe?.() } catch {}
  planeWidgetSub = null
  try { cameraSub?.unsubscribe?.() } catch {}
  cameraSub = null
  try { widgetManager?.removeWidgets?.() } catch {}
  try { widgetManager?.delete?.() } catch {}
  actorsByPatch.clear()
  actorsByInternal.clear()
  actorsBySlice.clear()
  icActors.clear()
  try { scalarBar?.delete() } catch {}
  try { annotationPicker?.delete?.() } catch {}
  try { grw?.delete() } catch {}
  try { interactor?.delete?.() } catch {}
  grw = null
  renderer = null
  scalarBar = null
  widgetManager = null
  planeWidget = null
  clipPlane = null
  interactionStyle = null
  annotationPicker = null
}

function clearStaleResultsView() {
  if (grw) disposeRenderer()
  inventory.value = null
  selectedSnap.value = null
  flameInventory.value = null
  flameMode.value = false
  busy.value = false
  error.value = ''
  loadedCasePath = ''
  latestSolverTime.value = null
  observedSolverSignature = ''
  cameraInitialized = false
}

function resetCaseScopedResultsState() {
  stopPlay()
  stopLive()
  clearStaleResultsView()
  resultSourceKind.value = 'active'
  selectedRunId.value = ''
  selectedRunCaseId.value = ''
  selectedRunVariant.value = ''
  selectedRegion.value = null
  selectedField.value = 'T'
  selectedSnap.value = null
  fieldComponent.value = -1
  colormap.value = 'BlackBody'
  userRange.value = { min: null, max: null, auto: true }
  currentRange.value = { min: 0, max: 1 }
  patchVisibility.value = {}
  internalSurfaceVisible.value = false
  sliceVisibility.value = {}
  showWire.value = false
  setSliceTool(false)
  runVideos.value = []
  selectedVideo.value = null
  videoPanelOpen.value = false
  videoError.value = ''
  clearVideoBlob()
  observedSolverSignature = ''
  liveRefreshing = false
  runtimeResultsAvailable.value = false
}

// ---- data load -----------------------------------------------------------
async function requestInventory(casePath, action) {
  const active = resultSourceKind.value === 'active'
  const region = selectedRegion.value
  const params = active ? { case_path: casePath, region } : {
    run_id: selectedRunId.value, case_id: selectedRunCaseId.value, variant: selectedRunVariant.value, region,
  }
  if (action === 'export') {
    // Only the explicit Export button requests conversion. Never fall back
    // to it on a missing frame, a saved scene, a live poll or a failed GET.
    if (active) return getVtkInventory(casePath, true, region)
    return (await axios.post('/api/results/run/vtk', { ...params, force: true }, { timeout: 3_600_000 })).data
  }
  try {
    return (await axios.get(active ? '/api/results/inventory' : '/api/results/run/inventory', { params })).data
  } catch (e) {
    if (props.sceneMode || e.response?.status !== 409) throw e
    // No prepared export for this region. Keep its siblings selectable.
    return { region, available_regions: inventory.value?.available_regions || [],
      snapshots: [], boundary_patches: [], fields_volume: [], fields_boundary: [] }
  }
}

async function fetchInventory({ action = 'read', preserveSelection = false, sceneSettings = null } = {}) {
  if (action === 'export' && (busy.value || !canExport.value)) return
  const casePath = canonicalCasePath(props.workflow.geometry?.case_path)
  if (resultSourceKind.value === 'active' && !casePath) return
  if (resultSourceKind.value === 'benchmark' && !selectedRunVariant.value) return
  const identity = resultIdentity.value
  const firstIdentityLoad = identity !== loadedCasePath
  if (firstIdentityLoad) {
    loadedCasePath = identity
    selectedRegion.value = sceneSettings?.region || null
    cameraInitialized = false
    internalSurfaceVisible.value = resultPresentationDefaults(
      props.workflow,
      resultSourceKind.value,
    ).showInternalSurface
    sliceVisibility.value = {}
    setSliceTool(false)
  }
  cancelResultReads()
  const seq = ++loadSeq
  busy.value = true
  error.value = ''
  try {
    const prevTime = selectedSnap.value?.time
    const wasAtEnd = inventory.value
      ? selectedSnap.value === inventory.value.snapshots.at(-1)
      : false

    const data = await requestInventory(casePath, action)
    if (
      seq !== loadSeq || disposed || identity !== resultIdentity.value
      || (resultSourceKind.value === 'active' && casePath !== canonicalCasePath(props.workflow.geometry?.case_path))
    ) return
    // Active conversions refresh their cache in getVtkInventory. A read-only
    // refresh and a benchmark conversion bypass that store.
    if (action === 'refresh' || (action === 'export' && resultSourceKind.value === 'benchmark')) {
      invalidateResultAssets(identity)
    }
    inventory.value = data
    selectedRegion.value = data.available_regions?.length > 1 && !data.available_regions.includes(data.region)
      ? null : data.region
    if(props.sceneMode){runtimeResultsAvailable.value=Boolean(data.snapshots?.length);return data}
    // Initialise visibility so the checkboxes immediately reflect actor state.
    // Atmosphere_Open and Ceiling default OFF — they're the outer shell;
    // most users want to see what's inside.
    for (const p of data.boundary_patches) {
      if (!(p in patchVisibility.value)) {
        patchVisibility.value[p] = !(p === 'Atmosphere_Open' || p === 'Ceiling')
      }
    }
    for (const m of data.slice_monitors || []) {
      if (!(m in sliceVisibility.value)) sliceVisibility.value[m] = false
    }
    // Selection strategy:
    //  - first load (no prior selection): jump to the latest snapshot
    //  - preserveSelection (live poll): keep current frame UNLESS user was at
    //    the end, in which case auto-advance to the new latest (so the user
    //    "stays on the bleeding edge" of the simulation as it progresses)
    if (!preserveSelection || prevTime == null) {
      selectedSnap.value = data.snapshots.at(-1) ?? null
    } else {
      const match = data.snapshots.find(s => Math.abs(s.time - prevTime) < 1e-9)
      selectedSnap.value = wasAtEnd
        ? data.snapshots.at(-1) ?? null
        : match ?? data.snapshots.at(-1) ?? null
    }
    const fields = [...new Set([...(data.fields_volume || []), ...(data.fields_boundary || [])])]
    const defaults = resultPresentationDefaults(props.workflow, resultSourceKind.value, fields)
    if (firstIdentityLoad && defaults.preferredField) {
      selectedField.value = defaults.preferredField
      colormap.value = defaults.colormap
    } else if (!fields.includes(selectedField.value)) {
      selectedField.value = fields.includes('T')
        ? 'T'
        : (fields[0] || 'T')
    }
    primeResultSnapshots()
    if (resultSourceKind.value === 'benchmark') await fetchRunVideos()
    else {
      runVideos.value = []
      selectedVideo.value = null
      clearVideoBlob()
    }
  } catch (e) {
    if (seq === loadSeq) {
      selectedRegion.value = inventory.value?.region ?? null
      error.value = pickError(e)
    }
  } finally {
    if (seq === loadSeq) busy.value = false
  }
}

async function switchResultRegion(event) {
  const region = event.target.value
  if (!region || region === inventory.value?.region || busy.value) return
  stopPlay()
  setSliceTool(false)
  if (flameMode.value) {
    flameMode.value = false
    clearFlameActors()
  }
  selectedRegion.value = region
  patchVisibility.value = {}
  internalSurfaceVisible.value = false
  sliceVisibility.value = {}
  await fetchInventory()
}

// ---- Live mode -----------------------------------------------------------

function startLive() {
  if(props.sceneMode)return
  // Central guard: `disposed` only means the renderer was temporarily torn down, but an
  // unmounted component must never restart the poll interval that stopLive just cleaned up.
  if (unmounted || liveTimer) return
  liveWatching.value = true
  pollLiveState()
  liveTimer = setInterval(pollLiveState, livePollSec * 1000)
}
function stopLive() {
  liveWatching.value = false
  if (liveTimer) { clearInterval(liveTimer); liveTimer = null }
}

async function pollLiveState() {
  const casePath = props.workflow.geometry?.case_path
  if (resultSourceKind.value !== 'active' || !casePath || liveRefreshing || busy.value || chooseRegion.value) return
  const region = selectedRegion.value
  liveRefreshing = true
  try {
    const { data } = await axios.post('/api/results/state', { case_path: casePath, region }, { timeout: 10_000 })
    if (!liveWatching.value || resultSourceKind.value !== 'active' || busy.value ||
        casePath !== props.workflow.geometry?.case_path || region !== selectedRegion.value) return
    const signature = solverResultStateSignature(data)
    if (signature !== observedSolverSignature) {
      observedSolverSignature = signature
      return
    }
    latestSolverTime.value = data.solver_latest_time
    if (!runtimeResultsAvailable.value && (hasWrittenSolverResults(data) || data.vtk_latest_time > 0)) {
      runtimeResultsAvailable.value = true
      if (!inventory.value?.snapshots?.length) return
    }
    const lastFrame = inventory.value?.snapshots?.at(-1)
    if (data.vtk_latest_time != null && (!lastFrame || data.vtk_latest_time > lastFrame.time + 1e-9)) {
      await fetchInventory({ action: 'refresh', preserveSelection: true })
    }
  } catch {
    // A transient stat failure is retried by the next lightweight poll.
  } finally {
    liveRefreshing = false
  }
}

// ---- (re)build the scene from the current snapshot + field ---------------
async function loadVtpInto(url, store, key, isSlice, seq, identity, render) {
  const asset = await getCachedPolyData(url, identity, resultReads.signal)
  const { polydata } = asset
  if (render !== renderSeq || seq !== loadSeq || disposed || identity !== resultIdentity.value || !renderer) return null
  if (asset.stale) return null
  // Native empty patches can have no tuples for any field. They are not missing data.
  if(!polydata.getNumberOfCells()){
    store.get(key)?.mapper.setInputData(polydata)
    return null
  }
  let entry = store.get(key)
  let mapper = entry?.mapper
  let actor = entry?.actor
  if (!entry) {
    mapper = vtkMapper.newInstance({
      interpolateScalarsBeforeMapping: true,
      scalarVisibility: true,
    })
    actor = vtkActor.newInstance()
    actor.setMapper(mapper)
    store.set(key, { actor, mapper, range: [0, 1], url })
    renderer.addActor(actor)
    entry = store.get(key)
  }
  entry.polydata = polydata
  mapper.setInputData(polydata)
  mapper.setScalarVisibility(true)

  const arr = polydata.getPointData().getArrayByName(selectedField.value)
    || polydata.getCellData().getArrayByName(selectedField.value)
  let range = [0, 1]
  if (arr) {
    const comp = isVector.value && fieldComponent.value === -1
      ? -1
      : (isVector.value ? fieldComponent.value : 0)
    range = arr.getRange(comp)
    const isCell = polydata.getPointData().getArrayByName(selectedField.value) == null
    mapper.setScalarMode(isCell ? ScalarMode.USE_CELL_FIELD_DATA : ScalarMode.USE_POINT_FIELD_DATA)
    mapper.setColorByArrayName(selectedField.value)
    if (isVector.value && fieldComponent.value === -1) {
      mapper.setColorMode(1)
    }
  } else {
    if(props.sceneMode)throw new Error(`Field ${selectedField.value} is missing on ${key}. Review this scene's source.`)
    mapper.setScalarVisibility(false)
  }

  actor.getProperty().setEdgeVisibility(showWire.value)
  actor.getProperty().setEdgeColor(0.15, 0.15, 0.2)
  actor.getProperty().setOpacity(1.0)
  actor.getProperty().setColor(1, 1, 1)
  if (key === 'Internal Field') {
    actor.getProperty().setLineWidth(1.0)
    actor.getProperty().setEdgeColor(0.10, 0.10, 0.12)
    actor.getProperty().setEdgeVisibility(showWire.value)
  } else if (isSlice) {
    actor.getProperty().setLineWidth(1.5)
    actor.getProperty().setEdgeColor(0.05, 0.05, 0.05)
    actor.getProperty().setEdgeVisibility(showWire.value)
  } else if (key === 'Atmosphere_Open' || key === 'Ceiling') {
    // Outer transparent shell — otherwise it blocks the view of slices and
    // iso-surfaces inside. Default OFF too (see fetchInventory).
    actor.getProperty().setOpacity(0.18)
  }

  entry.range = range
  entry.url = url
  const slicePrefix = key === 'Internal Field' ? 'internal' : (isSlice ? 'monitor' : 'patch')
  updateInteractiveSliceEntry(`${slicePrefix}:${key}`, polydata, isSlice)
  return range
}

function removeStaleActors(store, desiredKeys, slicePrefix) {
  for (const [key, entry] of [...store.entries()]) {
    if (desiredKeys.has(key)) continue
    try {
      renderer.removeActor(entry.actor)
      entry.actor.delete()
      entry.mapper.delete()
      entry.reader?.delete?.()
    } catch {}
    store.delete(key)
    removeInteractiveSliceEntry(`${slicePrefix}:${key}`)
  }
}

async function rebuild() {
  if (!props.active || disposed || !grw || !renderer || !inventory.value || !selectedSnap.value) return
  const seq = loadSeq
  const identity = resultIdentity.value
  const render = ++renderSeq
  const requestedScene = sceneKey.value
  renderedSceneKey = ''
  busy.value = true
  error.value = ''
  try {
    // ---- boundary patches ----
    const snapUrl = selectedSnap.value.static_url
    const internalSurface = (!props.sceneMode || internalSurfaceVisible.value) && internalSurfaceForSnapshot(selectedSnap.value)
    const internalJobs = []
    if (internalSurface) {
      removeStaleActors(actorsByInternal, new Set(['Internal Field']), 'internal')
      internalJobs.push(loadVtpInto(`/api${internalSurface.static_url}`, actorsByInternal, 'Internal Field', false, seq, identity, render))
    } else {
      removeStaleActors(actorsByInternal, new Set(), 'internal')
    }

    const baseDir = `/api${snapUrl.replace('internal.vtu', 'boundary')}`
    const selectedPatches=inventory.value.boundary_patches.filter(p=>!props.sceneMode || (patchVisibility.value[p] ?? true))
    removeStaleActors(actorsByPatch, new Set(selectedPatches), 'patch')
    const patchJobs = selectedPatches.map(p =>
      loadVtpInto(`${baseDir}/${p}.vtp`, actorsByPatch, p, false, seq, identity, render)
    )

    // ---- cross-section slices (closest time to the snapshot) ----
    const sliceMatches = pickSlicesForTime(
      inventory.value.slices || [],
      selectedSnap.value.time,
    ).filter(s=>!props.sceneMode || sliceVisibility.value[s.monitor_name]===true)
    removeStaleActors(actorsBySlice, new Set(sliceMatches.map((s) => s.monitor_name)), 'monitor')
    const sliceJobs = sliceMatches.map(s =>
      loadVtpInto(`/api${s.static_url}`, actorsBySlice, s.monitor_name, true, seq, identity, render)
    )

    // ---- flame iso-surfaces for THIS snapshot ----
    // Each snapshot has up to N levels of `flame_iso_<level>.vtp` written
    // by /results/extract_flame. Build one actor per level — emissive
    // styling so they look self-lit, not lit-by-scene-light.
    const ranges = (await Promise.all([...internalJobs, ...patchJobs, ...sliceJobs, rebuildFlameForSnapshot()])).filter(Boolean)
    if (render !== renderSeq || seq !== loadSeq || disposed || identity !== resultIdentity.value || !grw || !renderer) return

    // Apply current visibility flags
    for (const [, e] of actorsByInternal) {
      e.actor.setVisibility(internalSurfaceVisible.value)
    }
    for (const [p, e] of actorsByPatch) {
      // When flame mode is on, dim Stack to dark grey so the fire pops.
      // Atmosphere_Open / Ceiling stay translucent as before.
      const dimForFlame = flameMode.value && p === 'Stack'
      e.actor.setVisibility(patchVisibility.value[p] ?? true)
      if (dimForFlame) {
        e.actor.getProperty().setColor(0.20, 0.20, 0.22)
        e.actor.getProperty().setOpacity(0.55)
        // Skip scalar coloring of Stack so the dark tone holds
        e.mapper.setScalarVisibility(false)
      }
    }
    for (const [m, e] of actorsBySlice) e.actor.setVisibility(sliceVisibility.value[m] ?? false)

    // Aggregate range from VISIBLE actors only — slices often dominate hot pockets
    const visibleRanges = []
    for (const [, e] of actorsByInternal)
      if (internalSurfaceVisible.value) visibleRanges.push(e.range)
    for (const [p, e] of actorsByPatch)
      if (patchVisibility.value[p] ?? true) visibleRanges.push(e.range)
    for (const [m, e] of actorsBySlice)
      if (sliceVisibility.value[m] ?? false) visibleRanges.push(e.range)
    if (visibleRanges.length) {
      currentRange.value = {
        min: Math.min(...visibleRanges.map(r => r[0])),
        max: Math.max(...visibleRanges.map(r => r[1])),
      }
    }
    applyRange()
    updateSliceWidgetPlacement()
    refreshInteractiveSlicePipeline()
    rebuildSamplingReference()

    scalarBar.setAxisLabel(selectedField.value + (isVector.value && fieldComponent.value === -1 ? ' (|·|)' : ''))
    if (!cameraInitialized) {
      const canShareActiveCaseCamera = resultSourceKind.value === 'active' && props.cameraState
      if (!canShareActiveCaseCamera || !applyCameraState(props.cameraState)) {
        applyingCameraState = true
        renderer.resetCamera()
        applyingCameraState = false
        emitCameraState()
      }
      cameraInitialized = true
    } else {
      renderer.resetCameraClippingRange?.()
    }
    safeRender()
    if(props.sceneMode && !ranges.length)throw new Error('This scene has no prepared display surfaces. Export display data explicitly first.')
    if (requestedScene === sceneKey.value && ranges.length) renderedSceneKey = requestedScene
  } catch (e) {
    if (render === renderSeq && !axios.isCancel(e)) error.value = pickError(e)
  } finally {
    if (render === renderSeq) busy.value = false
  }
}

function applyRange() {
  const lo = userRange.value.auto ? currentRange.value.min : Number(userRange.value.min)
  const hi = userRange.value.auto ? currentRange.value.max : Number(userRange.value.max)
  if (!Number.isFinite(lo) || !Number.isFinite(hi) || hi <= lo) return
  buildColorTF(selectedField.value, lo, hi)
  for (const { mapper } of actorsByPatch.values()) {
    mapper.setLookupTable(colorTF)
    mapper.setUseLookupTableScalarRange(true)
    mapper.setScalarRange(lo, hi)
  }
  for (const { mapper } of actorsByInternal.values()) {
    mapper.setLookupTable(colorTF)
    mapper.setUseLookupTableScalarRange(true)
    mapper.setScalarRange(lo, hi)
  }
  for (const { mapper } of actorsBySlice.values()) {
    mapper.setLookupTable(colorTF)
    mapper.setUseLookupTableScalarRange(true)
    mapper.setScalarRange(lo, hi)
  }
  for (const { mapper } of interactiveSliceActors.values()) {
    mapper.setLookupTable(colorTF)
    mapper.setUseLookupTableScalarRange(true)
    mapper.setScalarRange(lo, hi)
  }
  scalarBar.setScalarsToColors(colorTF)
  safeRender()
}

function togglePatch(patch) {
  // First toggle: undefined defaults to true (visible), so flip to false.
  const cur = patchVisibility.value[patch] ?? true
  patchVisibility.value[patch] = !cur
  const e = actorsByPatch.get(patch)
  if (e) {
    e.actor.setVisibility(patchVisibility.value[patch])
    safeRender()
  }
}

function toggleInternalSurface() {
  internalSurfaceVisible.value = !internalSurfaceVisible.value
  for (const { actor } of actorsByInternal.values()) {
    actor.setVisibility(internalSurfaceVisible.value)
  }
  safeRender()
}

function toggleSlice(monitor) {
  const cur = sliceVisibility.value[monitor] ?? false
  sliceVisibility.value[monitor] = !cur
  const e = actorsBySlice.get(monitor)
  if (e) {
    e.actor.setVisibility(sliceVisibility.value[monitor])
    safeRender()
  }
}

function toggleWire() {
  showWire.value = !showWire.value
  for (const { actor } of actorsByPatch.values()) {
    actor.getProperty().setEdgeVisibility(showWire.value)
  }
  for (const { actor } of actorsByInternal.values()) {
    actor.getProperty().setEdgeVisibility(showWire.value)
  }
  for (const { actor } of actorsBySlice.values()) {
    actor.getProperty().setEdgeVisibility(showWire.value)
  }
  safeRender()
}

function cameraSnapshot() {
  const camera = renderer?.getActiveCamera?.()
  if (!camera) return null
  return {
    position: [...camera.getPosition()],
    focalPoint: [...camera.getFocalPoint()],
    viewUp: [...camera.getViewUp()],
    parallelProjection: Boolean(camera.getParallelProjection?.()),
    parallelScale: Number(camera.getParallelScale?.()) || 1,
    viewAngle: Number(camera.getViewAngle?.()) || 45,
  }
}

function emitCameraState() {
  if (applyingCameraState || !props.active || disposed) return
  const state = cameraSnapshot()
  if (state) emit('camera-change', state)
}

function applyCameraState(state) {
  const camera = renderer?.getActiveCamera?.()
  if (!camera || !state?.position || !state?.focalPoint) return false
  applyingCameraState = true
  camera.setPosition(...state.position)
  camera.setFocalPoint(...state.focalPoint)
  camera.setViewUp(...(state.viewUp || [0, 0, 1]))
  camera.setParallelProjection?.(Boolean(state.parallelProjection))
  if (Number(state.parallelScale) > 0) camera.setParallelScale?.(Number(state.parallelScale))
  if (Number(state.viewAngle) > 0) camera.setViewAngle?.(Number(state.viewAngle))
  camera.orthogonalizeViewUp?.()
  const bounds = activeDataBounds()
  if (bounds) renderer.resetCameraClippingRange?.(bounds)
  else renderer.resetCameraClippingRange?.()
  applyingCameraState = false
  safeRender()
  return true
}

function resetView() {
  if (disposed || !renderer) return
  applyingCameraState = true
  renderer.resetCamera()
  applyingCameraState = false
  cameraInitialized = true
  emitCameraState()
  safeRender()
}

async function captureScreenshot() {
  for (let attempt = 0; attempt < 300 && props.active && (
    busy.value || !selectedSnap.value
    || !(actorsByPatch.size || actorsByInternal.size || actorsBySlice.size)
  ); attempt += 1) {
    await new Promise(resolve => setTimeout(resolve, 100))
  }
  const renderWindow = grw?.getRenderWindow?.()
  if (
    !renderWindow?.captureImages || !props.active || !selectedSnap.value
    || !(actorsByPatch.size || actorsByInternal.size || actorsBySlice.size)
  ) {
    throw new Error('The Results viewport is not ready to capture.')
  }
  const pending = renderWindow.captureImages('image/png')?.[0]
  if (!pending) throw new Error('The Results viewport cannot capture its current renderer.')
  const image = await pending
  if (!image) throw new Error('The Results viewport did not return a screenshot.')
  await nextTick()
  safeResize()
  safeRender()
  return image
}

function resolveAnnotationMarks(marks) {
  if (!annotationPicker || !renderer || !container.value) return marks || []
  const width = container.value.clientWidth
  const height = container.value.clientHeight
  const ratio = Number(grw?.getApiSpecificRenderWindow?.()?.getComputedDevicePixelRatio?.()) || 1
  return (marks || []).map(mark => {
    const worldPoints = (mark.points || []).map(([u, v]) => {
      try {
        annotationPicker.pick([u * width * ratio, (1 - v) * height * ratio, 0], renderer)
        if (!(annotationPicker.getActors?.() || []).length) return null
        const point = Array.from(annotationPicker.getPickPosition?.() || [])
        return point.length >= 3 && point.every(Number.isFinite)
          ? point.slice(0, 3).map(value => +value.toFixed(6))
          : null
      } catch {
        return null
      }
    })
    return { ...mark, world_points: worldPoints }
  })
}

function getAnnotationContext() {
  return {
    source: resultSourceKind.value,
    run_id: selectedRunId.value,
    case_id: selectedRunCaseId.value,
    variant: selectedRunVariant.value,
    field: selectedField.value,
    component: fieldComponent.value,
    time: selectedSnap.value?.time ?? null,
    snapshot: selectedSnap.value?.name || '',
    range: { ...currentRange.value },
  }
}

function captureSceneSettings(){
  if(!inventory.value || !selectedSnap.value)throw new Error('Open prepared result data before capturing a scalar scene.')
  return {source:resultSourceKind.value,run_id:selectedRunId.value,case_id:selectedRunCaseId.value,variant:selectedRunVariant.value,
    region:inventory.value.region,snapshot:selectedSnap.value.name,field:selectedField.value,component:fieldComponent.value,
    colormap:colormap.value,range:{...userRange.value},patches:{...patchVisibility.value},slices:{...sliceVisibility.value},
    internal:internalSurfaceVisible.value,wire:showWire.value,
    clip:sliceTool.value && clipPlane?{origin:Array.from(clipPlane.getOrigin()),normal:Array.from(clipPlane.getNormal())}:null}
}
let sceneRestoreSequence=0
let sceneApplying=false
async function applySceneSettings(settings,isCurrent=()=>true){
  const sequence=++sceneRestoreSequence
  const current=()=>isCurrent() && sequence===sceneRestoreSequence && !unmounted
  stopPlay();stopLive();loadSeq++;clearStaleResultsView()
  if(!['active','benchmark',undefined].includes(settings.source))throw new Error('Unsupported scene data source.')
  resultSourceKind.value=settings.source || 'active'
  selectedRunId.value=settings.run_id || '';selectedRunCaseId.value=settings.case_id || '';selectedRunVariant.value=settings.variant || ''
  loadedCasePath=''
  await nextTick()
  if(!current())return
  if(!rendererUsable())throw new Error('Result viewport is not ready.')
  if(!grw)initRenderer()
  const data=await fetchInventory({ sceneSettings: settings })
  if(!current())return
  if(!data)throw new Error(error.value || 'Prepared result data is unavailable.')
  const fields=[...(data.fields_volume || []),...(data.fields_boundary || [])]
  if(!settings.field || !fields.includes(settings.field))throw new Error(`Field ${settings.field || '(not selected)'} is unavailable in this source.`)
  const snapshot=data.snapshots.find(row=>row.name===settings.snapshot)
  if(!snapshot)throw new Error(`Time directory ${settings.snapshot || '(not selected)'} is unavailable. Choose an existing saved snapshot.`)
  if(settings.colormap && !Object.hasOwn(COLOR_PRESETS,settings.colormap))throw new Error('The saved colour map is not supported by this viewer.')
  if(settings.range && !settings.range.auto && (!Number.isFinite(settings.range.min) || !Number.isFinite(settings.range.max) || settings.range.max<=settings.range.min))throw new Error('A manual colour range needs finite min < max.')
  const component=Number(settings.component ?? -1)
  if(![-1,0,1,2].includes(component))throw new Error('Unsupported field component.')
  sceneApplying=true
  selectedField.value=settings.field;fieldComponent.value=component
  colormap.value=settings.colormap || 'CoolWarm'
  userRange.value=settings.range?{...settings.range}:{min:null,max:null,auto:true}
  patchVisibility.value={...settings.patches};sliceVisibility.value={...settings.slices}
  internalSurfaceVisible.value=settings.internal ?? true;showWire.value=settings.wire ?? false
  selectedSnap.value=snapshot
  await nextTick();sceneApplying=false
  if(!current())return
  await rebuild()
  if(!current())return
  if(error.value)throw new Error(error.value)
  if(settings.clip){await setSliceTool(true);if(!current())return;clipPlane?.setOrigin(...settings.clip.origin);clipPlane?.setNormal(...settings.clip.normal);refreshInteractiveSlicePipeline();grw?.getRenderWindow()?.render()}
  else await setSliceTool(false)
}

// ---- interactive slicing -------------------------------------------------

function activeDataBounds() {
  const bounds = []
  for (const { actor } of actorsByInternal.values()) bounds.push(actorBounds(actor))
  for (const { actor } of actorsByPatch.values()) bounds.push(actorBounds(actor))
  for (const { actor } of actorsBySlice.values()) bounds.push(actorBounds(actor))
  return mergeBounds(bounds.filter(Boolean))
}

function actorBounds(actor) {
  try {
    const b = actor.getBounds?.()
    if (!Array.isArray(b) || b.length !== 6 || !b.every((v) => Number.isFinite(v))) return null
    return b
  } catch {
    return null
  }
}

function mergeBounds(bounds) {
  if (!bounds.length) return null
  return [
    Math.min(...bounds.map((b) => b[0])),
    Math.max(...bounds.map((b) => b[1])),
    Math.min(...bounds.map((b) => b[2])),
    Math.max(...bounds.map((b) => b[3])),
    Math.min(...bounds.map((b) => b[4])),
    Math.max(...bounds.map((b) => b[5])),
  ]
}

function metricsFromBounds(bounds) {
  const dims = [
    Math.max(bounds[1] - bounds[0], 1e-9),
    Math.max(bounds[3] - bounds[2], 1e-9),
    Math.max(bounds[5] - bounds[4], 1e-9),
  ]
  return {
    center: [
      (bounds[0] + bounds[1]) * 0.5,
      (bounds[2] + bounds[3]) * 0.5,
      (bounds[4] + bounds[5]) * 0.5,
    ],
    dims,
  }
}

function ensureSliceWidget() {
  if (!renderer || !widgetManager) return
  if (!clipPlane) clipPlane = vtkPlane.newInstance({ normal: [0, 0, 1], origin: [0, 0, 0] })
  if (planeWidget) return
  planeWidget = vtkImplicitPlaneWidget.newInstance({
    planeVisible: true,
    outlineVisible: true,
    normalVisible: true,
    originVisible: true,
  })
  planeWidget.setPlaceFactor?.(1.05)
  planeWidgetSub = planeWidget.onWidgetChange(() => {
    syncClipPlaneFromWidget()
    refreshInteractiveSlicePipeline()
    safeRender()
  })
  widgetManager.addWidget(planeWidget)
  updateSliceWidgetPlacement()
}

function updateSliceWidgetPlacement() {
  if (!sliceTool.value || !renderer || !widgetManager) return
  ensureSliceWidget()
  const bounds = activeDataBounds()
  if (!bounds || !planeWidget) return
  const { center, dims } = metricsFromBounds(bounds)
  planeWidget.placeWidget(bounds)
  const axis = dims.indexOf(Math.min(...dims))
  const normal = [0, 0, 0]
  normal[axis] = 1
  const state = planeWidget.getWidgetState()
  if (!state.getOrigin?.()) state.setOrigin(...center)
  if (!state.getNormal?.()) state.setNormal(...normal)
  syncClipPlaneFromWidget()
}

function syncClipPlaneFromWidget() {
  if (!planeWidget || !clipPlane) return
  const state = planeWidget.getWidgetState()
  const origin = state.getOrigin?.() || [0, 0, 0]
  const normal = state.getNormal?.() || [0, 0, 1]
  clipPlane.setOrigin(...origin)
  clipPlane.setNormal(...normal)
}

function updateInteractiveSliceEntry(key, polydata, isMonitorSlice = false) {
  if (!renderer || !polydata) return
  let entry = interactiveSliceActors.get(key)
  if (!entry) {
    const cutter = vtkCutter.newInstance({ cutFunction: clipPlane || vtkPlane.newInstance() })
    const mapper = vtkMapper.newInstance({
      interpolateScalarsBeforeMapping: true,
      scalarVisibility: true,
    })
    mapper.setInputConnection(cutter.getOutputPort())
    const actor = vtkActor.newInstance()
    actor.setMapper(mapper)
    actor.getProperty().setLineWidth(isMonitorSlice ? 1.4 : 2.0)
    actor.getProperty().setOpacity(1.0)
    actor.getProperty().setEdgeVisibility(true)
    actor.getProperty().setEdgeColor(0.04, 0.04, 0.05)
    actor.setVisibility(sliceTool.value)
    renderer.addActor(actor)
    entry = { actor, mapper, cutter }
    interactiveSliceActors.set(key, entry)
  }
  entry.cutter.setInputData(polydata)
  configureInteractiveSliceMapper(entry.mapper)
}

function configureInteractiveSliceMapper(mapper) {
  mapper.setLookupTable(colorTF)
  mapper.setUseLookupTableScalarRange(true)
  mapper.setColorByArrayName(selectedField.value)
  mapper.setScalarMode(4)
  mapper.setScalarVisibility(true)
}

function removeInteractiveSliceEntry(key) {
  const entry = interactiveSliceActors.get(key)
  if (!entry) return
  try {
    renderer?.removeActor(entry.actor)
    entry.actor.delete()
    entry.mapper.delete()
    entry.cutter.delete()
  } catch {}
  interactiveSliceActors.delete(key)
}

function clearInteractiveSliceActors() {
  for (const key of [...interactiveSliceActors.keys()]) removeInteractiveSliceEntry(key)
}

function refreshInteractiveSlicePipeline() {
  const enabled = sliceTool.value && props.active && clipPlane
  for (const { mapper } of actorsByInternal.values()) setInteractiveMapperClipping(mapper, enabled)
  for (const { mapper } of actorsByPatch.values()) setInteractiveMapperClipping(mapper, enabled)
  for (const { mapper } of actorsBySlice.values()) setInteractiveMapperClipping(mapper, enabled)
  for (const { actor, cutter, mapper } of interactiveSliceActors.values()) {
    if (clipPlane) cutter.setCutFunction(clipPlane)
    configureInteractiveSliceMapper(mapper)
    actor.setVisibility(Boolean(enabled))
    actor.modified?.()
  }
}

function setInteractiveMapperClipping(mapper, enabled) {
  mapper.removeAllClippingPlanes()
  if (enabled && clipPlane) mapper.addClippingPlane(clipPlane)
  mapper.modified?.()
}

function setSliceTool(value) {
  sliceTool.value = value
  if (value && widgetManager) {
    ensureSliceWidget()
    updateSliceWidgetPlacement()
    widgetManager.enablePicking()
    planeWidget?.setVisibility?.(true)
    planeWidget?.setPickable?.(true)
  } else if (widgetManager) {
    widgetManager.disablePicking()
    widgetManager.releaseFocus?.()
    planeWidget?.setVisibility?.(false)
    planeWidget?.setPickable?.(false)
  }
  refreshInteractiveSlicePipeline()
  safeRender()
}

// ---- animation ----------------------------------------------------------
const snapshotIndex = computed({
  get() {
    if (!inventory.value || !selectedSnap.value) return 0
    return Math.max(0, inventory.value.snapshots.indexOf(selectedSnap.value))
  },
  set(v) {
    if (!inventory.value?.snapshots?.length) return
    const idx = Math.max(0, Math.min(v, inventory.value.snapshots.length - 1))
    selectedSnap.value = inventory.value.snapshots[idx] ?? null
  },
})

function stepNext() {
  if (!inventory.value?.snapshots?.length) return
  const i = snapshotIndex.value + 1
  if (i >= inventory.value.snapshots.length) {
    if (loop.value) snapshotIndex.value = 0
    else stopPlay()
  } else {
    snapshotIndex.value = i
  }
}

function stepPrev() {
  if (!inventory.value?.snapshots?.length) return
  snapshotIndex.value = snapshotIndex.value - 1
}

function togglePlay() {
  if (playing.value) stopPlay()
  else startPlay()
}

function startPlay() {
  if (!inventory.value?.snapshots?.length) return
  // Auto-lock range while playing so colours stay comparable frame-to-frame.
  if (userRange.value.auto && !lockRange.value) {
    lockRange.value = true
    userRange.value.auto = false
    userRange.value.min = currentRange.value.min
    userRange.value.max = currentRange.value.max
  }
  playing.value = true
  playTimer = setInterval(stepNext, Math.max(50, 1000 / fps.value))
}

function stopPlay() {
  playing.value = false
  if (playTimer) clearInterval(playTimer)
  playTimer = null
  if (lockRange.value) {
    lockRange.value = false
    userRange.value.auto = true
  }
}

watch(fps, () => {
  if (playing.value) { stopPlay(); startPlay() }
})

function pickError(e) {
  return e?.response?.data?.detail
    ? typeof e.response.data.detail === 'string'
      ? e.response.data.detail
      : JSON.stringify(e.response.data.detail)
    : e.message
}

function resultUrlsForSnapshot(snap) {
  if (!inventory.value || !snap) return []
  const baseDir = `/api${snap.static_url.replace('internal.vtu', 'boundary')}`
  const urls = []
  const internalSurface = internalSurfaceForSnapshot(snap)
  if (internalSurface) urls.push(`/api${internalSurface.static_url}`)
  urls.push(...inventory.value.boundary_patches.map((p) => `${baseDir}/${p}.vtp`))
  for (const s of pickSlicesForTime(inventory.value.slices || [], snap.time)) {
    urls.push(`/api${s.static_url}`)
  }
  return urls
}

function primeResultSnapshots() {
  if (!props.active || !selectedSnap.value || !inventory.value?.snapshots?.length) return
  const idx = inventory.value.snapshots.indexOf(selectedSnap.value)
  if (idx < 0) return
  const candidates = inventory.value.snapshots.slice(idx+1,idx+3)
  const identity = resultIdentity.value
  const sequence = ++primeSeq
  // Speculation is serial and never resubmits a failed foreground read.
  const run = async () => {
    for (const snap of candidates) {
      for (const url of resultUrlsForSnapshot(snap)) {
        if (sequence !== primeSeq || disposed || !props.active || identity !== resultIdentity.value) return
        try { await getCachedPolyData(url, identity, resultReads.signal) }
        catch { return }
      }
    }
  }
  if ('requestIdleCallback' in window) window.requestIdleCallback(run, { timeout: 1500 })
  else setTimeout(run, 0)
}

// ---- Flame iso-surfaces --------------------------------------------------

function flameSnapshotEntry() {
  if (!flameInventory.value || !selectedSnap.value) return null
  return flameInventory.value.snapshots.find(s => s.name === selectedSnap.value.name) || null
}

function clearFlameActors() {
  for (const { actor, mapper, reader } of flameActorsByKey.values()) {
    try { renderer.removeActor(actor); actor.delete(); mapper.delete(); reader?.delete?.() } catch {}
  }
  flameActorsByKey.clear()
}

async function rebuildFlameForSnapshot() {
  clearFlameActors()
  if (!flameMode.value || !flameInventory.value || !selectedSnap.value) return
  const entry = flameSnapshotEntry()
  if (!entry || !entry.files?.length) return
  const prefix = flameInventory.value.static_url_prefix
  const seq = loadSeq
  const identity = resultIdentity.value
  const render = renderSeq
  const jobs = entry.files.map(async (f) => {
    if (!flameLevelVisible.value[f.level]) return
    const url = `/api${prefix}/${entry.name}/${f.file}`
    const asset = await getCachedPolyData(url, identity, resultReads.signal)
    const { polydata } = asset
    if (render !== renderSeq || seq !== loadSeq || identity !== resultIdentity.value || disposed || !renderer) return
    if (asset.stale) return
    if (!polydata || polydata.getNumberOfPoints() === 0) return
    const mapper = vtkMapper.newInstance({ scalarVisibility: false })
    mapper.setInputData(polydata)
    const actor = vtkActor.newInstance()
    actor.setMapper(mapper)
    const style = flameStyleFor(f.level)
    actor.getProperty().setColor(...style.color)
    actor.getProperty().setOpacity(style.opacity)
    // "Emissive" look in vtk.js: full ambient, no diffuse → no shading
    // gradient → looks uniformly self-lit like a flame.
    actor.getProperty().setAmbient(1.0)
    actor.getProperty().setDiffuse(0.0)
    actor.getProperty().setSpecular(0.0)
    actor.setForceTranslucent(true)
    renderer.addActor(actor)
    flameActorsByKey.set(`${entry.name}|${f.level}`, { actor, mapper })
  })
  await Promise.all(jobs)
}

async function ensureFlameExtracted() {
  if (flameInventory.value || flameBusy.value) return
  if (resultSourceKind.value !== 'active' || !props.workflow.geometry?.case_path) return
  flameBusy.value = true
  flameError.value = ''
  try {
    const { data } = await axios.post('/api/results/extract_flame', {
      case_path: props.workflow.geometry.case_path,
      field: 'Qdot',
      levels: [5e4, 2e5, 5e5],
    }, { timeout: 900_000 })
    flameInventory.value = data
  } catch (e) {
    flameError.value = pickError(e)
  } finally {
    flameBusy.value = false
  }
}

async function toggleFlame() {
  if (flameMode.value) {
    flameMode.value = false
    clearFlameActors()
    // restore Stack color/opacity — re-running rebuild() does that
    await rebuild()
    return
  }
  await ensureFlameExtracted()
  if (flameError.value) return
  flameMode.value = true
  await rebuild()
}

watch(flameLevelVisible, async () => {
  const render = renderSeq
  try { await rebuildFlameForSnapshot(); if (render === renderSeq) safeRender() }
  catch (e) { if (render === renderSeq && !axios.isCancel(e)) flameError.value = pickError(e) }
}, { deep: true })

// ---- IC region overlays --------------------------------------------------
// Show the ignition spark / hot-pocket / etc. as fixed-position coloured
// shapes so the user can see where the fire started while watching it
// spread through the time-series.
function rebuildIcOverlays() {
  for (const { actor, mapper, source } of icActors.values()) {
    renderer?.removeActor(actor)
    try { actor.delete(); mapper.delete(); source.delete() } catch {}
  }
  icActors.clear()
  if (!renderer) return
  const regions = props.workflow?.initial?.regions || []
  for (const r of regions) {
    const rgb = IC_ROLE_COLORS_RGB[r.role] ?? IC_ROLE_COLORS_RGB.custom
    let source = null
    if (r.shape === 'sphere' && r.sphere_center && r.sphere_radius) {
      source = vtkSphereSource.newInstance({
        center: [...r.sphere_center],
        radius: r.sphere_radius,
        thetaResolution: 32, phiResolution: 24,
      })
    } else if (r.shape === 'box' && r.box_min && r.box_max) {
      const cx = (r.box_min[0] + r.box_max[0]) / 2
      const cy = (r.box_min[1] + r.box_max[1]) / 2
      const cz = (r.box_min[2] + r.box_max[2]) / 2
      source = vtkCubeSource.newInstance({
        center: [cx, cy, cz],
        xLength: Math.max(r.box_max[0] - r.box_min[0], 1e-4),
        yLength: Math.max(r.box_max[1] - r.box_min[1], 1e-4),
        zLength: Math.max(r.box_max[2] - r.box_min[2], 1e-4),
      })
    } else {
      continue
    }
    const mapper = vtkMapper.newInstance({ scalarVisibility: false })
    mapper.setInputConnection(source.getOutputPort())
    const actor = vtkActor.newInstance()
    actor.setMapper(mapper)
    actor.getProperty().setColor(rgb[0], rgb[1], rgb[2])
    actor.getProperty().setOpacity(r.role === 'ignition' ? 0.55 : 0.40)
    actor.getProperty().setEdgeVisibility(true)
    actor.getProperty().setEdgeColor(rgb[0], rgb[1], rgb[2])
    actor.getProperty().setLineWidth(1.4)
    renderer.addActor(actor)
    icActors.set(r.name, { actor, mapper, source })
  }
  safeRender()
}

// ---- lifecycle ----------------------------------------------------------
onMounted(async () => {
  await nextTick()
  if (!rendererUsable()) return
  if(props.sceneMode)return
  await loadRunCatalog()
  if (!rendererUsable()) return
  if (meshPending.value) return
  // A prepared archive may contain VTK without raw numeric time folders.
  initRenderer()
  if (!rendererUsable() || disposed) return
  await fetchInventory()
  if (!rendererUsable() || disposed) return
  if (props.active) await rebuild()
  else primeResultSnapshots()
  if (!rendererUsable() || disposed) return
  rebuildIcOverlays()
  if (props.active && resultSourceKind.value === 'active') startLive()
})

onBeforeUnmount(() => {
  unmounted = true
  clearVideoBlob()
  disposeRenderer()
})

watch(selectedSnap, async () => {
  if(sceneApplying)return
  await rebuild()
  primeResultSnapshots()
})
watch(selectedField, () => {if(!sceneApplying)void rebuild()})
watch(fieldComponent, () => {if(!sceneApplying)void rebuild()})
watch(() => userRange.value.auto, () => applyRange())
watch(() => userRange.value.min, () => { if (!userRange.value.auto) applyRange() })
watch(() => userRange.value.max, () => { if (!userRange.value.auto) applyRange() })
watch(() => props.workflow?.initial?.regions, () => rebuildIcOverlays(), { deep: true })
watch(colormap, () => {
  if(!sceneApplying)applyFirePresetRange()
  applyRange()
})
watch(() => props.active, async (active) => {
  if (!active) {
    cancelResultReads()
    busy.value = false
    stopPlay()
    stopLive()
    widgetManager?.disablePicking?.()
    pauseInteractor()
    try { grw?.setContainer?.(null) } catch {}
    return
  }
  if(props.sceneMode)return
  if (meshPending.value) {
    clearStaleResultsView()
    return
  }
  await nextTick()
  if (!rendererUsable()) return
  if (!grw) {
    initRenderer()
    await fetchInventory()
    if (!rendererUsable() || disposed) return
    if (inventory.value && selectedSnap.value) await rebuild()
    if (!rendererUsable() || disposed) return
    rebuildIcOverlays()
    if (resultSourceKind.value === 'active') startLive()
    return
  }
  if (!container.value) return
  try { grw?.setContainer?.(container.value) } catch {}
  resumeInteractor()
  safeResize()
  if (inventory.value && selectedSnap.value) await rebuild()
  if (!rendererUsable() || disposed) return
  if (sliceTool.value) setSliceTool(true)
  safeRender()
  if (resultSourceKind.value === 'active') startLive()
})
watch(meshPending, async (pending, previous) => {
  if (pending) {
    clearStaleResultsView()
  } else if (previous && props.active) {
    await nextTick()
    if (!rendererUsable()) return
    initRenderer()
    await fetchInventory()
    if (!rendererUsable() || disposed) return
    if (inventory.value && selectedSnap.value) await rebuild()
    if (!rendererUsable() || disposed) return
    rebuildIcOverlays()
    startLive()
  }
})
watch(() => props.workflow.geometry?.case_path, async (value) => {
  resetCaseScopedResultsState()
  await loadRunCatalog()
  if (!value || !props.active || !rendererUsable()) return
  if (meshPending.value) return
  await nextTick()
  if (!rendererUsable()) return
  initRenderer()
  await fetchInventory()
  if (!rendererUsable() || disposed) return
  if (inventory.value && selectedSnap.value) await rebuild()
  if (!rendererUsable() || disposed) return
  rebuildIcOverlays()
  startLive()
})
watch(noResultsAvailable, async (unavailable, previous) => {
  if (unavailable) {
    clearStaleResultsView()
    if (props.active && resultSourceKind.value === 'active') startLive()
    return
  }
  if (previous && props.active && props.workflow.geometry?.case_path && !inventory.value?.snapshots?.length && !chooseRegion.value) {
    await nextTick()
    if (!rendererUsable()) return
    if (!grw) initRenderer()
    if (!rendererUsable() || disposed) return
    await fetchInventory({ action: 'refresh' })
    if (!rendererUsable() || disposed) return
    if (inventory.value && selectedSnap.value) await rebuild()
    if (!rendererUsable() || disposed) return
    rebuildIcOverlays()
    startLive()
  }
})
watch(() => props.cameraState, (state) => {
  if (state) applyCameraState(state)
})

async function confirmDisplayed(casePath) {
  const seq = loadSeq
  const key = sceneKey.value
  const empty = meshPending.value || emptyResultsView.value
  const current = () => props.active && (empty || !disposed) && seq === loadSeq && key === sceneKey.value
    && canonicalCasePath(props.workflow.geometry?.case_path) === canonicalCasePath(casePath)
  if (!current()) return { status: 'pending' }
  if (resultSourceKind.value !== 'active') return { status: 'conflict', detail: 'Results displays a historical run, not the linked Case. Select Active Case to resume display acknowledgement.' }
  if (error.value) return { status: 'failed', detail: error.value }
  if (!empty && (busy.value || renderedSceneKey !== key || !grw)) return { status: 'pending' }
  try {
    if (!empty) grw.getRenderWindow().render()
    const shown = await nextVisibleFrame()
    return { status: shown && current() ? 'ready' : 'pending', view: empty ? 'results_unavailable' : 'results' }
  } catch (error) {
    return { status: 'failed', detail: error.message }
  }
}
defineExpose({ resetView, captureScreenshot, resolveAnnotationMarks, getAnnotationContext, confirmDisplayed,captureSceneSettings,applySceneSettings })
</script>

<template>
  <div class="h-full flex flex-col bg-white min-w-0"
       data-testid="result-viewport" :data-scene-field="selectedField" :data-scene-snapshot="selectedSnap?.name || ''" :data-scene-colormap="colormap"
       :data-scene-range="JSON.stringify(userRange)" :data-scene-patches="JSON.stringify(patchVisibility)"
       :data-slice-tool-active="sliceTool ? 'true' : 'false'" :data-sampling-overlay="samplingOverlayReady">
    <div v-if="postProcessingPreview?.location && postProcessingPreview.visible !== false" data-testid="post-result-location-preview" class="px-3 py-2 text-xs text-slate-700 bg-blue-50" role="status">{{postProcessingPreview.location.name}} · {{uiText(samplingReference.location && !samplingOverlayReady?'results.referenceUnavailable':'results.'+samplingReference.status)}}</div>
    <header class="px-3 min-h-9 py-1 border-b border-slate-200 flex flex-wrap items-center gap-2 shrink-0 bg-gray-50 text-xs">
      <span class="text-slate-900 font-semibold tracking-widest uppercase">Results · VTK.js</span>
      <select v-model="resultSourceKind" :disabled="sceneMode" @change="switchResultSource"
        class="rounded bg-white border border-slate-300 px-1 py-0.5 text-[10px] text-slate-800"
        title="Choose the active workspace case or an immutable Benchmark run">
        <option value="active">Active case</option>
        <option value="benchmark" :disabled="!runCatalog.length">Benchmark run</option>
      </select>
      <template v-if="resultSourceKind === 'benchmark'">
        <select v-model="selectedRunId" :disabled="sceneMode" @change="normalizeRunSelection('run'); switchResultSource()"
          class="max-w-36 rounded bg-white border border-slate-300 px-1 py-0.5 font-mono text-[10px]">
          <option v-for="run in runCatalog" :key="run.id" :value="run.id">{{ run.id }}</option>
        </select>
        <select v-model="selectedRunCaseId" :disabled="sceneMode" @change="normalizeRunSelection('case'); switchResultSource()"
          class="max-w-44 rounded bg-white border border-slate-300 px-1 py-0.5 font-mono text-[10px]">
          <option v-for="item in selectedRun?.cases || []" :key="item.id" :value="item.id">{{ item.id }}</option>
        </select>
        <select v-model="selectedRunVariant" :disabled="sceneMode" @change="switchResultSource"
          class="rounded bg-white border border-slate-300 px-1 py-0.5 font-mono text-[10px]">
          <option v-for="variant in selectedRunCase?.variants || []" :key="variant.id" :value="variant.id">
            {{ variant.id }} · {{ variant.solver_time_count }} times
          </option>
        </select>
        <span v-if="selectedRunVariantInfo" class="text-[9px] text-slate-500 whitespace-nowrap">
          {{ selectedRunCase?.highest_level || '—' }} · t={{ selectedRunVariantInfo.solver_latest_time ?? '—' }} s
        </span>
      </template>
      <select v-if="inventory?.available_regions?.length > 1"
        :value="selectedRegion || ''" @change="switchResultRegion"
        :disabled="busy || sceneMode"
        title="OpenFOAM result region"
        class="rounded bg-blue-50 border border-blue-200 px-1 py-0.5 font-mono text-[10px] text-blue-700 disabled:opacity-50">
        <option v-if="chooseRegion" value="" disabled>{{ uiText('results.chooseRegion') }}</option>
        <option v-for="region in inventory.available_regions" :key="region" :value="region">{{ region }}</option>
      </select>
      <span v-else-if="inventory?.region" class="rounded bg-blue-50 border border-blue-200 px-1 py-0.5 font-mono text-[10px] text-blue-700">
        {{ inventory.region }}
      </span>
      <select
        v-if="inventory?.snapshots?.length > 1"
        v-model="selectedSnap"
        title="Result time"
        class="bg-white border border-slate-300 rounded px-1 py-0.5 text-xs text-slate-800"
      >
        <option v-for="s in inventory.snapshots" :key="s.name" :value="s">
          {{ frameLabel(s) }}  ({{ s.name }})
        </option>
      </select>
      <span v-else-if="selectedSnap" title="Result time" class="font-mono text-slate-700">
        {{ frameLabel(selectedSnap) }}<span class="sr-only"> ({{ selectedSnap.name }})</span>
      </span>
      <span v-if="previewBehind" class="text-amber-800" role="status">{{ uiText('results.newerSolverTime') }}</span>
      <span class="text-slate-300">·</span>
      <span v-if="selectedSnap && inventory?.boundary_patches?.length && !internalSurfaceForSnapshot(selectedSnap) && !inventory?.slices?.length && !sliceTool && !flameMode"
        class="text-[11px] text-amber-800" role="status">{{ uiText('results.boundaryPreviewOnly') }}</span>
      <select v-model="selectedField" :disabled="!availableFields.length"
        title="Result field"
        class="bg-white border border-slate-300 rounded px-1 py-0.5 text-xs text-slate-800">
        <option v-for="f in availableFields" :key="f">{{ f }}</option>
      </select>
      <select v-if="isVector" v-model.number="fieldComponent"
        class="bg-white border border-slate-300 rounded px-1 py-0.5 text-xs text-slate-800">
        <option :value="-1">|U|</option>
        <option :value="0">Ux</option>
        <option :value="1">Uy</option>
        <option :value="2">Uz</option>
      </select>
      <span class="text-slate-300">·</span>
      <select v-model="colormap" title="Color map preset"
        class="bg-white border border-slate-300 rounded px-1 py-0.5 text-xs text-slate-800">
        <option value="BlackBody">BlackBody</option>
        <option value="Inferno">Inferno</option>
        <option value="CoolWarm">CoolWarm</option>
        <option value="Viridis">Viridis</option>
      </select>
      <span class="text-slate-300">·</span>
      <label class="text-[10px] text-slate-700 inline-flex items-center gap-1">
        <input type="checkbox" v-model="userRange.auto" /> auto range
      </label>
      <template v-if="!userRange.auto">
        <input v-model.number="userRange.min" type="number" step="any" placeholder="min"
          class="w-16 bg-white border border-slate-300 rounded px-1 py-0.5 text-[11px] text-slate-800 font-mono" />
        <input v-model.number="userRange.max" type="number" step="any" placeholder="max"
          class="w-16 bg-white border border-slate-300 rounded px-1 py-0.5 text-[11px] text-slate-800 font-mono" />
      </template>
      <span class="ml-auto flex items-center gap-2">
        <button v-if="resultSourceKind === 'benchmark'" @click="videoPanelOpen = !videoPanelOpen"
          class="px-2 py-0.5 rounded border border-slate-300 hover:border-blue-500 text-slate-700 bg-white">
          videos ({{ runVideos.length }})
        </button>
        <button @click="toggleWire" class="px-2 py-0.5 rounded border border-slate-300 hover:border-blue-500 text-slate-700 bg-white">
          {{ showWire ? 'hide wire' : 'show wire' }}
        </button>
        <button @click="resetView" class="px-2 py-0.5 rounded border border-slate-300 hover:border-blue-500 text-slate-700 bg-white">
          reset view
        </button>
        <button v-if="!sceneMode" @click="fetchInventory({ action: 'refresh', preserveSelection: true })"
          :disabled="busy || meshPending" :title="uiText('results.refreshInventory')"
          class="px-2 py-0.5 rounded border border-slate-300 hover:border-blue-500 text-slate-700 bg-white disabled:opacity-40">
          {{ uiText('common.refresh') }}
        </button>
        <button v-if="canExport" @click="fetchInventory({ action: 'export', preserveSelection: true })"
          :disabled="busy"
          class="px-2 py-0.5 rounded border border-slate-300 hover:border-blue-500 text-slate-700 bg-white disabled:opacity-40">
          {{ uiText(selectedSnap ? 'results.reExportVtk' : 'results.exportVtk') }}
        </button>
      </span>
    </header>

    <!-- animation toolbar -->
    <div v-if="inventory?.snapshots?.length > 1"
         class="px-3 h-9 border-b border-slate-200 flex items-center gap-2 shrink-0 bg-gray-50 text-xs">
      <button @click="stepPrev"
        :disabled="snapshotIndex === 0"
        class="px-2 py-0.5 rounded border border-slate-300 hover:border-blue-500 text-slate-700 bg-white disabled:opacity-40">
        ◀
      </button>
      <button @click="togglePlay"
        class="px-2 py-0.5 rounded border w-12 text-center"
        :class="playing ? 'bg-rose-600 border-rose-600 text-white' : 'border-blue-500 text-blue-700 hover:bg-blue-50 bg-white'">
        {{ playing ? '■ stop' : '▶ play' }}
      </button>
      <button @click="stepNext"
        :disabled="snapshotIndex === inventory.snapshots.length - 1 && !loop"
        class="px-2 py-0.5 rounded border border-slate-300 hover:border-blue-500 text-slate-700 bg-white disabled:opacity-40">
        ▶
      </button>
      <span class="text-slate-300">·</span>
      <input type="range"
        :min="0" :max="inventory.snapshots.length - 1"
        :value="snapshotIndex" @input="snapshotIndex = +$event.target.value"
        class="flex-1 max-w-xs accent-blue-600" />
      <span class="font-mono text-[11px] text-slate-700">
        {{ snapshotIndex + 1 }} / {{ inventory.snapshots.length }}
      </span>
      <span class="text-slate-300">·</span>
      <label class="inline-flex items-center gap-1 text-slate-600">
        <span class="text-[10px]">fps</span>
        <input v-model.number="fps" type="number" min="1" max="30"
          class="w-12 bg-white border border-slate-300 rounded px-1 py-0.5 text-[11px] font-mono" />
      </label>
      <label class="inline-flex items-center gap-1 text-slate-600 text-[10px]">
        <input type="checkbox" v-model="loop" /> loop
      </label>
      <span v-if="liveWatching" class="inline-flex items-center gap-1 text-[10px] text-emerald-700" title="Automatically checks for stable new solver writes">
        <span class="w-1.5 h-1.5 rounded-full bg-emerald-500"></span>live
      </span>
      <span class="text-slate-300">·</span>
      <button v-if="!sceneMode && resultSourceKind === 'active' && inventory.region === 'region0'" @click="toggleFlame" :disabled="flameBusy"
        class="px-2 py-0.5 rounded border text-[11px] disabled:opacity-60"
        :class="flameMode ? 'bg-rose-600 border-rose-600 text-white' : 'border-rose-500 text-rose-700 bg-white hover:bg-rose-50'"
        :title="flameMode ? 'Hide volumetric flame iso-surface' : 'Extract Qdot iso-surfaces and overlay as a glowing 3D flame'">
        {{ flameBusy ? 'extracting…' : (flameMode ? '🔥 flame on' : '🔥 flame') }}
      </button>
      <span class="ml-auto text-[10px] text-slate-500">
        t = <span class="font-mono text-slate-800">{{ selectedSnap?.time?.toFixed(3) ?? '—' }}</span>
      </span>
    </div>

    <div class="flex-1 relative">
      <div ref="container" class="absolute inset-0 bg-white"></div>

      <div v-if="meshPending" data-testid="no-results-state"
           class="absolute inset-0 z-50 bg-white/90 flex items-center justify-center">
        <div class="max-w-sm rounded border border-amber-300 bg-amber-50 px-4 py-3 text-center shadow-sm">
          <div class="text-sm font-semibold text-amber-900">No results available for this case</div>
          <div class="mt-1 text-[10px] leading-relaxed text-amber-800">
            The previous results were cleared. Generate the new mesh and run the solver before opening Results.
          </div>
        </div>
      </div>
      <div v-else-if="emptyResultsView" data-testid="no-results-state"
           class="absolute inset-0 z-50 bg-white flex items-center justify-center">
        <div class="rounded border border-slate-300 bg-white px-5 py-4 text-center shadow-sm">
          <div v-if="chooseRegion" class="text-sm text-slate-800">{{ uiText('results.chooseRegion') }}</div>
          <div v-else-if="inventory?.available_regions?.length > 1" class="text-sm text-slate-800">
            {{ uiText('results.noRegionPreview') }}
          </div>
          <div v-else-if="!noResultsAvailable" class="text-sm text-slate-800">{{ uiText('results.noVtk') }}</div>
          <template v-else>
            <div class="text-sm font-semibold text-slate-800">
              {{ liveWatching ? 'Waiting for the first saved result' : 'No results available for this case' }}
            </div>
            <div class="mt-1 text-[10px] text-slate-500">
              {{ liveWatching ? uiText('results.exportAfterWrite') : 'Run the solver or choose a manifest-backed Benchmark run.' }}
            </div>
          </template>
        </div>
      </div>
      <div v-if="busy && !meshPending" class="absolute top-2 left-1/2 -translate-x-1/2 bg-slate-900/85 text-white text-[11px] px-2 py-0.5 rounded font-mono pointer-events-none">
        loading…
      </div>
      <div v-if="error" role="alert" class="absolute z-[51] top-2 left-1/2 -translate-x-1/2 bg-rose-600 text-white text-[11px] px-3 py-1 rounded max-w-md text-center">
        {{ error }}
      </div>

      <div v-if="videoPanelOpen && resultSourceKind === 'benchmark'"
        class="absolute z-40 right-3 bottom-3 w-[520px] max-w-[calc(100%-24px)] rounded-lg border border-slate-300 bg-white/95 shadow-xl overflow-hidden">
        <div class="flex items-center gap-2 border-b border-slate-200 bg-slate-50 px-3 py-2 text-[11px]">
          <span class="font-semibold text-slate-800">Simulation Result videos</span>
          <select v-if="runVideos.length" :value="selectedVideo?.manifest_path" @change="selectVideo(runVideos[$event.target.selectedIndex])"
            class="min-w-0 flex-1 rounded border border-slate-300 bg-white px-1 py-0.5 font-mono text-[10px]">
            <option v-for="video in runVideos" :key="video.manifest_path" :value="video.manifest_path">
              {{ video.region || 'region0' }} · {{ video.field_label }} · {{ video.time_range_s?.[0] }}–{{ video.time_range_s?.[1] }} s · {{ video.fps }} fps
            </option>
          </select>
          <button @click="videoPanelOpen = false" class="text-slate-500 hover:text-slate-900">×</button>
        </div>
        <div v-if="videoBusy" class="h-64 grid place-items-center text-xs text-slate-500">loading video…</div>
        <div v-else-if="videoError" class="p-4 text-xs text-rose-700">{{ videoError }}</div>
        <div v-else-if="videoBlobUrl" class="bg-black">
          <video :src="videoBlobUrl" controls playsinline class="block w-full aspect-video"></video>
          <div class="flex items-center gap-3 bg-white px-3 py-2 text-[10px] text-slate-600">
            <span>{{ selectedVideo?.resolution?.join('×') }} · H.264 · {{ selectedVideo?.unit }}</span>
            <span class="font-mono">{{ selectedVideo?.media_run_id }}</span>
            <a :href="videoBlobUrl" :download="selectedVideo?.video"
              class="ml-auto rounded border border-blue-300 px-2 py-0.5 text-blue-700 hover:bg-blue-50">download MP4</a>
            <button @click="downloadVideoManifest"
              class="rounded border border-slate-300 px-2 py-0.5 text-slate-700 hover:bg-slate-50">manifest</button>
          </div>
        </div>
        <div v-else class="h-40 grid place-items-center text-xs text-slate-500">
          No G4 Simulation Result video for this variant.
        </div>
      </div>

      <details class="absolute top-3 right-3 z-30 max-w-[calc(100%-24px)] bg-white/95 border border-slate-200 rounded shadow-sm">
        <summary class="cursor-pointer px-3 py-2 text-sm font-semibold text-slate-700" data-testid="results-layers-menu">{{ uiText('results.displayLayers') }}</summary>
        <div class="max-h-64 overflow-auto space-y-2 border-t border-slate-200 px-3 py-2 text-xs">
        <label class="inline-flex items-center gap-1 px-2 py-0.5 rounded border border-slate-300 hover:border-blue-500 text-slate-700 bg-white cursor-pointer select-none">
          <input type="checkbox" :checked="sliceTool" @change="setSliceTool($event.target.checked)" />
          <span>{{ uiText('results.interactiveSliceLayer') }}</span>
        </label>
        <div v-if="inventory?.internal_surfaces?.length" class="space-y-1">
          <div class="text-[9px] uppercase tracking-widest text-slate-500">{{ uiText('results.savedSectionsLayer') }}</div>
          <label class="flex items-center gap-1.5 cursor-pointer">
            <input type="checkbox" :checked="internalSurfaceVisible" @change="toggleInternalSurface()" />
            <span class="font-mono text-slate-800">{{ uiText('results.centerSectionLayer') }}</span>
          </label>
        </div>
        <label v-if="samplingReference.location" class="flex items-center gap-1.5 cursor-pointer">
          <input type="checkbox" :checked="postProcessingPreview.visible !== false" @change="emit('sampling-visibility', $event.target.checked)" />
          <span>{{ uiText('results.samplingLocationOutline') }}</span>
        </label>
        <div v-if="inventory?.slice_monitors?.length" class="space-y-1 pt-1 border-t border-slate-200">
          <div class="text-[9px] uppercase tracking-widest text-slate-500">
            {{ uiText('results.sampledSectionsLayer') }}
          </div>
          <label v-for="m in inventory.slice_monitors" :key="m"
            class="flex items-center gap-1.5 cursor-pointer">
            <input type="checkbox" :checked="sliceVisibility[m] ?? false" @change="toggleSlice(m)" />
            <span class="font-mono text-slate-800">{{ m }}</span>
          </label>
        </div>
        <div v-if="flameMode" class="space-y-1 pt-1 border-t border-slate-200">
          <div class="text-[9px] uppercase tracking-widest text-rose-600">
            Flame (Qdot iso)
          </div>
          <label v-for="s in FLAME_STYLE" :key="s.level"
            class="flex items-center gap-1.5 cursor-pointer">
            <input type="checkbox" :checked="flameLevelVisible[s.level]"
                   @change="flameLevelVisible[s.level] = !flameLevelVisible[s.level]" />
            <span class="inline-block w-3 h-3 rounded-sm"
                  :style="{ background: `rgb(${(s.color[0]*255)|0},${(s.color[1]*255)|0},${(s.color[2]*255)|0})`,
                            opacity: s.opacity + 0.15 }" />
            <span class="font-mono text-slate-800">{{ s.level >= 1e6 ? (s.level/1e6).toFixed(1) + 'M' : (s.level/1e3).toFixed(0) + 'K' }} W/m³</span>
          </label>
        </div>
          <section v-if="inventory?.boundary_patches?.length" class="space-y-1 border-t border-slate-200 pt-2" :style="{ fontSize: 11 * patchLegendScale + 'px' }">
        <div class="flex items-center justify-between gap-3 mb-1">
          <div class="uppercase tracking-widest text-slate-500" :style="{ fontSize: `${9 * patchLegendScale}px` }">{{ uiText('results.boundaryPatchesLayer') }}</div>
          <div class="flex items-center gap-1">
            <div class="inline-flex rounded border border-slate-300 overflow-hidden bg-white">
            <button type="button" class="w-5 h-5 leading-none text-slate-600 hover:bg-slate-100 disabled:opacity-35"
                    :disabled="patchLegendScale <= 0.75" title="Smaller patch legend" @click="resizePatchLegend(-0.1)">−</button>
            <button type="button" class="w-5 h-5 leading-none border-l border-slate-300 text-slate-600 hover:bg-slate-100 disabled:opacity-35"
                    :disabled="patchLegendScale >= 1.6" title="Larger patch legend" @click="resizePatchLegend(0.1)">+</button>
            </div>

          </div>
        </div>
        <label v-for="name in inventory.boundary_patches" :key="name"
               class="flex items-center gap-2 whitespace-nowrap cursor-pointer select-none"
               :class="(patchVisibility[name] ?? true) ? 'text-slate-800' : 'text-slate-400'">
          <input type="checkbox" :checked="patchVisibility[name] ?? true" @change="togglePatch(name)" />
          <span class="inline-block rounded-sm border border-slate-300 shrink-0"
                :style="{ width: `${12 * patchLegendScale}px`, height: `${12 * patchLegendScale}px`, background: patchColorCss(name) }" />
          <span class="font-mono">{{ name }}</span>
        </label>
          </section>
        </div>
      </details>
      <div v-if="flameError" class="absolute top-12 left-1/2 -translate-x-1/2 bg-rose-600 text-white text-[11px] px-3 py-1 rounded max-w-md text-center">
        flame extract: {{ flameError }}
      </div>

      <!-- field range readout (bottom-right) -->
      <div class="absolute bottom-3 right-3 bg-white/95 backdrop-blur border border-slate-200 rounded px-3 py-2 text-[11px] text-right space-y-0.5 shadow-sm pointer-events-none">
        <div class="text-[9px] uppercase tracking-widest text-slate-500">{{ selectedField }}{{ isVector && fieldComponent === -1 ? ' (|·|)' : '' }}</div>
        <div><span class="text-slate-500">min</span> <span class="text-slate-900 font-mono">{{ currentRange.min.toFixed(3) }}</span></div>
        <div><span class="text-slate-500">max</span> <span class="text-slate-900 font-mono">{{ currentRange.max.toFixed(3) }}</span></div>
      </div>
    </div>
  </div>
</template>
