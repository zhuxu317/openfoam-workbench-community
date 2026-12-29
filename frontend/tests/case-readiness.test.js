import test from 'node:test'
import assert from 'node:assert/strict'
import { caseReadiness, findingDestination } from '../src/utils/caseReadiness.js'
import { meshStatistics } from '../src/utils/meshStatistics.js'
import { boundaryAssignmentStatus, savedBoundaryRole } from '../src/utils/boundaryLabels.js'

test('absence, saved state and draft cannot imply validation', () => {
  assert.equal(caseReadiness(null, false).stage, 'unverified')
  const saved = { case_status: { preparation_stage: 'mesh', has_mesh: true, mesh_synchronization: 'unknown', inspection_status: 'current' } }
  assert.equal(caseReadiness(saved, false).mesh, 'Mesh consistency unverified')
  assert.equal(caseReadiness(saved, true).check, 'saved-inputs-only')
  assert.match(caseReadiness(saved, true).mesh, /draft/)
  assert.equal(caseReadiness({ case_status: { inspection_status: 'stale' } }, false).check, 'stale')
})
test('finding navigation only opens an explicit settings node', () => {
  assert.equal(findingDestination({ id: 'sprinkler-outside-background:0' }), 'geom_sprinklers')
  assert.equal(findingDestination({ id: 'parent-patch-unresolved:0' }), 'geom_ignitors')
  assert.equal(findingDestination({ id: 'scene-background-bounds-mismatch' }), 'mesh_overview')
  assert.equal(findingDestination({ id: 'missing-fields:abc' }), 'ic_defaults')
})
test('hex cells are not tetrahedra; render triangles are not CFD cells', () => {
  const stats = meshStatistics({ geometry: { mesh_kind: 'snappyHexMesh', mesh_path: '/mesh', tets: 64, nodes: 125, params: { modules: [{ n_triangles: 12 }] } } })
  assert.deepEqual(stats.rows, [{ label: 'Mesh points', value: 125 }, { label: 'Cells', value: 64 }, { label: 'Preview triangles', value: 12 }])
  assert.equal(meshStatistics({ geometry: { mesh_kind: 'unknown', tets: 12 } }).cells, null)
  assert.equal(meshStatistics({ geometry: { mesh_kind: 'gmsh', tets: 20 } }).cellLabel, 'Tetrahedra')
})

test('semantic role, mesh type and field BC presence are independent', () => {
  assert.deepEqual(boundaryAssignmentStatus({ role: 'OpenFOAM boundary', mesh_patch_type: 'wall', bc_type: 'Unassigned' }),
    { role: '', meshType: 'wall', fields: 'Field BCs not inspected' })
  assert.deepEqual(boundaryAssignmentStatus({ semantic_role: 'inlet', field_boundary_conditions: { U: 'fixedValue', p: null } }),
    { role: 'inlet', meshType: '', fields: 'Missing field entries' })
  assert.equal(boundaryAssignmentStatus({ field_boundary_conditions: { U: 'fixedValue' } }).fields, 'Field entries present; not validated')
})

test('saved boundary role uses the explicit configuration patch identity, not native field types', () => {
  const workflow = { configurationDraft: { boundaries: [
    { name: 'boundary_xmin', target: 'xmin', parameters: { role: { status: 'user', value: 'inlet' } } },
  ] } }
  assert.equal(savedBoundaryRole(workflow, 'boundary_xmin'), 'inlet')
  assert.equal(savedBoundaryRole(workflow, 'xmin'), 'inlet')
  assert.equal(savedBoundaryRole(workflow, 'boundary_xmax'), '')
  workflow.configurationDraft.boundaries[0].parameters.role.status = 'unknown'
  assert.equal(savedBoundaryRole(workflow, 'boundary_xmin'), '')
  workflow.configurationDraft.boundaries.push({ name: 'boundary_xmin', target: 'other', parameters: { role: { status: 'user', value: 'wall' } } })
  assert.equal(savedBoundaryRole(workflow, 'boundary_xmin'), '')
})
