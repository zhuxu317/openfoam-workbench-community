<script setup>
import { threeSamplingFrame } from '../utils/samplingPicking.js'
import { nextVisibleFrame } from '../utils/renderReadiness'
import ReferenceLabel from './ReferenceLabel.vue'
import { ref, onMounted, onBeforeUnmount, watch, nextTick } from 'vue'
import * as THREE from 'three'
import { captureThreeDocumentFigures } from '../utils/documentFigures.js'
import { GeometryControls } from '../utils/geometryControls'
import { createMonitorOverlayGroup, disposeMonitorOverlayGroup } from '../utils/monitorOverlays'
import {
  analyzeTriangleSurface,
  nearestTriangleEdge,
  triangleArea,
  trianglesFromBufferGeometry,
} from '../utils/geometryMeasurements'
import {
  createMeasurementGroup,
  disposeMeasurementGroup,
} from '../utils/measurementScene'
import { GEOMETRY_SELECTION_STYLE } from '../utils/geometrySelection'
import { isEffectivelyVisibleObject } from '../utils/geometryBrowser'
import {
  createFuelInletOverlayGroup,
  disposeFuelInletOverlayGroup,
} from '../utils/fuelInletOverlays'
import { createEngineeringMarkerGroup, disposeEngineeringMarkerGroup, engineeringMarkerHit } from '../utils/engineeringMarkerThree'

const props = defineProps({
  meshData: { type: Object, default: null }, // { patches, bounds }
  surfaceColor: { type: Array, default: null },
  highlightPatch: { type: String, default: '' },
  highlightPatchIds: { type: Array, default: () => [] },
  selectedBodyId: { type: String, default: '' },
  selectionMode: { type: String, default: 'pointer' },
  patchVisibility: { type: Object, default: () => ({}) }, // name -> boolean
  showWireframe: { type: Boolean, default: false },         // overlay edges (mesh mode)
  paramAnnotations: { type: Array, default: () => [] },     // [{param,kind,p0,p1,...}]
  hoverParam: { type: String, default: '' },                // name of param being hovered
  active: { type: Boolean, default: true },
  cameraState: { type: Object, default: null },
  // When false, clicking on a patch does NOT emit `pick-patch`, the cursor
  // stays as the default arrow, and the hover tinge / name overlay are
  // suppressed. Used when the user is on a tree node where jumping to a
  // patch would be unwelcome (e.g. geom_params, solver_*).
  pickable: { type: Boolean, default: true },
  // Initial-condition regions (ignition spark / hot spot / cold pocket /
  // tracer / custom). Rendered as translucent coloured spheres or boxes
  // floating in the scene so the user can see where the IC overlay lands.
  icRegions: { type: Array, default: () => [] },
  sprinklers: { type: Array, default: () => [] },
  fuelInlets: { type: Array, default: () => [] },
  samplingLocation: {type:Object,default:null},
  engineeringMarkers: { type: Array, default: () => [] },
  engineeringMarkerStyles: { type: Object, default: () => ({}) },
  selectedEngineeringId: { type: String, default: '' },
  showEngineeringLabels: { type: Boolean, default: false },
  probes: { type: Array, default: () => [] },
  selectedMonitorLocation: { type: Object, default: null },
  crossSections: { type: Array, default: () => [] },
  measurementMode: { type: String, default: '' },
  measurementItems: { type: Array, default: () => [] },
  measurementUnit: { type: String, default: 'm' },
  selectedMeasurement: { type: String, default: '' },
})
const emit = defineEmits([
  'reference',
  'pick-patch', 'hover-patch', 'camera-change', 'measurement-hit', 'measurement-context',
  'geometry-select', 'geometry-context', 'interaction-start',
  'engineering-select',
])

const root = ref(null)
const overlayMsg = ref('')        // small label shown when hovering a patch
const dimLabelEl = ref(null)      // HTML overlay for the dimension's numeric label
const dimLabelVisible = ref(false)
const dimLabelText = ref('')
const dimensionReference = ref(null)
const selectedParameter = ref('')
function selectParameter() {
  selectedParameter.value = dimensionReference.value?.id || ''
  highlightParameterOverlay()
}
function highlightParameterOverlay() {
  overlayGroup?.traverse(object => {
    for (const material of [object.material].flat().filter(Boolean)) material.color?.setHex(0xd97706)
  })
}

// Three.js handles (kept outside reactive to avoid Vue proxying overhead)
let renderer, scene, camera, controls
let raycaster, pointer
let resizeObserver
let frameId
let patchMeshes = []          // [{ name, mesh, baseColor }]
let blockMeshes = []          // [{ id, mesh, line, baseColor }]
let hoveredMesh = null
let applyingCameraState = false
let measurementGroup = null
const DEFAULT_VIEW_ANGLE = 45

// Parameter-annotation overlay (dimension lines + highlight boxes).
// All visuals live under a single Group so we can dispose with one call.
let overlayGroup = null
let overlayPulseMeshes = []   // highlight boxes whose opacity oscillates
let overlayLabelWorldPos = null  // THREE.Vector3 or null

// IC-regions overlay (ignition spark, hot pocket, cold pocket, …). Lives
// outside the parameter-annotation group because its visibility is
// driven by workflow state, not hover.
let icGroup = null
let icPulseMaterials = []     // gently pulse the ignition sphere
let sprinklerGroup = null
let fuelInletGroup = null
let engineeringGroup = null
let monitorOverlayGroup = null
const IC_ROLE_COLORS = {
  ignition:    0xdc2626,      // red-600 — "the match"
  hot_spot:    0xf59e0b,      // amber-500
  cold_pocket: 0x06b6d4,      // cyan-500
  tracer:      0x10b981,      // emerald-500
  custom:      0x64748b,      // slate-500
}

const HIGHLIGHT_COLOR = new THREE.Color(0x2563eb)  // blue-600 — matches UI accent
const SELECTED_COLOR  = new THREE.Color(GEOMETRY_SELECTION_STYLE.color)
const SELECTED_EMISSIVE = new THREE.Color(GEOMETRY_SELECTION_STYLE.emissive)
const DIM_COLOR       = new THREE.Color(0x1d4ed8)  // dimension line colour
const DIM_EXT_COLOR   = new THREE.Color(0x60a5fa)  // extension lines (lighter)
const HIGHLIGHT_FILL  = new THREE.Color(0x3b82f6)  // highlight-box face colour
const INTERNAL_SOLID_COLOR = new THREE.Color(0x9ca3af)

function init() {
  const container = root.value
  const w = container.clientWidth || 800
  const h = container.clientHeight || 600

  scene = new THREE.Scene()
  scene.background = new THREE.Color(0xffffff)

  camera = new THREE.PerspectiveCamera(45, w / h, 0.05, 1000)
  camera.up.set(0, 0, 1)              // Z-up to match the OpenFOAM convention
  camera.position.set(10, 10, 8)

  renderer = new THREE.WebGLRenderer({ antialias: true, preserveDrawingBuffer: true })
  renderer.setSize(w, h)
  renderer.setPixelRatio(window.devicePixelRatio)
  container.appendChild(renderer.domElement)

  controls = new GeometryControls(camera, renderer.domElement, () => props.selectionMode === 'pointer')
  controls.addEventListener('change', onControlsChange)
  controls.addEventListener('start', onControlsStart)
  renderer.domElement.addEventListener('auxclick', preventMiddleAuxClick)
  renderer.domElement.addEventListener('contextmenu', onMeasurementContextMenu)

  // Lighting — neutral white from a couple of angles plus a soft ambient
  scene.add(new THREE.AmbientLight(0xffffff, 0.55))
  const key = new THREE.DirectionalLight(0xffffff, 0.7)
  key.position.set(5, 8, 10)
  scene.add(key)
  const fill = new THREE.DirectionalLight(0xffffff, 0.3)
  fill.position.set(-5, -8, -2)
  scene.add(fill)

  // Axes triad — small, so it stays unobtrusive
  scene.add(new THREE.AxesHelper(1.5))

  raycaster = new THREE.Raycaster()
  pointer = new THREE.Vector2()
  renderer.domElement.addEventListener('pointermove', onPointerMove)
  renderer.domElement.addEventListener('click', onClick)
  renderer.domElement.addEventListener('pointerleave', onPointerLeave)

  resizeObserver = new ResizeObserver(onResize)
  resizeObserver.observe(container)

  startAnimation()
}

function onControlsStart() {
  emit('interaction-start')
}

function preventMiddleAuxClick(event) {
  if (event.button === 1) event.preventDefault()
}

function loadPatches(data) {
  clearFuelInlets()
  // dispose previous
  for (const p of patchMeshes) {
    scene.remove(p.mesh)
    p.mesh.traverse((o) => {
      if (o.geometry) o.geometry.dispose()
      if (o.material) {
        if (Array.isArray(o.material)) o.material.forEach(m => m.dispose())
        else o.material.dispose()
      }
    })
  }
  patchMeshes = []
  for (const block of blockMeshes) {
    scene.remove(block.mesh)
    block.mesh.geometry?.dispose?.()
    block.mesh.material?.dispose?.()
    block.line.geometry?.dispose?.()
    block.line.material?.dispose?.()
  }
  blockMeshes = []
  hoveredMesh = null

  if (!data?.patches) return

  const hasInternalFill = data.patches.some((p) => p.name === 'internal')
  for (const p of data.patches) {
    const geo = new THREE.BufferGeometry()
    geo.setAttribute('position', p.vertices instanceof Float32Array
      ? new THREE.BufferAttribute(p.vertices, 3) : new THREE.Float32BufferAttribute(p.vertices, 3))
    geo.setIndex(ArrayBuffer.isView(p.indices) ? new THREE.BufferAttribute(p.indices, 1) : p.indices)
    geo.computeVertexNormals()

    const baseColor = new THREE.Color(p.color[0], p.color[1], p.color[2])
    // Outer shell patches (Atmosphere_Open/Ceiling) stay translucent so the
    // rack inside is visible. Stack is also translucent so the user can
    // verify the box interior is empty (the fluid domain is the air OUTSIDE
    // the obstacles, not inside) — see scripts/geometry_builder.py's
    // occ.cut() for why.
    const isOpen = p.name === 'Atmosphere_Open' || p.name === 'Ceiling'
    const isObstacle = p.name === 'Stack'
    const isInternalFill = p.name === 'internal'
    const isPlanarShell = hasInternalFill && !isInternalFill
    const isTranslucent = !isInternalFill && (isOpen || isObstacle || isPlanarShell)
    const displayColor = isInternalFill ? INTERNAL_SOLID_COLOR.clone() : baseColor.clone()
    const mat = new THREE.MeshLambertMaterial({
      color: displayColor,
      side: THREE.DoubleSide,
      transparent: isTranslucent,
      opacity: isInternalFill ? 1.0 : (isPlanarShell ? 0.18 : (isOpen ? 0.30 : (isObstacle ? 0.30 : 0.96))),
      depthWrite: true,
      polygonOffset: isInternalFill || props.showWireframe,
      polygonOffsetFactor: 1,
      polygonOffsetUnits: 1,
    })
    const mesh = new THREE.Mesh(geo, mat)
    mesh.userData = {
      name: p.name,
      patchId: p.patch_id || p.patchId || p.id || p.name,
      bodyId: p.body_id || p.bodyId || p.module_name || p.moduleName || p.name,
    }
    // Apply current visibility — undefined means "show" (first load).
    const vis = props.patchVisibility?.[mesh.userData?.patchId] ?? props.patchVisibility?.[p.name]
    mesh.visible = vis === undefined ? p.default_visible !== false : vis

    // Surface with Edges: solid material plus a dark wire overlay.
    if (isInternalFill || props.showWireframe) {
      const wireGeo = new THREE.WireframeGeometry(geo)
      const wireMat = new THREE.LineBasicMaterial({
        color: 0x333333, transparent: true, opacity: 0.5, depthTest: true,
      })
      const wire = new THREE.LineSegments(wireGeo, wireMat)
      wire.userData = { isWireframe: true }
      mesh.add(wire)
    }

    scene.add(mesh)
    patchMeshes.push({
      name: p.name,
      patchId: mesh.userData.patchId,
      bodyId: mesh.userData.bodyId,
      mesh,
      baseColor: displayColor,
      baseOpacity: mat.opacity,
      isInternalFill,
      isOpen,
    })
  }

  for (const block of data.blocks || []) {
    const geometry = new THREE.BufferGeometry()
    geometry.setAttribute('position', new THREE.Float32BufferAttribute(block.vertices, 3))
    geometry.setIndex(block.indices)
    geometry.computeVertexNormals()
    const material = new THREE.MeshBasicMaterial({
      color: 0xf59e0b,
      side: THREE.DoubleSide,
      transparent: true,
      opacity: 0.025,
      depthWrite: false,
    })
    const mesh = new THREE.Mesh(geometry, material)
    mesh.userData = { name: block.name, blockId: block.id, bodyId: block.id, entityKind: 'block' }
    const edgeGeometry = new THREE.BufferGeometry()
    edgeGeometry.setAttribute('position', new THREE.Float32BufferAttribute(block.edge_vertices, 3))
    const edgeMaterial = new THREE.LineBasicMaterial({ color: 0x334155, transparent: true, opacity: 0.72 })
    const line = new THREE.LineSegments(edgeGeometry, edgeMaterial)
    mesh.add(line)
    scene.add(mesh)
    blockMeshes.push({ id: block.id, name: block.name, mesh, line, baseColor: new THREE.Color(0xf59e0b) })
  }

  if (props.cameraState) applyCameraState(props.cameraState)
  else fitCamera(data.bounds)
  applyHighlight()
  rebuildFuelInlets()
}

function cameraSnapshot() {
  if (!camera || !controls) return null
  const distance = camera.position.distanceTo(controls.target)
  const parallel = camera.isOrthographicCamera === true
  return {
    position: camera.position.toArray(),
    focalPoint: controls.target.toArray(),
    viewUp: camera.up.toArray(),
    parallelProjection: parallel,
    parallelScale: parallel
      ? (camera.top - camera.bottom) / (2 * camera.zoom)
      : distance * Math.tan(THREE.MathUtils.degToRad(camera.fov * 0.5)),
    viewAngle: camera.isPerspectiveCamera ? camera.fov : DEFAULT_VIEW_ANGLE,
  }
}

function viewportAspect() {
  const container = root.value
  const width = container?.clientWidth || 800
  const height = container?.clientHeight || 600
  return width / Math.max(height, 1)
}

function setOrthographicScale(scale) {
  if (!camera?.isOrthographicCamera) return
  const halfHeight = Math.max(Number(scale) || 1, 1e-9)
  const halfWidth = halfHeight * viewportAspect()
  camera.left = -halfWidth
  camera.right = halfWidth
  camera.top = halfHeight
  camera.bottom = -halfHeight
  camera.zoom = 1
}

function ensureProjection(parallel, parallelScale = 1, viewAngle = DEFAULT_VIEW_ANGLE) {
  if (!camera || !controls) return
  if (parallel === camera.isOrthographicCamera) return
  const oldCamera = camera
  const next = parallel
    ? new THREE.OrthographicCamera(-1, 1, 1, -1, oldCamera.near, oldCamera.far)
    : new THREE.PerspectiveCamera(viewAngle, viewportAspect(), oldCamera.near, oldCamera.far)
  next.position.copy(oldCamera.position)
  next.quaternion.copy(oldCamera.quaternion)
  next.up.copy(oldCamera.up)
  camera = next
  controls.object = camera
  if (parallel) setOrthographicScale(parallelScale)
}

function updateLocalClipping() {
  if (!camera || !controls) return
  const bounds = props.meshData?.bounds
  const min = bounds?.min
  const max = bounds?.max
  const distance = Math.max(camera.position.distanceTo(controls.target), 1e-6)
  const span = min?.length === 3 && max?.length === 3
    ? Math.max(...min.map((value, index) => Math.abs(Number(max[index]) - Number(value))), 1e-6)
    : distance
  camera.near = Math.max(Math.min(distance * 0.01, span * 0.02), span * 1e-5, 1e-7)
  camera.far = Math.max(distance + span * 3, camera.near * 100)
}

function emitCameraState() {
  if (applyingCameraState || !props.active) return
  const state = cameraSnapshot()
  if (state) emit('camera-change', state)
}

function onControlsChange() {
  updateLocalClipping()
  camera?.updateProjectionMatrix?.()
  emitCameraState()
}

function applyCameraState(state) {
  if (!camera || !controls || !state?.position || !state?.focalPoint) return
  applyingCameraState = true
  const target = new THREE.Vector3(...state.focalPoint)
  const sourcePosition = new THREE.Vector3(...state.position)
  const direction = sourcePosition.clone().sub(target)
  if (direction.lengthSq() < 1e-18) direction.set(1, -1, 0.75)
  const viewAngle = Number(state.viewAngle) || DEFAULT_VIEW_ANGLE
  const parallelScale = Number(state.parallelScale) > 0 ? Number(state.parallelScale) : 1
  ensureProjection(Boolean(state.parallelProjection), parallelScale, viewAngle)
  if (camera.isPerspectiveCamera) camera.fov = viewAngle
  else setOrthographicScale(parallelScale)
  camera.position.copy(sourcePosition)
  camera.up.fromArray(state.viewUp || [0, 0, 1]).normalize()
  controls.target.copy(target)
  updateLocalClipping()
  camera.updateProjectionMatrix()
  controls.update()
  applyingCameraState = false
}

function fitCamera(bounds) {
  if (!bounds) return
  const { min, max } = bounds
  const cx = (min[0] + max[0]) / 2
  const cy = (min[1] + max[1]) / 2
  const cz = (min[2] + max[2]) / 2
  const dx = max[0] - min[0]
  const dy = max[1] - min[1]
  const dz = max[2] - min[2]
  const span = Math.max(dx, dy, dz, 1e-3)
  applyingCameraState = true
  const isTwoDimensional = props.meshData?.dimensionality?.dimensionality === 2
  ensureProjection(isTwoDimensional, span * 0.62, DEFAULT_VIEW_ANGLE)
  controls.target.set(cx, cy, cz)
  const dims = [dx, dy, dz]
  const view = preferredFaceView(dims)
  if (view) {
    const d = span * 2.2
    const pos = [cx, cy, cz]
    pos[view.axis] += view.sign * d
    camera.up.set(...view.up)
    camera.position.set(...pos)
  } else {
    camera.up.set(0, 0, 1)
    camera.position.set(cx + span * 1.7, cy - span * 1.6, cz + span * 1.2)
  }
  if (camera.isOrthographicCamera) {
    const inPlane = view ? [0, 1, 2].filter(axis => axis !== view.axis) : [0, 2]
    const halfHeight = Math.max(dims[inPlane[1]] * 0.58, dims[inPlane[0]] * 0.58 / viewportAspect(), 1e-3)
    setOrthographicScale(halfHeight)
  }
  camera.near = Math.max(span * 1e-5, 1e-6)
  camera.far = span * 20
  camera.updateProjectionMatrix()
  controls.update()
  applyingCameraState = false
  emitCameraState()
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
  return {
    axis,
    sign: axis === 1 ? -1 : 1,
    up: axis === 2 ? [0, 1, 0] : [0, 0, 1],
  }
}

function onResize() {
  if (!props.active) return
  const container = root.value
  if (!container || !renderer) return
  const w = container.clientWidth, h = container.clientHeight
  if (w === 0 || h === 0) return
  if (camera.isPerspectiveCamera) camera.aspect = w / h
  else setOrthographicScale((camera.top - camera.bottom) / (2 * camera.zoom))
  camera.updateProjectionMatrix()
  renderer.setSize(w, h)
}

function onPointerMove(e) {
  const rect = renderer.domElement.getBoundingClientRect()
  pointer.x = ((e.clientX - rect.left) / rect.width) * 2 - 1
  pointer.y = -((e.clientY - rect.top) / rect.height) * 2 + 1
  updateHover()
}

function onPointerLeave() {
  if (hoveredMesh) {
    restoreColor(hoveredMesh)
    hoveredMesh = null
    overlayMsg.value = ''
    renderer.domElement.style.cursor = ''
    emit('hover-patch', '')
  }
}

function onClick(event) {
  if (controls.dragged) return
  if (props.measurementMode) {
    const result = measureAtClient(event.clientX, event.clientY, props.measurementMode)
    emit('measurement-hit', { kind: props.measurementMode, detail: event.detail, result })
    return
  }
  const markerId = markerAtClient(event.clientX, event.clientY)
  if (markerId) { emit('engineering-select', markerId); return }
  if (props.selectionMode === 'pointer') return
  const hit = raycastAtClient(event.clientX, event.clientY)
  if (!hit) {
    emit('geometry-select', null)
    return
  }
  if (hit.object.userData.entityKind === 'block') {
    emit('geometry-select', {
      patchId: '',
      bodyId: hit.object.userData.blockId,
      bodyPatchIds: [],
      entityKind: 'block',
    })
    return
  }
  const patchId = hit.object.userData.patchId || hit.object.userData.name
  const bodyId = hit.object.userData.bodyId || patchId
  emit('geometry-select', {
    patchId,
    bodyId,
    bodyPatchIds: patchMeshes.filter(entry => entry.bodyId === bodyId).map(entry => entry.patchId),
  })
}

function markerAtClient(clientX, clientY) {
  if (!engineeringGroup || !renderer || !camera) return null
  const rect = renderer.domElement.getBoundingClientRect()
  const picker = new THREE.Raycaster()
  picker.setFromCamera(new THREE.Vector2(
    ((clientX - rect.left) / rect.width) * 2 - 1,
    -((clientY - rect.top) / rect.height) * 2 + 1,
  ), camera)
  return engineeringMarkerHit(engineeringGroup, picker)
}

function focusEngineeringMarker(id) {
  const marker = props.engineeringMarkers.find(item => item.id === id)
  if (!marker?.position || !controls || !camera) return false
  const offset = camera.position.clone().sub(controls.target)
  controls.target.fromArray(marker.position)
  camera.position.copy(controls.target).add(offset)
  updateLocalClipping()
  controls.update()
  return true
}

function clearMeasurementOverlay() {
  if (!measurementGroup) return
  scene?.remove(measurementGroup)
  disposeMeasurementGroup(measurementGroup)
  measurementGroup = null
}

function rebuildMeasurementOverlay() {
  clearMeasurementOverlay()
  if (!scene) return
  const bounds = props.meshData?.bounds
  const diagonal = bounds
    ? new THREE.Vector3(...bounds.max).sub(new THREE.Vector3(...bounds.min)).length()
    : 1
  measurementGroup = createMeasurementGroup(
    props.measurementItems,
    props.measurementUnit,
    props.selectedMeasurement,
    diagonal,
  )
  scene.add(measurementGroup)
}

function raycastAtClient(clientX, clientY) {
  if (!renderer || !camera || !raycaster) return null
  const rect = renderer.domElement.getBoundingClientRect()
  const screen = new THREE.Vector2(
    ((clientX - rect.left) / rect.width) * 2 - 1,
    -((clientY - rect.top) / rect.height) * 2 + 1,
  )
  raycaster.setFromCamera(screen, camera)
  const entries = patchMeshes
  return raycaster.intersectObjects(
    entries.filter(entry => isEffectivelyVisibleObject(entry.mesh, scene)).map(entry => entry.mesh),
    false,
  )[0] || null
}

function hitTriangle(hit) {
  const position = hit.object?.geometry?.attributes?.position
  if (!position || !hit.face) return null
  hit.object.updateWorldMatrix(true, false)
  return [hit.face.a, hit.face.b, hit.face.c].map(index =>
    new THREE.Vector3().fromBufferAttribute(position, index)
      .applyMatrix4(hit.object.matrixWorld).toArray(),
  )
}

function patchAnalysis(mesh) {
  if (mesh.userData.measurementAnalysis) return mesh.userData.measurementAnalysis
  mesh.updateWorldMatrix(true, false)
  const analysis = analyzeTriangleSurface(
    trianglesFromBufferGeometry(mesh.geometry, mesh.matrixWorld.elements),
    { topology: 'skip' },
  )
  mesh.userData.measurementAnalysis = analysis
  return analysis
}

function measureAtClient(clientX, clientY, kind = props.measurementMode) {
  const hit = raycastAtClient(clientX, clientY)
  if (!hit) return { supported: false, reason: 'No visible boundary patch was selected.' }
  const targetName = hit.object.userData.name || 'OpenFOAM boundary patch'
  const point = hit.point.toArray()
  if (kind === 'point' || kind === 'distance' || kind === 'polyline') {
    return { supported: true, point, targetName }
  }
  const triangle = hitTriangle(hit)
  if (kind === 'edge') {
    const edge = triangle ? nearestTriangleEdge(triangle, point) : null
    return edge
      ? { supported: true, ...edge, point, targetName, semantics: 'Triangulation edge' }
      : { supported: false, reason: 'The selected rendered triangle has no measurable edge.' }
  }
  if (kind === 'triangle-area') {
    return triangle
      ? { supported: true, area: triangleArea(triangle), point, targetName, targetKind: 'Rendered triangle' }
      : { supported: false, reason: 'The selected surface does not expose a rendered triangle.' }
  }
  const analysis = patchAnalysis(hit.object)
  if (kind === 'patch-area') {
    return {
      supported: true,
      area: analysis.surfaceArea,
      point,
      targetName,
      targetKind: 'OpenFOAM patch',
      analysis,
    }
  }
  if (kind === 'bbox') {
    return analysis.bounds
      ? { supported: true, point, targetName, bounds: analysis.bounds }
      : { supported: false, reason: 'The selected patch has no non-degenerate surface.' }
  }
  if (kind === 'body') {
    return {
      supported: false,
      point,
      targetName,
      analysis,
      reason: 'Body volume is unavailable: an OpenFOAM boundary patch is not a distinct CAD/B-rep body. Patch area and bounding box remain available.',
    }
  }
  return { supported: false, reason: `Unsupported measurement mode: ${kind}` }
}

function onMeasurementContextMenu(event) {
  event.preventDefault()
  const hit = raycastAtClient(event.clientX, event.clientY)
  if (!hit) {
    emit('geometry-context', { clientX: event.clientX, clientY: event.clientY })
    return
  }
  if (hit.object.userData.entityKind === 'block') {
    emit('geometry-context', {
      clientX: event.clientX, clientY: event.clientY,
      patchId: '', bodyId: hit.object.userData.blockId,
      bodyPatchIds: [], entityKind: 'block',
    })
    return
  }
  const patchId = hit.object.userData.patchId || hit.object.userData.name || ''
  const bodyId = hit.object.userData.bodyId || patchId
  emit('geometry-context', {
    clientX: event.clientX,
    clientY: event.clientY,
    patchId,
    bodyId,
    bodyPatchIds: patchMeshes.filter(entry => entry.bodyId === bodyId).map(entry => entry.patchId),
  })
}

function updateHover() {
  // When not pickable, skip hover feedback entirely so the viewport looks
  // and feels view-only (no pointer cursor, no name tooltip, no blue tinge).
  // The orbit controls (drag rotate / scroll zoom / middle/right-drag pan) still
  // work — only patch interaction is suppressed.
  if (props.selectionMode === 'pointer') {
    if (hoveredMesh) {
      restoreColor(hoveredMesh)
      hoveredMesh = null
      overlayMsg.value = ''
      renderer.domElement.style.cursor = ''
      emit('hover-patch', '')
    }
    return
  }
  raycaster.setFromCamera(pointer, camera)
  // three.js r160's intersectObject only tests `layers`, NOT `visible`.
  // So a hidden Atmosphere_Open / Ceiling shell would still swallow every
  // click from the outside. Filter by visibility ourselves so the user
  // can hide the outer patches to "click through" to Stack underneath.
  const entries = patchMeshes
  const meshes = entries.filter(p => isEffectivelyVisibleObject(p.mesh, scene)).map(p => p.mesh)
  const hits = raycaster.intersectObjects(meshes, false)
  const hit = hits.length ? hits[0].object : null

  if (hit === hoveredMesh) return
  if (hoveredMesh) restoreColor(hoveredMesh)
  hoveredMesh = hit
  if (hit) {
    const block = blockMeshes.find(p => p.mesh === hit)
    const entry = patchMeshes.find(p => p.mesh === hit)
    if (block) applyBlockAppearance(block, props.selectedBodyId === block.id ? 'selected' : 'hover')
    else applyPatchAppearance(entry, isSelectedMesh(hit) ? 'selected' : 'hover')
    overlayMsg.value = hit.userData.name
    renderer.domElement.style.cursor = 'pointer'
    emit('hover-patch', hit.userData.name)
  } else {
    overlayMsg.value = ''
    renderer.domElement.style.cursor = ''
    emit('hover-patch', '')
  }
}

function isSelectedMesh(mesh) {
  const highlighted = new Set(props.highlightPatchIds?.length ? props.highlightPatchIds : (props.highlightPatch ? [props.highlightPatch] : []))
  return highlighted.has(mesh.userData.patchId || mesh.userData.name)
    || Boolean(props.selectedBodyId && mesh.userData.bodyId === props.selectedBodyId)
}

function applyPatchAppearance(entry, state = 'base') {
  const material = entry?.mesh?.material
  if (!material) return
  if (state === 'selected') {
    material.color.copy(SELECTED_COLOR)
    material.emissive?.copy(SELECTED_EMISSIVE)
    material.emissiveIntensity = GEOMETRY_SELECTION_STYLE.emissiveIntensity
    material.opacity = GEOMETRY_SELECTION_STYLE.opacity
  } else {
    const surfaceColor = entry.isInternalFill ? null : props.surfaceColor
    if (surfaceColor) material.color.setRGB(...surfaceColor)
    else material.color.copy(entry.baseColor)
    if (state === 'hover') material.color.lerp(HIGHLIGHT_COLOR, 0.62)
    material.emissive?.set(0x000000)
    material.emissiveIntensity = 0
    material.opacity = entry.baseOpacity
  }
  material.needsUpdate = true
}

function restoreColor(mesh) {
  const block = blockMeshes.find(p => p.mesh === mesh)
  if (block) {
    applyBlockAppearance(block, props.selectedBodyId === block.id ? 'selected' : 'base')
    return
  }
  const entry = patchMeshes.find(p => p.mesh === mesh)
  applyPatchAppearance(entry, isSelectedMesh(mesh) ? 'selected' : 'base')
}

function applyHighlight() {
  for (const p of patchMeshes) {
    const selected = isSelectedMesh(p.mesh)
    applyPatchAppearance(p, selected ? 'selected' : (p.mesh === hoveredMesh ? 'hover' : 'base'))
  }
  for (const block of blockMeshes) {
    applyBlockAppearance(block, props.selectedBodyId === block.id ? 'selected' : (block.mesh === hoveredMesh ? 'hover' : 'base'))
  }
}

function applyBlockAppearance(entry, state = 'base') {
  if (!entry?.mesh?.material || !entry?.line?.material) return
  entry.mesh.material.opacity = state === 'selected' ? 0.28 : (state === 'hover' ? 0.14 : 0.025)
  entry.mesh.material.color.set(state === 'selected' ? 0xff7a00 : 0xf59e0b)
  entry.line.material.color.set(state === 'selected' ? 0xff4d00 : (state === 'hover' ? 0xf59e0b : 0x334155))
  entry.line.material.opacity = state === 'selected' ? 1 : (state === 'hover' ? 0.95 : 0.72)
  entry.mesh.material.needsUpdate = true
  entry.line.material.needsUpdate = true
}

function animate() {
  if (!props.active || !renderer || !scene || !camera) {
    frameId = null
    return
  }
  frameId = requestAnimationFrame(animate)
  updateOverlayPulse()
  updateOverlayLabelPosition()
  renderer.render(scene, camera)
}

function startAnimation() {
  if (frameId || !props.active || !renderer) return
  animate()
}

function stopAnimation() {
  if (!frameId) return
  cancelAnimationFrame(frameId)
  frameId = null
}

// --- Parameter-annotation overlays ----------------------------------------

function _v3(a) { return new THREE.Vector3(a[0], a[1], a[2]) }

function clearOverlay() {
  if (overlayGroup) {
    scene.remove(overlayGroup)
    overlayGroup.traverse((o) => {
      if (o.geometry) o.geometry.dispose()
      if (o.material) {
        if (Array.isArray(o.material)) o.material.forEach(m => m.dispose())
        else o.material.dispose()
      }
    })
    overlayGroup = null
  }
  overlayPulseMeshes = []
  overlayLabelWorldPos = null
  dimLabelVisible.value = false
  dimLabelText.value = ''
}

function buildOverlayForParam(name) {
  clearOverlay()
  dimensionReference.value = null
  if (!name || !props.paramAnnotations?.length) return
  const ann = props.paramAnnotations.find(a => a.param === name)
  if (!ann) return
  dimensionReference.value = { kind: 'dimension', id: name, label: ann.label, value: ann.value,
    unit: ann.unit ?? ann.unit_str?.trim() ?? null, details: { start_m: ann.p0, end_m: ann.p1 } }

  overlayGroup = new THREE.Group()
  overlayGroup.renderOrder = 999     // draw on top

  if (ann.kind === 'dimension') {
    _buildDimensionVisuals(overlayGroup, ann)
  } else if (ann.kind === 'highlight_boxes') {
    _buildHighlightBoxes(overlayGroup, ann)
  }

  if (selectedParameter.value === name) {
    highlightParameterOverlay()
  }
  scene.add(overlayGroup)
}

function _buildDimensionVisuals(group, ann) {
  const p0 = _v3(ann.p0)
  const p1 = _v3(ann.p1)
  const dir = _v3(ann.offset_dir).normalize()
  const off = ann.offset ?? 0.4
  const ep0 = p0.clone().addScaledVector(dir, off)
  const ep1 = p1.clone().addScaledVector(dir, off)

  // Dim line (thick, blue)
  const dimGeo = new THREE.BufferGeometry().setFromPoints([ep0, ep1])
  const dimMat = new THREE.LineBasicMaterial({
    color: DIM_COLOR, depthTest: false, transparent: true, opacity: 0.95,
  })
  const dimLine = new THREE.Line(dimGeo, dimMat)
  dimLine.renderOrder = 1000
  group.add(dimLine)

  // Extension lines (lighter, on each side)
  const extMat = new THREE.LineBasicMaterial({
    color: DIM_EXT_COLOR, depthTest: false, transparent: true, opacity: 0.7,
  })
  const ext0Geo = new THREE.BufferGeometry().setFromPoints([p0, ep0])
  const ext1Geo = new THREE.BufferGeometry().setFromPoints([p1, ep1])
  group.add(new THREE.Line(ext0Geo, extMat))
  group.add(new THREE.Line(ext1Geo, extMat))

  // Arrow heads — small cones at each end of the dim line, pointing inward.
  const dimVec = ep1.clone().sub(ep0)
  const dimLen = dimVec.length()
  const headLen = Math.min(0.18, dimLen * 0.25)
  const headWidth = headLen * 0.5
  const arrow0 = new THREE.ArrowHelper(
    dimVec.clone().normalize(), ep0,
    Math.max(headLen, 1e-3), DIM_COLOR.getHex(), headLen, headWidth,
  )
  const arrow1 = new THREE.ArrowHelper(
    dimVec.clone().negate().normalize(), ep1,
    Math.max(headLen, 1e-3), DIM_COLOR.getHex(), headLen, headWidth,
  )
  // ArrowHelper materials are not depth-tested out of the box; force overlay.
  ;[arrow0, arrow1].forEach(a => {
    a.line.material = new THREE.LineBasicMaterial({
      color: DIM_COLOR, depthTest: false, transparent: true, opacity: 0.95,
    })
    a.cone.material = new THREE.MeshBasicMaterial({
      color: DIM_COLOR, depthTest: false, transparent: true, opacity: 0.95,
    })
    a.renderOrder = 1001
  })
  group.add(arrow0); group.add(arrow1)

  // HTML label position = mid of dim line, lifted slightly along offset_dir
  overlayLabelWorldPos = ep0.clone().add(ep1).multiplyScalar(0.5)
                          .addScaledVector(dir, Math.max(off * 0.25, 0.1))
  const valTxt = Number(ann.value).toFixed(2).replace(/\.?0+$/, '') + (ann.unit_str || '')
  dimLabelText.value = `${ann.label} = ${valTxt}`
  dimLabelVisible.value = true
}

function _buildHighlightBoxes(group, ann) {
  const boxes = ann.boxes || []
  for (const b of boxes) {
    const mn = b.min, mx = b.max
    const cx = (mn[0] + mx[0]) / 2, cy = (mn[1] + mx[1]) / 2, cz = (mn[2] + mx[2]) / 2
    const sx = Math.max(mx[0] - mn[0], 1e-4)
    const sy = Math.max(mx[1] - mn[1], 1e-4)
    const sz = Math.max(mx[2] - mn[2], 1e-4)

    const geo = new THREE.BoxGeometry(sx, sy, sz)
    const fillMat = new THREE.MeshBasicMaterial({
      color: HIGHLIGHT_FILL, transparent: true, opacity: 0.30,
      depthWrite: false, side: THREE.DoubleSide,
    })
    const mesh = new THREE.Mesh(geo, fillMat)
    mesh.position.set(cx, cy, cz)
    mesh.renderOrder = 1000
    group.add(mesh)
    overlayPulseMeshes.push(fillMat)

    const edgeGeo = new THREE.EdgesGeometry(geo)
    const edgeMat = new THREE.LineBasicMaterial({
      color: DIM_COLOR, transparent: true, opacity: 0.95, depthTest: false,
    })
    const edges = new THREE.LineSegments(edgeGeo, edgeMat)
    edges.position.copy(mesh.position)
    edges.renderOrder = 1001
    group.add(edges)
  }

  if (boxes.length) {
    const first = boxes[0]
    const cx = (first.min[0] + first.max[0]) / 2
    const cy = (first.min[1] + first.max[1]) / 2
    const top = first.max[2]
    overlayLabelWorldPos = new THREE.Vector3(cx, cy, top + 0.25)
    dimLabelText.value = `${ann.label} = ${ann.value}`
    dimLabelVisible.value = true
  }
}

function updateOverlayPulse() {
  if (overlayPulseMeshes.length) {
    // Gentle 1.5 Hz pulse between 0.22 and 0.42 opacity
    const t = performance.now() * 0.001
    const o = 0.32 + Math.sin(t * 2 * Math.PI * 0.75) * 0.10
    for (const m of overlayPulseMeshes) m.opacity = o
  }
  if (icPulseMaterials.length) {
    // Slightly slower pulse for ignition spark — feels more like a flame
    const t = performance.now() * 0.001
    const o = 0.50 + Math.sin(t * 2 * Math.PI * 0.6) * 0.18
    for (const m of icPulseMaterials) m.opacity = o
  }
}

// ---- IC region overlays --------------------------------------------------

function rebuildIcRegions() {
  if (icGroup) {
    scene.remove(icGroup)
    icGroup.traverse((o) => {
      if (o.geometry) o.geometry.dispose()
      if (o.material) {
        if (Array.isArray(o.material)) o.material.forEach(m => m.dispose())
        else o.material.dispose()
      }
    })
    icGroup = null
  }
  icPulseMaterials = []
  if (!scene || !props.icRegions?.length) return

  icGroup = new THREE.Group()
  icGroup.renderOrder = 800     // draw under hover annotations but over patches

  for (const r of props.icRegions) {
    const colorHex = IC_ROLE_COLORS[r.role] ?? IC_ROLE_COLORS.custom
    const color = new THREE.Color(colorHex)
    const wantPulse = r.role === 'ignition'

    let geo = null, position = null
    if (r.shape === 'sphere' && r.sphere_center && r.sphere_radius) {
      geo = new THREE.SphereGeometry(r.sphere_radius, 24, 18)
      position = r.sphere_center
    } else if (r.shape === 'box' && r.box_min && r.box_max) {
      const sx = Math.max(r.box_max[0] - r.box_min[0], 1e-4)
      const sy = Math.max(r.box_max[1] - r.box_min[1], 1e-4)
      const sz = Math.max(r.box_max[2] - r.box_min[2], 1e-4)
      geo = new THREE.BoxGeometry(sx, sy, sz)
      position = [(r.box_min[0] + r.box_max[0]) / 2,
                  (r.box_min[1] + r.box_max[1]) / 2,
                  (r.box_min[2] + r.box_max[2]) / 2]
    } else {
      continue  // incomplete region (e.g. mid-edit) — skip until valid
    }

    const fillMat = new THREE.MeshLambertMaterial({
      color, transparent: true, opacity: wantPulse ? 0.55 : 0.40,
      depthWrite: false, side: THREE.DoubleSide,
      emissive: color, emissiveIntensity: wantPulse ? 0.35 : 0.0,
    })
    const fill = new THREE.Mesh(geo, fillMat)
    fill.position.set(position[0], position[1], position[2])
    icGroup.add(fill)
    if (wantPulse) icPulseMaterials.push(fillMat)

    // Edge silhouette so the sphere stays readable when it overlaps the
    // translucent Stack patch behind it.
    const edgeGeo = new THREE.EdgesGeometry(geo, 18)
    const edgeMat = new THREE.LineBasicMaterial({
      color, transparent: true, opacity: 0.85, depthTest: false,
    })
    const edges = new THREE.LineSegments(edgeGeo, edgeMat)
    edges.position.copy(fill.position)
    edges.renderOrder = 801
    icGroup.add(edges)
  }

  scene.add(icGroup)
}

function clearSprinklers() {
  if (!sprinklerGroup) return
  scene?.remove(sprinklerGroup)
  sprinklerGroup.traverse((object) => {
    object.geometry?.dispose?.()
    if (Array.isArray(object.material)) object.material.forEach(material => material.dispose())
    else object.material?.dispose?.()
  })
  sprinklerGroup = null
}

function rebuildSprinklers() {
  clearSprinklers()
  if (!scene || !props.sprinklers?.length) return
  sprinklerGroup = new THREE.Group()
  for (const head of props.sprinklers) {
    if (!Array.isArray(head.position) || head.position.length !== 3 || !head.position.every(Number.isFinite)) continue
    const position = new THREE.Vector3(...head.position)
    const direction = new THREE.Vector3(...(head.direction || [0, 0, -1]))
    if (direction.lengthSq() < 1e-12) continue
    direction.normalize()
    const length = 0.8
    const angle = THREE.MathUtils.degToRad(Math.min(80, Math.max(1, Number(head.cone_outer_angle) || 55)))
    const blue = new THREE.Color(0x0ea5e9)

    const bulb = new THREE.Mesh(
      new THREE.SphereGeometry(0.075, 16, 10),
      new THREE.MeshLambertMaterial({ color: 0x475569, emissive: 0x0f172a, emissiveIntensity: 0.2 }),
    )
    bulb.position.copy(position)
    sprinklerGroup.add(bulb)

    const ring = new THREE.Mesh(
      new THREE.TorusGeometry(0.11, 0.018, 8, 20),
      new THREE.MeshLambertMaterial({ color: 0x64748b }),
    )
    ring.position.copy(position)
    ring.quaternion.setFromUnitVectors(new THREE.Vector3(0, 0, 1), direction)
    sprinklerGroup.add(ring)

    const cone = new THREE.Mesh(
      new THREE.ConeGeometry(length * Math.tan(angle), length, 24, 1, true),
      new THREE.MeshBasicMaterial({ color: blue, transparent: true, opacity: 0.22, wireframe: true, depthWrite: false }),
    )
    cone.position.copy(position).addScaledVector(direction, length / 2)
    cone.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), direction.clone().negate())
    cone.renderOrder = 790
    sprinklerGroup.add(cone)

    const axisGeometry = new THREE.BufferGeometry().setFromPoints([
      position, position.clone().addScaledVector(direction, length),
    ])
    const axis = new THREE.Line(axisGeometry, new THREE.LineBasicMaterial({ color: blue, transparent: true, opacity: 0.8, depthTest: false }))
    axis.renderOrder = 791
    sprinklerGroup.add(axis)
  }
  scene.add(sprinklerGroup)
}

function clearFuelInlets() {
  if (!fuelInletGroup) return
  scene?.remove(fuelInletGroup)
  disposeFuelInletOverlayGroup(fuelInletGroup)
  fuelInletGroup = null
}

function rebuildFuelInlets() {
  clearFuelInlets()
  if (!scene || !props.fuelInlets?.length) return
  fuelInletGroup = createFuelInletOverlayGroup(
    props.fuelInlets,
    props.meshData?.bounds,
    (patchName) => {
      const row = patchMeshes.find(patch => patch.name === patchName)
      if (!row?.mesh?.geometry) return null
      row.mesh.updateMatrixWorld(true)
      return { geometry: row.mesh.geometry, matrixWorld: row.mesh.matrixWorld }
    },
  )
  scene.add(fuelInletGroup)
}

function rebuildEngineeringMarkers() {
  if (engineeringGroup) {
    scene?.remove(engineeringGroup)
    disposeEngineeringMarkerGroup(engineeringGroup)
  }
  engineeringGroup = createEngineeringMarkerGroup(props.engineeringMarkers, props.meshData?.bounds,
    props.selectedEngineeringId, props.showEngineeringLabels, props.engineeringMarkerStyles)
  scene?.add(engineeringGroup)
}

function rebuildMonitorOverlays() {
  if (monitorOverlayGroup) {
    scene?.remove(monitorOverlayGroup)
    disposeMonitorOverlayGroup(monitorOverlayGroup)
    monitorOverlayGroup = null
  }
  if (!scene || (!props.probes?.length && !props.crossSections?.length && !['bounds', 'points'].includes(props.selectedMonitorLocation?.kind) && !props.samplingLocation)) return
  monitorOverlayGroup = createMonitorOverlayGroup(
    props.meshData?.bounds,
    props.probes,
    props.crossSections,
    props.selectedMonitorLocation,
    props.samplingLocation,
  )
  scene.add(monitorOverlayGroup)
}

function updateOverlayLabelPosition() {
  if (!dimLabelVisible.value || !overlayLabelWorldPos || !dimLabelEl.value) return
  const v = overlayLabelWorldPos.clone().project(camera)
  // Behind camera → hide
  if (v.z > 1) {
    dimLabelEl.value.style.display = 'none'
    return
  }
  const rect = renderer.domElement.getBoundingClientRect()
  const x = (v.x * 0.5 + 0.5) * rect.width
  const y = (-v.y * 0.5 + 0.5) * rect.height
  dimLabelEl.value.style.display = ''
  dimLabelEl.value.style.left = `${x}px`
  dimLabelEl.value.style.top = `${y}px`
}

function resetView() {
  if (props.meshData?.bounds) fitCamera(props.meshData.bounds)
}

function captureScreenshot() {
  // Force a render with preserveDrawingBuffer momentarily by re-rendering first.
  renderer.render(scene, camera)
  return renderer.domElement.toDataURL('image/png')
}

function samplingFrame() {
  if (!renderer || !props.active) return null
  const meshes = patchMeshes.filter(entry => isEffectivelyVisibleObject(entry.mesh, scene)).map(entry => entry.mesh)
  return threeSamplingFrame({ camera, snapshot: cameraSnapshot(), canvas: renderer.domElement, meshes,
    bounds: props.meshData?.bounds, capture: captureScreenshot })
}

function resolveAnnotationMarks(marks) {
  if (!camera || !raycaster) return marks || []
  const meshes = patchMeshes.filter(entry => isEffectivelyVisibleObject(entry.mesh, scene)).map(entry => entry.mesh)
  return (marks || []).map(mark => {
    const worldHits = (mark.points || []).map(([u, v]) => {
      const screen = new THREE.Vector2(u * 2 - 1, 1 - v * 2)
      raycaster.setFromCamera(screen, camera)
      const hit = raycaster.intersectObjects(meshes, false)[0]
      return hit ? {
        point: hit.point.toArray().map(value => +value.toFixed(5)),
        patch_name: hit.object.userData.patchId || hit.object.userData.name || '',
      } : null
    })
    return {
      ...mark,
      world_points: worldHits.map(hit => hit?.point || null),
      world_hits: worldHits,
    }
  })
}

function cleanup() {
  stopAnimation()
  if (resizeObserver) resizeObserver.disconnect()
  clearOverlay()
  clearMeasurementOverlay()
  if (icGroup) {
    scene?.remove(icGroup)
    icGroup.traverse((o) => {
      if (o.geometry) o.geometry.dispose()
      if (o.material) {
        if (Array.isArray(o.material)) o.material.forEach(m => m.dispose())
        else o.material.dispose()
      }
    })
    icGroup = null
    icPulseMaterials = []
  }
  clearSprinklers()
  clearFuelInlets()
  if (engineeringGroup) {
    scene?.remove(engineeringGroup)
    disposeEngineeringMarkerGroup(engineeringGroup)
    engineeringGroup = null
  }
  if (monitorOverlayGroup) {
    scene?.remove(monitorOverlayGroup)
    disposeMonitorOverlayGroup(monitorOverlayGroup)
    monitorOverlayGroup = null
  }
  for (const p of patchMeshes) {
    p.mesh.geometry.dispose()
    p.mesh.material.dispose()
  }
  for (const block of blockMeshes) {
    scene?.remove(block.mesh)
    block.mesh.geometry?.dispose?.()
    block.mesh.material?.dispose?.()
    block.line.geometry?.dispose?.()
    block.line.material?.dispose?.()
  }
  blockMeshes = []
  if (renderer) {
    renderer.domElement.removeEventListener('auxclick', preventMiddleAuxClick)
    renderer.domElement.removeEventListener('contextmenu', onMeasurementContextMenu)
    controls?.removeEventListener('change', onControlsChange)
    controls?.removeEventListener('start', onControlsStart)
    controls?.dispose?.()
    renderer.dispose()
    if (renderer.domElement?.parentNode) {
      renderer.domElement.parentNode.removeChild(renderer.domElement)
    }
  }
}

onMounted(() => {
  init()
  if (props.meshData) loadPatches(props.meshData)
  rebuildIcRegions()
  rebuildSprinklers()
  rebuildFuelInlets()
  rebuildEngineeringMarkers()
  rebuildMonitorOverlays()
  rebuildMeasurementOverlay()
})
onBeforeUnmount(cleanup)
watch(() => props.meshData, (v) => {
  loadPatches(v)
  rebuildMonitorOverlays()
})
watch(() => props.showWireframe, () => { if (props.meshData) loadPatches(props.meshData) })
watch(() => [props.highlightPatch, props.highlightPatchIds.join('|'), props.selectedBodyId], () => applyHighlight())
watch(() => props.surfaceColor, applyHighlight)
watch(() => props.patchVisibility, () => {
  for (const { name, patchId, mesh } of patchMeshes) {
    const v = props.patchVisibility?.[patchId] ?? props.patchVisibility?.[name]
    const source = props.meshData?.patches?.find(patch => patch.name === name)
    const nextVisible = v === undefined ? source?.default_visible !== false : v
    mesh.visible = nextVisible
  }
}, { deep: true })

watch(() => props.hoverParam, (name) => {
  if (!scene) return
  buildOverlayForParam(name)
})
watch(() => props.selectionMode, (mode) => {
  // Going from pickable → not: clear any in-flight hover state so the
  // viewport snaps back to view-only look without needing a mouse move.
  if (mode === 'pointer' && hoveredMesh) {
    restoreColor(hoveredMesh)
    hoveredMesh = null
    overlayMsg.value = ''
    if (renderer) renderer.domElement.style.cursor = ''
    emit('hover-patch', '')
  }
})
watch(() => props.paramAnnotations, () => {
  // Annotations refreshed (e.g. new geometry) — rebuild current overlay.
  if (!scene) return
  buildOverlayForParam(props.hoverParam)
})
watch(() => props.icRegions, () => {
  if (!scene) return
  rebuildIcRegions()
}, { deep: true })
watch(() => props.sprinklers, () => {
  if (scene) rebuildSprinklers()
}, { deep: true })
watch(() => props.fuelInlets, () => {
  if (scene) rebuildFuelInlets()
}, { deep: true })
watch(() => [props.engineeringMarkers, props.selectedEngineeringId, props.showEngineeringLabels, props.engineeringMarkerStyles], rebuildEngineeringMarkers, { deep: true })
watch(() => props.samplingLocation, rebuildMonitorOverlays, {deep:true})
watch(() => props.probes, rebuildMonitorOverlays, { deep: true })
watch(() => props.selectedMonitorLocation, rebuildMonitorOverlays, { deep: true })
watch(() => props.crossSections, rebuildMonitorOverlays, { deep: true })
watch(() => [props.measurementItems, props.measurementUnit, props.selectedMeasurement], rebuildMeasurementOverlay, { deep: true })
watch(() => props.active, (active) => {
  if (active) {
    if (props.cameraState) applyCameraState(props.cameraState)
    startAnimation()
    onResize()
  } else {
    stopAnimation()
  }
})
watch(() => props.cameraState, (state) => {
  if (state) applyCameraState(state)
})

async function confirmDisplayed() {
  await nextTick()
  if (!renderer || !props.active || !props.meshData) return { status: 'pending' }
  if (renderer.getContext().isContextLost()) return { status: 'failed', detail: 'Geometry WebGL context is lost.' }
  const mesh = props.meshData
  renderer.render(scene, camera)
  const displayed = await nextVisibleFrame()
  return { status: displayed && mesh === props.meshData ? 'ready' : 'pending' }
}
function captureDocumentFigures(spec) {
  return captureThreeDocumentFigures(patchMeshes.map(entry => entry.mesh), spec)
}
function renderedHighlights() {
  return patchMeshes.filter(({ mesh }) => isEffectivelyVisibleObject(mesh, scene)
    && mesh.material?.color?.equals(SELECTED_COLOR) && isSelectedMesh(mesh)).map(entry => entry.patchId || entry.name)
}
defineExpose({ samplingFrame, renderedHighlights, resetView, captureScreenshot, captureDocumentFigures, resolveAnnotationMarks, measureAtClient, confirmDisplayed, focusEngineeringMarker })
</script>

<template>
  <div :data-sampling-reference="samplingLocation?.id" :data-sampling-origin="JSON.stringify(samplingLocation?.origin)" ref="root" class="relative w-full h-full bg-white">
    <div
      v-if="overlayMsg"
      class="absolute top-2 left-1/2 -translate-x-1/2 bg-slate-900/85 text-white text-[11px] px-2 py-0.5 rounded font-mono pointer-events-none"
    >
      {{ overlayMsg }}
    </div>
    <!-- Dimension label (projected from world space, see updateOverlayLabelPosition) -->
    <div
      ref="dimLabelEl"
      v-show="dimLabelVisible"
      class="absolute z-20 -translate-x-1/2 -translate-y-1/2 border text-[11px] px-2 py-0.5 rounded font-mono shadow-md whitespace-nowrap"
      :class="selectedParameter && selectedParameter === dimensionReference?.id ? 'border-amber-600 bg-amber-100 text-amber-950 font-semibold' : 'border-blue-300 bg-blue-600 text-white'"
      style="left: 0; top: 0"
    >
      <ReferenceLabel v-if="dimensionReference" :selected="selectedParameter === dimensionReference.id" @select="selectParameter" :reference="dimensionReference" @reference="emit('reference', $event)">{{ dimLabelText }}</ReferenceLabel>
    </div>
  </div>
</template>
