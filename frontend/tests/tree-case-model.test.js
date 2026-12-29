import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  caseStepEnabled,
  caseBoxEnabled,
  configuredBoxBoundaryNames,
  deviceCounts,
  geometrySummaryFor,
  hasSolidPyrolysis,
  initialConditionCounts,
  liveMonitorProjection,
  sourceBodyGroupsFor,
} from '../src/lib/treeCaseModel.js'

test('saved box boundaries stay navigable before native mesh evidence exists', () => {
  const workflow = { configurationDraft: { solver_profile: 'buoyantPimpleFoam-v2206', geometry: { boxes: [] },
    boundaries: [{ name: 'boundary_zmin' }, { name: 'boundary_zmax' }] } }
  assert.equal(caseBoxEnabled(workflow), true)
  assert.deepEqual(configuredBoxBoundaryNames(workflow), ['boundary_zmin', 'boundary_zmax'])
  workflow.caseStatus = { mesh_boundary_patches: [{ name: 'boundary_zmin' }] }
  assert.deepEqual(configuredBoxBoundaryNames(workflow), [])
})

test('Tree Case model keeps workflow counts and optional physics visibility pure', () => {
  const workflow = {
    sources: [{ enabled: true }, { enabled: false }],
    suppression: { sprinklers: [{ enabled: true }, { enabled: false }] },
    materials: { assignments: [{ patch: 'wall' }] },
    initial: { uniform_defaults: [{ field: 'U' }], regions: [{ name: 'fluid' }] },
    physicalModel: { conjugate_solids: { enabled: true } },
  }
  assert.deepEqual(deviceCounts(workflow), { ignitors: 1, sprinklers: 1, materials: 1 })
  assert.deepEqual(initialConditionCounts(workflow), { defaults: 1, regions: 1 })
  assert.equal(hasSolidPyrolysis(workflow), true)
  assert.equal(caseStepEnabled(workflow), false)
})

test('Tree Case model preserves configured step defaults', () => {
  const workflow = { configurationDraft: { backward_step: true } }
  assert.equal(caseStepEnabled(workflow), true)
  assert.deepEqual(initialConditionCounts(workflow, true), { defaults: 4, regions: 0 })
  assert.deepEqual(deviceCounts(workflow), { ignitors: 0, sprinklers: 0, materials: 0 })
})

test('Tree Case model groups geometry bodies without mutating source data', () => {
  const source = {
    sourceId: 'cad',
    bodies: [{ stableId: 'a' }, { stableId: 'b' }, { stableId: 'c' }],
  }
  const groups = [{ group_id: 'walls', member_ids: ['a', 'b'], bodies: [] }]
  const result = sourceBodyGroupsFor({}, source, groups)
  assert.deepEqual(result.map(group => group.group_id), ['walls', 'ungrouped'])
  assert.deepEqual(result[0].bodies.map(body => body.stableId), ['a', 'b'])
  assert.deepEqual(source.bodies.map(body => body.stableId), ['a', 'b', 'c'])
  assert.equal(geometrySummaryFor({ geometry: { patches: ['inlet', 'outlet'] } }, [], { triangles: null }), '2 surfaces')
})

test('live monitor projection keeps compact residual series and bounded progress', () => {
  const projection = liveMonitorProjection([
    { time: 0.1, residuals: { Ux: { initial: 0.2 }, p_rgh: { initial: 0 } } },
    { time: 0.5, residuals: { Ux: { initial: 0.05 }, CH4: { initial: 0.4 } } },
  ], 1)
  assert.deepEqual(projection.latest, {
    time: 0.5,
    residuals: { Ux: { initial: 0.05 }, CH4: { initial: 0.4 } },
  })
  assert.equal(projection.progressPct, 50)
  assert.deepEqual(projection.series.map(row => row.label), ['Ux', 'CH4'])
  assert.deepEqual(projection.series[0].points, [
    { t: 0.1, v: 0.2 },
    { t: 0.5, v: 0.05 },
  ])
})

test('live monitor projection handles empty or invalid telemetry safely', () => {
  const projection = liveMonitorProjection(null, 0)
  assert.deepEqual(projection.series, [])
  assert.equal(projection.latest, null)
  assert.equal(projection.progressPct, 0)
})
