import assert from 'node:assert/strict'
import { reactive, ref } from 'vue'
import { test } from 'node:test'
import { useMaterialController } from '../src/lib/materialController.js'

function makeController() {
  const workflow = reactive({
    geometry: { case_path: '/cases/demo', patches: ['inlet'] },
    materials: { assignments: [], library_schema: 4 },
  })
  const openScadModules = ref([{ name: 'rack' }])
  const emitted = []
  const calls = []
  const library = [
    {
      id: 'steel',
      name: 'Steel',
      target_hints: ['rack'],
      default_region: 'solidRack',
      thermal: { rho: 7800, cp: 500, kappa: 45 },
    },
    {
      id: 'pmma',
      name: 'PMMA',
      target_hints: ['acrylic'],
      default_region: 'solidPmma',
      thermal: { rho: 1114, cp: 1462, kappa: 0.135 },
      pyrolysis: {
        default_thickness: 0.0234,
        default_layers: 8,
        gas_species: 'CH4',
        reaction_equation: 'PMMA -> gas',
      },
    },
  ]
  const axios = {
    get: async url => {
      calls.push(['get', url])
      return { data: { materials: library } }
    },
    post: async (url, payload, options) => {
      calls.push(['post', url, payload, options])
      if (url.endsWith('/materials/apply')) {
        return { data: { assignments: payload.assignments, warnings: [] } }
      }
      return { data: { assignments: payload.assignments, regions: ['solidRack'] } }
    },
  }
  const controller = useMaterialController({
    workflow,
    emit: (...args) => emitted.push(args),
    axios,
    pickError: error => String(error?.message || error),
    openScadModules,
  })
  return { controller, workflow, emitted, calls }
}

test('material controller loads library and derives assignment defaults', async () => {
  const { controller, workflow, emitted, calls } = makeController()
  await controller.loadMaterialLibrary()
  assert.equal(calls[0][0], 'get')
  assert.deepEqual(controller.materialTargets.value, ['rack'])
  assert.equal(controller.suggestMaterial('rack'), 'steel')
  assert.equal(controller.suggestRegion('rack'), 'solidRack')

  controller.addMaterialAssignment()
  const assignment = emitted.at(-1)[1].materials.assignments[0]
  assert.equal(assignment.target, 'rack')
  assert.equal(assignment.material_id, 'steel')
  assert.equal(assignment.region, 'solidRack')
  workflow.materials = emitted.at(-1)[1].materials
  assert.equal(controller.materialLibrary.value.length, 2)
})

test('material controller applies and builds assignments through service boundary', async () => {
  const { controller, workflow, emitted, calls } = makeController()
  await controller.loadMaterialLibrary()
  controller.addMaterialAssignment()
  workflow.materials = emitted.at(-1)[1].materials
  controller.updateMaterialAssignment(0, { thickness: 0.02 })
  workflow.materials = emitted.at(-1)[1].materials
  await controller.applyMaterialAssignments()
  assert.equal(calls.at(-1)[1], '/api/materials/apply')
  assert.equal(controller.materialsMessage.value, 'Material assignments saved; all referenced solid regions are present.')
  await controller.buildMaterialRegions()
  assert.equal(calls.at(-1)[1], '/api/materials/build-regions')
  assert.match(controller.materialsMessage.value, /Built\/applied 1 solid region/)
})
