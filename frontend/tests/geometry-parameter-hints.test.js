import assert from 'node:assert/strict'
import test from 'node:test'
import { importedGeometryParameters } from '../src/utils/geometryParameterHints.js'

function rack() {
  return { params: {
    source: 'hybrid_imported_cad_openscad',
    modules: [
      { name: 'boxes', entity_id: 'box-id', bbox_min: [0, 0, 0.13], bbox_max: [7.17, 2.29, 4.24] },
      { name: 'pallets', entity_id: 'pallet-id', bbox_min: [0.01, 0.01, 0], bbox_max: [7.16, 2.28, 3.166] },
      { name: 'guide', display_only: true, bbox_min: [-2, -2, -2], bbox_max: [10, 10, 10] },
    ],
    demo: {
      cad_validation: { boxes: { assembly_name: 'boxes' }, pallets: { assembly_name: 'pallets' } },
      interpretation: {
        confirmed: { array: [2, 6, 3], box_size_m: [1.07, 1.07, 1.07], horizontal_flue_m: 0.15,
          pallet_plan_m: [1.05, 1.05], pallet_height_m: 0.126 },
        approximated_for_preview: { tier_pitch_m: 1.52 },
      },
    },
  } }
}

test('recorded rack dimensions use source array order and locate gaps between boxes', () => {
  const geometry = rack()
  const before = structuredClone(geometry)
  const rows = importedGeometryParameters(geometry)
  const byName = Object.fromEntries(rows.map(row => [row.name, row]))
  assert.equal(byName['source:count_x'].value, 6)
  assert.equal(byName['source:count_y'].value, 2)
  assert.equal(byName['source:count_z'].value, 3)
  assert.deepEqual(byName['source:flue_x'].segment, [[1.07, 0, 0.13], [1.22, 0, 0.13]])
  assert.deepEqual(byName['source:flue_y'].segment, [[0, 1.07, 0.13], [0, 1.22, 0.13]])
  assert.equal(byName['source:pallet_z'].value, 0.126)
  assert.deepEqual(byName['source:pallet_z'].targetModuleIds, ['pallet-id'])
  assert.equal(rows.length, 18)
  assert.deepEqual(geometry, before)
})

test('dimensions do not depend on case name and have no fallback rack defaults', () => {
  const geometry = rack()
  const rows = importedGeometryParameters(geometry)
  geometry.case_path = '/renamed-case'
  assert.deepEqual(importedGeometryParameters(geometry), rows)
  delete geometry.params.demo
  const bounds = importedGeometryParameters(geometry)
  assert.equal(bounds.length, 6)
  assert.equal(bounds[0].value, 7.17)
  assert.ok(bounds.every(row => row.name.startsWith('bounds:')))
})

test('stale source parameters cannot annotate a changed body or pallet', () => {
  const geometry = rack()
  geometry.params.modules[0].bbox_max[0] += 1
  assert.ok(importedGeometryParameters(geometry).every(row => row.name.startsWith('bounds:')))
  const changedPallet = rack()
  changedPallet.params.modules[1].bbox_max[2] += 1
  assert.ok(!importedGeometryParameters(changedPallet).some(row => row.name.startsWith('source:pallet_')))
})

test('invalid bounds and disabled or display-only modules are not measured', () => {
  const geometry = rack()
  delete geometry.params.demo
  geometry.params.modules[0].enabled = false
  geometry.params.modules[1].bbox_min = [null, 0, 0]
  assert.deepEqual(importedGeometryParameters(geometry), [])
  assert.deepEqual(importedGeometryParameters({ params: { source: 'openscad' } }), [])
})

test('absent or malformed reference records leave valid measured dimensions available', () => {
  for (const value of [undefined, null, {}, 'unknown']) {
    const geometry = rack()
    geometry.params.demo.interpretation.confirmed.pallet_plan_m = value
    assert.ok(!importedGeometryParameters(geometry).some(row => row.name.startsWith('source:pallet_')))
  }
})
