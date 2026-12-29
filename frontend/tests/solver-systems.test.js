import assert from 'node:assert/strict'
import { test } from 'node:test'
import { customSchematicSystems } from '../src/utils/projectSchematic.js'
import { emptySystems, solverPlanSystem } from '../src/lib/customSystems.js'
import { migrationRequestText, solverWorkspace } from '../src/lib/solverSystems.js'
import { geometryAuthoring } from '../src/utils/geometryAuthoring.js'

test('solver plan exposes six stages without inheriting the Project owner results', () => {
  const project = emptySystems()
  project.plugins.push(solverPlanSystem())
  project.instances.push({ id: 'sys_solver', type_id: 'workbench.solver-plan', title: 'pimpleFoam', values: { application: 'pimpleFoam' } })
  const pending = customSchematicSystems(project)[0]
  assert.deepEqual(pending.cells.map(row => row.label), ['Plan','Geometry','Mesh','Setup','Solution','Results'])
  assert.ok(pending.cells.every(row => row.status.key === 'waiting'))
  const observed = { status: 'bound', case_path: '/cases/new-pimple', application: 'pimpleFoam', stages: { Geometry: { key:'complete' }, Results: { key:'waiting' } } }
  const bound = customSchematicSystems(project, {}, false, { sys_solver: observed })[0]
  assert.equal(bound.summary, '/cases/new-pimple')
  assert.equal(bound.cells.find(row => row.label === 'Results').status.key, 'waiting')
  assert.equal(solverWorkspace(observed, 'Mesh').targetCasePath, '/cases/new-pimple')
  assert.equal(solverWorkspace({status:'unavailable'}, 'Mesh'), null)
  assert.equal(solverWorkspace(observed, 'Files'), null)
})

test('migration request identifies the target and preserves unprovided physical conditions', () => {
  const text = migrationRequestText({ case_path:'/cases/fire', source_case_path:'/cases/flow', application:'fireFoam', version:'v2306', input_revision:'target-revision' }, { issues:[{message:'Missing temperature'}] })
  for (const part of ['/cases/fire','/cases/flow','target-revision','Missing temperature','缺失物理条件先询问用户','不启动网格或求解']) assert.ok(text.includes(part))
})

test('external geometry keeps CAD authoring even when a background blockMeshDict exists', () => {
  const navigation = { nodes:[{refs:[{path:'system/blockMeshDict',role:'geometry-source',status:'present'}]}] }
  assert.equal(geometryAuthoring({geometry:{params:{source:'external-cad'}}}, navigation).kind, 'external-cad')
  assert.equal(geometryAuthoring({geometry:{params:{source:'build123d'}}}, navigation).kind, 'external-cad')
  assert.equal(geometryAuthoring({}, navigation).path, 'system/blockMeshDict')
})

test('blockMesh authoring opens the declared regional dictionary rather than an unrelated background file', () => {
  const workflow = {geometry:{params:{source:'openfoam-blockmesh', source_file:'system/fluid/blockMeshDict'}}}
  const result = geometryAuthoring(workflow, {nodes:[{refs:[{path:'system/blockMeshDict',role:'geometry-source',status:'present'}]}]})
  assert.equal(result.label, 'blockMeshDict')
  assert.equal(result.request.initialPath, 'system/fluid/blockMeshDict')
  assert.equal(result.request.fileRefs[0].path, 'system/fluid/blockMeshDict')
})
