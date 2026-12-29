import test from 'node:test'
import assert from 'node:assert/strict'
import { buildNavigationFallback, doubleClickRequest, normalizeFileRef, semanticTarget } from '../src/utils/caseNavigation.js'
import { resolvePhysicsNodes } from '../src/utils/openfoamWorkflowRegistry.js'

test('fallback preserves registry order and resolved physics children', () => {
  const nodes = buildNavigationFallback({ resolvedPhysicsContext: { effectiveModels: ['turbulence.kOmegaSST', 'radiation.fvDOM'] } })
  assert.deepEqual(nodes.slice(0, 4).map(node => node.id), ['geometry', 'mesh', 'physics', 'regions_interfaces'])
  assert.deepEqual(nodes[2].children.map(node => node.relatedModelId), ['turbulence.kOmegaSST', 'radiation.fvDOM'])
})

test('file refs normalize status and make missing files read-only', () => {
  const ref = normalizeFileRef({ relative_path: 'system/fvSchemes', status: 'missing', editable: true })
  assert.equal(ref.path, 'system/fvSchemes')
  assert.equal(ref.editable, false)
})

test('double click routes semantic terms to properties and source refs', () => {
  const node = { id: 'physics:radiation.fvDOM', label: 'Radiation', semanticKey: 'radiation.fvDOM', context: 'solver_physics', refs: [{ path: 'constant/radiationProperties', status: 'present', editable: true }] }
  assert.equal(semanticTarget(node), 'solver_physics')
  assert.equal(doubleClickRequest(node).initialPath, 'constant/radiationProperties')
})

test('semantic registry sections resolve to native Properties owners', () => {
  assert.equal(semanticTarget({ semanticKey: 'regions' }), 'regions_interfaces')
  assert.equal(semanticTarget({ semanticKey: 'mesh-quality' }), 'mesh_quality')
  assert.equal(semanticTarget({ semanticKey: 'mesh-controls' }), 'mesh_controls')
  assert.equal(semanticTarget({ semanticKey: 'mesh-method' }), 'mesh_method')
  assert.equal(semanticTarget({ semanticKey: 'mesh-validation' }), 'mesh_validation')
  assert.equal(semanticTarget({ semanticKey: 'numerics' }), 'solver_controlDict')
  assert.equal(semanticTarget({ id: 'solver_run' }), 'run_execution')
  assert.equal(semanticTarget({ propertyNode: 'solver_run' }), 'run_execution')
  assert.equal(semanticTarget({ semanticKey: 'boundary_conditions' }), 'bc_overview')
})

test('normalized physics nodes expose display labels and stable file refs', () => {
  const nodes = resolvePhysicsNodes({ resolvedPhysicsContext: { effectiveModels: ['transport.newtonian', 'turbulence.kOmegaSST'] } })
  assert.deepEqual(nodes.map(node => node.label), ['Newtonian transport', 'k-ω SST turbulence'])
  assert.deepEqual(nodes.map(node => node.modelLabel), ['Newtonian transport', 'k-ω SST turbulence'])
  assert.deepEqual(nodes.map(node => node.propertyNode), ['physics_flow', 'physics_turbulence'])
  assert.equal(semanticTarget(nodes[0]), 'physics_flow')
  assert.equal(doubleClickRequest({
    ...nodes[0],
    refs: nodes[0].fileRefs.map(ref => ({ ...ref, status: 'present' })),
  }).initialPath, 'constant/transportProperties')
  assert.equal(nodes[0].modelId, 'transport.newtonian')
  assert.ok(nodes[0].fileRefs.some(ref => ref.path === '0/U'))
  assert.ok(nodes[1].fileRefs.some(ref => ref.path === '0/k'))
})

test('known saved box intent projects physics without inventing prepared native evidence', () => {
  const workflow = { configurationDraft: { editor_origin: 'manual_box_v1', solver_profile: 'buoyantPimpleFoam-v2206',
    parameters: { turbulence_model: { value: 'laminar' } } } }
  const nodes = resolvePhysicsNodes(workflow)
  assert.deepEqual(nodes.map(node => node.modelId), ['transport.newtonian', 'turbulence.laminar', 'thermo.heRhoThermo', 'buoyancy.gravity'])
  assert.equal(nodes.every(node => node.fileRefs.every(ref => ref.status === 'missing')), true)
  assert.equal(nodes[0].fileRefs[0].path, 'constant/thermophysicalProperties')
  workflow.physics = { enabledModels: ['custom.myModel'] }
  assert.deepEqual(resolvePhysicsNodes(workflow).map(node => node.modelId), ['custom.myModel'])
  workflow.physics.enabledModels = []
  workflow.configurationDraft.solver_selection = { modelIds: [] }
  assert.deepEqual(resolvePhysicsNodes(workflow), [])
})
