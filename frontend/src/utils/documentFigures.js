import * as THREE from 'three'
import { normalizeGeometryClip } from './geometryClipping.js'

export const FIGURE_WIDTH = 1200
export const FIGURE_HEIGHT = 820

export function documentPlanFraming(surface, declared) {
  const source = new THREE.Box3(new THREE.Vector3(...surface.min), new THREE.Vector3(...surface.max))
  if (!declared) return { bounds: surface, framing: 'source_bounds' }
  const combined = source.clone().union(new THREE.Box3(new THREE.Vector3(...declared.min), new THREE.Vector3(...declared.max)))
  // Retain the saved units. An extreme domain/surface mismatch must not reduce
  // an actual object to a single pixel or silently rescale scientific geometry.
  if (combined.getSize(new THREE.Vector3()).length() > source.getSize(new THREE.Vector3()).length() * 20)
    return { bounds: surface, framing: 'surface_detail' }
  return { bounds: { min: combined.min.toArray(), max: combined.max.toArray() }, framing: 'domain_context' }
}

export function documentCamera(bounds, view, plane = 'xy') {
  const box = new THREE.Box3(new THREE.Vector3(...bounds.min), new THREE.Vector3(...bounds.max))
  const center = box.getCenter(new THREE.Vector3()), size = box.getSize(new THREE.Vector3())
  const normal = view === 'spatial_overview' ? new THREE.Vector3(1, -1.5, 1)
    : new THREE.Vector3(...({ xy: [0, 0, 1], xz: [0, -1, 0], yz: [1, 0, 0] }[plane]))
  const radius = Math.max(size.length(), 1e-5)
  const camera = new THREE.OrthographicCamera(-1, 1, 1, -1, radius / 10000, radius * 20)
  camera.up.set(...(view === 'engineering_plan' && plane === 'xy' ? [0, 1, 0] : [0, 0, 1]))
  camera.position.copy(center).addScaledVector(normal.normalize(), radius * 3)
  camera.lookAt(center); camera.updateMatrixWorld(true)
  const corners = []
  for (const x of [box.min.x, box.max.x]) for (const y of [box.min.y, box.max.y]) for (const z of [box.min.z, box.max.z]) {
    corners.push(new THREE.Vector3(x, y, z).applyMatrix4(camera.matrixWorldInverse))
  }
  const span = axis => Math.max(...corners.map(p => p[axis])) - Math.min(...corners.map(p => p[axis]))
  const height = Math.max(span('y'), span('x') * FIGURE_HEIGHT / FIGURE_WIDTH, radius * .01) * 1.18
  camera.top = height / 2; camera.bottom = -height / 2
  camera.right = height * FIGURE_WIDTH / FIGURE_HEIGHT / 2; camera.left = -camera.right
  camera.updateProjectionMatrix()
  return { camera, state: { position: camera.position.toArray(), focalPoint: center.toArray(), viewUp: camera.up.toArray(),
    parallelProjection: true, parallelScale: height / 2, clippingRange: [camera.near, camera.far] } }
}

export function projectedAnchor(point, camera) {
  const p = new THREE.Vector3(...point).project(camera)
  return Math.abs(p.x) <= 1 && Math.abs(p.y) <= 1 && Math.abs(p.z) <= 1
    ? [(p.x + 1) / 2, (1 - p.y) / 2] : null
}

export function surfaceAnchor(meshes) {
  const bounds = new THREE.Box3()
  for (const mesh of meshes) bounds.expandByObject(mesh)
  const center = bounds.getCenter(new THREE.Vector3())
  let nearest = null, distance = Infinity
  for (const mesh of meshes) {
    const positions = mesh.geometry.getAttribute('position'), index = mesh.geometry.index
    const count = index ? index.count : positions.count
    for (let i = 0; i + 2 < count; i += 3) {
      const a = new THREE.Vector3().fromBufferAttribute(positions, index ? index.getX(i) : i)
      const b = new THREE.Vector3().fromBufferAttribute(positions, index ? index.getX(i + 1) : i + 1)
      const c = new THREE.Vector3().fromBufferAttribute(positions, index ? index.getX(i + 2) : i + 2)
      if (new THREE.Vector3().crossVectors(b.clone().sub(a), c.clone().sub(a)).lengthSq() === 0) continue
      const point = a.add(b).add(c).multiplyScalar(1 / 3).applyMatrix4(mesh.matrixWorld)
      if (point.distanceToSquared(center) < distance) { distance = point.distanceToSquared(center); nearest = point.toArray() }
    }
  }
  return nearest
}

export function documentAnnotations(markers, camera, locate) {
  return markers.flatMap(marker => {
    let anchor = null
    if (marker.patch) anchor = locate(marker.patch, 'patch', marker.region || '')
    if (!anchor && marker.position_m) anchor = { point: marker.position_m, kind: 'declared_coordinate', entity: marker.id }
    if (!anchor && marker.target_body) anchor = locate(marker.target_body, 'body', '')
    if (!anchor) return []
    const screen = projectedAnchor(anchor.point, camera)
    if (!screen) return []
    const end = marker.direction && projectedAnchor(anchor.point.map((p, i) => p + marker.direction[i]), camera)
    return [{ marker_id: marker.id, ...anchor, screen, direction: end ? [end[0] - screen[0], end[1] - screen[1]] : null }]
  })
}

export function captureThreeDocumentFigures(roots, spec) {
  const meshes = []
  for (const root of roots) {
    root.updateWorldMatrix(true, true)
    root.traverse(object => {
      if (!object.isMesh || !object.geometry?.getAttribute('position')) return
      for (let parent = object; parent; parent = parent.parent) if (!parent.visible) return
      meshes.push(object)
    })
  }
  if (!meshes.length) throw new Error('No visible geometry is loaded. Open Geometry or choose the Mesh source first.')
  const bounds = new THREE.Box3()
  const scene = new THREE.Scene(); scene.background = new THREE.Color('#ffffff')
  const materials = []
  const clip = spec.clip ? normalizeGeometryClip(spec.clip) : null
  let documentPlane = null
  if (clip?.enabled) {
    const sign = clip.keep === 'positive' ? 1 : -1
    const normal = new THREE.Vector3(); normal.setComponent(clip.axisIndex, sign)
    documentPlane = new THREE.Plane(normal, -sign * clip.position)
  }
  for (const object of meshes) {
    const original = Array.isArray(object.material) ? object.material[0] : object.material
    const material = new THREE.MeshLambertMaterial({ color: original?.color || '#a6b8c8', side: THREE.DoubleSide,
      transparent: original?.transparent || false, opacity: original?.opacity ?? 1,
      clippingPlanes: clip ? (documentPlane ? [documentPlane] : []) : original?.clippingPlanes || [], depthWrite: !original?.transparent })
    const mesh = new THREE.Mesh(object.geometry, material)
    mesh.applyMatrix4(object.matrixWorld); scene.add(mesh); materials.push(material); bounds.expandByObject(mesh)
  }
  scene.add(new THREE.AmbientLight(0xffffff, .7))
  const declared = spec.schematic.domain_m
  const sourceBounds = { min: bounds.min.toArray(), max: bounds.max.toArray() }
  const plan = documentPlanFraming(sourceBounds, declared)
  let domainOutline = null
  if (declared) {
    const box = new THREE.Box3(new THREE.Vector3(...declared.min), new THREE.Vector3(...declared.max))
    domainOutline = new THREE.Box3Helper(box, '#94a3b8'); scene.add(domainOutline)
  }
  const light = new THREE.DirectionalLight(0xffffff, 1.5); light.position.set(2, -3, 5); scene.add(light)
  const renderer = new THREE.WebGLRenderer({ antialias: true, preserveDrawingBuffer: true })
  renderer.localClippingEnabled = true; renderer.setPixelRatio(1); renderer.setSize(FIGURE_WIDTH, FIGURE_HEIGHT)
  const entityId = (mesh, kind) => {
    for (let object = mesh; object; object = object.parent) {
      const value = kind === 'patch' ? object.userData.patchId : object.userData.bodyId || object.userData.moduleName
      if (value) return value
    }
    return ''
  }
  const anchors = new Map()
  const locate = (id, kind, region) => {
    const key = JSON.stringify([id, kind, region])
    if (anchors.has(key)) return anchors.get(key)
    const targets = meshes.filter(mesh => entityId(mesh, kind) === id && (!region || mesh.userData.region === region))
    const point = targets.length ? surfaceAnchor(targets) : null
    const anchor = point ? { point, kind: kind + '_surface', entity: id } : null
    anchors.set(key, anchor); return anchor
  }
  try {
    return Object.fromEntries(['engineering_plan', 'spatial_overview'].map(view => {
      const fit = view === 'engineering_plan' ? plan.bounds : sourceBounds
      if (domainOutline) domainOutline.visible = view === 'engineering_plan' && plan.framing === 'domain_context'
      const { camera, state } = documentCamera(fit, view, spec.plane)
      renderer.render(scene, camera)
      return [view, { image_data_url: renderer.domElement.toDataURL('image/png'), width: FIGURE_WIDTH, height: FIGURE_HEIGHT,
        camera: state, renderer: 'three', source_mode: 'geometry', source_basis: spec.sourceBasis[view],
        framing: view === 'engineering_plan' ? plan.framing : 'source_bounds',
        clipping_planes: [...new Map(materials.flatMap(material => material.clippingPlanes.map(plane => {
          const value = { normal: plane.normal.toArray(), constant: plane.constant }; return [JSON.stringify(value), value]
        }))).values()],
        visible_entities: [...new Set(meshes.map(mesh => entityId(mesh, 'body') || entityId(mesh, 'patch')).filter(Boolean))].slice(0, 400),
        annotations: documentAnnotations(spec.schematic.markers, camera, locate), plane: spec.plane }]
    }))
  } finally {
    renderer.dispose(); renderer.forceContextLoss(); materials.forEach(material => material.dispose())
    if (domainOutline) { domainOutline.geometry.dispose(); domainOutline.material.dispose() }
  }
}
