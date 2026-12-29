import test from 'node:test'
import assert from 'node:assert/strict'
import { controlDraftReview, meshPropertySummary, nativePropertyGroups, propertySource, boxPropertyGroups } from '../src/utils/propertyPanels.js'

test('saved native quality takes precedence over a legacy passing geometry badge', () => {
  const panel = meshPropertySummary({ caseStatus: { has_mesh: true, mesh_evidence: {
    check_mesh_log: 'log.checkMesh', check_mesh_ok: false, failed_checks: 8, freshness: 'unknown',
  } }, geometry: { params: { mesh_quality: { strict_full_check_passed: true } } } })
  assert.equal(panel.quality.strict_full_check_passed, false)
  assert.equal(panel.checks[0].value, 8)
  assert.equal(panel.quality.freshness, 'unknown')
})

test('shared regional counts and stale input state override a legacy preview count', () => {
  const panel = meshPropertySummary({ caseStatus: { has_mesh: true, mesh_synchronization: 'stale', mesh_evidence: { cells: 218443, points: 262715 } },
    geometry: { params: { mesh_quality: { metrics: { n_cells: 1, n_points: 2 } } } } })
  assert.equal(panel.cells, 218443)
  assert.equal(panel.points, 262715)
  assert.equal(panel.status, 'Outdated')
})

test('absent mesh counts remain unknown even when the geometry has zero preview nodes', () => {
  const panel = meshPropertySummary({ geometry: { mesh_kind: 'blockMesh', nodes: 0, tets: 120 } })
  assert.equal(panel.cells, null)
  assert.equal(panel.points, null)
  assert.equal(panel.status, 'Not generated')
  assert.equal(panel.quality, null)
  assert.equal(panel.source, 'system/blockMeshDict')
})

test('an expired CAD mesh keeps measured zero counts and cannot appear current', () => {
  const panel = meshPropertySummary({
    caseStatus: { has_mesh: true, mesh_evidence: { cells: 0, points: 0 } },
    geometry: { params: { source: 'geometry-studio', geometry_mesh_evidence: { status: 'stale' } } },
  })
  assert.equal(panel.status, 'Outdated')
  assert.equal(panel.needsPreparation, true)
  assert.equal(panel.cells, 0)
  assert.equal(panel.points, 0)
})

test('retained mesh evidence exposes outdated state without claiming an absent check passed', () => {
  const panel = meshPropertySummary({ caseStatus: { has_mesh: true, mesh_cells: 2544 },
    geometry: { mesh_kind: 'blockMesh', params: { mesh_pending: true, mesh_quality: { metrics: { n_cells: 2544 } } } } })
  assert.equal(panel.status, 'Outdated')
  assert.equal(panel.cells, 2544)
  assert.equal(panel.checks.find(row => row.label === 'Strict geometry audit').value, null)
  assert.equal(panel.preparation, 'Not checked')
})

test('time and output units follow steady and transient dictionary semantics', () => {
  const steady = nativePropertyGroups('controlDict', { application: 'simpleFoam', write_control: 'timeStep' }).flatMap(group => group.fields)
  const transient = nativePropertyGroups('controlDict', { application: 'pimpleFoam', write_control: 'runTime' }).flatMap(group => group.fields)
  assert.equal(steady.find(field => field.key === 'end_time').unit, 'iterations')
  assert.equal(transient.find(field => field.key === 'end_time').unit, 's')
  assert.equal(transient.find(field => field.key === 'write_interval').unit, 's')
  assert.equal(steady.some(field => field.key === 'max_di'), false)
})

test('native property projection never normalizes custom values or claims a file editable', () => {
  const values = { ddt: 'localEuler', customModel: { include: '$otherModel' } }
  const before = structuredClone(values)
  nativePropertyGroups('fvSchemes', values)
  assert.deepEqual(values, before)
  assert.deepEqual(propertySource('constant/momentumTransport', 'physics'), {
    context: 'physics', initialPath: 'constant/momentumTransport', title: 'Related files',
  })
})

test('managed thermal and incompressible Properties retain their distinct pressure dimensions', () => {
  const fields = profile => boxPropertyGroups({ profile }, 'ic_defaults').flatMap(group => group.fields)
  assert.equal(fields('pimpleFoam-v2206').find(field => field.key === 'initialPressure').unit, 'm²/s²')
  assert.equal(fields('buoyantPimpleFoam-v2206').find(field => field.key === 'initialPressure').unit, 'Pa')
  assert.equal(fields('buoyantPimpleFoam-v2206').find(field => field.key === 'initialTemperature').unit, 'K')
  assert.deepEqual(boxPropertyGroups(null, 'ic_defaults'), [])
})

test('external controlDict review requires a choice only when a field has different edits', () => {
  const base = { application: 'icoFoam', end_time: 0.5, delta_t: 0.005, write_interval: 1 }
  const draft = { ...base, end_time: 7.25, write_interval: 2 }
  const disk = { ...base, end_time: 1, delta_t: 0.0025, write_interval: 2 }
  assert.deepEqual(controlDraftReview(base, base, draft, disk).map(({ key, conflict }) => [key, conflict]),
    [['end_time', true], ['delta_t', false], ['write_interval', false]])
})
