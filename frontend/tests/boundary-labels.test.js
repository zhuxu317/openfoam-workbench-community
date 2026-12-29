import assert from 'node:assert/strict'
import test from 'node:test'
import { boundaryLabelSource, boundaryTreeCategory, mergeBoundaryLabels, sortBoundaryRows } from '../src/utils/boundaryLabels.js'

test('auto labeling preserves edits made while the request was in flight', () => {
  const initial = [{ patch: 'inlet', role: 'old' }]
  const current = [{ patch: 'inlet', role: 'user edit', assignment_source: 'manual' }, { patch: 'newGroup', role: 'new' }]
  const proposals = [{ patch: 'inlet', semantic_role: 'AI guess' }, { patch: 'walls', suggested_bc_type: 'wall' }]
  const merged = mergeBoundaryLabels(proposals, initial, current)
  assert.deepEqual(merged, [current[0], proposals[1], current[1]])
  assert.equal(initial[0].role, 'old')
})

test('unchanged labels accept server preservation and review metadata', () => {
  const old = [{ patch: 'wall', bc_type: 'wall' }]
  const rows = [{ ...old[0], preserved: true, label_source: 'existing' }]
  assert.deepEqual(mergeBoundaryLabels(rows, old, structuredClone(old)), rows)
  assert.equal(boundaryLabelSource(rows[0]), 'Existing')
  assert.equal(boundaryLabelSource({ label_source: 'metadata' }), 'Metadata')
  assert.equal(boundaryLabelSource({ label_source: 'source_analysis' }), 'Source analysis')
  assert.equal(boundaryLabelSource({ label_source: 'vision' }), 'Vision')
})

test('boundary tree uses a declared role or specific topology before field conventions', () => {
  const patch = { mesh_patch_type: 'patch' }
  assert.equal(boundaryTreeCategory('port', 'outlet', patch, { U: { type: 'flowRateInletVelocity' } }), 'outlet')
  assert.equal(boundaryTreeCategory('SC_Inlet', '', { mesh_patch_type: 'wall' }), 'wall')
  assert.equal(boundaryTreeCategory('plane', '', { mesh_patch_type: 'symmetryPlane' }), 'symmetry')
  assert.equal(boundaryTreeCategory('AMI1', '', { mesh_patch_type: 'cyclicAMI' }), 'interface')
  const mapped = { mesh_patch_type: 'mappedWall', sample_patch: 'solid_to_fluid', sample_region: 'solid' }
  assert.equal(boundaryTreeCategory('fluid_to_solid', '', mapped), 'interface')
  assert.equal(boundaryTreeCategory('unlinked_wall', '', { mesh_patch_type: 'mappedWall' }), 'wall')
})

test('ordinary patches need directional field evidence to receive a flow role', () => {
  const patch = { mesh_patch_type: 'patch' }
  const inlet = { U: { type: 'flowRateInletVelocity' } }
  const pressurePort = { U: { type: 'pressureInletOutletVelocity' }, p: { type: 'fixedValue' } }
  assert.equal(boundaryTreeCategory('SC_Inlet', '', patch, inlet), 'inlet')
  assert.equal(boundaryTreeCategory('DT_OUTLET', '', patch, pressurePort), 'outlet')
  assert.equal(boundaryTreeCategory('DT_OUTLET', '', patch, { p: pressurePort.p }), 'unclassified')
  assert.equal(boundaryTreeCategory('SC_Inlet', '', patch, { U: { type: 'fixedValue' } }), 'unclassified')
  assert.equal(boundaryTreeCategory('port', '', patch, pressurePort), 'unclassified')
  assert.equal(boundaryTreeCategory('inlet_outlet', '', patch, pressurePort), 'unclassified')
})

test('boundary tree keeps mesh order within each category and puts unknowns last', () => {
  const rows = [
    { name: 'patch', category: 'unclassified' },
    { name: 'wall1', category: 'wall' },
    { name: 'outlet', category: 'outlet' },
    { name: 'AMI', category: 'interface' },
    { name: 'wall2', category: 'wall' },
    { name: 'inlet', category: 'inlet' },
  ]
  const before = structuredClone(rows)
  assert.deepEqual(sortBoundaryRows(rows).map(row => row.name), ['inlet', 'outlet', 'wall1', 'wall2', 'AMI', 'patch'])
  assert.deepEqual(rows, before)
})
