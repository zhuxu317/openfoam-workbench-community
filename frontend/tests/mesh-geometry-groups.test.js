import assert from 'node:assert/strict'
import test from 'node:test'
import { rectangularGeometryFaces, matchBoundaryCells, filterGroupedCells, meshGroupCoverage, buildSurfaceTopology, connectedSurfaceCells, meshBodySelection } from '../src/utils/meshGeometryGroups.js'

const face = { face_id: 'face-a', surface_type: 'Plane', bbox_min: [0, 0, 0], bbox_max: [1, 1, 0], normal: [0, 0, 1], area_m2: 1 }
const workflow = { geometry: { params: { modules: [{ faces: [face] }] } } }
const points = new Float32Array([0, 0, 0, 1, 0, 0, 1, 1, 0, 0, 0, 1, 1, 0, 1, 1, 1, 1])
const polys = new Uint32Array([3, 0, 1, 2, 3, 3, 4, 5])
const group = { group_id: 'group-a', face_ids: ['face-a', 'unmatched-face'] }

test('mesh group matching uses all vertices and exact supported geometry, not names', () => {
  const cells = matchBoundaryCells(points, polys, rectangularGeometryFaces(workflow))
  assert.equal(cells[0].faceId, 'face-a')
  assert.equal(cells[1].faceId, '')
  assert.equal(meshGroupCoverage([group], [cells])[0].matchedFaces, 1)
  assert.equal(meshGroupCoverage([group], [cells])[0].meshCells, 1)
  const crossing = new Uint32Array([3, 0, 1, 5])
  assert.equal(matchBoundaryCells(points, crossing, rectangularGeometryFaces(workflow))[0].faceId, '')
})

test('curves, trimmed faces, stale displacement and ambiguous matches are not silently assigned', () => {
  for (const altered of [{ ...face, surface_type: 'Cylinder' }, { ...face, area_m2: 0.7 }]) {
    assert.deepEqual(rectangularGeometryFaces({ geometry: { params: { modules: [{ faces: [altered] }] } } }), [])
  }
  const candidates = rectangularGeometryFaces(workflow)
  const ambiguous = matchBoundaryCells(points, polys, [...candidates, { ...candidates[0], id: 'face-b' }])
  assert.equal(ambiguous[0].ambiguous, true)
  assert.equal(ambiguous[0].faceId, '')
  assert.equal(matchBoundaryCells(points, polys, [{ ...candidates[0], position: 0.01 }])[0].faceId, '')
})

test('group masks retain unmatched cells by default, isolate explicitly and preserve source arrays', () => {
  const before = Array.from(polys)
  const cells = matchBoundaryCells(points, polys, rectangularGeometryFaces(workflow))
  const hide = filterGroupedCells(polys, cells, [group], ['group-a'], '', {}, '', [0.5, 0.5, 0.5])
  assert.deepEqual(Array.from(hide.polys), [3, 3, 4, 5])
  const isolate = filterGroupedCells(polys, cells, [group], [], 'group-a', {}, '', [0.5, 0.5, 0.5])
  assert.deepEqual(Array.from(isolate.polys), [3, 0, 1, 2])
  const restored = filterGroupedCells(polys, cells, [group], [], '', { 'face-a': [1, 0, 0] }, '', [0.5, 0.5, 0.5])
  assert.equal(restored.count, 2)
  assert.deepEqual(Array.from(restored.colors), [255, 0, 0, 128, 128, 128])
  assert.deepEqual(Array.from(polys), before)
})

test('face and polygon masks preserve filtered-to-source picking identity and restore without mutation', () => {
  const cells = matchBoundaryCells(points, polys, rectangularGeometryFaces(workflow))
  const args = [polys, cells, [group], [], '', {}, '', [0.5, 0.5, 0.5]]
  const hiddenFace = filterGroupedCells(...args, ['face-a'])
  assert.deepEqual(hiddenFace.sourceCellIds, [1])
  assert.equal(cells[hiddenFace.sourceCellIds[0]].faceId, '')
  const hiddenInterior = filterGroupedCells(...args, ['face-a'], [1])
  assert.equal(hiddenInterior.count, 0)
  assert.deepEqual(filterGroupedCells(...args).sourceCellIds, [0, 1])
  assert.deepEqual(filterGroupedCells(...args, [], [1]).sourceCellIds, [0])
  assert.equal(polys.length, 8)
})

test('surface selection colors only its polygons, not the enclosing physical Patch', () => {
  const cells = matchBoundaryCells(points, polys, rectangularGeometryFaces(workflow))
  const subset = filterGroupedCells(polys, cells, [], [], '', {}, '', [0.5, 0.5, 0.5], [], [], [0])
  assert.deepEqual(Array.from(subset.colors), [255, 66, 8, 128, 128, 128])
  assert.deepEqual(subset.sourceCellIds, [0, 1])
})

function planarRing() {
  const vertices = []
  for (let y = 0; y < 4; y++) for (let x = 0; x < 4; x++) vertices.push(x, y, 0)
  const faces = []
  for (let y = 0; y < 3; y++) for (let x = 0; x < 3; x++) {
    if (x === 1 && y === 1) continue
    const a = y * 4 + x
    faces.push(4, a, a + 1, a + 5, a + 4)
  }
  // Disconnected sheet, a perpendicular wall, and a parallel sheet behind it.
  vertices.push(5, 0, 0, 6, 0, 0, 6, 1, 0, 5, 1, 0, 0, 0, -1, 1, 0, -1, 1, 1, -1, 0, 1, -1)
  faces.push(4, 16, 17, 18, 19, 4, 0, 20, 21, 1, 4, 20, 21, 22, 23)
  const p = new Float32Array(vertices), f = new Uint32Array(faces)
  const cells = matchBoundaryCells(p, f, [])
  return { p, f, cells, topology: buildSurfaceTopology(p, f, cells) }
}

test('a holed ceiling is selected by mesh connectivity without crossing its rim or assigning a CAD identity', () => {
  const { p, cells, topology } = planarRing()
  const selected = connectedSurfaceCells(p, topology, 0, cells.map((_, index) => index))
  assert.deepEqual(selected, [0, 1, 2, 3, 4, 5, 6, 7])
  assert.ok(cells.every(cell => cell.faceId === ''))
  assert.deepEqual(connectedSurfaceCells(p, topology, 8, cells.map((_, index) => index)), [8])
  assert.deepEqual(connectedSurfaceCells(p, topology, 10, cells.map((_, index) => index)), [10])
})

test('surface growth respects visible cell masks and restores original polygons', () => {
  const { p, f, cells, topology } = planarRing()
  const original = Array.from(f)
  const all = cells.map((_, index) => index)
  const ceiling = connectedSurfaceCells(p, topology, 0, all)
  const subset = filterGroupedCells(f, cells, [], [], '', {}, '', [0.5, 0.5, 0.5], [], ceiling)
  assert.deepEqual(subset.sourceCellIds, [8, 9, 10])
  assert.deepEqual(connectedSurfaceCells(p, topology, 0, subset.sourceCellIds), [])
  assert.deepEqual(connectedSurfaceCells(p, topology, 10, subset.sourceCellIds), [10])
  assert.deepEqual(connectedSurfaceCells(p, topology, 0, [0, 7]), [0])
  assert.equal(filterGroupedCells(f, cells, [], [], '', {}, '', [0.5, 0.5, 0.5]).count, 11)
  assert.deepEqual(Array.from(f), original)
})

test('surface growth stays in the seed plane instead of following a chain of small bends', () => {
  const p = new Float64Array([0, 0, 0, 1, 0, 0, 1, 1, 0, 0, 1, 0, 2, 0, 0.001, 2, 1, 0.001])
  const f = new Uint32Array([4, 0, 1, 2, 3, 4, 1, 4, 5, 2])
  const cells = matchBoundaryCells(p, f, [])
  assert.deepEqual(connectedSurfaceCells(p, buildSurfaceTopology(p, f, cells), 0, [0, 1]), [0])
})

test('mesh body selection uses visible cells and explicit identity across patches', () => {
  const state = { geometry: { params: { modules: [
    { name: 'Room', entity_id: 'room', faces: [{ face_id: 'outer' }] },
    { name: 'Rack', entity_id: 'rack', faces: [{ face_id: 'inner' }, { face_id: 'side' }] },
  ] } } }
  const entries = [
    { patch: 'shared', cells: [{ faceId: 'outer' }, { faceId: 'inner' }], visibleIndices: [1] },
    { patch: 'rack-side', cells: [{ faceId: 'side' }], visibleIndices: [0] },
  ]
  const selection = meshBodySelection(state, { patch: 'shared', faceId: 'inner' }, entries)
  assert.equal(selection.bodyId, 'rack')
  assert.deepEqual(selection.cellsByPatch, { shared: [1], 'rack-side': [0] })
  assert.equal(meshBodySelection(state, { patch: 'unknown', faceId: '' }, entries).bodyId, '')
  const single = meshBodySelection(state, { patch: 'Room', faceId: '' }, [{ patch: 'Room', cells: [{ faceId: '' }], visibleIndices: [0] }])
  assert.equal(single.bodyId, 'room')
  assert.deepEqual(single.cellsByPatch, { Room: [0] })
})
