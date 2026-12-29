import * as THREE from 'three'
import { markerStyle } from './engineeringMarkerStyle.js'

function span(bounds) {
  if (!bounds?.min || !bounds?.max) return 1
  return Math.max(1, ...bounds.min.map((value, index) => Math.abs(bounds.max[index] - value)))
}

function labelSprite(value, color) {
  const canvas = document.createElement('canvas')
  canvas.width = 512
  canvas.height = 96
  const context = canvas.getContext('2d')
  context.fillStyle = 'rgba(255,255,255,0.94)'
  context.fillRect(0, 0, 512, 96)
  context.fillStyle = `#${color.toString(16).padStart(6, '0')}`
  context.font = 'bold 38px sans-serif'
  context.fillText(value.slice(0, 24), 14, 63)
  const texture = new THREE.CanvasTexture(canvas)
  const sprite = new THREE.Sprite(new THREE.SpriteMaterial({ map: texture, depthTest: false }))
  return sprite
}

export function createEngineeringMarkerGroup(markers, bounds, selectedId = '', showLabels = false, styles = {}) {
  const group = new THREE.Group()
  group.name = 'workbenchEngineeringMarkers'
  const scale = span(bounds)
  const baseSize = Math.max(0.024, Math.min(0.18, scale * 0.012))
  for (const marker of markers) {
    if (!marker.position) continue
    const style = markerStyle(marker.kind, styles[marker.kind])
    const color = new THREE.Color(style.color).getHex()
    const size = baseSize * style.size
    const point = new THREE.Vector3(...marker.position)
    const item = new THREE.Group()
    item.name = marker.id
    item.userData = { engineeringMarkerId: marker.id, engineeringMarkerKind: marker.kind }
    const selected = marker.id === selectedId
    const symbol = new THREE.Mesh(
      marker.symbol === 'ignitor'
        ? new THREE.OctahedronGeometry(size * (selected ? 1.55 : 1.2))
        : new THREE.SphereGeometry(size * (selected ? 1.5 : 1.15), 16, 12),
      new THREE.MeshBasicMaterial({ color, depthTest: false }),
    )
    symbol.position.copy(point)
    symbol.renderOrder = 810
    item.add(symbol)
    if (selected) {
      const halo = new THREE.Mesh(
        new THREE.RingGeometry(size * 1.9, size * 2.35, 32),
        new THREE.MeshBasicMaterial({ color, side: THREE.DoubleSide, depthTest: false }),
      )
      halo.position.copy(point)
      halo.renderOrder = 811
      item.add(halo)
    }
    if (marker.direction) {
      const direction = new THREE.Vector3(...marker.direction)
      const length = Math.max(size * 5, Math.min(scale * 0.08, 0.8))
      const arrow = new THREE.ArrowHelper(direction, point, length, color, length * 0.28, size * 0.65)
      arrow.traverse(object => {
        if (object.material) object.material.depthTest = false
        object.renderOrder = 809
      })
      item.add(arrow)
      if (marker.cone) {
        const cone = new THREE.Mesh(
          new THREE.ConeGeometry(marker.cone.lengthM * Math.tan(marker.cone.angleDeg * Math.PI / 180), marker.cone.lengthM, 24, 1, true),
          new THREE.MeshBasicMaterial({ color, wireframe: true, transparent: true, opacity: 0.28, depthWrite: false }),
        )
        cone.position.copy(point).addScaledVector(direction, marker.cone.lengthM / 2)
        cone.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), direction.clone().negate())
        cone.renderOrder = 790
        item.add(cone)
      }
      if (marker.footprint) {
        const geometry = marker.footprint.shape === 'circle'
          ? new THREE.RingGeometry(marker.footprint.radiusM * 0.96, marker.footprint.radiusM, 40)
          : new THREE.PlaneGeometry(...marker.footprint.dimensionsM)
        const outline = new THREE.LineSegments(
          new THREE.EdgesGeometry(geometry),
          new THREE.LineBasicMaterial({ color, depthTest: false }),
        )
        geometry.dispose()
        outline.position.copy(point)
        outline.quaternion.setFromUnitVectors(new THREE.Vector3(0, 0, 1), direction)
        outline.renderOrder = 808
        item.add(outline)
      }
    }
    if (showLabels || selected) {
      const label = labelSprite(marker.name, color)
      label.position.copy(point).add(new THREE.Vector3(0, 0, size * 3))
      label.scale.set(size * 8, size * 1.5, 1)
      label.renderOrder = 812
      item.add(label)
    }
    group.add(item)
  }
  return group
}

export function engineeringMarkerHit(group, raycaster) {
  if (!group) return null
  const hit = raycaster.intersectObjects(group.children, true)[0]
  let item = hit?.object
  while (item && item !== group) {
    if (item.userData?.engineeringMarkerId) return item.userData.engineeringMarkerId
    item = item.parent
  }
  return null
}

export function disposeEngineeringMarkerGroup(group) {
  group?.traverse(object => {
    object.geometry?.dispose?.()
    const materials = Array.isArray(object.material) ? object.material : [object.material]
    for (const material of materials) {
      material?.map?.dispose?.()
      material?.dispose?.()
    }
  })
}
