import assert from 'node:assert/strict'
import test from 'node:test'
import * as THREE from 'three'
import {
  analyzeTriangleSurface,
  convertArea,
  convertLength,
  convertVolume,
  formatMeasurementValue,
  nearestTriangleEdge,
  normalizeMeasurementState,
  pointDistance,
  polylineLengths,
  trianglesFromBufferGeometry,
} from '../src/utils/geometryMeasurements.js'

function close(actual, expected, tolerance = 1e-8) {
  assert.ok(Math.abs(actual - expected) <= tolerance, `${actual} != ${expected}`)
}

function analyzed(geometry, matrix = null, options = { volumeSafety: 'compiled-solid' }) {
  return analyzeTriangleSurface(
    trianglesFromBufferGeometry(geometry, matrix?.elements || null),
    options,
  )
}

test('point distance reports world-coordinate delta and total distance', () => {
  const result = pointDistance([2, -1, 0.5], [5, 3, 12.5])
  assert.deepEqual(result.delta, [3, 4, 12])
  close(result.distance, 13)
})

test('polyline reports every segment and total length', () => {
  const result = polylineLengths([[0, 0, 0], [3, 4, 0], [3, 4, 12]])
  assert.deepEqual(result.segments, [5, 12])
  close(result.total, 17)
})

test('1 x 2 x 3 box has exact area, volume, bounds and centroid', () => {
  const result = analyzed(new THREE.BoxGeometry(1, 2, 3))
  close(result.surfaceArea, 22)
  close(result.volume, 6)
  assert.deepEqual(result.bounds.size, [1, 2, 3])
  result.volumeCentroid.forEach(value => close(value, 0))
  assert.equal(result.topology.closed, true)
  assert.equal(result.topology.manifold, true)
  assert.equal(result.topology.consistentlyOriented, true)
})

test('cylinder area and volume converge to the analytic values', () => {
  const radius = 0.5
  const height = 2
  const result = analyzed(new THREE.CylinderGeometry(radius, radius, height, 256))
  close(result.volume, Math.PI * radius ** 2 * height, 2e-4)
  close(result.surfaceArea, 2 * Math.PI * radius * (radius + height), 4e-4)
})

test('world transform is included in bounds, centroid, area and volume', () => {
  const matrix = new THREE.Matrix4().compose(
    new THREE.Vector3(10, -4, 2),
    new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(0, 0, 1), Math.PI / 2),
    new THREE.Vector3(2, 0.5, 1),
  )
  const result = analyzed(new THREE.BoxGeometry(1, 2, 3), matrix)
  result.bounds.size.forEach((value, axis) => close(value, [1, 2, 3][axis]))
  result.volumeCentroid.forEach((value, axis) => close(value, [10, -4, 2][axis]))
  close(result.surfaceArea, 22)
  close(result.volume, 6)
})

test('open surface exposes area and bounds but refuses volume', () => {
  const result = analyzeTriangleSurface([
    [[0, 0, 0], [1, 0, 0], [1, 1, 0]],
    [[0, 0, 0], [1, 1, 0], [0, 1, 0]],
  ], { volumeSafety: 'compiled-solid' })
  close(result.surfaceArea, 1)
  assert.equal(result.volume, null)
  assert.match(result.volumeReason, /open/)
  assert.equal(result.topology.boundaryEdges, 4)
})

test('non-manifold edge refuses volume with an explicit reason', () => {
  const result = analyzeTriangleSurface([
    [[0, 0, 0], [1, 0, 0], [0, 1, 0]],
    [[1, 0, 0], [0, 0, 0], [0, -1, 0]],
    [[0, 0, 0], [1, 0, 0], [0, 0, 1]],
  ], { volumeSafety: 'compiled-solid' })
  assert.equal(result.volume, null)
  assert.match(result.volumeReason, /non-manifold/)
  assert.equal(result.topology.nonManifoldEdges, 1)
})

test('untrusted quick CSG with unexcluded overlaps/self-intersections refuses volume', () => {
  const triangles = trianglesFromBufferGeometry(new THREE.BoxGeometry(1, 2, 3))
  const result = analyzeTriangleSurface(triangles)
  assert.equal(result.volume, null)
  assert.match(result.volumeReason, /not a trusted compiled solid/)
  close(result.surfaceArea, 22)
})

test('large boundary-patch mode can skip topology while retaining exact area and bounds', () => {
  const result = analyzeTriangleSurface(
    trianglesFromBufferGeometry(new THREE.BoxGeometry(1, 2, 3)),
    { topology: 'skip' },
  )
  close(result.surfaceArea, 22)
  assert.deepEqual(result.bounds.size, [1, 2, 3])
  assert.equal(result.topology.checked, false)
  assert.equal(result.volume, null)
  assert.match(result.volumeReason, /topology validation was skipped/)
})

test('multiple closed components can be measured as one compiled module', () => {
  const box = new THREE.BoxGeometry(1, 2, 3)
  const first = trianglesFromBufferGeometry(box)
  const second = trianglesFromBufferGeometry(
    box,
    new THREE.Matrix4().makeTranslation(4, 0, 0).elements,
  )
  const result = analyzeTriangleSurface([...first, ...second], { volumeSafety: 'compiled-solid' })
  close(result.surfaceArea, 44)
  close(result.volume, 12)
  assert.deepEqual(result.bounds.size, [5, 2, 3])
})

test('disconnected shells with inconsistent normal orientation refuse volume', () => {
  const box = new THREE.BoxGeometry(1, 2, 3)
  const outward = trianglesFromBufferGeometry(box)
  const inward = trianglesFromBufferGeometry(
    box,
    new THREE.Matrix4().compose(
      new THREE.Vector3(4, 0, 0),
      new THREE.Quaternion(),
      new THREE.Vector3(-1, 1, 1),
    ).elements,
  )
  const result = analyzeTriangleSurface([...outward, ...inward], { volumeSafety: 'compiled-solid' })
  assert.equal(result.volume, null)
  assert.equal(result.topology.consistentlyOriented, false)
  assert.match(result.volumeReason, /inconsistent normal orientation/)
})

test('nearest triangulation edge has an explicit, exact length', () => {
  const edge = nearestTriangleEdge(
    [[0, 0, 0], [3, 0, 0], [0, 4, 0]],
    [1.4, 0.1, 0],
  )
  close(edge.length, 3)
  assert.deepEqual(edge.points, [[0, 0, 0], [3, 0, 0]])
})

test('m/mm conversions modify values, areas and volumes', () => {
  close(convertLength(1.25, 'mm'), 1250)
  close(convertArea(2, 'mm'), 2_000_000)
  close(convertVolume(0.003, 'mm'), 3_000_000)
  assert.equal(formatMeasurementValue(1.25, 1, 'mm'), '1250.0 mm')
  assert.equal(formatMeasurementValue(2, 2, 'mm'), '2000000.0 mm²')
  assert.equal(formatMeasurementValue(-8.8e-16, 1, 'm'), '0.000 m')
})

test('old workflows without measurements normalize safely and items can be cleared', () => {
  assert.deepEqual(normalizeMeasurementState(undefined), {
    schema_version: 1,
    unit: 'm',
    items: [],
  })
  const state = normalizeMeasurementState({ unit: 'mm', items: [{ id: 'one' }] })
  assert.equal(state.unit, 'mm')
  assert.equal(state.items.length, 1)
  const cleared = { ...state, items: [] }
  assert.deepEqual(cleared.items, [])
})
