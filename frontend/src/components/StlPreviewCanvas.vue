<script setup>
import { threeSamplingFrame } from '../utils/samplingPicking.js'
import { nextVisibleFrame } from '../utils/renderReadiness'
import ReferenceLabel from './ReferenceLabel.vue'
/**
 * Compact three.js STL viewer for the AI Freeform preview stage.
 *
 * Props:
 *   modules — [{ name, role, material, stl_url, bbox_min, bbox_max, ... }]
 *   bboxMin, bboxMax — union bounding box across all modules (for camera fit)
 *
 * Appearance overrides come from source/group/material display metadata.
 * Ordinary surfaces are opaque; only overlays use transparency.
 */

import { ref, onMounted, onBeforeUnmount, watch, nextTick } from 'vue'
import axios from 'axios'
import * as THREE from 'three'
import { captureThreeDocumentFigures } from '../utils/documentFigures.js'
import { GeometryControls } from '../utils/geometryControls'
import { STLLoader } from 'three/examples/jsm/loaders/STLLoader.js'
import { mergeGeometries } from 'three/examples/jsm/utils/BufferGeometryUtils.js'
import { patchColor } from '../utils/patchColors'
import { previewClippingRange } from '../utils/cameraViewState'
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
import {
  createFuelInletOverlayGroup,
  disposeFuelInletOverlayGroup,
} from '../utils/fuelInletOverlays'
import { canonicalTransform } from '../utils/freecadTransform'
import { isEffectivelyVisibleObject } from '../utils/geometryBrowser'
import { normalizeGeometryClip, pointPassesGeometryClip } from '../utils/geometryClipping'
import { createEngineeringMarkerGroup, disposeEngineeringMarkerGroup, engineeringMarkerHit } from '../utils/engineeringMarkerThree'

const props = defineProps({
  modules: { type: Array, required: true },
  bboxMin: { type: Array, required: true },
  bboxMax: { type: Array, required: true },
  domainMin: { type: Array, default: null },
  domainMax: { type: Array, default: null },
  highlightModule: { type: String, default: '' },
  highlightPatchIds: { type: Array, default: () => [] },
  selectedBodyId: { type: String, default: '' },
  selectionMode: { type: String, default: 'pointer' },
  patchVisibility: { type: Object, default: () => ({}) },
  faceColors: { type: Object, default: () => ({}) },
  icRegions: { type: Array, default: () => [] },
  sprinklers: { type: Array, default: () => [] },
  fuelInlets: { type: Array, default: () => [] },
  samplingLocation: {type:Object,default:null},
  engineeringMarkers: { type: Array, default: () => [] },
  engineeringMarkerStyles: { type: Object, default: () => ({}) },
  boundaryPatchOverlay: { type: Object, default: null },
  selectedEngineeringId: { type: String, default: '' },
  showEngineeringLabels: { type: Boolean, default: false },
  probes: { type: Array, default: () => [] },
  selectedMonitorLocation: { type: Object, default: null },
  crossSections: { type: Array, default: () => [] },
  parameterHint: { type: Object, default: null },
  active: { type: Boolean, default: true },
  cameraState: { type: Object, default: null },
  measurementMode: { type: String, default: '' },
  measurementItems: { type: Array, default: () => [] },
  measurementUnit: { type: String, default: 'm' },
  selectedMeasurement: { type: String, default: '' },
  moduleTransforms: { type: Object, default: () => ({}) },
  geometryContextMenu: { type: Boolean, default: false },
  clipPlane: { type: Object, default: () => ({ enabled: false }) },
})
const emit = defineEmits([
  'reference',
  'pick-module', 'camera-change', 'measurement-hit', 'measurement-context',
  'geometry-select', 'geometry-context', 'interaction-start',
  'engineering-select',
])

const container = ref(null)
const parameterLabelEl = ref(null)
const selectedParameter = ref('')
function selectParameter() {
  selectedParameter.value = props.parameterHint?.name || ''
  highlightParameterOverlay()
}
function highlightParameterOverlay() {
  parameterGroup?.traverse(object => {
    for (const material of [object.material].flat().filter(Boolean)) material.color?.setHex(0xd97706)
  })
}
let renderer, scene, camera, controls, animationId
let cameraReady = false
const modulesGroup = new THREE.Group()
const loadedByName = new Map()   // module.name → THREE.Mesh
const loadedByPatchId = new Map()
let applyingCameraState = false
let icGroup = null
let icPulseMaterials = []
let sprinklerGroup = null
let fuelInletGroup = null
let engineeringGroup = null
let boundaryPatchOverlayMesh = null
const renderedBoundaryPatch = ref('')
let monitorOverlayGroup = null
let parameterGroup = null
let parameterLabelWorldPosition = null
let parameterPulseMaterials = []
let auxiliaryClickHandler = null
let contextMenuHandler = null
let measurementGroup = null
let moduleLoadGeneration = 0
let modulesReady = false
let moduleErrors = []
let componentDisposed = false
let resizeObserver = null

const IC_ROLE_COLORS = {
  ignition: 0xdc2626,
  hot_spot: 0xf59e0b,
  cold_pocket: 0x06b6d4,
  tracer: 0x10b981,
  custom: 0x64748b,
}

function materialFor(name) {
  const rgb = props.faceColors[name] || patchColor(name)
  return new THREE.MeshLambertMaterial({
    color: new THREE.Color(...rgb),
    emissive: new THREE.Color(...rgb).multiplyScalar(0.18),
    emissiveIntensity: 0.15,
    transparent: false,
    opacity: 1,
    side: THREE.DoubleSide,
  })
}

function captureSelectionBase(material) {
  if (!material || material.userData?.selectionBase) return
  material.userData.selectionBase = {
    color: material.color?.clone?.() || null,
    emissive: material.emissive?.clone?.() || null,
    emissiveIntensity: Number(material.emissiveIntensity) || 0,
    opacity: Number(material.opacity),
  }
}

function setMaterialSelected(material, selected) {
  if (!material) return
  captureSelectionBase(material)
  const base = material.userData.selectionBase
  if (selected) {
    material.color?.setHex?.(GEOMETRY_SELECTION_STYLE.color)
    material.emissive?.setHex?.(GEOMETRY_SELECTION_STYLE.emissive)
    if ('emissiveIntensity' in material) material.emissiveIntensity = GEOMETRY_SELECTION_STYLE.emissiveIntensity
    material.opacity = GEOMETRY_SELECTION_STYLE.opacity
  } else {
    if (base.color && material.color) material.color.copy(base.color)
    if (base.emissive && material.emissive) material.emissive.copy(base.emissive)
    if ('emissiveIntensity' in material) material.emissiveIntensity = base.emissiveIntensity
    material.opacity = base.opacity
  }
  material.needsUpdate = true
}

function initScene() {
  const el = container.value
  const w = el.clientWidth
  const h = el.clientHeight

  scene = new THREE.Scene()
  scene.background = new THREE.Color(0xf8fafc)   // slate-50

  camera = new THREE.PerspectiveCamera(45, w / h, 0.01, 1000)
  camera.up.set(0, 0, 1)   // z-up like our SCAD convention

  renderer = new THREE.WebGLRenderer({ antialias: true, preserveDrawingBuffer: true })
  renderer.localClippingEnabled = true
  renderer.setPixelRatio(window.devicePixelRatio)
  renderer.setSize(w, h)
  el.appendChild(renderer.domElement)

  controls = new GeometryControls(camera, renderer.domElement, () => props.selectionMode === 'pointer')
  controls.zoomSpeed = 1.2
  controls.panSpeed = 0.8
  controls.addEventListener('change', onControlsChange)
  controls.addEventListener('start', onControlsStart)
  auxiliaryClickHandler = (event) => {
    if (event.button === 1) event.preventDefault()
  }
  contextMenuHandler = onMeasurementContextMenu
  renderer.domElement.addEventListener('auxclick', auxiliaryClickHandler)
  renderer.domElement.addEventListener('contextmenu', contextMenuHandler)

  // Lighting — key + fill + ambient
  scene.add(new THREE.AmbientLight(0xffffff, 0.55))
  const key = new THREE.DirectionalLight(0xffffff, 0.8)
  key.position.set(4, 4, 8)
  scene.add(key)
  const fill = new THREE.DirectionalLight(0xffffff, 0.35)
  fill.position.set(-3, -2, 3)
  scene.add(fill)

  scene.add(modulesGroup)

  const loop = () => {
    animationId = requestAnimationFrame(loop)
    updateIcPulse()
    updateParameterOverlay()
    updateParameterLabelPosition()
    renderer.render(scene, camera)
  }
  loop()
}

function onControlsStart() {
  emit('interaction-start')
}

function clearIcRegions() {
  if (!icGroup) return
  scene?.remove(icGroup)
  icGroup.traverse((object) => {
    object.geometry?.dispose?.()
    if (Array.isArray(object.material)) object.material.forEach((material) => material.dispose())
    else object.material?.dispose?.()
  })
  icGroup = null
  icPulseMaterials = []
}

function rebuildIcRegions() {
  clearIcRegions()
  if (!scene || !props.icRegions?.length) return
  icGroup = new THREE.Group()
  for (const region of props.icRegions) {
    const color = new THREE.Color(IC_ROLE_COLORS[region.role] ?? IC_ROLE_COLORS.custom)
    const ignition = region.role === 'ignition'
    let geometry = null
    let position = null
    if (region.shape === 'sphere' && region.sphere_center && region.sphere_radius) {
      geometry = new THREE.SphereGeometry(region.sphere_radius, 24, 18)
      position = region.sphere_center
    } else if (region.shape === 'box' && region.box_min && region.box_max) {
      geometry = new THREE.BoxGeometry(
        Math.max(region.box_max[0] - region.box_min[0], 1e-4),
        Math.max(region.box_max[1] - region.box_min[1], 1e-4),
        Math.max(region.box_max[2] - region.box_min[2], 1e-4),
      )
      position = region.box_min.map((value, axis) => (value + region.box_max[axis]) / 2)
    }
    if (!geometry || !position) continue
    const fillMaterial = new THREE.MeshBasicMaterial({
      color, transparent: true, opacity: ignition ? 0.55 : 0.40,
      depthWrite: false, side: THREE.DoubleSide,
    })
    const fill = new THREE.Mesh(geometry, fillMaterial)
    fill.position.fromArray(position)
    fill.renderOrder = 800
    icGroup.add(fill)
    if (ignition) icPulseMaterials.push(fillMaterial)

    const edges = new THREE.LineSegments(
      new THREE.EdgesGeometry(geometry, 18),
      new THREE.LineBasicMaterial({ color, transparent: true, opacity: 0.9, depthTest: false }),
    )
    edges.position.copy(fill.position)
    edges.renderOrder = 801
    icGroup.add(edges)
  }
  scene.add(icGroup)
}

function updateIcPulse() {
  if (!icPulseMaterials.length) return
  const opacity = 0.50 + Math.sin(performance.now() * 0.001 * Math.PI * 1.2) * 0.18
  for (const material of icPulseMaterials) material.opacity = opacity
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
    const axis = new THREE.Line(
      new THREE.BufferGeometry().setFromPoints([position, position.clone().addScaledVector(direction, length)]),
      new THREE.LineBasicMaterial({ color: blue, transparent: true, opacity: 0.8, depthTest: false }),
    )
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
  const bounds = validDomainBounds()
    ? { min: props.domainMin, max: props.domainMax }
    : { min: props.bboxMin, max: props.bboxMax }
  fuelInletGroup = createFuelInletOverlayGroup(
    props.fuelInlets,
    bounds,
    (patchName) => {
      const object = loadedByName.get(patchName)
      if (!object) return null
      object.updateMatrixWorld(true)
      let mesh = object.isMesh ? object : null
      object.traverse(child => {
        if (!mesh && child.isMesh) mesh = child
      })
      if (!mesh?.geometry) return null
      mesh.updateMatrixWorld(true)
      return { geometry: mesh.geometry, matrixWorld: mesh.matrixWorld }
    },
  )
  scene.add(fuelInletGroup)
}

function rebuildEngineeringMarkers() {
  if (engineeringGroup) {
    scene?.remove(engineeringGroup)
    disposeEngineeringMarkerGroup(engineeringGroup)
  }
  const bounds = validDomainBounds()
    ? { min: props.domainMin, max: props.domainMax }
    : { min: props.bboxMin, max: props.bboxMax }
  engineeringGroup = createEngineeringMarkerGroup(props.engineeringMarkers, bounds,
    props.selectedEngineeringId, props.showEngineeringLabels, props.engineeringMarkerStyles)
  scene?.add(engineeringGroup)
}

function rebuildBoundaryPatchOverlay() {
  if (boundaryPatchOverlayMesh) {
    scene?.remove(boundaryPatchOverlayMesh)
    boundaryPatchOverlayMesh.geometry.dispose()
    boundaryPatchOverlayMesh.material.dispose()
    boundaryPatchOverlayMesh = null
  }
  renderedBoundaryPatch.value = ''
  const patch = props.boundaryPatchOverlay
  if (!scene || !patch?.positions?.length || !patch?.indices?.length) return
  const geometry = new THREE.BufferGeometry()
  geometry.setAttribute('position', new THREE.BufferAttribute(patch.positions, 3))
  geometry.setIndex(new THREE.BufferAttribute(patch.indices, 1))
  const material = new THREE.MeshBasicMaterial({
    color: 0xf59e0b, side: THREE.DoubleSide, transparent: true,
    // Regional patches include interfaces and the heat source underneath the solid.
    opacity: patch.source ? 0.5 : 0.62, depthTest: !patch.source, depthWrite: false,
    clippingPlanes: [sectionPlane()].filter(Boolean),
    polygonOffset: true, polygonOffsetFactor: -2, polygonOffsetUnits: -2,
  })
  boundaryPatchOverlayMesh = new THREE.Mesh(geometry, material)
  boundaryPatchOverlayMesh.name = `meshPatch:${patch.name}`
  boundaryPatchOverlayMesh.renderOrder = 805
  scene.add(boundaryPatchOverlayMesh)
  renderedBoundaryPatch.value = patch.name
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

function markerAtClient(clientX, clientY) {
  if (!engineeringGroup || !renderer || !camera) return null
  const rect = renderer.domElement.getBoundingClientRect()
  const raycaster = new THREE.Raycaster()
  raycaster.setFromCamera(new THREE.Vector2(
    ((clientX - rect.left) / rect.width) * 2 - 1,
    -((clientY - rect.top) / rect.height) * 2 + 1,
  ), camera)
  return engineeringMarkerHit(engineeringGroup, raycaster)
}

function rebuildMonitorOverlays() {
  if (monitorOverlayGroup) {
    scene?.remove(monitorOverlayGroup)
    disposeMonitorOverlayGroup(monitorOverlayGroup)
    monitorOverlayGroup = null
  }
  if (!scene || (!props.probes?.length && !props.crossSections?.length && !['bounds', 'points'].includes(props.selectedMonitorLocation?.kind) && !props.samplingLocation)) return
  const bounds = validDomainBounds()
    ? { min: props.domainMin, max: props.domainMax }
    : { min: props.bboxMin, max: props.bboxMax }
  monitorOverlayGroup = createMonitorOverlayGroup(bounds, props.probes, props.crossSections, props.selectedMonitorLocation, props.samplingLocation)
  scene.add(monitorOverlayGroup)
}

function disposeGroup(group) {
  group?.traverse((object) => {
    object.geometry?.dispose?.()
    if (Array.isArray(object.material)) object.material.forEach(material => material.dispose())
    else object.material?.dispose?.()
  })
}

function clearParameterOverlay() {
  if (parameterGroup) {
    scene?.remove(parameterGroup)
    disposeGroup(parameterGroup)
  }
  parameterGroup = null
  parameterLabelWorldPosition = null
  parameterPulseMaterials = []
  if (parameterLabelEl.value) parameterLabelEl.value.style.display = 'none'
}

function moduleBounds(module) {
  if (!module?.bbox_min?.length || !module?.bbox_max?.length) return null
  return new THREE.Box3(
    new THREE.Vector3(...module.bbox_min),
    new THREE.Vector3(...module.bbox_max),
  )
}

function boundsForParameter(hint) {
  const tokens = hint?.targetTokens || []
  const matching = hint?.targetModuleIds?.length
    ? props.modules.filter(module => hint.targetModuleIds.includes(module.entity_id || module.name))
    : tokens.length
    ? props.modules.filter((module) => {
        const name = String(module.name || '').toUpperCase()
        return tokens.some(token => name.includes(token))
      })
    : []
  const selected = matching.length ? matching : props.modules
  const bounds = new THREE.Box3()
  let found = false
  for (const module of selected) {
    const box = moduleBounds(module)
    if (!box) continue
    bounds.union(box)
    found = true
  }
  if (!found) {
    bounds.min.fromArray(props.bboxMin)
    bounds.max.fromArray(props.bboxMax)
  }
  return { bounds, modules: selected }
}

function addParameterLine(points, color = 0x2563eb, opacity = 0.95) {
  const material = new THREE.LineBasicMaterial({
    color, transparent: true, opacity, depthTest: false,
  })
  const line = new THREE.LineSegments(
    new THREE.BufferGeometry().setFromPoints(points),
    material,
  )
  line.renderOrder = 1201
  parameterGroup.add(line)
  parameterPulseMaterials.push(material)
}

function addEndpoint(point, radius, color = 0x2563eb) {
  const material = new THREE.MeshBasicMaterial({
    color, transparent: true, opacity: 0.95, depthTest: false,
  })
  const marker = new THREE.Mesh(new THREE.SphereGeometry(radius, 12, 8), material)
  marker.position.copy(point)
  marker.renderOrder = 1202
  parameterGroup.add(marker)
  parameterPulseMaterials.push(material)
}

function rebuildParameterOverlay() {
  clearParameterOverlay()
  const hint = props.parameterHint
  if (!scene || !hint) return

  parameterGroup = new THREE.Group()
  parameterGroup.renderOrder = 1200
  const { bounds, modules } = boundsForParameter(hint)
  const size = bounds.getSize(new THREE.Vector3())
  const center = bounds.getCenter(new THREE.Vector3())
  const diagonal = Math.max(size.length(), 0.1)
  const offset = Math.max(diagonal * 0.055, 0.025)
  const markerRadius = Math.max(diagonal * 0.008, 0.008)
  const blue = 0x2563eb

  for (const module of modules.slice(0, 12)) {
    const box = moduleBounds(module)
    if (!box) continue
    const helper = new THREE.Box3Helper(box, blue)
    helper.material.transparent = true
    helper.material.opacity = 0.55
    helper.material.depthTest = false
    helper.renderOrder = 1199
    parameterGroup.add(helper)
    parameterPulseMaterials.push(helper.material)
  }

  if (hint.segment?.length === 2) {
    const [p0, p1] = hint.segment.map(point => new THREE.Vector3(...point))
    addParameterLine([p0, p1])
    const radius = Math.min(markerRadius, Math.max(p0.distanceTo(p1) * 0.12, 0.003))
    addEndpoint(p0, radius)
    addEndpoint(p1, radius)
    parameterLabelWorldPosition = p0.clone().lerp(p1, 0.5)
  } else if (hint.kind === 'angle') {
    const value = THREE.MathUtils.degToRad(Math.max(0, Math.min(80, Number(hint.value) || 0)))
    const origin = new THREE.Vector3(center.x, center.y, bounds.max.z + offset * 0.2)
    const rayLength = Math.max(size.x * 0.28, diagonal * 0.18)
    const left = origin.clone().add(new THREE.Vector3(
      -Math.cos(value) * rayLength, 0, Math.sin(value) * rayLength,
    ))
    const right = origin.clone().add(new THREE.Vector3(
      Math.cos(value) * rayLength, 0, Math.sin(value) * rayLength,
    ))
    addParameterLine([left, origin, origin, right])
    addEndpoint(origin, markerRadius)
    parameterLabelWorldPosition = origin.clone().add(new THREE.Vector3(0, 0, offset))
  } else if (hint.axis) {
    const axisIndex = { x: 0, y: 1, z: 2 }[hint.axis]
    const extent = [size.x, size.y, size.z][axisIndex]
    const requestedLength = Number(hint.value)
    const length = hint.kind === 'count' || !Number.isFinite(requestedLength) || requestedLength <= 0
      ? extent
      : requestedLength
    const p0 = center.clone()
    const p1 = center.clone()
    if (hint.kind !== 'count' && Number.isFinite(requestedLength) && requestedLength > 0) {
      p0.setComponent(axisIndex, bounds.min.getComponent(axisIndex))
      p1.setComponent(axisIndex, bounds.min.getComponent(axisIndex) + length)
    }

    if (hint.axis === 'x') {
      if (hint.kind === 'count') {
        p0.x -= length / 2
        p1.x += length / 2
      }
      p0.y = p1.y = bounds.min.y - offset
      p0.z = p1.z = bounds.min.z
    } else if (hint.axis === 'y') {
      if (hint.kind === 'count') {
        p0.y -= length / 2
        p1.y += length / 2
      }
      p0.x = p1.x = bounds.max.x + offset
      p0.z = p1.z = bounds.min.z
    } else {
      if (hint.kind === 'count') {
        p0.z -= length / 2
        p1.z += length / 2
      }
      p0.x = p1.x = bounds.max.x + offset
      p0.y = p1.y = bounds.min.y - offset * 0.35
    }

    addParameterLine([p0, p1])
    addEndpoint(p0, markerRadius)
    addEndpoint(p1, markerRadius)

    const tickSize = offset * 0.28
    const tickPoints = []
    const count = hint.kind === 'count'
      ? Math.max(1, Math.min(24, Math.round(Number(hint.value) || 1)))
      : 2
    for (let index = 0; index < count; index += 1) {
      const ratio = count === 1 ? 0.5 : index / (count - 1)
      const point = p0.clone().lerp(p1, ratio)
      if (hint.axis === 'x') {
        tickPoints.push(
          point.clone().add(new THREE.Vector3(0, -tickSize, 0)),
          point.clone().add(new THREE.Vector3(0, tickSize, 0)),
        )
      } else if (hint.axis === 'y') {
        tickPoints.push(
          point.clone().add(new THREE.Vector3(-tickSize, 0, 0)),
          point.clone().add(new THREE.Vector3(tickSize, 0, 0)),
        )
      } else {
        tickPoints.push(
          point.clone().add(new THREE.Vector3(-tickSize, 0, 0)),
          point.clone().add(new THREE.Vector3(tickSize, 0, 0)),
        )
      }
    }
    addParameterLine(tickPoints, 0x60a5fa, 0.8)
    parameterLabelWorldPosition = p0.clone().lerp(p1, 0.5)
    parameterLabelWorldPosition.z += hint.axis === 'z' ? 0 : offset * 0.45
  } else {
    parameterLabelWorldPosition = new THREE.Vector3(center.x, center.y, bounds.max.z + offset)
  }

  if (selectedParameter.value && selectedParameter.value === hint.name) {
    highlightParameterOverlay()
  }
  scene.add(parameterGroup)
}

function updateParameterOverlay() {
  if (!parameterPulseMaterials.length) return
  const pulse = 0.62 + Math.sin(performance.now() * 0.006) * 0.20
  for (const material of parameterPulseMaterials) {
    material.opacity = Math.min(1, pulse)
  }
}

function updateParameterLabelPosition() {
  const element = parameterLabelEl.value
  if (!element || !parameterLabelWorldPosition || !camera || !container.value) return
  const point = parameterLabelWorldPosition.clone().project(camera)
  const width = container.value.clientWidth
  const height = container.value.clientHeight
  element.style.display = point.z < -1 || point.z > 1 ? 'none' : 'block'
  element.style.left = `${(point.x * 0.5 + 0.5) * width}px`
  element.style.top = `${(-point.y * 0.5 + 0.5) * height}px`
}

function fitCamera() {
  if (!camera || !controls) return
  applyingCameraState = true
  const lo = validDomainBounds() ? props.domainMin : props.bboxMin
  const hi = validDomainBounds() ? props.domainMax : props.bboxMax
  const cx = (lo[0] + hi[0]) / 2
  const cy = (lo[1] + hi[1]) / 2
  const cz = (lo[2] + hi[2]) / 2
  const dx = Math.max(0.1, hi[0] - lo[0])
  const dy = Math.max(0.1, hi[1] - lo[1])
  const dz = Math.max(0.1, hi[2] - lo[2])
  const r = Math.max(dx, dy, dz) * 1.8
  camera.up.set(0, 0, 1)
  camera.position.set(cx + r, cy - r, cz + r * 0.7)
  controls.target.set(cx, cy, cz)
  controls.update()
  cameraReady = true
  applyingCameraState = false
  emitCameraState()
}

function validDomainBounds() {
  return props.domainMin?.length === 3
    && props.domainMax?.length === 3
    && props.domainMin.every((value, index) =>
      Number.isFinite(Number(value))
      && Number(props.domainMax[index]) > Number(value),
    )
}

function buildAtmosphereEnvelope() {
  if (!validDomainBounds()) return
  const lo = props.domainMin.map(Number)
  const hi = props.domainMax.map(Number)
  const size = hi.map((value, index) => value - lo[index])
  const center = hi.map((value, index) => (value + lo[index]) * 0.5)
  const rgb = patchColor('Atmosphere_Open')
  const geometry = new THREE.BoxGeometry(...size)
  const edgeGeometry = new THREE.EdgesGeometry(geometry)
  geometry.dispose()
  const edges = new THREE.LineSegments(
    edgeGeometry,
    new THREE.LineBasicMaterial({
      color: new THREE.Color(...rgb),
      transparent: true,
      opacity: 0.55,
      depthWrite: false,
    }),
  )
  edges.raycast = () => {}
  const group = new THREE.Group()
  group.userData.moduleName = 'Atmosphere_Open'
  group.userData.role = 'Boundary'
  group.position.set(...center)
  group.visible = props.patchVisibility.Atmosphere_Open !== false
  group.add(edges)
  modulesGroup.add(group)
  loadedByName.set('Atmosphere_Open', group)
}

async function loadModules() {
  const generation = ++moduleLoadGeneration
  modulesReady = false
  moduleErrors = []
  // Clear old
  const oldMaterials = new Set()
  loadedByName.forEach((object) => object.traverse((mesh) => {
    mesh.geometry?.dispose()
    if (mesh.material) oldMaterials.add(mesh.material)
  }))
  oldMaterials.forEach(material => material.dispose())
  modulesGroup.clear()
  loadedByName.clear()
  loadedByPatchId.clear()
  const loader = new STLLoader()
  const loadOne = (m) => new Promise((resolve) => {
    if (generation !== moduleLoadGeneration || componentDisposed) {
      resolve()
      return
    }
    if (m.face_layout === 'contiguous-triangles' && m.faces?.length) {
      const group = new THREE.Group()
      group.userData.moduleName = m.name
      group.userData.bodyId = m.entity_id || m.name
      group.userData.role = m.role
      group.visible = props.patchVisibility[m.name] !== false
      modulesGroup.add(group)
      loadedByName.set(m.name, group)
      const requestUrl = String(m.stl_url).startsWith('/api/') ? m.stl_url : `/api${m.stl_url}`
      axios.get(requestUrl, { responseType: 'arraybuffer', timeout: 240_000 }).then(({ data }) => {
        const surface = loader.parse(data)
        if (generation !== moduleLoadGeneration || componentDisposed) { surface.dispose(); return }
        const position = surface.getAttribute('position').array
        for (const face of m.faces) {
          const start = face.triangle_start * 9
          const end = start + face.triangle_count * 9
          if (start < 0 || end > position.length) throw new Error('Geometry face layout does not match its surface')
          const geometry = new THREE.BufferGeometry()
          geometry.setAttribute('position', new THREE.BufferAttribute(position.slice(start, end), 3))
          geometry.computeVertexNormals()
          const mesh = new THREE.Mesh(geometry, materialFor(face.face_id))
          mesh.userData = { moduleName: m.name, bodyId: group.userData.bodyId, patchId: face.face_id, faceMetadata: face, measurementVolumeSafety: face.entity_kind === 'cad_face' ? 'cad-face' : 'open-surface' }
          mesh.visible = props.patchVisibility[face.face_id] !== false
          group.add(mesh)
          loadedByPatchId.set(face.face_id, mesh)
        }
        surface.dispose()
      }).catch(err => {
        if (generation === moduleLoadGeneration) moduleErrors.push(`Body ${m.name} could not load: ${err.message}`)
      }).finally(resolve)
      return
    }
    if (m.faces?.length) {
      const group = new THREE.Group()
      group.userData.moduleName = m.name
      group.userData.bodyId = m.entity_id || m.body_id || m.name
      group.userData.role = m.role
      group.userData.measurementVolumeSafety = 'compiled-solid'
      group.visible = props.patchVisibility[m.name] !== false
      modulesGroup.add(group)
      loadedByName.set(m.name, group)
      Promise.all(m.faces.map(face => {
        const requestUrl = String(face.stl_url || '').startsWith('/api/')
          ? face.stl_url
          : `/api${face.stl_url || ''}`
        return axios.get(requestUrl, { responseType: 'arraybuffer', timeout: 240_000 })
          .then(({ data }) => {
            const geometry = loader.parse(data)
            if (generation !== moduleLoadGeneration || componentDisposed) {
              geometry.dispose()
              return
            }
            geometry.computeVertexNormals()
            const mesh = new THREE.Mesh(geometry, materialFor(face.face_id))
            mesh.userData.moduleName = m.name
            mesh.userData.bodyId = group.userData.bodyId
            mesh.userData.patchId = face.face_id
            mesh.userData.faceMetadata = face
            mesh.userData.measurementVolumeSafety = 'cad-face'
            mesh.visible = props.patchVisibility[face.face_id] !== false
            group.add(mesh)
            loadedByPatchId.set(face.face_id, mesh)
          })
          .catch(err => { if (generation === moduleLoadGeneration) moduleErrors.push(`Face ${face.face_id} could not load`); console.warn('CAD face STL load failed for', face.face_id, err) })
      })).then(resolve)
      return
    }
    if (m.primitives?.length) {
      const group = new THREE.Group()
      group.userData.moduleName = m.name
      group.userData.role = m.role
      const material = materialFor(m.name)
      const geometries = []
      for (const primitive of m.primitives) {
        let geometry
        const local = new THREE.Matrix4()
        if (primitive.kind === 'cube') {
          geometry = new THREE.BoxGeometry(...primitive.size)
          if (!primitive.center) {
            local.makeTranslation(
              primitive.size[0] / 2, primitive.size[1] / 2, primitive.size[2] / 2,
            )
          }
        } else if (primitive.kind === 'sphere') {
          geometry = new THREE.SphereGeometry(primitive.radius, 20, 12)
        } else if (primitive.kind === 'cylinder') {
          geometry = new THREE.CylinderGeometry(
            primitive.radius_top, primitive.radius_bottom, primitive.height, 20,
          )
          const rotateToZ = new THREE.Matrix4().makeRotationX(Math.PI / 2)
          const z = primitive.center ? 0 : primitive.height / 2
          local.makeTranslation(0, 0, z).multiply(rotateToZ)
        } else {
          moduleErrors.push(`Unsupported primitive in ${m.name}`)
          continue
        }
        const world = new THREE.Matrix4().set(...primitive.matrix)
        geometry.applyMatrix4(world.multiply(local))
        geometries.push(geometry)
      }
      const geometry = mergeGeometries(geometries, false)
      geometries.forEach(item => item.dispose())
      if (geometry) {
        const mesh = new THREE.Mesh(geometry, material)
        mesh.userData.moduleName = m.name
        mesh.userData.role = m.role
        mesh.userData.measurementVolumeSafety = 'quick-csg'
        group.userData.measurementVolumeSafety = 'quick-csg'
        group.add(mesh)
      }
      group.visible = props.patchVisibility[m.name] !== false
      modulesGroup.add(group)
      loadedByName.set(m.name, group)
      resolve()
      return
    }
    const stlUrl = String(m.stl_url || '')
    if (!stlUrl) {
      moduleErrors.push(`No preview geometry for ${m.name}`)
      console.warn('STL URL is missing for', m.name)
      resolve()
      return
    }
    const requestUrl = stlUrl.startsWith('/api/') ? stlUrl : `/api${stlUrl}`
    axios.get(requestUrl, { responseType: 'arraybuffer', timeout: 240_000 })
      .then(({ data }) => {
        const geometry = loader.parse(data)
        if (generation !== moduleLoadGeneration || componentDisposed) {
          geometry.dispose()
          resolve()
          return
        }
        geometry.computeVertexNormals()
        const mesh = new THREE.Mesh(geometry, materialFor(m.name))
        mesh.userData.moduleName = m.name
        mesh.userData.role = m.role
        mesh.userData.measurementVolumeSafety = 'compiled-solid'
        mesh.visible = props.patchVisibility[m.name] !== false
        modulesGroup.add(mesh)
        loadedByName.set(m.name, mesh)
        resolve()
      })
      .catch((err) => { if (generation === moduleLoadGeneration) moduleErrors.push(`Body ${m.name} could not load`); console.warn('STL load failed for', m.name, err); resolve() })
  })
  await Promise.all(props.modules.map(loadOne))
  if (generation !== moduleLoadGeneration || componentDisposed) return
  buildAtmosphereEnvelope()
  updateFaceColors()
  applyModuleTransforms()
  applySectionClipping()
  rebuildFuelInlets()
  if (props.cameraState) applyCameraState(props.cameraState)
  else fitCamera()
  modulesReady = true
}

async function confirmDisplayed() {
  await nextTick()
  if (!modulesReady || !renderer || componentDisposed || !props.active) return { status: 'pending' }
  if (moduleErrors.length) return { status: 'failed', detail: moduleErrors.slice(0, 5).join('; ') }
  if (renderer.getContext().isContextLost()) return { status: 'failed', detail: 'Geometry WebGL context is lost.' }
  const generation = moduleLoadGeneration
  renderer.render(scene, camera)
  const displayed = await nextVisibleFrame()
  return { status: displayed && generation === moduleLoadGeneration ? 'ready' : 'pending', modules: loadedByName.size }
}

function transformMatrix(value) {
  const transform = canonicalTransform(value)
  const rotation = new THREE.Quaternion(...transform.quaternion_xyzw)
  const center = new THREE.Vector3(...transform.center_m)
  const translation = new THREE.Vector3(...transform.translation_m)
  const offset = center.clone().sub(center.clone().applyQuaternion(rotation)).add(translation)
  return new THREE.Matrix4().compose(offset, rotation, new THREE.Vector3(1, 1, 1))
}

function applyModuleTransforms() {
  for (const module of props.modules) {
    const object = loadedByName.get(module.name)
    if (!object) continue
    const current = transformMatrix(module.transform)
    const requested = transformMatrix(props.moduleTransforms?.[module.name] || module.transform)
    const relative = requested.multiply(current.invert())
    object.matrixAutoUpdate = false
    object.matrix.copy(relative)
    object.matrixWorldNeedsUpdate = true
    delete object.userData.measurementAnalysis
  }
  rebuildFuelInlets()
}

function sectionPlane() {
  const clip = normalizeGeometryClip(props.clipPlane)
  if (!clip.enabled) return null
  const sign = clip.keep === 'positive' ? 1 : -1
  const normal = new THREE.Vector3(0, 0, 0)
  normal.setComponent(clip.axisIndex, sign)
  return new THREE.Plane(normal, -sign * clip.position)
}

function applySectionClipping() {
  const plane = sectionPlane()
  if (boundaryPatchOverlayMesh) {
    boundaryPatchOverlayMesh.material.clippingPlanes = plane ? [plane] : []
    boundaryPatchOverlayMesh.material.needsUpdate = true
  }
  modulesGroup.traverse((object) => {
    const materials = Array.isArray(object.material) ? object.material : [object.material]
    for (const material of materials) {
      if (!material) continue
      material.clippingPlanes = plane ? [plane] : []
      material.needsUpdate = true
    }
  })
}

function cameraSnapshot() {
  if (!camera || !controls) return null
  const distance = camera.position.distanceTo(controls.target)
  return {
    position: camera.position.toArray(), focalPoint: controls.target.toArray(),
    viewUp: camera.up.toArray(), parallelProjection: false,
    parallelScale: distance * Math.tan(THREE.MathUtils.degToRad(camera.fov * 0.5)),
    viewAngle: camera.fov,
  }
}

function updateLocalClipping() {
  if (!camera || !controls) return
  const bounds = validDomainBounds()
    ? { min: props.domainMin, max: props.domainMax }
    : { min: props.bboxMin, max: props.bboxMax }
  Object.assign(camera, previewClippingRange(bounds, camera.position.toArray(), controls.target.toArray()))
}

function emitCameraState() {
  if (!cameraReady || applyingCameraState || !props.active) return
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
  camera.position.fromArray(state.position)
  camera.up.fromArray(state.viewUp || [0, 0, 1]).normalize()
  camera.fov = Number(state.viewAngle) || 45
  controls.target.fromArray(state.focalPoint)
  updateLocalClipping()
  camera.updateProjectionMatrix()
  controls.update()
  cameraReady = true
  applyingCameraState = false
}

function captureScreenshot() {
  if (!renderer || !scene || !camera) return ''
  renderer.render(scene, camera)
  return renderer.domElement.toDataURL('image/png')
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
  const diagonal = new THREE.Vector3(...props.bboxMax)
    .sub(new THREE.Vector3(...props.bboxMin)).length()
  measurementGroup = createMeasurementGroup(
    props.measurementItems,
    props.measurementUnit,
    props.selectedMeasurement,
    diagonal,
  )
  scene.add(measurementGroup)
}

function moduleTarget(object) {
  let current = object
  while (current && current !== modulesGroup) {
    const name = current.userData?.moduleName
    if (name && loadedByName.has(name)) return loadedByName.get(name)
    current = current.parent
  }
  return null
}

function raycastAtClient(clientX, clientY) {
  if (!renderer || !camera) return null
  const rect = renderer.domElement.getBoundingClientRect()
  const mouse = new THREE.Vector2(
    ((clientX - rect.left) / rect.width) * 2 - 1,
    -((clientY - rect.top) / rect.height) * 2 + 1,
  )
  const raycaster = new THREE.Raycaster()
  raycaster.setFromCamera(mouse, camera)
  return firstUnclippedHit(raycaster.intersectObjects(visibleGeometryMeshes(), false))
}

function firstUnclippedHit(hits) {
  return hits.find(hit => pointPassesGeometryClip(hit.point?.toArray(), props.clipPlane)) || null
}

function visibleGeometryMeshes() {
  const meshes = []
  modulesGroup.traverse((object) => {
    if (object.isMesh && isEffectivelyVisibleObject(object, modulesGroup)) meshes.push(object)
  })
  return meshes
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

function targetAnalysis(target) {
  if (target.userData.measurementAnalysis) return target.userData.measurementAnalysis
  target.updateWorldMatrix(true, true)
  const triangles = []
  let safety = target.userData.measurementVolumeSafety || ''
  target.traverse((child) => {
    if (!child.isMesh || !child.geometry) return
    child.updateWorldMatrix(true, false)
    triangles.push(...trianglesFromBufferGeometry(child.geometry, child.matrixWorld.elements))
    if (child.userData.measurementVolumeSafety !== 'compiled-solid') safety = ''
  })
  const analysis = analyzeTriangleSurface(triangles, {
    volumeSafety: safety === 'compiled-solid' ? 'compiled-solid' : '',
  })
  target.userData.measurementAnalysis = analysis
  return analysis
}

function measureAtClient(clientX, clientY, kind = props.measurementMode) {
  const hit = raycastAtClient(clientX, clientY)
  if (!hit) return { supported: false, reason: 'No visible geometry was selected.' }
  const target = moduleTarget(hit.object)
  const faceMetadata = hit.object.userData.faceMetadata
  const targetName = faceMetadata?.face_id || hit.object.userData.moduleName || target?.userData.moduleName || 'geometry'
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
  if (!target) return { supported: false, reason: 'The selected triangle is not associated with a geometry entity.' }
  const analysis = targetAnalysis(target)
  if (kind === 'patch-area') {
    if (faceMetadata) {
      return {
        supported: true,
        area: faceMetadata.area_m2,
        point,
        targetName,
        targetKind: `CAD ${faceMetadata.surface_type || 'face'}`,
        centroid: faceMetadata.centroid_m,
        normal: faceMetadata.normal,
      }
    }
    return {
      supported: true,
      area: analysis.surfaceArea,
      point,
      targetName,
      targetKind: 'OpenSCAD module',
      analysis,
    }
  }
  if (kind === 'bbox') {
    if (faceMetadata?.bbox_min && faceMetadata?.bbox_max) {
      const min = faceMetadata.bbox_min
      const max = faceMetadata.bbox_max
      return {
        supported: true,
        point,
        targetName,
        bounds: {
          min, max,
          size: min.map((value, index) => max[index] - value),
          centroid: min.map((value, index) => (value + max[index]) * 0.5),
        },
      }
    }
    return analysis.bounds
      ? { supported: true, point, targetName, bounds: analysis.bounds }
      : { supported: false, reason: 'The selected module has no non-degenerate surface.' }
  }
  if (kind === 'body') {
    return {
      supported: analysis.volume != null,
      reason: analysis.volumeReason,
      point,
      targetName,
      analysis,
    }
  }
  return { supported: false, reason: `Unsupported measurement mode: ${kind}` }
}

function onMeasurementContextMenu(event) {
  event.preventDefault()
  const hit = raycastAtClient(event.clientX, event.clientY)
  if (!hit) {
    if (props.measurementMode) {
      emit('measurement-context', { clientX: event.clientX, clientY: event.clientY })
    } else {
      emit('geometry-context', { clientX: event.clientX, clientY: event.clientY })
    }
    return
  }
  const target = moduleTarget(hit.object)
  const targetName = hit.object.userData.moduleName || target?.userData.moduleName || ''
  const faceMetadata = hit.object.userData.faceMetadata || null
  if (props.selectionMode === 'pointer' && !faceMetadata && !props.geometryContextMenu) {
    emit('measurement-context', {
      clientX: event.clientX,
      clientY: event.clientY,
      point: hit.point.toArray(),
      targetName: hit.object.userData.patchId || targetName,
      faceMetadata: hit.object.userData.faceMetadata || null,
      volumeRepresentation: target?.userData.measurementVolumeSafety || '',
    })
    return
  }
  emit('geometry-context', {
    clientX: event.clientX,
    clientY: event.clientY,
    point: hit.point.toArray(),
    moduleName: targetName,
    patchId: hit.object.userData.patchId || targetName,
    bodyId: hit.object.userData.bodyId || target?.userData.bodyId || targetName,
    bodyPatchIds: target
      ? [...new Set(target.children.map(child => child.userData.patchId).filter(Boolean))]
      : [targetName],
    faceMetadata,
    entityKind: faceMetadata ? 'face' : 'body',
  })
}

function samplingFrame() {
  if (!modulesReady || moduleErrors.length || !renderer || !props.active) return null
  const plane = sectionPlane()
  const clip = plane && { origin: plane.coplanarPoint(new THREE.Vector3()).toArray(), normal: plane.normal.toArray() }
  const bounds = validDomainBounds()
    ? { min: props.domainMin, max: props.domainMax }
    : { min: props.bboxMin, max: props.bboxMax }
  return threeSamplingFrame({ camera, snapshot: cameraSnapshot(), canvas: renderer.domElement, clip,
    meshes: visibleGeometryMeshes(), bounds, capture: captureScreenshot })
}

function resolveAnnotationMarks(marks) {
  if (!camera) return marks || []
  const raycaster = new THREE.Raycaster()
  const meshes = visibleGeometryMeshes()
  return (marks || []).map(mark => {
    const worldHits = (mark.points || []).map(([u, v]) => {
      raycaster.setFromCamera(new THREE.Vector2(u * 2 - 1, 1 - v * 2), camera)
      const hit = firstUnclippedHit(raycaster.intersectObjects(meshes, false))
      if (!hit) return null
      const target = moduleTarget(hit.object)
      return {
        point: hit.point.toArray().map(value => +value.toFixed(5)),
        body_name: hit.object.userData.moduleName || target?.userData.moduleName || '',
        patch_name: hit.object.userData.patchId || hit.object.userData.moduleName || target?.userData.moduleName || '',
      }
    })
    return {
      ...mark,
      world_points: worldHits.map(hit => hit?.point || null),
      world_hits: worldHits,
    }
  })
}

function resetView() { fitCamera() }

function applyHighlight(name) {
  const highlighted = new Set(props.highlightPatchIds?.length ? props.highlightPatchIds : (name ? [name] : []))
  loadedByName.forEach((object, n) => {
    const bodyId = object.userData.bodyId || n
    object.traverse((mesh) => {
      if (!mesh.material) return
      const patchId = mesh.userData.patchId || n
      const selected = highlighted.has(patchId) || highlighted.has(n)
        || Boolean(props.selectedBodyId && bodyId === props.selectedBodyId)
      mesh.userData.reviewHighlight = selected ? patchId : null
      const materials = Array.isArray(mesh.material) ? mesh.material : [mesh.material]
      materials.forEach(material => setMaterialSelected(material, selected))
    })
  })
}

function updateFaceColors() {
  props.modules.forEach(module => {
    loadedByName.get(module.name)?.traverse(mesh => {
      if (!mesh.isMesh) return
      const id = mesh.userData.patchId || module.patch_id || module.name
      const rgb = props.faceColors[id] || module.color || patchColor(module.material || module.name)
      const material = mesh.material
      setMaterialSelected(material, false)
      delete material.userData.selectionBase
      material.color.setRGB(...rgb)
      material.emissive.copy(material.color).multiplyScalar(0.18)
    })
  })
  applyHighlight(props.highlightModule)
}

function onCanvasClick(evt) {
  if (controls.dragged) return
  if (props.measurementMode) {
    const result = measureAtClient(evt.clientX, evt.clientY, props.measurementMode)
    emit('measurement-hit', { kind: props.measurementMode, detail: evt.detail, result })
    return
  }
  const markerId = markerAtClient(evt.clientX, evt.clientY)
  if (markerId) { emit('engineering-select', markerId); return }
  if (props.selectionMode === 'pointer') return
  const hit = raycastAtClient(evt.clientX, evt.clientY)
  if (!hit) {
    emit('geometry-select', null)
    return
  }
  const target = moduleTarget(hit.object)
  const patchId = hit.object.userData.patchId || hit.object.userData.moduleName || target?.userData.moduleName
  const bodyId = hit.object.userData.bodyId || target?.userData.bodyId || target?.userData.moduleName
  if (!patchId || !bodyId) return
  const bodyPatchIds = target
    ? [...new Set(target.children.map(child => child.userData.patchId).filter(Boolean))]
    : [patchId]
  emit('geometry-select', {
    patchId,
    bodyId,
    bodyPatchIds: bodyPatchIds.length ? bodyPatchIds : [patchId],
    toggle: evt.ctrlKey || evt.metaKey || evt.shiftKey,
    faceMetadata: hit.object.userData.faceMetadata || null,
  })
}

function onResize() {
  if (!container.value || !renderer) return
  const w = container.value.clientWidth
  const h = container.value.clientHeight
  if (!w || !h) return
  renderer.setSize(w, h)
  camera.aspect = w / h
  camera.updateProjectionMatrix()
}

onMounted(async () => {
  componentDisposed = false
  initScene()
  resizeObserver = new ResizeObserver(onResize)
  resizeObserver.observe(container.value)
  await loadModules()
  rebuildIcRegions()
  rebuildSprinklers()
  rebuildFuelInlets()
  rebuildEngineeringMarkers()
  rebuildBoundaryPatchOverlay()
  rebuildMonitorOverlays()
  rebuildParameterOverlay()
  rebuildMeasurementOverlay()
  renderer.domElement.addEventListener('click', onCanvasClick)
  window.addEventListener('resize', onResize)
})

onBeforeUnmount(() => {
  componentDisposed = true
  resizeObserver?.disconnect()
  cameraReady = false
  moduleLoadGeneration += 1
  cancelAnimationFrame(animationId)
  clearIcRegions()
  clearSprinklers()
  clearFuelInlets()
  if (engineeringGroup) {
    scene?.remove(engineeringGroup)
    disposeEngineeringMarkerGroup(engineeringGroup)
    engineeringGroup = null
  }
  if (boundaryPatchOverlayMesh) {
    scene?.remove(boundaryPatchOverlayMesh)
    boundaryPatchOverlayMesh.geometry.dispose()
    boundaryPatchOverlayMesh.material.dispose()
    boundaryPatchOverlayMesh = null
  }
  if (monitorOverlayGroup) {
    scene?.remove(monitorOverlayGroup)
    disposeMonitorOverlayGroup(monitorOverlayGroup)
    monitorOverlayGroup = null
  }
  clearParameterOverlay()
  clearMeasurementOverlay()
  window.removeEventListener('resize', onResize)
  renderer?.domElement.removeEventListener('click', onCanvasClick)
  renderer?.domElement.removeEventListener('auxclick', auxiliaryClickHandler)
  renderer?.domElement.removeEventListener('contextmenu', contextMenuHandler)
  controls?.removeEventListener('change', onControlsChange)
  controls?.removeEventListener('start', onControlsStart)
  controls?.dispose()
  renderer?.dispose()
  const materials = new Set()
  loadedByName.forEach((object) => object.traverse((mesh) => {
    mesh.geometry?.dispose()
    if (mesh.material) materials.add(mesh.material)
  }))
  materials.forEach(material => material.dispose())
})

watch(
  () => [
    JSON.stringify(props.modules.map(m => [m.name, m.preview_key, m.stl_url, m.primitives, m.faces])),
    props.domainMin?.join(',') || '',
    props.domainMax?.join(',') || '',
  ].join('|'),
  loadModules,
)
watch(() => [props.highlightModule, props.highlightPatchIds.join('|'), props.selectedBodyId], () => applyHighlight(props.highlightModule))
watch(() => props.faceColors, updateFaceColors, { deep: true })
watch(() => props.patchVisibility, () => {
  loadedByName.forEach((object, name) => {
    object.visible = props.patchVisibility[name] !== false
  })
  loadedByPatchId.forEach((object, patchId) => {
    object.visible = props.patchVisibility[patchId] !== false
  })
}, { deep: true })
watch(() => props.selectionMode, (mode) => {
})
watch(() => props.icRegions, rebuildIcRegions, { deep: true })
watch(() => props.sprinklers, rebuildSprinklers, { deep: true })
watch(() => props.fuelInlets, rebuildFuelInlets, { deep: true })
watch(() => [props.engineeringMarkers, props.selectedEngineeringId, props.showEngineeringLabels, props.engineeringMarkerStyles], rebuildEngineeringMarkers, { deep: true })
watch(() => props.boundaryPatchOverlay, rebuildBoundaryPatchOverlay)
watch(() => props.samplingLocation, rebuildMonitorOverlays, {deep:true})
watch(() => props.probes, rebuildMonitorOverlays, { deep: true })
watch(() => props.selectedMonitorLocation, rebuildMonitorOverlays, { deep: true })
watch(() => props.crossSections, rebuildMonitorOverlays, { deep: true })
watch(
  () => [props.bboxMin?.join(','), props.bboxMax?.join(','), props.domainMin?.join(','), props.domainMax?.join(',')],
  () => {
    rebuildMonitorOverlays()
    rebuildFuelInlets()
    rebuildEngineeringMarkers()
  },
)
watch(() => props.parameterHint, rebuildParameterOverlay, { deep: true })
watch(() => [props.measurementItems, props.measurementUnit, props.selectedMeasurement], rebuildMeasurementOverlay, { deep: true })
watch(() => props.cameraState, (state) => { if (state) applyCameraState(state) })
watch(() => props.moduleTransforms, applyModuleTransforms, { deep: true })
watch(() => props.clipPlane, applySectionClipping, { deep: true })
watch(() => props.active, async (active) => {
  if (!active) return
  await nextTick()
  onResize()
  if (props.cameraState) applyCameraState(props.cameraState)
})

function captureDocumentFigures(spec) {
  if (!modulesReady || moduleErrors.length || componentDisposed) throw new Error('Geometry is still loading or has missing parts. Resolve the preview before capturing figures.')
  return captureThreeDocumentFigures(modulesGroup ? [modulesGroup] : [], spec)
}
function renderedHighlights() {
  return visibleGeometryMeshes().filter(m => m.userData.reviewHighlight)
    .map(m => m.userData.reviewHighlight)
}
defineExpose({ samplingFrame, renderedHighlights, captureScreenshot, captureDocumentFigures, resetView, resolveAnnotationMarks, measureAtClient, confirmDisplayed, focusEngineeringMarker })
</script>

<template>
  <div :data-sampling-reference="samplingLocation?.id" :data-sampling-origin="JSON.stringify(samplingLocation?.origin)" ref="container" data-testid="geometry-three-canvas" class="w-full h-full bg-slate-50 relative" :data-rendered-boundary-patch="renderedBoundaryPatch || undefined" :data-selected-body-id="selectedBodyId || undefined" :data-highlight-patch-ids="highlightPatchIds.join('|')" :data-selected-engineering-id="selectedEngineeringId || undefined">
    <div v-if="parameterHint" data-testid="geometry-parameter-hint"
         class="absolute top-3 left-3 z-10 max-w-[260px] rounded-md border border-blue-300 bg-white/95 px-3 py-2 text-slate-800 shadow-lg backdrop-blur pointer-events-none">
      <div class="flex items-center gap-2">
        <span class="h-2 w-2 rounded-full bg-blue-400 shadow-[0_0_10px_#60a5fa]"></span>
        <span class="text-[10px] uppercase tracking-widest text-blue-700">{{ parameterHint.kind }}</span>
      </div>
      <div class="mt-1 flex flex-wrap items-baseline gap-x-2 gap-y-0.5">
        <span class="text-[12px] font-semibold">{{ parameterHint.label }}</span>
        <span class="font-mono text-[11px] text-blue-700">
          {{ parameterHint.value }}{{ parameterHint.unit }}
        </span>
      </div>
      <div class="mt-0.5 text-[10px] leading-snug text-slate-600">{{ parameterHint.description }}</div>
    </div>
    <div ref="parameterLabelEl" data-testid="geometry-parameter-dimension"
         class="absolute z-10 -translate-x-1/2 -translate-y-full rounded border px-2 py-0.5 font-mono text-[10px] shadow"
         :class="selectedParameter && selectedParameter === parameterHint?.name ? 'border-amber-600 bg-amber-100 text-amber-950 font-semibold' : 'border-blue-300 bg-blue-600/95 text-white'"
         style="display: none;">
      <ReferenceLabel v-if="parameterHint" :selected="selectedParameter === parameterHint.name" @select="selectParameter" :reference="{ kind: 'dimension', id: parameterHint.name, label: parameterHint.label, value: parameterHint.value, unit: parameterHint.unit, details: { axis: parameterHint.axis, parameter_kind: parameterHint.kind } }" @reference="emit('reference', $event)">{{ parameterHint.label }} · {{ parameterHint.value }}{{ parameterHint.unit }}</ReferenceLabel>
    </div>
  </div>
</template>
