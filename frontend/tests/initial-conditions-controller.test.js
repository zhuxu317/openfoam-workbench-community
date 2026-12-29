import assert from 'node:assert/strict'
import { reactive, ref } from 'vue'
import { test } from 'node:test'
import { useInitialConditionsController } from '../src/lib/initialConditionsController.js'

function makeController(overrides = {}) {
  const workflow = reactive({
    solverConfig: { application: 'pimpleFoam' },
    geometry: {
      domain: [4, 6, 8],
      stack: [2, 2, 3],
      params: {
        base_z: 0.4,
        preview_bounds: { min: [-1, -2, 0], max: [3, 4, 5] },
      },
    },
    initial: { uniform_defaults: [], regions: [] },
    ...overrides,
  })
  const emitted = []
  const initialClient = {
    defaults: async (...args) => {
      emitted.push(['initialClient', ...args])
      return { data: { uniform_defaults: [{ field: 'U', value: '(0 0 0)' }] } }
    },
  }
  const controller = useInitialConditionsController({
    workflow,
    emit: (...args) => emitted.push(args),
    initialClient,
    solidInitialTargetRegions: ref([{ value: 'solid0', label: 'Solid · solid0' }]),
  })
  return { controller, workflow, emitted }
}

test('loads solver defaults and updates the uniform field list', async () => {
  const { controller, emitted } = makeController()
  await controller.loadIcDefaults()
  assert.deepEqual(emitted[0], ['initialClient', 'pimpleFoam'])
  assert.deepEqual(emitted[1], ['update', {
    initial: { uniform_defaults: [{ field: 'U', value: '(0 0 0)' }], regions: [] },
  }])
  assert.equal(controller.icDefaultsBusy.value, false)
})

test('creates deterministic hotspot and custom-region presets', () => {
  const { controller, emitted } = makeController({
    initial: {
      uniform_defaults: [],
      regions: [{ name: 'numerical_hot_spot', target_region: 'region0' }],
    },
  })
  controller.icAddHotSpot()
  const hotspot = emitted.at(-1)[1].initial.regions[1]
  assert.equal(hotspot.name, 'numerical_hot_spot_2')
  assert.deepEqual(hotspot.sphere_center, [1, 1.85, 0.6])
  controller.icAddCustomRegion()
  const custom = emitted.at(-1)[1].initial.regions[1]
  assert.equal(custom.name, 'region_1')
  assert.deepEqual(custom.box_min, [1.7, 2.7, 3.7])
  assert.deepEqual(custom.box_max, [2.3, 3.3, 4.3])
})

test('adds solid preheat and updates nested field rows immutably', () => {
  const { controller, workflow, emitted } = makeController()
  controller.icAddSolidPreheat()
  workflow.initial = emitted.at(-1)[1].initial
  const preheat = workflow.initial.regions[0]
  assert.equal(preheat.target_region, 'solid0')
  assert.deepEqual(preheat.box_min, [0.7, 0.7, 0.05])
  assert.deepEqual(preheat.box_max, [1.3, 1.3, 0.65])
  controller.icAddRegionField(0)
  workflow.initial = emitted.at(-1)[1].initial
  assert.deepEqual(workflow.initial.regions[0].field_values, [
    { field: 'T', value: '450' },
    { field: '', value: '' },
  ])
  controller.icUpdateRegionField(0, 1, { field: 'rho', value: '1000' })
  assert.deepEqual(emitted.at(-1)[1].initial.regions[0].field_values[1], { field: 'rho', value: '1000' })
})
