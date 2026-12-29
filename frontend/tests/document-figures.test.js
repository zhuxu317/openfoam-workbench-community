import test from 'node:test'
import assert from 'node:assert/strict'
import * as THREE from 'three'
import { documentCamera, documentAnnotations, projectedAnchor, surfaceAnchor, documentPlanFraming } from '../src/utils/documentFigures.js'

test('extreme saved domain extents keep a readable source detail without changing scientific units', () => {
  const surface = { min: [0, 0, 0], max: [.3, .1, .4] }, before = structuredClone(surface)
  assert.deepEqual(documentPlanFraming(surface, { min: [-120, -120, 0], max: [120, 120, 240] }), { bounds: surface, framing: 'surface_detail' })
  assert.equal(documentPlanFraming(surface, { min: [-1, -1, -1], max: [1, 1, 1] }).framing, 'domain_context')
  assert.deepEqual(surface, before)
})

test('document cameras fit the actual bounds on all planes and leave the input unchanged', () => {
  const bounds = { min: [-26, -19, -.5], max: [16, 0, 3] }, before = structuredClone(bounds)
  for (const plane of ['xy', 'xz', 'yz']) for (const view of ['engineering_plan', 'spatial_overview']) {
    const { camera } = documentCamera(bounds, view, plane)
    for (const x of [-26, 16]) for (const y of [-19, 0]) for (const z of [-.5, 3]) {
      const point = projectedAnchor([x, y, z], camera)
      assert.ok(point && point.every(v => v > 0 && v < 1))
    }
  }
  assert.deepEqual(bounds, before)
})

test('unlocated intent is not converted to a body centre and patch matches precede declared seeds', () => {
  const { camera } = documentCamera({ min: [0, 0, 0], max: [1, 1, 1] }, 'engineering_plan')
  const markers = [{ id: 'unknown' }, { id: 'seed', position_m: [.1, .1, .1] },
    { id: 'supply', patch: 'inlet', region: 'air', position_m: [.8, .8, .8] }]
  const anchors = documentAnnotations(markers, camera, (id, kind, region) => id === 'inlet' && kind === 'patch' && region === 'air'
    ? { point: [0, .5, .5], entity: id, kind: 'patch_surface' } : null)
  assert.deepEqual(anchors.map(a => a.marker_id), ['seed', 'supply'])
  assert.equal(anchors[0].kind, 'declared_coordinate')
  assert.deepEqual(anchors[1].point, [0, .5, .5])
})

test('surface representatives lie on actual transformed triangles rather than envelope centres', () => {
  const geometry = new THREE.BufferGeometry()
  geometry.setAttribute('position', new THREE.Float32BufferAttribute([0, 0, 0, 3, 0, 0, 0, 3, 0], 3))
  const mesh = new THREE.Mesh(geometry); mesh.position.set(10, 20, 30); mesh.updateMatrixWorld()
  assert.deepEqual(surfaceAnchor([mesh]), [11, 21, 30])
  geometry.dispose(); mesh.material.dispose()
})
