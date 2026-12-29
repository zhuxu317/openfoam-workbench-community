import * as THREE from 'three'
import {samplingGeometry} from './postProcessingObjects.js'

function finiteVector(values, fallback) {
  if (!Array.isArray(values) || values.length !== 3) return fallback.clone()
  const numbers = values.map(Number)
  return numbers.every(Number.isFinite) ? new THREE.Vector3(...numbers) : fallback.clone()
}

function sceneScale(bounds) {
  const lo = finiteVector(bounds?.min, new THREE.Vector3(-1, -1, -1))
  const hi = finiteVector(bounds?.max, new THREE.Vector3(1, 1, 1))
  return Math.max(1, hi.clone().sub(lo).length())
}

function labelSprite(text, color, scale) {
  const canvas = document.createElement('canvas')
  canvas.width = 512
  canvas.height = 80
  const context = canvas.getContext('2d')
  context.fillStyle = 'rgba(15,23,42,0.86)'
  context.roundRect(0, 0, canvas.width, canvas.height, 14)
  context.fill()
  context.font = '600 28px ui-monospace, monospace'
  context.fillStyle = color
  context.textBaseline = 'middle'
  context.fillText(text.slice(0, 30), 18, canvas.height / 2)
  const texture = new THREE.CanvasTexture(canvas)
  texture.minFilter = THREE.LinearFilter
  const sprite = new THREE.Sprite(new THREE.SpriteMaterial({ map: texture, depthTest: false }))
  sprite.scale.set(scale * 0.30, scale * 0.047, 1)
  sprite.renderOrder = 950
  return sprite
}

function addProbe(group, probe, scale) {
  const position = finiteVector(probe.position, new THREE.Vector3())
  const radius = Math.max(0.025, scale * 0.005)
  const color = 0xfacc15
  const sphere = new THREE.Mesh(
    new THREE.SphereGeometry(radius, 16, 12),
    new THREE.MeshBasicMaterial({ color, depthTest: false }),
  )
  sphere.position.copy(position)
  sphere.renderOrder = 940
  group.add(sphere)
}

function addCrossSection(group, section, scale) {
  const origin = finiteVector(section.origin, new THREE.Vector3())
  const normal = finiteVector(section.normal, new THREE.Vector3(0, 0, 1))
  if (normal.lengthSq() < 1e-12) normal.set(0, 0, 1)
  normal.normalize()
  const size = scale * 0.72
  const geometry = new THREE.PlaneGeometry(size, size)
  geometry.applyQuaternion(
    new THREE.Quaternion().setFromUnitVectors(new THREE.Vector3(0, 0, 1), normal),
  )
  const plane = new THREE.Mesh(
    geometry,
    new THREE.MeshBasicMaterial({
      color: 0x8b5cf6,
      transparent: true,
      opacity: 0.13,
      depthWrite: false,
      side: THREE.DoubleSide,
    }),
  )
  plane.position.copy(origin)
  plane.renderOrder = 900
  group.add(plane)

  const edges = new THREE.LineSegments(
    new THREE.EdgesGeometry(geometry),
    new THREE.LineBasicMaterial({ color: 0x7c3aed, transparent: true, opacity: 0.9, depthTest: false }),
  )
  edges.position.copy(origin)
  edges.renderOrder = 901
  group.add(edges)

  const arrow = new THREE.ArrowHelper(normal, origin, scale * 0.1, 0x7c3aed, scale * 0.025, scale * 0.015)
  arrow.line.material.depthTest = false
  arrow.cone.material.depthTest = false
  arrow.renderOrder = 902
  group.add(arrow)

  const label = labelSprite(`SECTION  ${section.name || 'unnamed'}`, '#c4b5fd', scale)
  label.position.copy(origin).addScaledVector(normal, scale * 0.06)
  group.add(label)
}

export function createMonitorOverlayGroup(bounds, probes = [], crossSections = [], selectedLocation = null, samplingLocation = null) {
  const group = new THREE.Group()
  group.name = 'prepfoam-monitor-overlays'
  const scale = sceneScale(bounds)
  for (const probe of probes) addProbe(group, probe, scale)
  for (const section of crossSections) addCrossSection(group, section, scale)
  if (selectedLocation?.kind === 'points') {
    for (const values of selectedLocation.points) {
      const position = new THREE.Vector3(...values)
      const radius = Math.max(0.05, scale * 0.01)
      const halo = new THREE.Mesh(
        new THREE.RingGeometry(radius * 1.3, radius * 1.8, 32),
        new THREE.MeshBasicMaterial({ color: 0xf97316, side: THREE.DoubleSide, depthTest: false }),
      )
      halo.position.copy(position)
      halo.renderOrder = 960
      group.add(halo)
      const centre = new THREE.Mesh(new THREE.SphereGeometry(radius * 0.7, 12, 8),
        new THREE.MeshBasicMaterial({ color: 0xf97316, depthTest: false }))
      centre.position.copy(position)
      centre.renderOrder = 961
      group.add(centre)
    }
  }
  if (selectedLocation?.kind === 'bounds') {
    const volume = new THREE.Box3(
      new THREE.Vector3(...selectedLocation.bounds.min),
      new THREE.Vector3(...selectedLocation.bounds.max),
    )
    const outline = new THREE.Box3Helper(volume, 0xf59e0b)
    outline.material.depthTest = false
    outline.renderOrder = 940
    group.add(outline)
  }
  const reference = samplingGeometry(samplingLocation, bounds)
  const pieces = samplingLocation?.sectionPieces ?? (reference?.kind==='plane' ? [reference.points] : [])
  if (pieces.length) {
    const vertices=[], indices=[], edges=[]
    for (const poly of pieces) {
      const offset=vertices.length
      vertices.push(...poly.map(p=>new THREE.Vector3(...p)))
      for (let i=1;i<poly.length-1;i++) indices.push(offset, offset+i, offset+i+1)
      if (!samplingLocation.sectionOutline) {
        for (let i=0;i<poly.length;i++) edges.push(vertices[offset+i], vertices[offset+(i+1)%poly.length])
      }
    }
    if (indices.length) {
      const geometry = new THREE.BufferGeometry().setFromPoints(vertices)
      geometry.setIndex(indices)
      const plane = new THREE.Mesh(geometry, new THREE.MeshBasicMaterial({color:0x2563eb,side:THREE.DoubleSide,transparent:true,opacity:.22,depthWrite:false,depthTest:false}))
      plane.name = 'post-processing-reference'
      group.add(plane)
    }
    for (const edge of samplingLocation.sectionOutline || []) edges.push(...edge.map(p=>new THREE.Vector3(...p)))
    const outlineGeometry = new THREE.BufferGeometry().setFromPoints(edges)
    const outline = new THREE.LineSegments(outlineGeometry, new THREE.LineBasicMaterial({color:0x2563eb,depthTest:false}))
    outline.name = 'post-processing-reference-outline'
    group.add(outline)
  } else if (reference?.kind === 'point') {
    const marker = new THREE.Mesh(new THREE.SphereGeometry(reference.scale*.012,12,8),new THREE.MeshBasicMaterial({color:0x2563eb,depthTest:false}))
    marker.position.set(...reference.points[0]);marker.name='post-processing-reference';group.add(marker)
  }
  return group
}

export function disposeMonitorOverlayGroup(group) {
  group?.traverse((object) => {
    object.geometry?.dispose?.()
    const materials = Array.isArray(object.material) ? object.material : [object.material]
    for (const material of materials) {
      material?.map?.dispose?.()
      material?.dispose?.()
    }
  })
}
