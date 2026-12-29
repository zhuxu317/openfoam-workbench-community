import assert from 'node:assert/strict'
import test from 'node:test'

import {
  blockMeshDimensionPayload,
  blockMeshGenerationPayload,
  meshPatchTypeMap,
} from '../src/utils/blockMeshAgent.js'


function blockMeshWorkflow() {
  return {
    geometry: {
      case_path: '/data/cases/rectangular2d',
      params: {
        source: 'openfoam-blockmesh',
        source_fingerprint: 'a'.repeat(64),
        blockmesh_summary: {
          editable_dimensions: [
            { key: 'side_length', label: 'Sides length', value: 1, min: 0.001, max: 100, unit: 'm' },
          ],
        },
      },
    },
  }
}


test('blockMesh actions build validated dimension and confirmed generation payloads', () => {
  const geometry = blockMeshWorkflow().geometry
  assert.deepEqual(blockMeshDimensionPayload(geometry, { side_length: 0.5 }), {
    case_path: '/data/cases/rectangular2d',
    source_fingerprint: 'a'.repeat(64),
    values: { side_length: 0.5 },
  })
  assert.deepEqual(blockMeshGenerationPayload(geometry), {
    case_path: '/data/cases/rectangular2d',
    confirm: true,
    force: false,
  })
})


test('blockMesh action rejects dimensions absent from the active adapter contract', () => {
  assert.throws(
    () => blockMeshDimensionPayload(blockMeshWorkflow().geometry, { invented_length: 0.5 }),
    /unknown blockMesh dimension/,
  )
})


test('solver patch types come from mesh metadata and never field BC types', () => {
  const geometry = {
    patch_catalog: [
      { name: 'base', mesh_patch_type: 'wall' },
      { name: 'outlet', mesh_patch_type: 'patch' },
      { name: 'frontAndBack', mesh_patch_type: 'empty' },
      { name: 'symmetrySide', mesh_patch_type: 'symmetryPlane' },
    ],
  }
  const contaminatedLabels = [
    { patch: 'base', mesh_patch_type: 'patch', bc_type: 'noSlip' },
    { patch: 'outlet', mesh_patch_type: 'patch', bc_type: 'inletOutlet' },
    { patch: 'inlet', mesh_patch_type: 'patch', bc_type: 'fixedValue' },
  ]

  assert.deepEqual(meshPatchTypeMap(geometry, contaminatedLabels), {
    base: 'wall',
    outlet: 'patch',
    frontAndBack: 'empty',
    symmetrySide: 'symmetry',
  })
  assert.equal(Object.values(meshPatchTypeMap(geometry, contaminatedLabels)).includes('noSlip'), false)
})


test('solver patch type fallback ignores labels without mesh metadata', () => {
  assert.deepEqual(meshPatchTypeMap({}, [
    { patch: 'base', mesh_patch_type: 'wall', bc_type: 'noSlip' },
    { patch: 'outlet', bc_type: 'inletOutlet' },
  ]), { base: 'wall' })
})
