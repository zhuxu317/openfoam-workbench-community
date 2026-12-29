<script setup>
import { useSurfaces } from '../lib/surfaceSelection'
import RegionalSurfaces from './RegionalSurfaces.vue'
import { meshHit, projectRay } from '../utils/samplingPicking.js'
import { formatCount, uiText } from '../i18n/index.js'
import { setupText as tr } from '../utils/guidedSetup'
import { computed, ref, watch, onMounted, onBeforeUnmount, onActivated, onDeactivated, nextTick } from 'vue'
import ViewportSelectionModes from './ViewportSelectionModes.vue'
import ReferenceActions from './ReferenceActions.vue'
import ReferenceLabel from './ReferenceLabel.vue'

import '@kitware/vtk.js/Rendering/Profiles/Geometry'
import vtkGenericRenderWindow from '@kitware/vtk.js/Rendering/Misc/GenericRenderWindow'
import { documentCamera, documentAnnotations, FIGURE_WIDTH, FIGURE_HEIGHT } from '../utils/documentFigures.js'
import vtkActor from '@kitware/vtk.js/Rendering/Core/Actor'
import vtkMapper from '@kitware/vtk.js/Rendering/Core/Mapper'
import vtkPolyData from '@kitware/vtk.js/Common/DataModel/PolyData'
import vtkDataArray from '@kitware/vtk.js/Common/Core/DataArray'
import { Eye, EyeOff, Focus } from '@lucide/vue'
import vtkCellPicker from '@kitware/vtk.js/Rendering/Core/CellPicker'
import vtkPlane from '@kitware/vtk.js/Common/DataModel/Plane'
import vtkCutter from '@kitware/vtk.js/Filters/Core/Cutter'
import vtkWidgetManager from '@kitware/vtk.js/Widgets/Core/WidgetManager'
import vtkImplicitPlaneWidget from '@kitware/vtk.js/Widgets/Widgets3D/ImplicitPlaneWidget'
import { applyViewportInteractionStyle, installVtkWheelPan } from '../utils/vtkViewportInteraction'
import { layoutViewportLabels, surfaceLabelAnchor } from '../utils/viewportLabels'
import { samplingGeometry, samplingPreview } from '../utils/postProcessingObjects'
let removeMeshWheel
import { getCachedPolyData, getMeshPreview, getCaseAssetEpoch } from '../stores/caseAssets'
import { patchColor, patchColorCss } from '../utils/patchColors'
import { canonicalCasePath, workflowMeshAvailable, workflowMeshPending } from '../utils/caseScope'
import { nextVisibleFrame } from '../utils/renderReadiness'
import { geometryGroupAppearance } from '../utils/geometryBrowser'
import { rectangularGeometryFaces, matchBoundaryCells, filterGroupedCells, meshGroupCoverage, buildSurfaceTopology, connectedSurfaceCells, meshBodySelection } from '../utils/meshGeometryGroups'

const props = defineProps({
  workflow: { type: Object, required: true },
  highlightPatch: { type: String, default: '' },
  active: { type: Boolean, default: true },
  cameraState: { type: Object, default: null },
  hoverParam: { type: String, default: '' },
  meshGeneration: Object,
  blockMeshGenerationState: { type: String, default: 'idle' },
  blockMeshGenerationError: { type: String, default: '' },
  postProcessingPreview: { type: Object, default: null },
})
const emit = defineEmits(['camera-change', 'preview-mesh', 'generate-mesh', 'patch-action', 'reference', 'open-mesh-overview', 'mesh-environment'])

const INTERNAL_COLOR = [0.61, 0.64, 0.69]
const FALLBACK_COLOR = [0.62, 0.66, 0.72]
const SURFACE_FILM_COLOR = [0.02, 0.64, 0.82]

const container = ref(null)
const busy = ref(false)
const error = ref('')
const inventory = ref(null)
const previewCache = ref(null)
const ventola = computed(() => props.workflow.caseStatus?.boundary_review?.adapter === 'ventola-v1')
const regional = useSurfaces()
const regionalIds = computed(() => regional?.mapped ? regional.shown : [])
const regionalPreview = computed(() => props.workflow.caseStatus?.mesh_evidence?.preview)
const loadedCount = ref(0)
const totalCount = ref(0)
const meshReady = ref(false)
const sliceTool = ref(false)
const sliceAxis = ref('z')
const internalLoading = ref(false)
const meshSlices = ref([])
const activeSliceId = ref(null)
const patchLegendScale = ref(1)
const patchPanelOpen = ref(!regional?.mapped)
const patchVisibility = ref({})
const planarGridVisible = ref(true)
const boundarySurfaceVisible = ref(true)
const boundaryEdgesVisible = ref(true)
const comparisonEdges = ref(false)
const comparing = computed(() => regionalIds.value.length > 1)
const displayEdges = computed({
  get: () => comparing.value ? comparisonEdges.value : boundaryEdgesVisible.value,
  set: value => { (comparing.value ? comparisonEdges : boundaryEdgesVisible).value = value },
})
const patchNamesVisible = ref(true)
const dimensionsVisible = ref(true)
const fullCellEdgesVisible = ref(false)
const surfaceFilmVisible = ref(true)
const patchLabels = ref([])
const dimensionLabels = ref([])
const samplingReference = computed(() => samplingPreview(props.postProcessingPreview, props.workflow.geometry?.case_path,
  props.postProcessingPreview?.sameInputs ? props.postProcessingPreview.location?.source_id : 'case'))
const samplingOverlay = ref(null)
const selectedDimension = ref('')
const selectedPatch = ref('')
const selectedSurface = ref(null)
const selectionMode = ref('face')
const hiddenGeometryGroups = ref([])
const hiddenGeometryFaces = ref([])
const hiddenMeshCells = ref({})
const isolatedGeometryGroup = ref('')
const selectedGeometryGroup = ref('')
const groupMappingTick = ref(0)
const groupAppearance = computed(() => geometryGroupAppearance(props.workflow))
const meshGeometryGroups = computed(() => {
  groupMappingTick.value
  return meshGroupCoverage(groupAppearance.value.groups, [...actorsByPatch.values()].map(entry => entry.groupCells || []))
})
const visibleBoundaryCells = computed(() => {
  groupMappingTick.value
  return [...actorsByPatch.values()].reduce((total, entry) => total + (entry.groupVisibleCount ?? entry.groupCells?.length ?? 0), 0)
})
const patchContextMenu = ref(null)
const meshLayerState = ref({ boundarySurfaces: 0, boundaryEdges: 0, surfaceFilm: 0, internal: 0, slices: 0, visibleSlices: 0, total: 0 })

// vtk.js handles (kept outside reactive — no Vue proxy overhead)
let grw = null
let renderer = null
let resizeObs = null
let renderActive = false
// `disposed` is temporary (the renderer is torn down but this component may re-init on a
// view or Case change). `unmounted` is permanent, so an in-flight async continuation can
// never resurrect a detached component after Vue has removed it.
let disposed = false
let unmounted = false
let loadSeq = 0
let meshAssetsController

function cancelMeshAssets() {
  meshAssetsController?.abort()
  meshAssetsController = undefined
}
let widgetManager = null
let planeWidget = null
let planeWidgetSub = null
let clipPlane = null
const actorsByPatch = new Map()
const sliceEntries = new Map()
const internalGridEntries = new Map()
let surfaceFilmEntry = null
let meshBounds = null
let loadedAssetEpoch = -1
let cameraSub = null
let overlaySubscriptions = []
let overlayResizeObs = null
let labelMeasure = null
let applyingCameraState = false
let nextSliceId = 1
let interactionStyle = null
let cellPicker = null
let overlayFrame = 0
let meshPointerStart = null

const blockMeshDimensions = computed(() => (
  props.workflow.geometry?.params?.blockmesh_summary?.editable_dimensions || []
))
const isTwoDimensionalBlockMesh = computed(() => (
  props.workflow.geometry?.params?.source === 'openfoam-blockmesh'
  && props.workflow.geometry?.params?.dimensionality?.dimensionality === 2
))

const availableSliceAxes = computed(() => {
  const axes = (previewCache.value?.internal_grid?.sections || []).map((section) => section.axis)
  return axes.length ? axes : ['z']
})
const meshPending = computed(() => workflowMeshPending(props.workflow))
const retainedMeshOutdated = computed(() => props.workflow.geometry?.params?.mesh_pending === true && workflowMeshAvailable(props.workflow))
const noMeshAvailable = computed(() => (
  !meshPending.value
  && props.workflow.caseStatus?.has_mesh === false
  && !workflowMeshAvailable(props.workflow)
  && !props.workflow.geometry?.params?.temporary_mesh_preview
))
const renderablePatchCount = computed(() => (
  previewCache.value?.patches?.filter(patch => patch.static_url).length || 0
))

function resizePatchLegend(delta) {
  patchLegendScale.value = Math.min(1.6, Math.max(0.75, patchLegendScale.value + delta))
}

function patchCatalog() {
  return previewCache.value?.patch_catalog || props.workflow.geometry?.patch_catalog || []
}

function renderedPatchCatalog() {
  const metadata = new Map(patchCatalog().map((patch) => [patch.name, patch]))
  return [...actorsByPatch.entries()].flatMap(([name, entry]) => {
    if (!entry.actor.getVisibility()) return []
    const patch = metadata.get(name) || { name }
    const data = entry.mapper.getInputData()
    const bounds = Array.from(data?.getBounds?.() || [])
    const target = Array.isArray(patch.label_anchor) && patch.label_anchor.length === 3 && patch.label_anchor.every(Number.isFinite)
      ? patch.label_anchor : bounds.length === 6 && bounds.every(Number.isFinite)
      ? [
          (bounds[0] + bounds[1]) * 0.5,
          (bounds[2] + bounds[3]) * 0.5,
          (bounds[4] + bounds[5]) * 0.5,
        ]
      : null
    if (!target) return []
    if (entry.labelData !== data || entry.labelMTime !== data.getMTime()) {
      entry.labelAnchor = surfaceLabelAnchor(data.getPoints().getData(), data.getPolys().getData(), target)
      entry.labelData = data
      entry.labelMTime = data.getMTime()
    }
    return [{ ...patch, label_anchor: entry.labelAnchor }]
  })
}

function worldToScreen(point) {
  if (!Array.isArray(point) || point.length !== 3 || !renderer || !container.value) return null
  const view = grw?.getApiSpecificRenderWindow?.()
  if (!view) return null
  try {
    const [width, height] = view.getFramebufferSize()
    const display = view.worldToDisplay(point[0], point[1], point[2], renderer)
    const x = display[0] * container.value.clientWidth / width
    const y = container.value.clientHeight * (1 - display[1] / height)
    if (![x, y, display[2]].every(Number.isFinite) || display[2] < 0 || display[2] > 1) return null
    return { x, y, depth: display[2] }
  } catch {
    return null
  }
}

function scheduleOverlayUpdate() {
  if (overlayFrame || disposed) return
  overlayFrame = requestAnimationFrame(() => {
    overlayFrame = 0
    updateScreenOverlays()
  })
}

function projectSamplingLocation() {
  const location = samplingReference.value.location
  if (!location || !meshBounds) return null
  if (location.kind === 'patch') {
    return location.patches.some(name => actorsByPatch.get(name)?.actor.getVisibility()) ? { location } : null
  }
  const [xmin, xmax, ymin, ymax, zmin, zmax] = meshBounds
  const geometry = samplingGeometry(location, { min: [xmin, ymin, zmin], max: [xmax, ymax, zmax] })
  const pieces=location.sectionPieces ?? (geometry ? [geometry.points] : [])
  if (!pieces.length) return null
  const polygons=pieces.map(points=>points.map(worldToScreen))
  if (polygons.some(points=>points.some(p=>!p))) return null
  const outline=location.sectionOutline?.map(edge=>edge.map(worldToScreen))
  return {location,points:polygons[0],polygons,outline}
}

function updateScreenOverlays() {
  if (!props.active || !renderActive || !meshReady.value) {
    patchLabels.value = []
    dimensionLabels.value = []
    samplingOverlay.value = null
    return
  }
  samplingOverlay.value = projectSamplingLocation()
  const width = container.value.clientWidth, height = container.value.clientHeight
  const origin = container.value.getBoundingClientRect()
  const obstacles = [...container.value.parentElement.querySelectorAll('[data-mesh-overlay-obstacle]')]
    .map(node => {
      const box = node.getBoundingClientRect()
      return { x: box.x - origin.x, y: box.y - origin.y, width: box.width, height: box.height }
    })
  labelMeasure ||= document.createElement('canvas').getContext('2d')
  const sizeLabel = label => {
    labelMeasure.font = `${label.active || label.selected ? '600 ' : ''}9px monospace`
    return { ...label, width: Math.min(280, Math.ceil(labelMeasure.measureText(label.text).width) + 16), height: 20 }
  }
  const patches = patchNamesVisible.value
    ? renderedPatchCatalog().flatMap((patch) => {
      if (regional?.mapped) {
        if (regionalIds.value.length && !regionalIds.value.includes(patch.name)) return []
        if (!regional.visibility[patch.name] && !regional.preview?.includes(patch.name)) return []
      } else if (regionalPreview.value && props.highlightPatch && patch.name !== props.highlightPatch) return []
      if (!regional?.mapped && !(patchVisibility.value[patch.name] ?? true) && !(regionalPreview.value && patch.name === props.highlightPatch)) return []
      const position = worldToScreen(patch.label_anchor)
      if (!position) return []
      const layer = comparisonLayer(patch.name)
      const side = layer === 'flow' ? -1 : layer === 'thermal' ? 1 : 0
      return [{ x:position.x + side * Math.min(width * .24, 180), y:position.y + side * Math.min(height * .17, 110),
        id: `patch:${patch.name}`, anchorX: position.x, anchorY: position.y, layer,
        text: patch.name, name: patch.name, selected: regional?.mapped ? regionalIds.value.includes(patch.name) : selectedPatch.value === patch.name || props.highlightPatch === patch.name }]
    })
    : []

  const dimensions = dimensionsVisible.value && isTwoDimensionalBlockMesh.value
    ? blockMeshDimensions.value.flatMap((row) => {
      const start = worldToScreen(row.start)
      const end = worldToScreen(row.end)
      if (!start || !end) return []
      const projectedLength = Math.hypot(end.x - start.x, end.y - start.y)
      const midpoint = { x: (start.x + end.x) / 2, y: (start.y + end.y) / 2 }
      const normal = projectedLength < 5 ? [1, 1] : [(start.y - end.y) / projectedLength, (end.x - start.x) / projectedLength]
      const sign = normal[0] * (midpoint.x - width / 2) + normal[1] * (midpoint.y - height / 2) < 0 ? -1 : 1
      const offset = normal.map(value => value * sign * 24)
      return [{
        id: `dimension:${row.key}`,
        key: row.key,
        label: row.label,
        value: Number(row.value),
        unit: row.unit || 'm',
        x1: start.x + offset[0], y1: start.y + offset[1],
        x2: end.x + offset[0], y2: end.y + offset[1],
        text: `${row.label} · ${Number(row.value).toFixed(4).replace(/\.?0+$/, '')} ${row.unit || 'm'}`,
        anchorX: midpoint.x, anchorY: midpoint.y,
        x: midpoint.x + offset[0], y: midpoint.y + offset[1],
        pointOnly: projectedLength < 5,
        active: props.hoverParam === row.key || selectedDimension.value === row.key,
      }]
    })
    : []
  const labels = layoutViewportLabels([...patches, ...dimensions].map(label => sizeLabel({ ...label,
    priority: label.selected || label.active ? 2 : label.name ? 1 : 0 })), width, height, obstacles)
  patchLabels.value = labels.filter(label => label.name)
  dimensionLabels.value = labels.filter(label => label.key)
}

// Distinguish fluid and solid faces while comparing regional selections.
function comparisonLayer(name) {
  if (regionalIds.value.length < 2 || !regionalIds.value.includes(name)) return ''
  const fields = regional.inventory.index.get(name)?.fields
  return fields?.U ? 'flow' : fields?.T ? 'thermal' : ''
}

function applyPatchHighlight() {
  const activeName = selectedSurface.value || selectedGeometryGroup.value ? '' : selectedPatch.value || props.highlightPatch
  const location = samplingReference.value.location
  const sampledPatches = location?.kind === 'patch' ? location.patches : []
  for (const [name, entry] of actorsByPatch) {
    const selected = (regional?.mapped ? regionalIds.value.includes(name) : name === activeName) || sampledPatches.includes(name)
    const layer = comparisonLayer(name)
    entry.reviewHighlight = selected
    const property = entry.actor.getProperty()
    if (regionalPreview.value) {
      const active = regional?.mapped ? regionalIds.value.length > 0 : !!activeName
      const overlap = !selected && regionalIds.value.includes(regional?.inventory.peers.get(name))
      const visible = regional?.mapped ? regional.visibility[name] || regional.preview?.includes(name) : selected || patchVisibility.value[name]
      entry.actor.setVisibility(!overlap && !!visible &&
        boundarySurfaceVisible.value && entry.groupVisibleCount !== 0)
      property.setEdgeVisibility(displayEdges.value && (!active || selected))
      property.setOpacity(layer === 'flow' ? 0.2 : active && !selected ? 0.12 : 1)
    }
    const tint = layer === 'flow' ? [0.34, 0.65, 1] : layer === 'thermal' ? [0.03, 0.58, 0.59] : null
    property.setColor(...(tint || (selected ? [1.0, 0.26, 0.03] : patchColor(name))))
    property.setEdgeColor(...(tint || (selected ? [0.55, 0.06, 0.0] : [0.10, 0.14, 0.20])))
    property.setLineWidth(selected && !tint ? 3.0 : 1.0)
    entry.mapper.setScalarVisibility(!selected && Boolean(entry.groupPreview))
  }
  scheduleOverlayUpdate()
  safeRender()
}

async function captureScreenshot() {
  for (let attempt = 0; attempt < 100 && props.active && !meshReady.value; attempt += 1) {
    await new Promise(resolve => setTimeout(resolve, 100))
  }
  const renderWindow = grw?.getRenderWindow?.()
  if (!renderWindow?.captureImages || !props.active || !meshReady.value) {
    throw new Error('The Mesh viewport is not ready to capture.')
  }
  const pending = renderWindow.captureImages('image/png')?.[0]
  if (!pending) throw new Error('The Mesh viewport cannot capture its current renderer.')
  const image = await pending
  if (!image) throw new Error('The Mesh viewport did not return a screenshot.')
  return image
}

async function captureDocumentFigures(spec) {
  const entries = [...actorsByPatch.entries()].filter(([, entry]) => entry.actor.getVisibility())
  if (!meshReady.value || !meshBounds || !entries.length) throw new Error('Open Mesh and wait for the actual boundary surfaces to load before generating figures.')
  const epoch = loadSeq
  const mount = document.createElement('div')
  Object.assign(mount.style, { position: 'fixed', left: '-10000px', top: '0', width: FIGURE_WIDTH + 'px', height: FIGURE_HEIGHT + 'px' })
  document.body.appendChild(mount)
  const window = vtkGenericRenderWindow.newInstance({ background: [1, 1, 1] })
  window.setContainer(mount); window.resize()
  window.getApiSpecificRenderWindow().setSize(FIGURE_WIDTH, FIGURE_HEIGHT)
  const target = window.getRenderer(), figures = {}, anchors = new Map()
  for (const [, entry] of entries) target.addActor(entry.actor)
  const locate = (id, kind, region) => {
    if (kind !== 'patch' || region) return null
    if (anchors.has(id)) return anchors.get(id)
    const entry = entries.find(([name]) => name === id)?.[1]
    if (!entry) return null
    const data = entry.mapper.getInputData(), points = data.getPoints().getData(), cells = data.getPolys().getData()
    const cell = Array.from(cells.slice(1, Number(cells[0]) + 1))
    const point = cell.length >= 3 ? [0, 1, 2].map(axis => cell.reduce((sum, i) => sum + points[i * 3 + axis], 0) / cell.length) : null
    const anchor = point ? { point, kind: 'patch_surface', entity: id } : null
    anchors.set(id, anchor); return anchor
  }
  try {
    const bounds = { min: [meshBounds[0], meshBounds[2], meshBounds[4]], max: [meshBounds[1], meshBounds[3], meshBounds[5]] }
    for (const view of ['engineering_plan', 'spatial_overview']) {
      const { camera, state } = documentCamera(bounds, view, spec.plane)
      const vtkCamera = target.getActiveCamera()
      vtkCamera.setPosition(...state.position); vtkCamera.setFocalPoint(...state.focalPoint); vtkCamera.setViewUp(...state.viewUp)
      vtkCamera.setParallelProjection(true); vtkCamera.setParallelScale(state.parallelScale); target.resetCameraClippingRange()
      // captureImages also schedules an immediate render. A synchronous render
      // here would resolve its promise and dispose the temporary window before
      // that scheduled callback. Capture on this dedicated view instead.
      const pending = window.getApiSpecificRenderWindow().captureNextImage('image/png')
      window.getRenderWindow().render()
      const image = await pending
      if (!image || epoch !== loadSeq || unmounted) throw new Error('The Mesh source changed during capture; retry after loading completes.')
      figures[view] = { image_data_url: image, width: FIGURE_WIDTH, height: FIGURE_HEIGHT, camera: state,
        renderer: 'vtk', source_mode: 'mesh', source_basis: spec.sourceBasis[view],
        visible_entities: entries.map(([name]) => name).slice(0, 400),
        annotations: documentAnnotations(spec.schematic.markers, camera, locate), plane: spec.plane }
    }
    return figures
  } finally { for (const [, entry] of entries) target.removeActor(entry.actor); window.setContainer(null); window.delete(); mount.remove() }
}

function samplingFrame() {
  if (!props.active || !meshReady.value || !meshBounds || !renderer || !container.value || meshPending.value) return null
  const patches = [...actorsByPatch].filter(([,entry])=>entry.actor.getVisibility() && entry.actor.getProperty().getOpacity()>0)
    .map(([name,entry])=>[name,entry.mapper.getInputData()])
  if (!patches.length) return null
  const view = grw.getApiSpecificRenderWindow()
  const [width,height] = view.getFramebufferSize()
  const [xmin,xmax,ymin,ymax,zmin,zmax] = meshBounds
  const plane = [...actorsByPatch.values()][0].mapper.getClippingPlanes()?.[0]
  const clip = plane && { origin:[...plane.getOrigin()], normal:[...plane.getNormal()] }
  return { mode:'mesh', camera:{ ...cameraSnapshot(), width, height }, rect:container.value.getBoundingClientRect(),
    capture:captureScreenshot, clip, bounds:{ min:[xmin,ymin,zmin], max:[xmax,ymax,zmax] },
    identity:JSON.stringify([loadSeq,patches.map(([name,data])=>[name,data.getPolys().getMTime()])]),
    project(u,w) {
      const at = depth => Array.from(view.displayToWorld(u*width,(1-w)*height,depth,renderer))
      return projectRay(at(0),at(1))
    },
    hit:ray=>meshHit(ray,patches,clip) }
}

function resolveAnnotationMarks(marks) {
  if (!cellPicker || !renderer || !container.value) return marks || []
  const width = container.value.clientWidth
  const height = container.value.clientHeight
  const ratio = Number(grw?.getApiSpecificRenderWindow?.()?.getComputedDevicePixelRatio?.()) || 1
  return (marks || []).map(mark => {
    const worldHits = (mark.points || []).map(([u, v]) => {
      try {
        cellPicker.pick([u * width * ratio, (1 - v) * height * ratio, 0], renderer)
        const actor = (cellPicker.getActors?.() || [])[0]
        if (!actor) return null
        const point = Array.from(cellPicker.getPickPosition?.() || [])
        if (point.length < 3 || !point.every(Number.isFinite)) return null
        const patchName = [...actorsByPatch.entries()]
          .find(([, entry]) => entry.actor === actor)?.[0] || ''
        return {
          point: point.slice(0, 3).map(value => +value.toFixed(6)),
          patch_name: patchName,
        }
      } catch {
        return null
      }
    })
    return {
      ...mark,
      world_points: worldHits.map(hit => hit?.point || null),
      world_hits: worldHits,
    }
  })
}

function pickedPatchFromEvent(event) {
  if (!cellPicker || !renderer || !container.value) return null
  const rect = container.value.getBoundingClientRect()
  const ratio = Number(grw?.getApiSpecificRenderWindow?.()?.getComputedDevicePixelRatio?.()) || 1
  try {
    cellPicker.pick([
      (event.clientX - rect.left) * ratio,
      (rect.height - (event.clientY - rect.top)) * ratio,
      0,
    ], renderer)
    const pickedActor = cellPicker.getActors?.()[0]
    for (const [name, entry] of actorsByPatch) {
      if (pickedActor === entry.actor && entry.actor.getVisibility()) {
        const visibleIndex = cellPicker.getCellId()
        const sourceIndex = entry.visibleSourceCellIds ? entry.visibleSourceCellIds[visibleIndex] : visibleIndex
        if (regional?.mapped) return {patch:name,sourceIndex,point:Array.from(cellPicker.getPickPosition())}
        const cell = entry.groupCells[sourceIndex]
        return cell ? { patch: name, sourceIndex, faceId: cell.faceId || '', point: Array.from(cellPicker.getPickPosition()) } : null
      }
    }
  } catch {}
  return null
}

function selectMeshSurface(hit) {
  selectedGeometryGroup.value = ''
  selectedPatch.value = ''
  selectedSurface.value = null
  const entry = actorsByPatch.get(hit?.patch)
  if (entry && Number.isInteger(hit.sourceIndex)) {
    if (selectionMode.value === 'body') {
      const body = meshBodySelection(props.workflow, hit, [...actorsByPatch].map(([patch, item]) => ({
        patch, cells: item.groupCells,
        visibleIndices: item.actor.getVisibility() ? item.visibleSourceCellIds || item.groupCells.map((_, index) => index) : [],
      })))
      selectedSurface.value = { ...hit, ...body, sourceIndices: body.cellsByPatch[hit.patch] || [] }
      updateMeshGroups()
      return
    }
    const visible = entry.visibleSourceCellIds || entry.groupCells.map((_, index) => index)
    let sourceIndices
    if (hit.faceId) sourceIndices = visible.filter(index => entry.groupCells[index].faceId === hit.faceId)
    else {
      entry.surfaceTopology ||= buildSurfaceTopology(entry.polydata.getPoints().getData(), entry.polydata.getPolys().getData(), entry.groupCells)
      sourceIndices = connectedSurfaceCells(entry.polydata.getPoints().getData(), entry.surfaceTopology, hit.sourceIndex, visible)
      if (!sourceIndices.length) sourceIndices = [hit.sourceIndex]
    }
    const face = (props.workflow.geometry?.params?.modules || []).flatMap(body => body.faces || []).find(face => face.face_id === hit.faceId)
    selectedSurface.value = { ...hit, sourceIndices, name: face?.display_name || 'Mesh surface' }
  } else selectedPatch.value = hit?.patch || ''
  updateMeshGroups()
}

function onMeshPointerDown(event) {
  dismissPatchContext()
  meshPointerStart = event.button === 0 ? { x: event.clientX, y: event.clientY } : null
}

function onMeshPointerMove(event) {
  if (meshPointerStart && Math.hypot(event.clientX - meshPointerStart.x, event.clientY - meshPointerStart.y) > 4) meshPointerStart = null
}

function onMeshPointerUp(event) {
  const start = meshPointerStart
  meshPointerStart = null
  if (regional?.mapped && event.button === 0 && start && Math.hypot(event.clientX-start.x,event.clientY-start.y)<=4) {
    const hit = pickedPatchFromEvent(event)
    if (hit) regional.select([hit.patch],regional.multi || event.metaKey || event.ctrlKey)
    return
  }
  if (selectionMode.value !== 'pointer' && event.button === 0 && start && Math.hypot(event.clientX - start.x, event.clientY - start.y) <= 4) selectMeshSurface(pickedPatchFromEvent(event))
}

function cancelMeshPointer() {
  meshPointerStart = null
}

function chooseSelectionMode(mode) {
  selectionMode.value = mode
  selectedSurface.value = null
  selectedPatch.value = ''
  selectedGeometryGroup.value = ''
  dismissPatchContext()
  updateMeshGroups()
}

function onMeshContextMenu(event, labelHit = null) {
  event.preventDefault()
  event.stopPropagation()
  const hit = labelHit || pickedPatchFromEvent(event)
  if (hit && regional?.mapped) return regional.menuFor(event, hit.patch)
  const rect = container.value.getBoundingClientRect()
  selectMeshSurface(hit)
  patchContextMenu.value = {
    ...hit, element: event.currentTarget,
    name: selectedSurface.value?.name,
    sourceIndices: selectedSurface.value?.sourceIndices || [],
    bodyId: selectedSurface.value?.bodyId || '',
    cellsByPatch: selectedSurface.value?.cellsByPatch,
    groups: hit?.faceId ? groupAppearance.value.groups.filter(group => group.face_ids.includes(hit.faceId)) : [],
    x: Math.max(8, Math.min(rect.width - 230, event.clientX - rect.left)),
    y: Math.max(8, Math.min(rect.height - 280, event.clientY - rect.top)),
  }
}

function dismissPatchContext() {
  patchContextMenu.value = null
}

function referenceMeshTarget(target) {
  const hit = patchContextMenu.value
  if (!hit?.patch) return
  emit('reference', { target, sourceElement: hit.element, reference: { kind: hit.bodyId ? 'body' : hit.faceId ? 'face' : 'patch',
    id: hit.bodyId || hit.faceId || hit.patch, label: hit.name || hit.patch,
    details: { mesh_patch: hit.patch, face_id: hit.faceId || null, body_id: hit.bodyId || null,
      picked_point_m: hit.point || null, source_cell: hit.sourceIndex ?? null,
      selection_scope: hit.bodyId ? 'body' : hit.faceId ? 'geometry_face' : Number.isInteger(hit.sourceIndex) ? 'mesh_surface_sample' : 'whole_patch' } } })
  dismissPatchContext()
}

function onContextKey(event) {
  if (event.key === 'Escape') dismissPatchContext()
}

function hidePickedFace() {
  const hit = patchContextMenu.value
  if (hit?.cellsByPatch) {
    for (const [patch, indices] of Object.entries(hit.cellsByPatch)) hiddenMeshCells.value = {
      ...hiddenMeshCells.value, [patch]: [...new Set([...(hiddenMeshCells.value[patch] || []), ...indices])],
    }
  } else if (hit?.faceId) hiddenGeometryFaces.value = [...new Set([...hiddenGeometryFaces.value, hit.faceId])]
  else if (Number.isInteger(hit?.sourceIndex)) hiddenMeshCells.value = {
    ...hiddenMeshCells.value,
    [hit.patch]: [...new Set([...(hiddenMeshCells.value[hit.patch] || []), ...hit.sourceIndices])],
  }
  dismissPatchContext()
  selectedPatch.value = ''
  selectedSurface.value = null
  updateMeshGroups()
}

function hidePickedGroup(group) {
  hiddenGeometryGroups.value = [...new Set([...hiddenGeometryGroups.value, group.group_id])]
  dismissPatchContext()
  selectedPatch.value = ''
  selectedSurface.value = null
  updateMeshGroups()
}

function showAllBoundaryFaces() {
  hiddenGeometryGroups.value = []
  hiddenGeometryFaces.value = []
  hiddenMeshCells.value = {}
  isolatedGeometryGroup.value = ''
  patchVisibility.value = {}
  selectedSurface.value = null
  selectedPatch.value = ''
  selectedGeometryGroup.value = ''
  dismissPatchContext()
  updateMeshGroups()
}

function choosePatchAction(action) {
  const patch = patchContextMenu.value?.patch
  if (!patch) return
  emit('patch-action', { action, patch })
  patchContextMenu.value = null
}

// ---- init / teardown -----------------------------------------------------

function init() {
  if (unmounted || !container.value) return
  disposed = false
  renderActive = props.active
  grw = vtkGenericRenderWindow.newInstance({ background: [1, 1, 1] })
  if (props.active) {
    grw.setContainer(container.value)
    grw.resize()
  }
  renderer = grw.getRenderer()
  cellPicker = vtkCellPicker.newInstance({ tolerance: 0.002 })
  configureMiddleButtonPan()
  removeMeshWheel = installVtkWheelPan(container.value, {
    getInteractor: () => grw.getInteractor(),
    getRenderer: () => renderer,
    isActive: () => renderActive && !disposed,
    render: () => { safeRender(); scheduleOverlayUpdate() },
    onStart: dismissPatchContext,
  })
  cameraSub = renderer.getActiveCamera()?.onModified?.(() => { dismissPatchContext(); emitCameraState() }) ?? null
  const interactor = grw.getInteractor()
  overlaySubscriptions = [interactor.onAnimation(scheduleOverlayUpdate), interactor.onEndAnimation(scheduleOverlayUpdate)]
  overlayResizeObs = new ResizeObserver(scheduleOverlayUpdate)
  clipPlane = vtkPlane.newInstance({ normal: [0, 0, 1], origin: [0, 0, 0] })
  widgetManager = vtkWidgetManager.newInstance()
  widgetManager.setRenderer(renderer)
  widgetManager.disablePicking()
  resizeObs = new ResizeObserver(() => safeResize())
  resizeObs.observe(container.value)
  container.value.addEventListener('contextmenu', onMeshContextMenu)
  container.value.addEventListener('pointerdown', onMeshPointerDown, true)
  container.value.addEventListener('pointermove', onMeshPointerMove, true)
  container.value.addEventListener('pointerup', onMeshPointerUp, true)
  container.value.addEventListener('pointercancel', cancelMeshPointer, true)
}

function configureMiddleButtonPan() {
  if (unmounted || !container.value) return
  const interactor = grw?.getInteractor?.()
  if (!interactor) return
  interactor.setPreventDefaultOnPointerDown?.(true)
  interactor.setPreventDefaultOnPointerUp?.(true)
  if (!interactionStyle) interactionStyle = applyViewportInteractionStyle(interactor)
  else interactor.setInteractorStyle(interactionStyle)
}

function updateMeshLayerState() {
  meshLayerState.value = {
    boundarySurfaces: actorsByPatch.size,
    boundaryEdges: actorsByPatch.size,
    surfaceFilm: surfaceFilmEntry ? 1 : 0,
    internal: internalGridEntries.size,
    slices: sliceEntries.size,
    visibleSlices: [...sliceEntries.values()].filter(({ actor }) => actor.getVisibility?.()).length,
    total: Number(renderer?.getActors?.()?.length || 0),
  }
}

function tearDown() {
  patchContextMenu.value = null
  patchLabels.value = []
  dimensionLabels.value = []
  clearSliceEntries()
  for (const { actor, mapper, groupPreview, groupColors } of actorsByPatch.values()) {
    renderer?.removeActor(actor)
    try { actor.delete(); mapper.delete() } catch {}
    groupPreview?.delete()
    groupColors?.delete()
  }
  actorsByPatch.clear()
  groupMappingTick.value++
  if (surfaceFilmEntry) {
    renderer?.removeActor(surfaceFilmEntry.actor)
    try { surfaceFilmEntry.actor.delete(); surfaceFilmEntry.mapper.delete() } catch {}
    surfaceFilmEntry = null
  }
  meshBounds = null
  disposeInternalGrids()
  updateMeshLayerState()
}

function clearStaleMeshView() {
  loadSeq += 1
  tearDown()
  inventory.value = null
  previewCache.value = null
  loadedCount.value = 0
  totalCount.value = 0
  meshReady.value = false
  busy.value = false
  error.value = ''
  meshBounds = null
  loadedAssetEpoch = -1
  safeRender()
}

function disposeInternalGrid(id) {
  const entry = internalGridEntries.get(id)
  if (entry) {
    renderer?.removeActor(entry.actor)
    try {
      entry.actor.delete()
      entry.mapper.delete()
    } catch {}
    internalGridEntries.delete(id)
    updateMeshLayerState()
  }
}

function disposeInternalGrids() {
  for (const id of [...internalGridEntries.keys()]) disposeInternalGrid(id)
}

function safeResize() {
  if (!props.active || !renderActive || disposed || !grw) return
  try {
    grw.resize()
    refreshClippingRange()
    scheduleOverlayUpdate()
  } catch {}
}

function safeRender() {
  if (!props.active || !renderActive || disposed || !grw) return
  try {
    refreshClippingRange()
    grw.getRenderWindow()?.render()
    scheduleOverlayUpdate()
  } catch {}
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

function detachRenderWindow(deleteWindow = false) {
  cancelMeshAssets()
  renderActive = false
  loadSeq += 1
  const interactor = grw?.getInteractor?.()
  pauseInteractor()
  try { grw?.setContainer?.(null) } catch {}
  if (deleteWindow) {
    disposed = true
    removeMeshWheel?.()
    removeMeshWheel = null
    if (overlayFrame) cancelAnimationFrame(overlayFrame)
    overlayFrame = 0
    container.value?.removeEventListener('contextmenu', onMeshContextMenu)
    container.value?.removeEventListener('pointerdown', onMeshPointerDown, true)
    container.value?.removeEventListener('pointermove', onMeshPointerMove, true)
    container.value?.removeEventListener('pointerup', onMeshPointerUp, true)
    container.value?.removeEventListener('pointercancel', cancelMeshPointer, true)
    resizeObs?.disconnect()
    resizeObs = null
    tearDown()
    try { planeWidgetSub?.unsubscribe?.() } catch {}
    planeWidgetSub = null
    try { cameraSub?.unsubscribe?.() } catch {}
    cameraSub = null
    overlaySubscriptions.forEach(sub => sub.unsubscribe())
    overlaySubscriptions = []
    overlayResizeObs?.disconnect()
    overlayResizeObs = null
    try { widgetManager?.removeWidgets?.() } catch {}
    try { widgetManager?.delete?.() } catch {}
    widgetManager = null
    planeWidget = null
    clipPlane = null
    interactionStyle = null
    try { grw?.delete() } catch {}
    try { interactor?.delete?.() } catch {}
    try { cellPicker?.delete?.() } catch {}
    cellPicker = null
    grw = null
    renderer = null
  }
}

// ---- fetch + render ------------------------------------------------------

async function fetchInventory() {
  if (!props.active) return
  const requestedCase = canonicalCasePath(props.workflow.geometry?.case_path)
  if (!requestedCase) {
    clearStaleMeshView()
    return
  }
  if (meshPending.value) {
    clearStaleMeshView()
    return
  }
  if (noMeshAvailable.value) {
    clearStaleMeshView()
    return
  }
  const seq = ++loadSeq
  cancelMeshAssets()
  const controller = new AbortController()
  meshAssetsController = controller
  const assetEpoch = getCaseAssetEpoch(requestedCase)
  meshReady.value = false
  busy.value = true
  error.value = ''
  loadedCount.value = 0
  totalCount.value = 0
  try {
    const data = regionalPreview.value || props.workflow.geometry?.params?.temporary_mesh_preview
      || await getMeshPreview(requestedCase, 500_000, controller.signal)
    if (
      seq !== loadSeq || disposed
      || requestedCase !== canonicalCasePath(props.workflow.geometry?.case_path)
    ) return
    previewCache.value = data
    inventory.value = { boundary_patches: data.patches.map((patch) => patch.name) }
    for (const name of inventory.value.boundary_patches) {
      if (!(name in patchVisibility.value)) {
        const metadata = (data.patch_catalog || props.workflow.geometry?.patch_catalog || [])
          .find((patch) => patch.name === name)
        patchVisibility.value[name] = regionalPreview.value
          ? data.patches.find(patch => patch.name === name)?.visible !== false
          : metadata?.mesh_patch_type === 'empty'
          ? false
          : !(name === 'Atmosphere_Open' || name === 'Ceiling')
      }
    }
    await rebuild()
    if (seq === loadSeq && !disposed) loadedAssetEpoch = assetEpoch
  } catch (e) {
    if (seq !== loadSeq || controller.signal.aborted) return
    error.value = e?.response?.data?.detail
      ? typeof e.response.data.detail === 'string'
        ? e.response.data.detail
        : JSON.stringify(e.response.data.detail)
      : e.message
  } finally {
    if (seq === loadSeq) busy.value = false
  }
}

async function rebuild() {
  if (!props.active || !renderActive || disposed || !grw || !renderer || !previewCache.value) return
  const seq = loadSeq
  meshAssetsController ??= new AbortController()
  const signal = meshAssetsController.signal
  const requestedCase = canonicalCasePath(props.workflow.geometry?.case_path)
  meshReady.value = false
  hiddenMeshCells.value = {}
  selectedSurface.value = null
  tearDown()
  loadedCount.value = 0

  const previewUrls = new Map(
    (previewCache.value?.patches ?? []).filter(p => p.static_url).map((p) => [p.name, `/api${p.static_url}`]),
  )
  totalCount.value = inventory.value.boundary_patches.length

  async function loadPatch(name) {
    const url = previewUrls.get(name)
    if (!url) return
    const asset = await getCachedPolyData(url, requestedCase, signal)
    const { polydata } = asset
    if (seq !== loadSeq || disposed || !props.active || !renderActive || !renderer) {
      return
    }
    if (asset.stale) return
    const mapper = vtkMapper.newInstance({ scalarVisibility: false })
    mapper.setInputData(polydata)

    const actor = vtkActor.newInstance()
    actor.setMapper(mapper)
    actor.getProperty().setColor(...patchColor(name))
    actor.getProperty().setRepresentationToSurface?.()
    actor.getProperty().setOpacity(1.0)
    actor.getProperty().setEdgeVisibility(boundaryEdgesVisible.value)
    actor.getProperty().setEdgeColor(0.10, 0.14, 0.20)
    actor.getProperty().setLineWidth(1.0)
    actor.getProperty().setAmbient(1.0)
    actor.getProperty().setDiffuse(0.0)
    actor.getProperty().setSpecular(0.0)
    actor.setVisibility((patchVisibility.value[name] ?? true) && boundarySurfaceVisible.value)

    const groupCells = matchBoundaryCells(polydata.getPoints().getData(), polydata.getPolys().getData(), rectangularGeometryFaces(props.workflow))
    const entry = { actor, mapper, polydata, groupCells }
    actorsByPatch.set(name, entry)
    updateGroupedPatch(name, entry)
    groupMappingTick.value++
    renderer.addActor(actor)
    addSliceEntry(`patch:${name}`, polydata)
    loadedCount.value += 1
    updateMeshLayerState()
    safeRender()
  }

  try {
    await Promise.all(inventory.value.boundary_patches.map((name) => loadPatch(name)))
  } catch (error) {
    if (signal.aborted) return
    throw error
  }
  if (seq !== loadSeq || disposed || !props.active || !renderActive || !renderer) return
  if (
    actorsByPatch.size === 0
    || ![...actorsByPatch.values()].some(
      ({ polydata }) => Number(polydata?.getNumberOfPoints?.() || 0) > 0,
    )
  ) {
    throw new Error('The reconstructed mesh has no non-empty boundary patches to display.')
  }
  await loadSurfaceFilm(seq)
  if (seq !== loadSeq || disposed || !props.active || !renderActive || !renderer) return
  for (const slice of meshSlices.value) {
    await loadInternalGrid(seq, slice)
    if (seq !== loadSeq || disposed || !props.active || !renderActive || !renderer) return
  }
  if (previewCache.value?.internal_grid?.default_visible) {
    await loadInternalGrid(seq, {
      id: 'planar-grid',
      axis: previewCache.value.internal_grid.plane_axis || 'z',
      visible: planarGridVisible.value,
      defaultGrid: true,
    })
    if (seq !== loadSeq || disposed || !props.active || !renderActive || !renderer) return
  }
  updateMeshBounds()
  updateSliceWidgetPlacement()
  refreshSlicePipeline()
  applyMeshCamera()
  meshReady.value = true
  applyPatchHighlight()
  updateMeshLayerState()
  safeRender()
}

async function loadSurfaceFilm(seq) {
  const film = previewCache.value?.surface_film
  if (!film?.static_url) return
  const requestedCase = canonicalCasePath(props.workflow.geometry?.case_path)
  const asset = await getCachedPolyData(`/api${film.static_url}`, requestedCase)
  const { polydata } = asset
  if (seq !== loadSeq || disposed || asset.stale || !props.active || !renderActive || !renderer) return
  const mapper = vtkMapper.newInstance({ scalarVisibility: false })
  mapper.setInputData(polydata)
  mapper.setResolveCoincidentTopologyToPolygonOffset?.()
  mapper.setRelativeCoincidentTopologyPolygonOffsetParameters?.(-2, -2)
  const actor = vtkActor.newInstance()
  actor.setMapper(mapper)
  actor.getProperty().setColor(...SURFACE_FILM_COLOR)
  actor.getProperty().setRepresentationToSurface?.()
  actor.getProperty().setOpacity(0.82)
  actor.getProperty().setEdgeVisibility(false)
  actor.getProperty().setAmbient(1.0)
  actor.getProperty().setDiffuse(0.0)
  actor.getProperty().setSpecular(0.0)
  actor.setVisibility(surfaceFilmVisible.value)
  surfaceFilmEntry = { actor, mapper, polydata }
  renderer.addActor(actor)
  updateMeshLayerState()
}

async function loadInternalGrid(seq, slice) {
  const grid = previewCache.value?.internal_grid
  const section = (grid?.sections || []).find((item) => item.axis === slice.axis)
  const staticUrl = section?.static_url || grid?.static_url
  if (!staticUrl || grid.skipped) return
  internalLoading.value = true
  const requestedCase = canonicalCasePath(props.workflow.geometry?.case_path)
  const asset = await getCachedPolyData(`/api${staticUrl}`, requestedCase)
  const { polydata } = asset
  if (seq !== loadSeq || disposed || !props.active || !renderActive || !renderer) {
    internalLoading.value = false
    return
  }
  if (asset.stale) {
    internalLoading.value = false
    return
  }
  disposeInternalGrid(slice.id)
  const mapper = vtkMapper.newInstance({ scalarVisibility: false })
  mapper.setInputData(polydata)
  const actor = vtkActor.newInstance()
  actor.setMapper(mapper)
  actor.getProperty().setColor(...INTERNAL_COLOR)
  if (slice.fullCellEdges) actor.getProperty().setRepresentationToWireframe?.()
  else actor.getProperty().setRepresentationToSurface?.()
  actor.getProperty().setOpacity(1.0)
  actor.getProperty().setEdgeVisibility(!slice.fullCellEdges)
  actor.getProperty().setEdgeColor(0.20, 0.20, 0.20)
  actor.getProperty().setLineWidth(1.0)
  actor.getProperty().setDiffuse(0.0)
  actor.getProperty().setAmbient(1.0)
  actor.getProperty().setSpecular(0.0)
  actor.setVisibility(slice.fullCellEdges
    ? fullCellEdgesVisible.value
    : (slice.defaultGrid ? planarGridVisible.value : sliceTool.value && slice.visible))
  renderer.addActor(actor)
  internalGridEntries.set(slice.id, {
    actor, mapper, polydata, axis: section?.axis || 'all', sliceId: slice.id,
    defaultGrid: Boolean(slice.defaultGrid), fullCellEdges: Boolean(slice.fullCellEdges),
  })
  internalLoading.value = false
  updateMeshLayerState()
  safeRender()
}

function toggleSurfaceFilm() {
  surfaceFilmVisible.value = !surfaceFilmVisible.value
  surfaceFilmEntry?.actor.setVisibility(surfaceFilmVisible.value)
  updateMeshLayerState()
  safeRender()
}

function togglePatch(name) {
  patchVisibility.value[name] = !(patchVisibility.value[name] ?? true)
  refreshBoundaryLayers()
  scheduleOverlayUpdate()
  safeRender()
}

function refreshBoundaryLayers() {
  if (regional?.mapped && regionalPreview.value) return applyPatchHighlight()
  for (const [name, entry] of actorsByPatch) {
    const patchVisible = patchVisibility.value[name] ?? true
    entry.actor.setVisibility(patchVisible && boundarySurfaceVisible.value && entry.groupVisibleCount !== 0)
    entry.actor.getProperty().setEdgeVisibility(boundaryEdgesVisible.value)
  }
  scheduleOverlayUpdate()
  safeRender()
}

function updateGroupedPatch(name, entry) {
  const selectedCells = selectedSurface.value?.cellsByPatch?.[name] || (selectedSurface.value?.patch === name ? selectedSurface.value.sourceIndices : [])
  if (!groupAppearance.value.groups.length && !hiddenGeometryFaces.value.length && !(hiddenMeshCells.value[name]?.length) && !selectedCells.length) {
    entry.mapper.setInputData(entry.polydata)
    entry.mapper.setScalarVisibility(false)
    entry.groupVisibleCount = undefined
    entry.visibleSourceCellIds = null
    entry.groupPreview?.delete()
    entry.groupColors?.delete()
    entry.groupPreview = null
    entry.groupColors = null
    return
  }
  const subset = filterGroupedCells(entry.polydata.getPolys().getData(), entry.groupCells,
    groupAppearance.value.groups, hiddenGeometryGroups.value, isolatedGeometryGroup.value,
    groupAppearance.value.faceColors, selectedGeometryGroup.value, patchColor(name),
    hiddenGeometryFaces.value, hiddenMeshCells.value[name] || [], selectedCells)
  entry.visibleSourceCellIds = subset.sourceCellIds
  if (!entry.groupPreview) {
    entry.groupPreview = vtkPolyData.newInstance()
    entry.groupPreview.getPoints().setData(entry.polydata.getPoints().getData(), 3)
    entry.groupColors = vtkDataArray.newInstance({ name: 'GeometryGroupColor', numberOfComponents: 3, values: new Uint8Array(0) })
    entry.groupPreview.getCellData().setScalars(entry.groupColors)
  }
  entry.groupPreview.getPolys().setData(subset.polys)
  // vtkCellPicker retains cell offsets after its first pick; masks change those offsets.
  entry.groupPreview.buildCells()
  entry.groupColors.setData(subset.colors, 3)
  entry.groupPreview.modified()
  entry.groupVisibleCount = subset.count
  entry.actor.setVisibility(subset.count > 0 && (patchVisibility.value[name] ?? true) && boundarySurfaceVisible.value)
  entry.mapper.setInputData(entry.groupPreview)
  entry.mapper.setColorModeToDirectScalars()
  entry.mapper.setScalarModeToUseCellData()
  entry.mapper.setScalarVisibility(true)
}

function updateMeshGroups() {
  for (const [name, entry] of actorsByPatch) updateGroupedPatch(name, entry)
  if (!regional?.mapped) refreshBoundaryLayers()
  applyPatchHighlight()
  groupMappingTick.value++
}

function toggleGeometryGroup(group) {
  hiddenGeometryGroups.value = hiddenGeometryGroups.value.includes(group.group_id)
    ? hiddenGeometryGroups.value.filter(id => id !== group.group_id)
    : [...hiddenGeometryGroups.value, group.group_id]
  updateMeshGroups()
}

function isolateGeometryGroup(group) {
  isolatedGeometryGroup.value = isolatedGeometryGroup.value === group.group_id ? '' : group.group_id
  hiddenGeometryGroups.value = hiddenGeometryGroups.value.filter(id => id !== group.group_id)
  updateMeshGroups()
}

function selectGeometryGroup(group) {
  selectedPatch.value = ''
  selectedSurface.value = null
  selectedGeometryGroup.value = selectedGeometryGroup.value === group.group_id ? '' : group.group_id
  updateMeshGroups()
}

async function toggleFullCellEdges() {
  fullCellEdgesVisible.value = !fullCellEdgesVisible.value
  const id = 'full-cell-edges'
  if (fullCellEdgesVisible.value && !internalGridEntries.has(id)) {
    try {
      await loadInternalGrid(loadSeq, { id, axis: 'all', visible: true, fullCellEdges: true })
    } catch (e) {
      fullCellEdgesVisible.value = false
      error.value = e.message
    }
  }
  if (fullCellEdgesVisible.value) internalGridEntries.get(id)?.actor.setVisibility(true)
  else disposeInternalGrid(id)
  updateMeshLayerState()
  safeRender()
}

function togglePlanarGrid() {
  planarGridVisible.value = !planarGridVisible.value
  refreshSlicePipeline()
  safeRender()
}

function resetView() {
  if (!props.active || !renderActive || disposed || !renderer) return
  applyMeshCamera(true)
  safeRender()
}

// ---- interactive slicing -------------------------------------------------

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
    refreshSlicePipeline()
    safeRender()
  })
  widgetManager.addWidget(planeWidget)
  updateSliceWidgetPlacement()
}

function updateSliceWidgetPlacement() {
  if (!sliceTool.value || !renderer || !widgetManager) return
  const activeSlice = meshSlices.value.find((slice) => slice.id === activeSliceId.value)
  if (!activeSlice) return
  ensureSliceWidget()
  const bounds = meshBounds || boundsFromDomain(props.workflow.geometry?.domain)
  if (!bounds || !planeWidget) return
  const { center } = metricsFromBounds(bounds)
  planeWidget.placeWidget(bounds)
  const normal = [0, 0, 0]
  normal[{ x: 0, y: 1, z: 2 }[activeSlice.axis] ?? 2] = 1
  const state = planeWidget.getWidgetState()
  state.setOrigin(...center)
  state.setNormal(...normal)
  sliceAxis.value = activeSlice.axis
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

function addSliceEntry(key, polydata) {
  if (!renderer || !polydata) return
  const cutter = vtkCutter.newInstance({ cutFunction: clipPlane || vtkPlane.newInstance() })
  cutter.setInputData(polydata)
  const mapper = vtkMapper.newInstance({ scalarVisibility: false })
  mapper.setInputConnection(cutter.getOutputPort())
  const actor = vtkActor.newInstance()
  actor.setMapper(mapper)
  actor.getProperty().setColor(0.05, 0.16, 0.28)
  actor.getProperty().setLineWidth(2.0)
  actor.getProperty().setOpacity(1.0)
  actor.setVisibility(sliceTool.value)
  renderer.addActor(actor)
  sliceEntries.set(key, { actor, mapper, cutter })
}

function clearSliceEntries() {
  for (const { actor, mapper, cutter } of sliceEntries.values()) {
    try {
      renderer?.removeActor(actor)
      actor.delete()
      mapper.delete()
      cutter.delete()
    } catch {}
  }
  sliceEntries.clear()
  updateMeshLayerState()
}

function refreshSlicePipeline() {
  const activeSlice = meshSlices.value.find((slice) => slice.id === activeSliceId.value)
  const enabled = sliceTool.value && Boolean(activeSlice?.visible) && props.active && renderActive && clipPlane
  for (const { mapper } of actorsByPatch.values()) {
    setMapperClipping(mapper, enabled)
  }
  for (const [id, entry] of internalGridEntries) {
    if (entry.fullCellEdges) {
      setMapperClipping(entry.mapper, false)
      entry.actor.setVisibility(fullCellEdgesVisible.value)
      continue
    }
    if (entry.defaultGrid) {
      setMapperClipping(entry.mapper, false)
      entry.actor.setVisibility(planarGridVisible.value)
      continue
    }
    const slice = meshSlices.value.find((item) => item.id === id)
    setMapperClipping(entry.mapper, enabled && entry.axis === 'all')
    entry.actor.setVisibility(Boolean(enabled && slice?.visible))
  }
  for (const { actor, cutter } of sliceEntries.values()) {
    if (clipPlane) cutter.setCutFunction(clipPlane)
    actor.setVisibility(Boolean(enabled))
    actor.modified?.()
  }
  updateMeshLayerState()
}

function setMapperClipping(mapper, enabled) {
  mapper.removeAllClippingPlanes()
  if (enabled && clipPlane) mapper.addClippingPlane(clipPlane)
  mapper.modified?.()
}

async function setSliceTool(value) {
  sliceTool.value = value
  if (value && widgetManager) {
    for (const slice of meshSlices.value) {
      if (internalGridEntries.has(slice.id)) continue
      try {
        await loadInternalGrid(loadSeq, slice)
      } catch (e) {
        internalLoading.value = false
        error.value = e.message
      }
    }
    ensureSliceWidget()
    updateSliceWidgetPlacement()
    const interactiveVolume = !(previewCache.value?.internal_grid?.sections?.length)
    if (interactiveVolume) {
      widgetManager.enablePicking()
      planeWidget?.setVisibility?.(true)
      planeWidget?.setPickable?.(true)
    } else {
      widgetManager.disablePicking()
      planeWidget?.setVisibility?.(false)
      planeWidget?.setPickable?.(false)
    }
  } else if (widgetManager) {
    widgetManager.disablePicking()
    widgetManager.releaseFocus?.()
    planeWidget?.setVisibility?.(false)
    planeWidget?.setPickable?.(false)
  }
  refreshSlicePipeline()
  safeRender()
}

async function addMeshSlice(axis) {
  const existing = meshSlices.value.find((slice) => slice.axis === axis)
  if (existing) {
    selectMeshSlice(existing.id)
    return
  }
  const slice = { id: nextSliceId++, axis, visible: true }
  meshSlices.value = [...meshSlices.value, slice]
  activeSliceId.value = slice.id
  sliceAxis.value = axis
  await setSliceTool(true)
}

function selectMeshSlice(id) {
  const slice = meshSlices.value.find((item) => item.id === id)
  if (!slice) return
  activeSliceId.value = id
  sliceAxis.value = slice.axis
  updateSliceWidgetPlacement()
  refreshSlicePipeline()
  safeRender()
}

async function toggleMeshSlice(id) {
  meshSlices.value = meshSlices.value.map((slice) =>
    slice.id === id ? { ...slice, visible: !slice.visible } : slice,
  )
  const activeSlice = meshSlices.value.find((slice) => slice.id === activeSliceId.value)
  if (id === activeSliceId.value) {
    await setSliceTool(Boolean(activeSlice?.visible))
    return
  }
  refreshSlicePipeline()
  safeRender()
}

function deleteMeshSlice(id) {
  disposeInternalGrid(id)
  meshSlices.value = meshSlices.value.filter((slice) => slice.id !== id)
  if (activeSliceId.value === id) {
    activeSliceId.value = meshSlices.value[0]?.id ?? null
  }
  if (!meshSlices.value.length) {
    void setSliceTool(false)
    return
  }
  const activeSlice = meshSlices.value.find((slice) => slice.id === activeSliceId.value)
  if (activeSlice) sliceAxis.value = activeSlice.axis
  updateSliceWidgetPlacement()
  refreshSlicePipeline()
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
  scheduleOverlayUpdate()
  if (applyingCameraState || !props.active || !renderActive) return
  const state = cameraSnapshot()
  if (state) emit('camera-change', state)
}

function applyCameraState(state) {
  const camera = renderer?.getActiveCamera?.()
  if (!camera || !state?.position || !state?.focalPoint) return false
  applyingCameraState = true
  try {
    camera.setPosition(...state.position)
    camera.setFocalPoint(...state.focalPoint)
    camera.setViewUp(...(state.viewUp || [0, 0, 1]))
    camera.setParallelProjection?.(Boolean(state.parallelProjection))
    if (Number(state.parallelScale) > 0) camera.setParallelScale?.(Number(state.parallelScale))
    if (Number(state.viewAngle) > 0) camera.setViewAngle?.(Number(state.viewAngle))
    camera.orthogonalizeViewUp?.()
    refreshClippingRange()
    grw?.getRenderWindow?.()?.render()
    scheduleOverlayUpdate()
    return true
  } finally {
    applyingCameraState = false
  }
}

function applyMeshCamera(forceDefault = false) {
  if (!renderer) return
  if (!forceDefault && props.cameraState && applyCameraState(props.cameraState)) return
  applyingCameraState = true
  const bounds = meshBounds || boundsFromDomain(props.workflow.geometry?.domain)
  if (!bounds) {
    renderer.resetCamera()
    renderer.getActiveCamera()?.setParallelProjection?.(false)
    refreshClippingRange()
    applyingCameraState = false
    emitCameraState()
    return
  }
  const { center, dims, span } = metricsFromBounds(bounds)
  const camera = renderer.getActiveCamera()
  if (!camera) {
    applyingCameraState = false
    return
  }

  const view = preferredFaceView(dims)
  if (!view) {
    camera?.setParallelProjection?.(false)
    const aspect = container.value.clientWidth / Math.max(1, container.value.clientHeight)
    const distance = span * 2.4 / Math.min(1, Math.max(.4, aspect))
    camera.setViewUp(0, 0, 1)
    camera.setFocalPoint(...center)
    camera.setPosition(center[0] + distance, center[1] - distance, center[2] + distance * 0.75)
    camera.setParallelScale(span * 0.72)
    renderer.resetCameraClippingRange?.(bounds)
    refreshClippingRange()
    applyingCameraState = false
    emitCameraState()
    return
  }
  const distance = span * 3.0
  const pos = [...center]
  pos[view.axis] += view.sign * distance
  camera.setParallelProjection(false)
  camera.setFocalPoint(...center)
  camera.setPosition(...pos)
  camera.setViewUp(...view.up)
  camera.setParallelScale(view.parallelScale)
  renderer.resetCameraClippingRange?.(bounds)
  refreshClippingRange()
  applyingCameraState = false
  emitCameraState()
}

function updateMeshBounds() {
  const bounds = []
  for (const { actor } of internalGridEntries.values()) bounds.push(actorBounds(actor))
  for (const { actor } of actorsByPatch.values()) bounds.push(actorBounds(actor))
  meshBounds = mergeBounds(bounds.filter(Boolean))
}

function actorBounds(actor) {
  try {
    const b = actor.getBounds?.()
    if (!Array.isArray(b) || b.length !== 6) return null
    if (!b.every((v) => Number.isFinite(v))) return null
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

function boundsFromDomain(domain) {
  if (!Array.isArray(domain) || domain.length !== 3) return null
  const dims = domain.map((v) => Math.abs(Number(v) || 0))
  if (!dims.some((v) => v > 0)) return null
  return [0, dims[0], 0, dims[1], 0, dims[2]]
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
    span: Math.max(...dims, 1e-6),
  }
}

function preferredFaceView(dims) {
  const areas = [
    dims[1] * dims[2],
    dims[0] * dims[2],
    dims[0] * dims[1],
  ]
  const order = [0, 1, 2].sort((a, b) => areas[b] - areas[a])
  const axis = order[0]
  const dominance = areas[axis] / Math.max(areas[order[1]], 1e-12)
  const thin = Math.min(...dims) / Math.max(...dims, 1e-9)
  if (dominance < 1.12 && thin > 0.35) return null
  const inPlane = [0, 1, 2].filter((idx) => idx !== axis)
  return {
    axis,
    sign: axis === 1 ? -1 : 1,
    up: axis === 2 ? [0, 1, 0] : [0, 0, 1],
    parallelScale: Math.max(dims[inPlane[0]], dims[inPlane[1]]) * 0.68,
  }
}

function refreshClippingRange() {
  if (!renderer || !meshBounds) return
  const camera = renderer.getActiveCamera()
  if (!camera) return
  const { center, dims, span } = metricsFromBounds(meshBounds)
  const pos = camera.getPosition?.()
  if (!Array.isArray(pos) || pos.length !== 3) {
    renderer.resetCameraClippingRange?.(meshBounds)
    return
  }
  const distance = Math.hypot(pos[0] - center[0], pos[1] - center[1], pos[2] - center[2])
  const radius = Math.hypot(...dims) * 0.5
  const nearestBound = distance - radius * 1.05
  const near = nearestBound > span * 1e-4
    ? Math.max(nearestBound * 0.8, span * 1e-4)
    : span * 1e-4
  const far = Math.max(distance + radius * 1.2, near * 100)
  const current = camera.getClippingRange?.()
  const unchanged = Array.isArray(current)
    && Math.abs(current[0] - near) <= Math.max(near, 1) * 1e-7
    && Math.abs(current[1] - far) <= Math.max(far, 1) * 1e-7
  if (!unchanged) camera.setClippingRange?.(near, far)
}

// ---- lifecycle -----------------------------------------------------------

onMounted(async () => {
  document.addEventListener('keydown', onContextKey)
  document.addEventListener('pointerdown', dismissPatchContext)
  await nextTick()
  if (unmounted) return
  init()
  if (unmounted || disposed) return
  await fetchInventory()
})

onBeforeUnmount(() => {
  unmounted = true
  document.removeEventListener('keydown', onContextKey)
  document.removeEventListener('pointerdown', dismissPatchContext)
  detachRenderWindow(true)
})

onActivated(async () => {
  await nextTick()
  if (unmounted) return
  if (!grw) {
    init()
    if (unmounted || disposed) return
    await fetchInventory()
    return
  }
  renderActive = true
  disposed = false
  try { grw.setContainer(container.value) } catch {}
  configureMiddleButtonPan()
  resumeInteractor()
  safeResize()
  if (!inventory.value || loadedAssetEpoch !== getCaseAssetEpoch(props.workflow.geometry?.case_path)) await fetchInventory()
  else if (actorsByPatch.size !== renderablePatchCount.value) await rebuild()
  else {
    meshReady.value = true
    applyMeshCamera()
    refreshSlicePipeline()
  }
  safeRender()
})

onDeactivated(() => {
  detachRenderWindow(false)
})

watch(() => props.workflow.geometry?.case_path, async (v, previous) => {
  patchPanelOpen.value = !regional?.mapped
  selectedDimension.value = ''
  selectedPatch.value = ''
  selectedSurface.value = null
  meshPointerStart = null
  hiddenGeometryGroups.value = []
  hiddenGeometryFaces.value = []
  hiddenMeshCells.value = {}
  isolatedGeometryGroup.value = ''
  selectedGeometryGroup.value = ''
  patchContextMenu.value = null
  clearStaleMeshView()
  patchVisibility.value = {}
  meshSlices.value = []
  activeSliceId.value = null
  planarGridVisible.value = true
  boundarySurfaceVisible.value = true
  boundaryEdgesVisible.value = true
  comparisonEdges.value = false
  surfaceFilmVisible.value = true
  fullCellEdgesVisible.value = false
  patchNamesVisible.value = true
  dimensionsVisible.value = true
  setSliceTool(false)
  if (!v || noMeshAvailable.value) return
  await fetchInventory()
})
watch(() => props.workflow.geometry?.params?.mesh_fingerprint, async (fingerprint, previous) => {
  if (!previous || fingerprint === previous || !props.active || !renderActive) return
  selectedSurface.value = null
  hiddenGeometryFaces.value = []
  hiddenMeshCells.value = {}
  clearStaleMeshView()
  await fetchInventory()
})
watch(() => props.workflow.configurationDraft, (configuration, previous) => {
  if (!previous || configuration === previous || !props.active || !renderActive) return
  clearStaleMeshView()
  void fetchInventory()
})
watch(() => props.workflow.suppression?.surface_film_revision, async (revision, previous) => {
  if (!revision || revision === previous || !props.active || !renderActive) return
  clearStaleMeshView()
  await fetchInventory()
})
watch(noMeshAvailable, async (unavailable, previous) => {
  if (unavailable) clearStaleMeshView()
  else if (previous && props.active && renderActive) await fetchInventory()
})
watch(() => regionalPreview.value?.revision || props.workflow.geometry?.params?.temporary_mesh_preview, async (preview) => {
  if (!preview || !props.active) return
  clearStaleMeshView()
  await fetchInventory()
})
watch(meshPending, async (pending, previous) => {
  if (pending) {
    clearStaleMeshView()
  } else if (previous && props.active && renderActive) {
    await fetchInventory()
  }
})
watch(() => props.active, async (activeNow) => {
  if (!activeNow) {
    widgetManager?.disablePicking?.()
    detachRenderWindow(false)
    return
  }
  if (meshPending.value) {
    clearStaleMeshView()
    return
  }
  if (noMeshAvailable.value) {
    clearStaleMeshView()
    return
  }
  await nextTick()
  if (unmounted || !container.value) return
  renderActive = true
  disposed = false
  try { grw?.setContainer?.(container.value) } catch {}
  if (unmounted || !container.value) return
  configureMiddleButtonPan()
  resumeInteractor()
  safeResize()
  if (!inventory.value || loadedAssetEpoch !== getCaseAssetEpoch(props.workflow.geometry?.case_path)) await fetchInventory()
  else if (actorsByPatch.size !== renderablePatchCount.value) await rebuild()
  else {
    meshReady.value = true
    applyMeshCamera()
    refreshSlicePipeline()
  }
  if (sliceTool.value) setSliceTool(true)
  safeRender()
})
watch(() => props.cameraState, (state) => {
  if (state && props.active && renderActive) applyCameraState(state)
})
watch(samplingReference, applyPatchHighlight)
let scheduledSelection
onBeforeUnmount(() => cancelAnimationFrame(scheduledSelection))
watch(() => [regional?.mapped, regional?.shown, regional?.visibility], () => {
  cancelAnimationFrame(scheduledSelection)
  if (!regional?.mapped) return
  patchVisibility.value = {...regional.visibility}
  scheduledSelection = requestAnimationFrame(applyPatchHighlight)
}, {deep:true})
watch(() => props.highlightPatch, () => {
  if (regional?.mapped) return
  selectedSurface.value = null
  selectedPatch.value = ''
  selectedGeometryGroup.value = ''
  updateMeshGroups()
})
watch(groupAppearance, () => {
  selectedSurface.value = null
  const ids = new Set(groupAppearance.value.groups.map(group => group.group_id))
  hiddenGeometryGroups.value = hiddenGeometryGroups.value.filter(id => ids.has(id))
  if (!ids.has(isolatedGeometryGroup.value)) isolatedGeometryGroup.value = ''
  if (!ids.has(selectedGeometryGroup.value)) selectedGeometryGroup.value = ''
  for (const entry of actorsByPatch.values()) {
    const points = entry.polydata?.getPoints?.()?.getData?.()
    const polys = entry.polydata?.getPolys?.()?.getData?.()
    if (!points || !polys) {
      clearStaleMeshView()
      if (props.active && renderActive) void fetchInventory()
      return
    }
    entry.groupCells = matchBoundaryCells(points, polys, rectangularGeometryFaces(props.workflow))
  }
  groupMappingTick.value++
  updateMeshGroups()
})
watch(() => props.hoverParam, () => scheduleOverlayUpdate())
watch([patchNamesVisible, dimensionsVisible, selectedDimension], () => scheduleOverlayUpdate())
watch([meshReady, patchPanelOpen, patchLegendScale, patchContextMenu], async () => {
  await nextTick()
  overlayResizeObs?.disconnect()
  container.value?.parentElement.querySelectorAll('[data-mesh-overlay-obstacle]').forEach(node => overlayResizeObs?.observe(node))
  scheduleOverlayUpdate()
})

async function confirmDisplayed(casePath) {
  const seq = loadSeq
  const current = () => props.active && !disposed && seq === loadSeq
    && canonicalCasePath(props.workflow.geometry?.case_path) === canonicalCasePath(casePath)
  if (!current()) return { status: 'pending' }
  if (error.value) return { status: 'failed', detail: error.value }
  const empty = meshPending.value || noMeshAvailable.value
  if (!empty && (busy.value || !meshReady.value || !grw)) return { status: 'pending' }
  try {
    if (!empty) grw.getRenderWindow().render()
    const shown = await nextVisibleFrame()
    return { status: shown && current() ? 'ready' : 'pending', view: empty ? 'mesh_unavailable' : 'mesh' }
  } catch (error) {
    return { status: 'failed', detail: error.message }
  }
}
function captureSceneSettings(){
  if(!meshReady.value)throw new Error('Open an existing mesh before capturing a mesh scene.')
  return {patches:{...patchVisibility.value},faces:boundarySurfaceVisible.value,edges:displayEdges.value,names:patchNamesVisible.value,
    dimensions:dimensionsVisible.value,full_edges:fullCellEdgesVisible.value,film:surfaceFilmVisible.value,grid:planarGridVisible.value,
    hidden_groups:[...hiddenGeometryGroups.value],hidden_faces:[...hiddenGeometryFaces.value],hidden_cells:{...hiddenMeshCells.value},
    isolated_group:isolatedGeometryGroup.value,slice_axes:meshSlices.value.filter(s=>s.visible).map(s=>s.axis),
    clip:sliceTool.value && clipPlane?{origin:Array.from(clipPlane.getOrigin()),normal:Array.from(clipPlane.getNormal())}:null}
}
let sceneRestoreSequence=0
async function applySceneSettings(settings,isCurrent=()=>true){
  const sequence=++sceneRestoreSequence
  const current=()=>isCurrent() && sequence===sceneRestoreSequence && !disposed
  if(!meshReady.value)await fetchInventory()
  if(!current())return
  if(!meshReady.value)throw new Error('No existing mesh is available for this scene. Generate a mesh explicitly first.')
  patchVisibility.value={...settings.patches}
  if (regional?.mapped) {
    for (const id of regional.inventory.index.keys()) {
      if (typeof settings.patches?.[id] === 'boolean') regional.visibility[id] = settings.patches[id]
    }
    regional.isolation = null
  }
  boundarySurfaceVisible.value=settings.faces ?? true;displayEdges.value=settings.edges ?? true
  patchNamesVisible.value=settings.names ?? true;dimensionsVisible.value=settings.dimensions ?? true
  if(fullCellEdgesVisible.value!==Boolean(settings.full_edges))await toggleFullCellEdges()
  if(!current())return
  surfaceFilmVisible.value=settings.film ?? true;planarGridVisible.value=settings.grid ?? true
  surfaceFilmEntry?.actor.setVisibility(surfaceFilmVisible.value)
  hiddenGeometryGroups.value=settings.hidden_groups || [];hiddenGeometryFaces.value=settings.hidden_faces || [];hiddenMeshCells.value=settings.hidden_cells || {}
  isolatedGeometryGroup.value=settings.isolated_group || ''
  for(const [name,entry] of actorsByPatch)updateGroupedPatch(name,entry)
  for(const slice of [...meshSlices.value])deleteMeshSlice(slice.id)
  for(const axis of settings.slice_axes || []){if(!['x','y','z'].includes(axis))throw new Error('Invalid saved mesh slice axis.');await addMeshSlice(axis);if(!current())return}
  await setSliceTool(Boolean(settings.clip))
  if(!current())return
  if(settings.clip){clipPlane?.setOrigin(...settings.clip.origin);clipPlane?.setNormal(...settings.clip.normal);refreshSlicePipeline()}
  refreshBoundaryLayers();safeRender()
}
function renderedHighlights() {
  if (!meshReady.value || meshPending.value || noMeshAvailable.value || sliceTool.value) return []
  return [...actorsByPatch].filter(([, entry]) => entry.reviewHighlight && entry.actor.getVisibility()
    && entry.actor.getProperty().getOpacity() > 0).map(([name]) => name)
}
defineExpose({ samplingFrame, renderedHighlights, resetView, captureScreenshot, captureDocumentFigures, resolveAnnotationMarks, confirmDisplayed,captureSceneSettings,applySceneSettings })
</script>

<template>
  <section class="h-full flex flex-col bg-white min-w-0"
           data-boundary-rendering="opaque-surface-with-edges"
           :data-mesh-ready="meshReady"
           :data-selection-mode="selectionMode"
           :data-selected-body-id="selectedSurface?.bodyId || ''"
           :data-group-visible-cells="visibleBoundaryCells"
           :data-selected-surface-cells="selectedSurface?.sourceIndices.length || 0"
           :data-selected-face-id="selectedSurface?.faceId || ''"
           :data-selected-source-cell="selectedSurface?.sourceIndex"
           :data-boundary-surface-actors="meshLayerState.boundarySurfaces"
           :data-boundary-edge-actors="meshLayerState.boundaryEdges"
           :data-surface-film-actors="meshLayerState.surfaceFilm"
           :data-surface-film-visible="surfaceFilmVisible ? 'true' : 'false'"
           :data-internal-grid-actors="meshLayerState.internal"
           :data-slice-actors="meshLayerState.slices"
           :data-visible-slice-actors="meshLayerState.visibleSlices"
           :data-slice-tool-active="sliceTool ? 'true' : 'false'"
           :data-total-mesh-actors="meshLayerState.total">
    <div v-if="active && postProcessingPreview?.location && postProcessingPreview.visible !== false"
         data-testid="post-location-preview" role="status"
         class="shrink-0 border-b border-blue-100 bg-blue-50 px-3 py-2 text-xs text-slate-700">
      {{ postProcessingPreview.location.name }} · {{ uiText(postProcessingPreview.draft ? 'results.objectDraft' : 'results.savedDefinitions') }}
      · {{ uiText('results.' + (samplingReference.location && !samplingOverlay ? 'referenceUnavailable' : samplingReference.status)) }}
    </div>
    <div class="flex-1 relative">
      <div ref="container" class="absolute inset-0 bg-white"></div>
      <svg v-if="active && meshReady && samplingOverlay?.points" class="pointer-events-none absolute inset-0 z-20 h-full w-full"
           :data-sampling-reference="samplingOverlay.location.id" :data-sampling-origin="JSON.stringify(samplingOverlay.location.origin)" aria-hidden="true">
        <circle v-if="samplingOverlay.location.kind === 'point'" :cx="samplingOverlay.points[0].x" :cy="samplingOverlay.points[0].y"
                r="5" fill="#2563eb" stroke="white" stroke-width="2" />
        <template v-else>
          <polygon v-for="(poly,i) in samplingOverlay.polygons" :key="i" :points="poly.map(({x,y}) => x + ',' + y).join(' ')"
                   fill="#2563eb" fill-opacity=".2" :stroke="samplingOverlay.outline ? 'none':'#2563eb'" stroke-width="1.5" stroke-dasharray="6 3" />
          <line v-for="([a,b],i) in samplingOverlay.outline" :key="'edge'+i" :x1="a.x" :x2="b.x" :y1="a.y" :y2="b.y"
                stroke="#2563eb" stroke-width="1.5" />
        </template>
      </svg>
      <svg v-if="meshReady" class="pointer-events-none absolute inset-0 z-20 h-full w-full">
        <g v-for="label in [...patchLabels, ...dimensionLabels]" :key="label.id" :data-label-leader="label.id"
           :color="label.layer === 'flow' ? '#2468c4' : label.layer === 'thermal' ? '#0a827d' : '#64748b'">
          <line :x1="label.anchorX" :y1="label.anchorY" :x2="label.leaderX" :y2="label.leaderY" stroke="currentColor" stroke-width="1" />
          <circle :cx="label.anchorX" :cy="label.anchorY" r="2" fill="currentColor" />
        </g>
      </svg>
      <svg v-if="meshReady && dimensionLabels.length"
           data-testid="blockmesh-dimension-overlay"
           class="pointer-events-none absolute inset-0 z-20 h-full w-full overflow-visible">
        <g v-for="item in dimensionLabels" :key="item.key"
           :class="item.active ? 'text-amber-600' : 'text-blue-700'">
          <line v-if="!item.pointOnly" :x1="item.x1" :y1="item.y1" :x2="item.x2" :y2="item.y2"
                stroke="currentColor" :stroke-width="item.active ? 3 : 1.5" stroke-dasharray="5 3" />
          <circle :cx="item.x1" :cy="item.y1" :r="item.active ? 4 : 2.5" fill="currentColor" />
          <circle v-if="!item.pointOnly" :cx="item.x2" :cy="item.y2" :r="item.active ? 4 : 2.5" fill="currentColor" />
        </g>
      </svg>
      <div v-for="item in dimensionLabels" :key="`dimension-${item.key}`"
           data-testid="mesh-dimension-name" :title="item.text"
           class="absolute z-20 -translate-x-1/2 -translate-y-1/2 truncate rounded border px-1.5 py-0.5 font-mono text-[9px] shadow-sm"
           :class="item.active ? 'border-amber-500 bg-amber-50 text-amber-900 font-semibold' : 'border-blue-300 bg-white/95 text-blue-800'"
           :style="{ left: `${item.x}px`, top: `${item.y}px`, width: `${item.width}px`, height: `${item.height}px` }">
        <ReferenceLabel :selected="selectedDimension === item.key" @select="selectedDimension = item.key" :reference="{ kind: 'dimension', id: item.key, label: item.label, value: item.value, unit: item.unit, details: { input_file: 'system/blockMeshDict' } }" @reference="emit('reference', $event)">{{ item.text }}</ReferenceLabel>
      </div>
      <button v-for="label in patchLabels" :key="`patch-label-${label.name}`" type="button"
           data-testid="mesh-patch-name"
           :title="label.name"
           class="absolute z-20 -translate-x-1/2 -translate-y-1/2 truncate rounded border px-1.5 py-0.5 text-left font-mono text-[9px] shadow-sm"
           @pointerdown.stop @click="regional?.mapped ? regional.select([label.name],regional.multi || $event.ctrlKey || $event.metaKey) : selectMeshSurface({ patch: label.name })"
           @contextmenu="onMeshContextMenu($event, { patch: label.name })"
           :class="label.layer === 'flow' ? 'border-blue-500 bg-white text-blue-800' :
             label.layer === 'thermal' ? 'border-teal-600 bg-white text-teal-800' :
             label.selected ? 'border-orange-600 bg-orange-500 text-white font-semibold' : 'border-slate-300 bg-white/90 text-slate-800'"
           :style="{ left: `${label.x}px`, top: `${label.y}px`, width: `${label.width}px`, height: `${label.height}px` }">
        {{ label.name }}
      </button>

      <div v-if="patchContextMenu" data-testid="mesh-patch-context-menu" data-mesh-overlay-obstacle
           :data-face-id="patchContextMenu.faceId || ''"
           :data-source-cell="patchContextMenu.sourceIndex"
           :data-surface-cells="patchContextMenu.sourceIndices.length"
           :data-pick-position="JSON.stringify(patchContextMenu.point || [])"
           class="absolute z-[80] max-h-64 w-56 overflow-auto rounded border border-slate-300 bg-white py-1 text-[11px] shadow-xl"
           :style="{ left: `${patchContextMenu.x}px`, top: `${patchContextMenu.y}px` }"
           @pointerdown.stop @contextmenu.prevent.stop>
        <ViewportSelectionModes :mode="selectionMode" @choose="chooseSelectionMode" />
        <div class="break-words border-b border-slate-100 px-3 py-1.5 font-semibold text-slate-800">{{ patchContextMenu.name || patchContextMenu.patch || 'Mesh' }}</div>
        <ReferenceActions v-if="patchContextMenu.patch" @choose="referenceMeshTarget" />
        <button v-if="Number.isInteger(patchContextMenu.sourceIndex)" type="button" class="block w-full px-3 py-1.5 text-left hover:bg-blue-50"
                @click="hidePickedFace">{{ patchContextMenu.cellsByPatch ? (patchContextMenu.bodyId ? 'Hide Body' : 'Hide boundary Patch') : patchContextMenu.faceId ? 'Hide Face' : 'Hide surface' }}</button>
        <button v-for="group in patchContextMenu.groups" :key="group.group_id" type="button"
                class="block w-full break-words px-3 py-1.5 text-left hover:bg-blue-50" @click="hidePickedGroup(group)">Hide group: {{ group.name }}</button>
        <button v-if="patchContextMenu.patch && (!patchContextMenu.cellsByPatch || patchContextMenu.bodyId)" type="button" class="block w-full px-3 py-1.5 text-left hover:bg-blue-50"
                @click="patchVisibility[patchContextMenu.patch] = false; dismissPatchContext(); refreshBoundaryLayers()">Hide boundary Patch</button>
        <button type="button" class="block w-full px-3 py-1.5 text-left hover:bg-blue-50" @click="showAllBoundaryFaces">Show All</button>
        <button v-if="patchContextMenu.patch" type="button" class="block w-full px-3 py-1.5 text-left text-slate-700 hover:bg-blue-50 hover:text-blue-800"
                @click="choosePatchAction('parameters')">Edit related dimensions</button>
        <button v-if="patchContextMenu.patch" type="button" class="block w-full px-3 py-1.5 text-left text-slate-700 hover:bg-blue-50 hover:text-blue-800"
                @click="choosePatchAction('boundary')">View / edit boundary condition</button>
      </div>

      <div v-if="retainedMeshOutdated" data-testid="outdated-mesh-state"
           class="absolute left-3 top-3 z-20 max-w-sm rounded border border-amber-300 bg-amber-50 px-3 py-2 text-xs text-amber-900">
        The retained mesh is outdated after geometry changes.
        <button type="button" class="text-blue-700 underline" @click="emit('open-mesh-overview')">Open Mesh › Overview</button>
      </div>
      <div v-if="ventola && (meshPending || noMeshAvailable)" data-testid="no-mesh-state"
           class="absolute inset-0 z-20 flex items-center justify-center bg-white/90">
        <div class="max-w-sm space-y-2 rounded border border-blue-200 bg-blue-50 p-4 text-center text-xs">
          <strong>{{ tr('Ventola · Regional mesh','Ventola · 分区网格') }}</strong>
          <p>{{ meshGeneration?.reasonKey ? uiText(meshGeneration.reasonKey) : meshGeneration?.reason || tr('Review both regions before generation.','生成前请核对两个分区。') }}</p>
          <button v-if="meshGeneration?.needsEnvironment" class="mr-2 text-blue-700" @click="emit('mesh-environment')">{{ tr('Review environment','核对环境') }}</button>
          <button :disabled="meshGeneration?.disabled" class="rounded bg-blue-700 p-2 text-white disabled:opacity-50" @click="emit('generate-mesh')">
            {{ tr('Generate mesh','生成网格') }}
          </button>
        </div>
      </div>
      <div v-else-if="meshPending" data-testid="no-mesh-state"
           class="absolute inset-0 z-20 bg-white/90 flex items-center justify-center pointer-events-auto">
        <div class="max-w-sm rounded border border-amber-300 bg-amber-50 px-4 py-3 text-center shadow-sm">
          <div class="text-sm font-semibold text-amber-900">No mesh available for this case</div>
          <div class="mt-1 text-[10px] leading-relaxed text-amber-800">
            {{ workflow.caseStatus?.has_mesh || workflow.geometry?.mesh_path ? 'The retained mesh is outdated after geometry changes.' : 'Mesh has not been generated for this Case.' }} Review current native inputs and generate the mesh under Mesh › Overview.
          </div>
          <button type="button" class="mt-2 text-xs text-blue-700 underline" @click="emit('open-mesh-overview')">Open Mesh › Overview</button>
        </div>
      </div>
      <div v-else-if="noMeshAvailable" data-testid="no-mesh-state"
           class="absolute inset-0 z-20 bg-white flex items-center justify-center pointer-events-auto">
        <div v-if="workflow.geometry?.params?.source === 'openfoam-blockmesh'"
             class="max-w-md rounded border px-5 py-4 text-center shadow-sm"
             :class="blockMeshGenerationState === 'failed' ? 'border-rose-300 bg-rose-50' : 'border-blue-200 bg-blue-50'">
          <div class="text-sm font-semibold" :class="blockMeshGenerationState === 'failed' ? 'text-rose-800' : 'text-blue-900'">
            {{ blockMeshGenerationState === 'failed' ? 'Mesh generation failed' : blockMeshGenerationState === 'generating' ? 'Generating blockMesh in this case…' : 'Mesh has not been generated for this case.' }}
          </div>
          <div v-if="blockMeshGenerationState === 'generating'" class="mt-1 text-[10px] leading-relaxed text-blue-700">
            PrepFOAM is staging blockMesh and checkMesh before atomically installing constant/polyMesh.
          </div>
          <div v-else-if="blockMeshGenerationState === 'failed'" class="mt-2 max-h-32 overflow-auto whitespace-pre-wrap break-words text-left font-mono text-[10px] text-rose-700">
            {{ blockMeshGenerationError || 'The backend rejected or could not complete mesh generation.' }}
          </div>
          <p v-if="meshGeneration?.disabled" class="mt-2 text-xs text-amber-700">{{ meshGeneration.reasonKey ? uiText(meshGeneration.reasonKey) : meshGeneration.reason }}</p>
          <button v-if="blockMeshGenerationState !== 'generating'" :disabled="meshGeneration?.disabled" :style="meshGeneration?.disabled ? {opacity:.45} : {}" type="button"
                  class="mt-3 rounded bg-blue-700 px-2.5 py-1 text-[10px] text-white hover:bg-blue-600"
                  @click="emit('generate-mesh')">
            {{ blockMeshGenerationState === 'failed' ? 'Retry Generate Mesh' : 'Generate Mesh' }}
          </button>
        </div>
        <div v-else class="rounded border border-slate-300 bg-white px-5 py-4 text-center shadow-sm">
          <div class="text-sm font-semibold text-slate-800">Mesh has not been generated for this Case.</div>
          <button v-if="workflow.configurationDraft?.backward_step" type="button" class="mt-2 text-xs text-blue-700 underline" @click="emit('open-mesh-overview')">Open Mesh › Overview</button>
        </div>
      </div>
      <div v-else-if="!meshReady"
           class="absolute inset-0 z-[60] bg-white/70 backdrop-blur-[1px] flex items-center justify-center cursor-wait pointer-events-auto">
        <div class="rounded border border-slate-300 bg-white px-4 py-3 shadow-md text-center space-y-2 max-w-sm">
          <div class="text-xs font-mono text-slate-700">
            {{ error ? 'mesh load failed' : 'loading mesh' }}<span v-if="!error && totalCount"> · {{ loadedCount }}/{{ totalCount }}</span><span v-if="!error">…</span>
          </div>
          <div v-if="error" class="text-[10px] text-rose-600 break-words">{{ error }}</div>
          <button v-if="error" type="button" @click="fetchInventory"
                  class="px-2 py-1 rounded border border-blue-500 text-[10px] text-blue-700 hover:bg-blue-50 cursor-pointer">
            retry
          </button>
        </div>
      </div>
      <div v-else-if="internalLoading" class="absolute top-2 left-1/2 -translate-x-1/2 bg-slate-900/85 text-white text-[11px] px-2 py-0.5 rounded font-mono pointer-events-none">
        loading {{ sliceAxis.toUpperCase() }} section…
      </div>
      <div v-if="error" class="absolute top-2 left-1/2 -translate-x-1/2 bg-rose-600 text-white text-[11px] px-3 py-1 rounded max-w-md text-center">
        {{ error }}
      </div>

      <div v-if="meshReady"
           data-mesh-overlay-obstacle
           data-testid="mesh-display-layers"
           class="absolute top-3 left-3 z-30 rounded border border-slate-200 bg-white/95 px-2.5 py-2 text-[10px] shadow-sm backdrop-blur">
        <div class="mb-1 uppercase tracking-widest text-[9px] text-slate-500">{{ tr('Mesh display', '网格显示') }}</div>
        <div v-if="workflow.caseStatus?.mesh_freshness === 'stale'"
             class="mb-1 max-w-52 text-[9px] leading-tight text-amber-700">
          {{ tr('Existing mesh is out of sync with saved inputs.', '网格与已保存输入不同步。') }}
        </div>
        <div v-else-if="workflow.caseStatus?.mesh_freshness === 'current'"
             class="mb-1 max-w-52 text-[9px] leading-tight text-emerald-700">
          {{ tr('Mesh matches recorded inputs. Check physics separately.', '网格与输入一致，物理设置需另行检查。') }}
        </div>
        <label class="flex cursor-pointer items-center gap-2 text-slate-700">
          <input v-model="displayEdges" type="checkbox" @change="refreshBoundaryLayers" />
          {{ tr('Boundary face edges','边界网格线') }}
        </label>
        <label class="mt-1 flex cursor-pointer items-center gap-2 text-slate-700">
          <input v-model="patchNamesVisible" type="checkbox" />
          {{ tr('Patch names','边界名称') }}
        </label>
        <label v-if="isTwoDimensionalBlockMesh" class="mt-1 flex cursor-pointer items-center gap-2 text-slate-700">
          <input v-model="dimensionsVisible" type="checkbox" />
          Dimensions
        </label>
        <label v-if="previewCache?.internal_grid?.mode === 'all_cells'"
               class="mt-1 flex cursor-pointer items-center gap-2 text-slate-700"
               title="Potentially expensive: shows every volume-cell edge">
          <input type="checkbox" :checked="fullCellEdgesVisible" @change="toggleFullCellEdges" />
          Full cell edges
        </label>
        <label v-if="previewCache?.surface_film"
               class="mt-1 flex cursor-pointer items-center gap-2 text-slate-700">
          <input type="checkbox" :checked="surfaceFilmVisible" @change="toggleSurfaceFilm" />
          <span class="h-2.5 w-2.5 shrink-0 rounded-sm border border-cyan-700 bg-cyan-500"></span>
          Surface film · {{ formatCount(Number(previewCache.surface_film.film_cells || 0)) }} cells
        </label>
        <div v-if="previewCache?.surface_film?.coverage_fraction != null"
             class="mt-1 max-w-52 border-t border-slate-200 pt-1 text-[9px] leading-tight text-amber-700">
          <template v-if="previewCache.surface_film.connected_top_to_sides">
            {{ (100 * previewCache.surface_film.coverage_fraction).toFixed(1) }}% connected top/side coverage · no edge seams
          </template>
          <template v-else>
            {{ (100 * previewCache.surface_film.coverage_fraction).toFixed(1) }}% directional-face coverage ·
            {{ formatCount(Number(previewCache.surface_film.edge_seam_omitted_faces || 0)) }} edge-seam faces omitted
            <template v-if="previewCache.surface_film.dry_seam_count">
              · {{ previewCache.surface_film.dry_seam_count }} local dry seam
            </template>
          </template>
        </div>
      </div>

      <div v-if="inventory?.boundary_patches?.length && patchPanelOpen"
           data-mesh-overlay-obstacle
           class="absolute top-3 right-3 z-30 max-h-[70%] overflow-y-auto bg-white/95 backdrop-blur border border-slate-200 rounded px-3 py-2 space-y-1 shadow-sm"
           :style="{ fontSize: `${11 * patchLegendScale}px` }">
        <div class="flex items-center justify-between gap-3 mb-1">
          <div class="uppercase tracking-widest text-slate-500" :style="{ fontSize: `${9 * patchLegendScale}px` }">Patches</div>
          <div class="flex items-center gap-1">
            <div class="inline-flex rounded border border-slate-300 overflow-hidden bg-white">
            <button type="button" class="w-5 h-5 leading-none text-slate-600 hover:bg-slate-100 disabled:opacity-35"
                    :disabled="patchLegendScale <= 0.75" title="Smaller patch legend" @click="resizePatchLegend(-0.1)">−</button>
            <button type="button" class="w-5 h-5 leading-none border-l border-slate-300 text-slate-600 hover:bg-slate-100 disabled:opacity-35"
                    :disabled="patchLegendScale >= 1.6" title="Larger patch legend" @click="resizePatchLegend(0.1)">+</button>
            </div>
            <button type="button" class="h-5 w-5 rounded border border-slate-300 bg-white leading-none text-slate-500 hover:text-slate-900" title="Hide Patches panel" aria-label="Hide Patches panel" @click="patchPanelOpen = false">×</button>
          </div>
        </div>
        <div v-if="meshGeometryGroups.length" data-testid="mesh-geometry-groups" class="mb-2 w-72 max-w-full border-b border-slate-200 pb-2 text-[10px]">
          <div class="mb-1 flex items-center justify-between">
            <span class="font-semibold text-slate-600">Geometry groups</span>
            <button v-if="hiddenGeometryGroups.length || isolatedGeometryGroup || hiddenGeometryFaces.length || Object.keys(hiddenMeshCells).length" type="button" class="px-1 text-blue-700" @click="showAllBoundaryFaces">Show all groups</button>
          </div>
          <div v-for="group in meshGeometryGroups" :key="group.group_id" class="flex items-center gap-1 py-1" data-testid="mesh-geometry-group" :data-group-id="group.group_id" :data-matched-cells="group.meshCells">
            <button type="button" class="shrink-0 p-0.5 text-slate-500 disabled:opacity-30" :disabled="!group.meshCells" :title="`${hiddenGeometryGroups.includes(group.group_id) ? 'Show' : 'Hide'} mesh group ${group.name}`" @click="toggleGeometryGroup(group)"><component :is="hiddenGeometryGroups.includes(group.group_id) ? EyeOff : Eye" :size="12" /></button>
            <span class="h-2.5 w-2.5 shrink-0 rounded-sm" :style="{ background: `rgb(${group.color.map(value => Math.round(value * 255)).join(',')})` }"></span>
            <button type="button" class="min-w-0 flex-1 truncate text-left disabled:text-slate-400" :class="selectedGeometryGroup === group.group_id ? 'text-orange-700' : ''" :disabled="!group.meshCells" :title="group.name" @click="selectGeometryGroup(group)">{{ group.name }}</button>
            <span class="text-[8px] text-slate-400">{{ group.entity_kind }}</span>
            <span class="shrink-0 font-mono text-[9px]" :class="group.matchedFaces < group.face_ids.length ? 'text-amber-700' : 'text-slate-500'" :title="`${group.meshCells} boundary preview cells; ${group.matchedFaces}/${group.face_ids.length} faces with matches (not area coverage)`">{{ group.meshCells ? `${group.matchedFaces}/${group.face_ids.length}` : 'Unmapped' }}</span>
            <button type="button" class="shrink-0 p-0.5 disabled:opacity-30" :class="isolatedGeometryGroup === group.group_id ? 'text-blue-700' : 'text-slate-400'" :disabled="!group.meshCells" :title="`Isolate mesh group ${group.name}`" @click="isolateGeometryGroup(group)"><Focus :size="12" /></button>
          </div>
          <div class="pt-1 text-[9px] text-slate-400" title="Only unique rectangular planar matches within 0.01 mm; curves, trimmed faces and ambiguous cells stay unmatched. Slices and volume-cell edges are independent.">Geometric match · boundary preview only</div>
        </div>
        <RegionalSurfaces v-if="regional?.mapped" place="mesh" />
        <template v-else>
        <label v-for="name in inventory.boundary_patches" :key="name"
               class="flex items-center gap-2 whitespace-nowrap cursor-pointer select-none"
               :class="(patchVisibility[name] ?? true) ? 'text-slate-800' : 'text-slate-400'">
          <input type="checkbox" :checked="patchVisibility[name] ?? true" @change="togglePatch(name)" />
          <span class="inline-block rounded-sm border border-slate-300 shrink-0"
                :style="{ width: `${12 * patchLegendScale}px`, height: `${12 * patchLegendScale}px`, background: patchColorCss(name) }" />
          <span class="font-mono">{{ name }}</span>
        </label>
        </template>
        <label v-if="previewCache?.internal_grid?.default_visible"
               class="flex items-center gap-2 whitespace-nowrap cursor-pointer select-none"
               :class="planarGridVisible ? 'text-slate-800' : 'text-slate-400'">
          <input type="checkbox" :checked="planarGridVisible" @change="togglePlanarGrid" />
          <span class="inline-block rounded-sm border border-slate-400 shrink-0 bg-slate-400"
                :style="{ width: `${12 * patchLegendScale}px`, height: `${12 * patchLegendScale}px` }" />
          <span class="font-mono">2-D internal grid</span>
        </label>
        <div v-if="!previewCache?.internal_grid?.default_visible"
             class="pt-1.5 mt-1 border-t border-slate-200 space-y-1">
          <div class="flex items-center justify-between gap-2">
            <span class="uppercase tracking-widest text-slate-500" :style="{ fontSize: `${9 * patchLegendScale}px` }">Slices</span>
            <div class="flex items-center gap-1">
              <button v-for="axis in availableSliceAxes" :key="axis" type="button"
                      @click="addMeshSlice(axis)"
                      :disabled="meshSlices.some((slice) => slice.axis === axis)"
                      class="h-5 px-1 rounded border border-slate-300 bg-white text-[9px] font-mono uppercase text-slate-600 hover:border-blue-400 hover:text-blue-700 disabled:opacity-35"
                      :title="`Add ${axis.toUpperCase()} center slice`">
                +{{ axis }}
              </button>
            </div>
          </div>
          <div v-if="!meshSlices.length" class="text-[9px] text-slate-400 italic">boundary only · add a center slice</div>
          <div v-for="slice in meshSlices" :key="slice.id"
               class="flex items-center gap-1 rounded border px-1 py-0.5"
               :class="activeSliceId === slice.id ? 'border-blue-400 bg-blue-50' : 'border-slate-200 bg-white'">
            <input type="checkbox" :checked="slice.visible" @change="toggleMeshSlice(slice.id)" title="Show or hide this slice" />
            <button type="button" @click="selectMeshSlice(slice.id)"
                    class="flex-1 text-left text-[10px] font-mono uppercase"
                    :class="activeSliceId === slice.id ? 'text-blue-700 font-semibold' : 'text-slate-600 hover:text-blue-700'">
              {{ slice.axis }} center
            </button>
            <span v-if="activeSliceId === slice.id" class="text-[8px] uppercase text-blue-600">active</span>
            <button type="button" @click="deleteMeshSlice(slice.id)"
                    class="w-4 h-4 leading-none text-slate-400 hover:text-rose-600" title="Delete slice">×</button>
          </div>
        </div>
      </div>
      <button v-else-if="inventory?.boundary_patches?.length" type="button"
              data-mesh-overlay-obstacle
              class="absolute top-3 right-3 z-30 rounded border border-slate-300 bg-white/95 px-2 py-1 text-[10px] font-semibold uppercase tracking-widest text-slate-600 shadow-sm hover:border-blue-400 hover:text-blue-700"
              title="Show Patches panel" @click="patchPanelOpen = true">
        {{ tr('Patches','边界') }} · {{ inventory.boundary_patches.length }}
      </button>
    </div>
  </section>
</template>
