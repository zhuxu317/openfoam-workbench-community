import * as THREE from 'three'
import { measurementSummary } from './geometryMeasurements'

function disposeObject(object) {
  object.geometry?.dispose?.()
  if (Array.isArray(object.material)) object.material.forEach(material => {
    material.map?.dispose?.()
    material.dispose?.()
  })
  else {
    object.material?.map?.dispose?.()
    object.material?.dispose?.()
  }
}

export function disposeMeasurementGroup(group) {
  group?.traverse(disposeObject)
}

function labelSprite(text, scale, selected) {
  const canvas = document.createElement('canvas')
  canvas.width = 1024
  canvas.height = 160
  const context = canvas.getContext('2d')
  context.fillStyle = selected ? 'rgba(180,83,9,0.96)' : 'rgba(15,23,42,0.92)'
  context.fillRect(0, 0, canvas.width, canvas.height)
  context.font = '600 48px ui-monospace, SFMono-Regular, Menlo, monospace'
  context.fillStyle = '#ffffff'
  context.textAlign = 'center'
  context.textBaseline = 'middle'
  context.fillText(text, canvas.width / 2, canvas.height / 2, canvas.width - 40)
  const texture = new THREE.CanvasTexture(canvas)
  texture.minFilter = THREE.LinearFilter
  const sprite = new THREE.Sprite(new THREE.SpriteMaterial({
    map: texture,
    transparent: true,
    depthTest: false,
    depthWrite: false,
  }))
  sprite.scale.set(scale * 5.2, scale * 0.82, 1)
  sprite.renderOrder = 1605
  return sprite
}

function itemAnchor(item) {
  if (item.labelPosition?.length === 3) return new THREE.Vector3(...item.labelPosition)
  if (item.bounds?.centroid?.length === 3) return new THREE.Vector3(...item.bounds.centroid)
  if (item.point?.length === 3) return new THREE.Vector3(...item.point)
  const points = item.points || []
  if (!points.length) return null
  const anchor = new THREE.Vector3()
  for (const point of points) anchor.add(new THREE.Vector3(...point))
  return anchor.multiplyScalar(1 / points.length)
}

export function createMeasurementGroup(items, unit, selectedId, sceneDiagonal = 1) {
  const group = new THREE.Group()
  group.name = 'prepfoam-measurements'
  const scale = Math.max(Number(sceneDiagonal) || 1, 0.1) * 0.018

  for (const item of items || []) {
    if (item.visible === false) continue
    const selected = item.id === selectedId
    const color = selected ? 0xf59e0b : item.pinned ? 0x16a34a : 0x06b6d4
    const itemGroup = new THREE.Group()
    itemGroup.userData.measurementId = item.id

    if (item.bounds?.min?.length === 3 && item.bounds?.max?.length === 3) {
      const box = new THREE.Box3(
        new THREE.Vector3(...item.bounds.min),
        new THREE.Vector3(...item.bounds.max),
      )
      const helper = new THREE.Box3Helper(box, color)
      helper.material.depthTest = false
      helper.material.transparent = true
      helper.material.opacity = 0.95
      helper.renderOrder = 1601
      itemGroup.add(helper)
    }

    const points = item.points || (item.point ? [item.point] : [])
    if (points.length > 1) {
      const line = new THREE.Line(
        new THREE.BufferGeometry().setFromPoints(points.map(point => new THREE.Vector3(...point))),
        new THREE.LineBasicMaterial({ color, depthTest: false, transparent: true, opacity: 0.98 }),
      )
      line.renderOrder = 1602
      itemGroup.add(line)
    }
    for (const point of points) {
      const marker = new THREE.Mesh(
        new THREE.SphereGeometry(scale, 14, 10),
        new THREE.MeshBasicMaterial({ color, depthTest: false }),
      )
      marker.position.fromArray(point)
      marker.renderOrder = 1603
      itemGroup.add(marker)
    }

    const anchor = itemAnchor(item)
    if (anchor) {
      const label = labelSprite(measurementSummary(item, unit), scale, selected)
      label.position.copy(anchor)
      label.position.z += scale * 2.5
      itemGroup.add(label)
    }
    group.add(itemGroup)
  }
  return group
}
