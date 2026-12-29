import assert from 'node:assert/strict'
import { test } from 'node:test'
import { geometryPresentationState, hasOnlyRegionalMeshes } from '../src/utils/propertiesGeometryModel.js'

test('geometry presentation model classifies OpenFOAM, CAD and OpenSCAD sources', () => {
  const state = geometryPresentationState({
    geometry: {
      params: {
        source: 'hybrid_imported_cad_openscad',
        blockmesh_summary: { editable_dimensions: [{ key: 'width', value: 1 }] },
        modules: [{
          name: 'Body',
          entity_id: 'body',
          bbox_min: [0, 0, 0],
          bbox_max: [1, 2, 3],
          enabled: true,
          display_only: false,
          role: 'Solid',
        }],
      },
    },
  })
  assert.equal(state.source, 'hybrid_imported_cad_openscad')
  assert.equal(state.isHybridGeometry, true)
  assert.equal(state.isScadMeshGeometry, true)
  assert.equal(state.isOpenScadGeometry, false)
  assert.deepEqual(state.blockMeshDimensions, [{ key: 'width', value: 1 }])
  assert.equal(state.importedParameters.length, 3)
  assert.equal(state.importedParameters[0].name, 'bounds:body:x')
})

test('geometry presentation model keeps safe defaults for an empty workflow', () => {
  const state = geometryPresentationState()
  assert.equal(state.source, 'parametric_rack')
  assert.equal(state.isScadMeshGeometry, false)
  assert.deepEqual(state.importedParameters, [])
  assert.deepEqual(state.blockMeshDimensions, [])
  assert.deepEqual(state.openScadParams, {})
})

test('a regional mesh without an authoring source does not expose rack parameters', () => {
  const workflow = { caseStatus: { has_mesh: true, regional_mesh_only: true }, geometry: { params: {} } }
  assert.equal(geometryPresentationState(workflow).source, 'regional-mesh')
  assert.equal(hasOnlyRegionalMeshes(workflow), true)
  workflow.geometry.params.source = 'openscad'
  assert.equal(geometryPresentationState(workflow).isOpenScadGeometry, true)
  workflow.caseStatus.regional_mesh_only = false
  assert.equal(hasOnlyRegionalMeshes(workflow), false)
})

test('active studio and temporary previews take precedence over the regional fallback', () => {
  const caseStatus = { regional_mesh_only: true }
  assert.equal(hasOnlyRegionalMeshes({ caseStatus, geometry: { params: { temporary_mesh_preview: true } } }), false)
  assert.equal(hasOnlyRegionalMeshes({ caseStatus: { ...caseStatus, geometry_studio_revision: 'r000001' } }), false)
  assert.equal(hasOnlyRegionalMeshes({}), false)
})
