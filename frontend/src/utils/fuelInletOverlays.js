import * as THREE from 'three'

const FACE_COLOR = 0xe11d48
const ARROW_COLOR = 0xbe123c

function finiteVector(values, fallback) {
  if (!Array.isArray(values) || values.length !== 3) return fallback.clone()
  const vector = new THREE.Vector3(...values.map(Number))
  return Number.isFinite(vector.lengthSq()) ? vector : fallback.clone()
}

function domainSpan(bounds) {
  if (!bounds?.min || !bounds?.max) return 1
  return Math.max(
    ...bounds.min.map((value, index) => Math.abs(Number(bounds.max[index]) - Number(value))),
    1e-6,
  )
}

function surfaceMetrics(geometry, matrixWorld) {
  const source = geometry?.getAttribute?.('position')
  if (!source?.count) return null
  const index = geometry.getIndex()
  const transform = matrixWorld || new THREE.Matrix4()
  const a = new THREE.Vector3()
  const b = new THREE.Vector3()
  const c = new THREE.Vector3()
  const cross = new THREE.Vector3()
  const center = new THREE.Vector3()
  const outward = new THREE.Vector3()
  let area = 0
  const triangleCount = index ? Math.floor(index.count / 3) : Math.floor(source.count / 3)
  for (let triangle = 0; triangle < triangleCount; triangle += 1) {
    const offset = triangle * 3
    const ai = index ? index.getX(offset) : offset
    const bi = index ? index.getX(offset + 1) : offset + 1
    const ci = index ? index.getX(offset + 2) : offset + 2
    a.fromBufferAttribute(source, ai).applyMatrix4(transform)
    b.fromBufferAttribute(source, bi).applyMatrix4(transform)
    c.fromBufferAttribute(source, ci).applyMatrix4(transform)
    cross.copy(b).sub(a).cross(c.clone().sub(a))
    const doubleArea = cross.length()
    if (doubleArea <= 1e-18) continue
    const triangleArea = doubleArea * 0.5
    center.add(a.clone().add(b).add(c).multiplyScalar(triangleArea / 3))
    outward.add(cross.multiplyScalar(0.5))
    area += triangleArea
  }
  if (area <= 0 || outward.lengthSq() <= 1e-18) return null
  return {
    center: center.multiplyScalar(1 / area),
    direction: outward.normalize().negate(),
    area,
  }
}

export function describeFuelInlet(source, resolvedPatch = null) {
  const selection = source.patch_creation
  const metrics = resolvedPatch
    ? surfaceMetrics(resolvedPatch.geometry, resolvedPatch.matrixWorld)
    : null
  if (metrics) {
    return {
      ...metrics,
      radius: Math.max(Math.sqrt(metrics.area / Math.PI), 1e-4),
      faceKind: 'resolved-patch',
      geometry: resolvedPatch.geometry.clone().applyMatrix4(
        resolvedPatch.matrixWorld || new THREE.Matrix4(),
      ),
    }
  }
  if (selection) {
    const direction = finiteVector(selection.normal, new THREE.Vector3(0, 0, 1))
    if (direction.lengthSq() <= 1e-18) return null
    return {
      center: finiteVector(selection.center, new THREE.Vector3()),
      direction: direction.normalize(),
      radius: Math.max(Number(selection.radius) || 0, 1e-4),
      faceKind: 'planned-disc',
      geometry: null,
    }
  }
  if (!Array.isArray(source.inlet_direction) || !Array.isArray(source.position)) return null
  const direction = finiteVector(source.inlet_direction, new THREE.Vector3())
  if (direction.lengthSq() <= 1e-18) return null
  return {
    center: finiteVector(source.position, new THREE.Vector3()),
    direction: direction.normalize(),
    radius: Math.max(Number(source.radius) || 0.05, 1e-4),
    faceKind: 'fallback-disc',
    geometry: null,
  }
}

export function createFuelInletOverlayGroup(
  sources,
  bounds,
  resolvePatch = () => null,
) {
  const group = new THREE.Group()
  group.name = 'prepFoamFuelInlets'
  const span = domainSpan(bounds)
  for (const source of sources || []) {
    if (source.enabled === false || source.delivery_mode !== 'surface_patch') continue
    const resolvedPatch = resolvePatch(source.patch_name)
    const descriptor = describeFuelInlet(source, resolvedPatch)
    if (!descriptor) continue
    const item = new THREE.Group()
    item.userData = {
      sourceName: source.name,
      patchName: source.patch_name,
      faceKind: descriptor.faceKind,
      center: descriptor.center.toArray(),
      direction: descriptor.direction.toArray(),
    }
    const faceGeometry = descriptor.geometry || new THREE.CircleGeometry(descriptor.radius, 40)
    const face = new THREE.Mesh(
      faceGeometry,
      new THREE.MeshBasicMaterial({
        color: FACE_COLOR,
        transparent: true,
        opacity: 0.52,
        side: THREE.DoubleSide,
        depthWrite: false,
        polygonOffset: true,
        polygonOffsetFactor: -2,
        polygonOffsetUnits: -2,
      }),
    )
    if (!descriptor.geometry) {
      face.position.copy(descriptor.center)
      face.quaternion.setFromUnitVectors(new THREE.Vector3(0, 0, 1), descriptor.direction)
    }
    face.renderOrder = 792
    item.add(face)

    const haloRadius = Math.max(descriptor.radius * 1.8, span * 0.0075)
    const halo = new THREE.Mesh(
      new THREE.RingGeometry(haloRadius * 0.68, haloRadius, 40),
      new THREE.MeshBasicMaterial({
        color: FACE_COLOR,
        transparent: true,
        opacity: 0.9,
        side: THREE.DoubleSide,
        depthTest: false,
        depthWrite: false,
      }),
    )
    halo.position.copy(descriptor.center).addScaledVector(descriptor.direction, span * 3e-4)
    halo.quaternion.setFromUnitVectors(new THREE.Vector3(0, 0, 1), descriptor.direction)
    halo.renderOrder = 793
    item.add(halo)

    const arrowLength = Math.min(
      Math.max(descriptor.radius * 4, span * 0.055),
      span * 0.2,
    )
    const origin = descriptor.center.clone().addScaledVector(descriptor.direction, span * 2e-4)
    const headLength = Math.max(arrowLength * 0.24, span * 0.012)
    const shaftLength = Math.max(arrowLength - headLength, arrowLength * 0.5)
    const shaftRadius = Math.max(span * 0.0012, descriptor.radius * 0.18)
    const arrowMaterial = new THREE.MeshBasicMaterial({
      color: ARROW_COLOR,
      transparent: true,
      opacity: 0.98,
      depthTest: false,
      depthWrite: false,
    })
    const shaft = new THREE.Mesh(
      new THREE.CylinderGeometry(shaftRadius, shaftRadius, shaftLength, 12),
      arrowMaterial,
    )
    shaft.position.copy(origin).addScaledVector(descriptor.direction, shaftLength / 2)
    shaft.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), descriptor.direction)
    shaft.renderOrder = 794
    item.add(shaft)
    const head = new THREE.Mesh(
      new THREE.ConeGeometry(Math.max(shaftRadius * 3.2, span * 0.004), headLength, 16),
      arrowMaterial.clone(),
    )
    head.position.copy(origin).addScaledVector(
      descriptor.direction,
      shaftLength + headLength / 2,
    )
    head.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), descriptor.direction)
    head.renderOrder = 794
    item.add(head)
    group.add(item)
  }
  group.userData.sourceCount = group.children.length
  return group
}

export function disposeFuelInletOverlayGroup(group) {
  group?.traverse(object => {
    object.geometry?.dispose?.()
    if (Array.isArray(object.material)) object.material.forEach(material => material.dispose())
    else object.material?.dispose?.()
  })
}
