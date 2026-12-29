import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  aggregateSectionStatus,
  REGISTRY_RESULT_SECTION_IDS,
  REGISTRY_ROOT_SECTION_IDS,
  registryChildrenFor,
  registryNodesFor,
  registryPhysicsFor,
  registrySectionsFor,
  statusHelpTarget,
  numericsEntriesFor,
} from '../src/utils/treeNavigationModel.js'

test('regional numerics open the actual source without fabricating missing root dictionaries', () => {
  const entries = numericsEntriesFor([{ id: 'numerics', refs: [
    { path: 'system/controlDict', status: 'present' },
    { path: 'system/air/fvSolution', status: 'present' },
    { path: 'system/metal/fvSchemes', status: 'missing' },
  ] }])
  assert.deepEqual(entries.map(row => [row.label, row.context, row.regional]), [
    ['controlDict', 'solver_controlDict', false], ['air / fvSolution', 'solver_solution', true], ['metal / fvSchemes', 'solver_schemes', true],
  ])
  assert.deepEqual(numericsEntriesFor([]).map(row => row.path), ['system/controlDict', 'system/fvSchemes', 'system/fvSolution'])
})

test('section symbols aggregate applicable issues without certifying file presence', () => {
  assert.equal(aggregateSectionStatus([{ status: 'present' }]).key, 'review')
  assert.equal(aggregateSectionStatus([{ status: 'missing', enabled: false }, { status: 'missing', optional: true }]).key, 'review')
  assert.equal(aggregateSectionStatus([{ status: 'present' }], { checked: true }).key, 'complete')
  assert.equal(aggregateSectionStatus([], { pending: true }).key, 'stale')
  assert.equal(aggregateSectionStatus([], { running: true }).key, 'running')
  const missing = aggregateSectionStatus([{ id: 'physics', children: [{ label: 'Required temperature', status: 'missing' }] }])
  assert.equal(missing.key, 'warning')
  assert.match(missing.detail, /Required temperature/)
  assert.equal(aggregateSectionStatus([{ status: 'missing' }, { status: 'invalid' }], { checked: true }).key, 'conflict')
})

test('status help keeps compatibility unknowns and action prerequisites distinct',()=>{
  const status=aggregateSectionStatus([{path:'constant/customModel',status:'unsupported'}],{checked:true})
  assert.equal(status.key,'review');assert.match(status.summary,/compatibility/)
  const target=statusHelpTarget('mesh','Mesh',status,{disabled:true,busy:false,reason:'Save the current draft.'},['solverConfig'],'draft-2')
  assert.equal(target.id,'status:mesh:generate');assert.equal(target.details.action.reason,'Save the current draft.')
  assert.equal(target.details.draft_token,'draft-2')
  assert.equal(statusHelpTarget('regions_interfaces','Regions',status).kind,'parameter')
})

test('registry fallback creates the navigable Case sections and resolved Physics children', () => {
  const workflow = {
    physics: { enabledModels: ['transport.newtonian', 'turbulence.kOmegaSST'] },
  }
  const nodes = registryNodesFor(null, workflow)
  assert.ok(nodes.some(node => node.id === 'geometry'))
  assert.deepEqual(
    registryChildrenFor(nodes, 'physics').map(node => node.relatedModelId),
    ['transport.newtonian', 'turbulence.kOmegaSST'],
  )
})

test('partial registries retain a Numerics owner without inventing file evidence', () => {
  const server = {nodes:[{id:'mesh',refs:[],children:[]}]}
  const before = JSON.stringify(server)
  const nodes = registryNodesFor(server)
  const numerics = registrySectionsFor(nodes,REGISTRY_ROOT_SECTION_IDS).find(node=>node.id==='numerics')
  assert.equal(numerics.label,'Numerics')
  assert.deepEqual(numerics.refs,[])
  assert.equal(aggregateSectionStatus([numerics]).key,'review')
  assert.equal(JSON.stringify(server),before)
})

test('OpenFOAM controls share one owner while internal records stay out of navigation', () => {
  const server = { nodes: [
    { id: 'numerics', refs: [{ path: 'system/controlDict', status: 'present' }] },
    { id: 'stopping_criteria', refs: [{ path: 'system/controlDict', status: 'present' }, { path: 'system/fvSolution', status: 'missing' }] },
    { id: 'automation', refs: [{ path: '.prepfoam_sources.json', status: 'missing' }] },
    { id: 'validation', refs: [{ path: 'log.checkMesh', status: 'generated' }] },
    { id: 'tools_provenance', refs: [{ path: '.viscfd_metadata.json', status: 'generated' }] },
    { id: 'workbench_records', refs: [{ path: '.prepfoam', status: 'generated' }] },
  ] }
  const before = JSON.stringify(server)
  const nodes = registryNodesFor(server)
  assert.deepEqual(registrySectionsFor(nodes, REGISTRY_ROOT_SECTION_IDS).map(node => node.id), ['numerics'])
  const numerics = nodes.find(node => node.id === 'numerics')
  assert.deepEqual(numerics.refs.map(ref => ref.path), ['system/controlDict', 'system/fvSolution'])
  assert.match(numerics.description, /residualControl.*fvSolution/)
  assert.equal(nodes.some(node => ['automation', 'validation', 'tools_provenance', 'workbench_records'].includes(node.id)), false)
  assert.equal(JSON.stringify(server), before)
})

test('registry nodes normalize server refs while preserving status and editability', () => {
  const nodes = registryNodesFor({
    nodes: [
      {
        id: 'physics',
        children: [{
          id: 'physics_transport',
          relatedModelId: 'transport.newtonian',
          status: 'generated',
          refs: [{ path: 'constant/transportProperties', status: 'generated', editable: true }],
        }],
      },
      { id: 'scenes', refs: [{ path: 'post/scene.vtk', status: 'missing', editable: true }] },
    ],
  }, {
    physics: { enabledModels: ['transport.newtonian'] },
  })
  const physicsChild = registryChildrenFor(nodes, 'physics')[0]
  assert.equal(physicsChild.refs[0].status, 'generated')
  assert.equal(physicsChild.refs[0].editable, true)
  assert.equal(registryChildrenFor(nodes, 'scenes')[0], undefined)
  assert.deepEqual(registrySectionsFor(nodes, REGISTRY_RESULT_SECTION_IDS).map(node => node.id), ['scenes'])
})

test('Physics merge prefers server status and refs but retains local model identity', () => {
  const nodes = registryNodesFor({
    nodes: [{
      id: 'physics',
      children: [{
        relatedModelId: 'transport.newtonian',
        modelLabel: 'Server label',
        status: 'present',
        refs: [{ path: 'constant/transportProperties', status: 'present', editable: true }],
      }],
    }],
  }, {
    physics: { enabledModels: ['transport.newtonian'] },
  })
  const [physics] = registryPhysicsFor(nodes, { physics: { enabledModels: ['transport.newtonian'] } })
  assert.equal(physics.modelId, 'transport.newtonian')
  assert.equal(physics.status, 'present')
  assert.equal(physics.modelLabel, 'Server label')
  assert.equal(physics.refs[0].path, 'constant/transportProperties')
  assert.ok(REGISTRY_ROOT_SECTION_IDS.includes('numerics'))
})
