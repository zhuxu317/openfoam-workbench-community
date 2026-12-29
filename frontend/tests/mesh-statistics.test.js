import assert from 'node:assert/strict'
import test from 'node:test'
import { meshStatistics } from '../src/utils/meshStatistics.js'

test('native mesh counts come from saved polyMesh, not zero-valued geometry placeholders', () => {
  const stats = meshStatistics({
    geometry: { nodes: 0, tets: 0, params: {} },
    caseStatus: { has_mesh: true, mesh_cells: 339627, mesh_points: 359136 },
  })
  assert.equal(stats.nodes, 359136)
  assert.equal(stats.cells, 339627)
  assert.deepEqual(stats.rows.slice(0, 2), [
    { label: 'Mesh points', value: 359136 },
    { label: 'Cells', value: 339627 },
  ])
  assert.equal(meshStatistics({ geometry: { nodes: 0 }, caseStatus: { has_mesh: true } }).nodes, null)
})
