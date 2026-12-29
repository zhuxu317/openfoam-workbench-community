import assert from 'node:assert/strict'
import { test } from 'node:test'
import { activeSchematicAnalysis, defaultSchematicConnections, projectSchematicSystems, customSchematicSystems, schematicCanvasSystems, restoreSchematicLayout, schematicConnectionValid } from '../src/utils/projectSchematic.js'

test('owned native startup output and task state reach Project without a root time directory', () => {
  const workflow = { geometry: { case_path: '/cases/a', params: {} }, solverConfig: { application: 'simpleFoam' } }
  const status = { has_native_results: true, native_startup_task: { status: 'done', current: true } }
  const evidence = { case_path: '/cases/a', has_results: false, case_status: status }
  const solution = () => projectSchematicSystems(workflow, evidence).find(row => row.id === 'simplefoam').cells.find(row => row.label === 'Solution').status
  assert.equal(solution().key, 'complete')
  status.native_startup_task.status = 'running'; assert.equal(solution().key, 'update')
  status.native_startup_task.status = 'failed'; status.native_startup_task.error = 'FOAM FATAL'; assert.equal(solution().key, 'conflict')
  status.native_startup_task.error = 'Cancelled by user'; assert.equal(solution().key, 'review')
  status.native_startup_task.status = 'done'; status.native_startup_task.current = false; assert.equal(solution().key, 'stale')
  status.native_startup_task.current = true; status.native_results_current = false; assert.equal(solution().key, 'stale')
})

test('empty project has no fabricated Case, materials, parameters or readiness', () => {
  const systems = projectSchematicSystems({ materials: { assignments: [], library_schema: 1 } })
  assert.ok(systems.every(system => !system.bound))
  assert.equal(systems.find(system => system.id === 'parameters').revision, '0 parameters')
  assert.equal(systems.some(system => system.id === 'materials'), false)
  assert.equal(systems.find(system => system.id === 'report').bound, false)
  assert.ok(!JSON.stringify(systems).includes('pitzDaily'))
  assert.deepEqual(schematicCanvasSystems(systems), [])
  assert.deepEqual(restoreSchematicLayout({}, 'foam-generic', []).connections, [])
})

test('a loaded Case instantiates only its matching workflow and explicitly declared variables', () => {
  const workflow = { geometry: { case_path: '/cases/step', params: {} }, solverConfig: { application: 'simpleFoam' } }
  const visible = schematicCanvasSystems(projectSchematicSystems(workflow)).map(row => row.id)
  assert.deepEqual(visible, ['simulation-plan', 'geometry', 'simplefoam', 'report'])
  const layout = restoreSchematicLayout({}, 'simplefoam', visible)
  assert.equal(layout.connections.length, 3)
  assert.ok(layout.connections.every(row => !row.source.includes('parameters') && !row.target.includes('firefoam')))
  workflow.geometry.params.geometry_parameters = [{ name: 'length', declared: true }]
  assert.ok(schematicCanvasSystems(projectSchematicSystems(workflow)).some(row => row.id === 'parameters'))
})

test('a saved study keeps its native Case output link only while both systems are visible', () => {
  const input = { id: 'channel_study:case', kind: 'in', data_type: 'case', owner: 'channel_study' }
  for (const id of ['foam-generic', 'simplefoam', 'firefoam']) {
    const link = { source: id + '-case-out', target: input.id }
    const saved = { connections: [link] }
    const restore = ids => restoreSchematicLayout(saved, id, ids, [input]).connections
    assert.deepEqual(restore([id, input.owner]), [{ ...link, id: link.source + ':' + input.id }])
    assert.deepEqual(restore([input.owner]), [])
    assert.deepEqual(restore([id]), [])
  }
})

test('saved unbound defaults cannot create ghost cards or links and layout stays scoped to visible systems', () => {
  const old = { connections: defaultSchematicConnections('simplefoam'), positions: { simplefoam: [10, 20] } }
  assert.deepEqual(restoreSchematicLayout(old, 'simplefoam', []).connections, [])
  const scoped = restoreSchematicLayout(old, 'simplefoam', ['geometry', 'simplefoam', 'report'])
  assert.equal(scoped.connections.length, 2)
  assert.deepEqual(scoped.positions.simplefoam, [10, 20])
  const changed = restoreSchematicLayout({ ...old, visibleSystems: ['geometry', 'simplefoam', 'report'] },
    'firefoam', ['geometry', 'firefoam', 'report'])
  assert.equal(changed.connections.length, 2)
  assert.ok(changed.connections.every(row => !row.target.startsWith('simplefoam')))
})

test('only the matching analysis binds to the current Case and geometry staleness is observed', () => {
  const workflow = { caseName: 'Actual Case', geometry: { case_path: '/cases/a', cells: 24, params: {
    studio_revision: 'r00003', mesh_pending: true,
    geometry_parameters: [{ name: 'width', declared: true }, { name: 'implicit_length' }],
  } }, solverConfig: { application: 'simpleFoam' } }
  const systems = projectSchematicSystems(workflow, { revision: 'saved-revision' })
  assert.equal(systems.find(system => system.id === 'simplefoam').status, 'Mesh stale')
  assert.equal(systems.find(system => system.id === 'firefoam').bound, false)
  assert.equal(systems.find(system => system.id === 'foam-generic').bound, false)
  assert.equal(systems.find(system => system.id === 'parameters').cells[0].status.label, '1 declared design variables')
  assert.equal(systems.find(system => system.id === 'geometry').revision, 'r00003')
  workflow.solverConfig.application = 'pimpleFoam'
  assert.equal(projectSchematicSystems(workflow).find(system => system.id === 'foam-generic').bound, true)
})

test('cell icons distinguish absent, stale, unverified and synchronized mesh evidence', () => {
  const workflow = { geometry: { case_path: '/cases/a', cells: 24, params: {} }, solverConfig: { application: 'simpleFoam' } }
  const mesh = evidence => projectSchematicSystems(workflow, evidence).find(row => row.id === 'simplefoam').cells.find(row => row.label === 'Mesh').status.key
  assert.equal(mesh({}), 'review')
  assert.equal(mesh({ case_path: '/cases/a', case_status: { has_mesh: false } }), 'waiting')
  workflow.geometry.params.mesh_pending = true
  assert.equal(mesh({}), 'stale')
  workflow.geometry.params.mesh_pending = false
  assert.equal(mesh({ case_path: '/cases/a', case_status: { has_mesh: true, mesh_synchronization: 'current' } }), 'complete')
})

test('Report follows the active analysis and only checks recorded report artifacts', () => {
  const workflow = { geometry: { case_path: '/cases/a', params: {} }, solverConfig: { application: 'fireFoam' } }
  const links = defaultSchematicConnections(activeSchematicAnalysis(workflow))
  assert.equal(links.find(link => link.target === 'report-results-in').source, 'firefoam-results-out')
  assert.ok(!links.some(link => link.source === 'materials-out'))
  assert.ok(links.every(schematicConnectionValid))
  const report = projectSchematicSystems(workflow, { case_path: '/cases/a', has_results: true }, {}, [
    { id: 'plots_reports', refs: [{ path: 'postProcessing', status: 'generated' }] },
  ]).find(row => row.id === 'report')
  assert.equal(report.cells.find(row => row.label === 'Reports').status.key, 'complete')
  assert.equal(report.cells.find(row => row.label === 'Plots').status.key, 'complete')
  const stale = projectSchematicSystems(workflow, { case_path: '/cases/other', has_results: true }).find(row => row.id === 'report')
  assert.equal(stale.cells.find(row => row.label === 'Plots').status.key, 'waiting')
})

test('changed prepared inputs flag existing downstream output for review without inventing results', () => {
  const workflow = { geometry: { case_path: '/cases/a', cells: 24, params: {} }, solverConfig: { application: 'simpleFoam' } }
  const evidence = { case_path: '/cases/a', has_results: true,
    configuration: { preparation: { status: 'stale', changed_inputs: ['configuration'] } } }
  const systems = projectSchematicSystems(workflow, evidence)
  const analysis = systems.find(row => row.id === 'simplefoam')
  for (const label of ['Setup', 'Solution', 'Results']) assert.equal(analysis.cells.find(row => row.label === label).status.key, 'stale')
  assert.equal(analysis.attention.key, 'stale')
  assert.equal(systems.find(row => row.id === 'firefoam').attention, undefined)
  evidence.has_results = false
  assert.equal(projectSchematicSystems(workflow, evidence).find(row => row.id === 'simplefoam').cells.find(row => row.label === 'Results').status.key, 'waiting')
})

test('native ownership and observed mesh configuration conflicts outrank stale status', () => {
  const workflow = { geometry: { case_path: '/cases/a', cells: 24, params: { mesh_pending: true } }, solverConfig: { application: 'simpleFoam' } }
  const evidence = { case_path: '/cases/a', case_status: { mesh_synchronization: 'configuration_conflict' },
    configuration: { preparation: { status: 'stale', changed_inputs: ['configuration', '0/U'] } } }
  const analysis = projectSchematicSystems(workflow, evidence).find(row => row.id === 'simplefoam')
  for (const label of ['Mesh', 'Setup']) assert.equal(analysis.cells.find(row => row.label === label).status.key, 'conflict')
  assert.equal(analysis.attention.key, 'conflict')
  evidence.case_path = '/cases/other'
  const another = projectSchematicSystems(workflow, evidence).find(row => row.id === 'simplefoam')
  assert.equal(another.cells.find(row => row.label === 'Setup').status.key, 'review')
  assert.equal(another.attention.key, 'stale')
})

test('current Case drafts and conflicts clear back to observed state without changing evidence', () => {
  const workflow = { geometry: { case_path: '/cases/a', params: {} }, solverConfig: { application: 'simpleFoam' } }
  const evidence = { case_path: '/cases/a', configuration: { preparation: { status: 'native_generated' } } }
  const original = JSON.stringify({ workflow, evidence })
  const setup = edits => projectSchematicSystems(workflow, evidence, {}, [], edits).find(row => row.id === 'simplefoam').cells.find(row => row.label === 'Setup').status.key
  assert.equal(setup({ casePath: '/cases/a', dirty: true }), 'update')
  assert.equal(setup({ casePath: '/cases/a', dirty: true, conflict: true }), 'conflict')
  assert.equal(setup({ casePath: '/cases/a', dirty: false, conflict: false }), 'complete')
  assert.equal(setup({ casePath: '/cases/other', dirty: true, conflict: true }), 'complete')
  assert.equal(JSON.stringify({ workflow, evidence }), original)
})

test('every connection endpoint identifies a concrete row and removed material ports are rejected', () => {
  for (const system of projectSchematicSystems()) {
    for (const port of system.ports) assert.ok(system.cells.some(row => row.label === port.row))
  }
  assert.equal(schematicConnectionValid({ source: 'materials-out', target: 'simplefoam-materials-in' }), false)
  assert.equal(schematicConnectionValid({ source: 'geometry-out', target: 'report-results-in' }), false)
})

test('layout restoration rejects invalid or duplicate typed links and cannot restore business status', () => {
  assert.ok(defaultSchematicConnections().every(schematicConnectionValid))
  const layout = restoreSchematicLayout({
    systems: { geometry: { status: 'Ready', revision: 'fake' } },
    positions: { geometry: [Infinity, 2], simplefoam: [-20, 200] },
    connections: [
      { source: 'geometry-out', target: 'simplefoam-geometry-in' },
      { source: 'geometry-out', target: 'simplefoam-geometry-in' },
      { source: 'materials-out', target: 'simplefoam-geometry-in' },
      { source: 'unknown-out', target: 'firefoam-geometry-in' },
    ], zoom: 9,
  })
  assert.equal(layout.connections.length, 2)
  assert.deepEqual(layout.positions.simplefoam, [0, 100])
  assert.equal(layout.zoom, 1.65)
  assert.equal(layout.systems, undefined)
  assert.deepEqual(restoreSchematicLayout({ connections: [] }).connections, [])
})

test('plan migration preserves existing positions and custom links and does not restore a deleted plan link', () => {
  const ids = ['simulation-plan', 'geometry', 'simplefoam', 'report']
  const saved = { visibleSystems: ids.slice(1), positions: { geometry: [12, 8], simplefoam: [47, 8], report: [82, 8] },
    connections: [{ source: 'geometry-out', target: 'simplefoam-geometry-in' }], panX: 20, panY: 30, zoom: .7 }
  const migrated = restoreSchematicLayout(saved, 'simplefoam', ids)
  for (const id of ids.slice(1)) assert.deepEqual(migrated.positions[id], saved.positions[id])
  assert.equal(migrated.connections.length, 2)
  assert.ok(migrated.connections.some(link => link.source === 'simulation-plan-out'))
  assert.ok(!migrated.connections.some(link => link.target === 'report-results-in'))
  assert.equal(migrated.panX, 20); assert.equal(migrated.zoom, .7)
  const retained = restoreSchematicLayout({ ...migrated, visibleSystems: ids, connections: [] }, 'simplefoam', ids)
  assert.deepEqual(retained.connections, [])
})


test('changed fluid inputs flag both coupling results while a structural edit stays downstream', () => {
  const project = {
    plugins: [{ manifest: { id: 'coupling', icon: 'analysis', ports: [] } }],
    instances: [{ id: 'fluid', type_id: 'coupling' }, { id: 'solid', type_id: 'coupling' }],
    artifacts: [],
  }
  const source = { port: 'fluid:loads', input_current: true }
  const target = { port: 'solid:loads', input_current: true }
  const results = () => customSchematicSystems(project, {}, false, {}, {}, { source, target })
    .map(card => card.cells.find(cell => cell.label === 'Results').status.key)
  assert.deepEqual(results(), ['review', 'review'])
  target.input_current = false
  assert.deepEqual(results(), ['review', 'stale'])
  target.input_current = true
  source.input_current = false
  assert.deepEqual(results(), ['stale', 'stale'])
})
