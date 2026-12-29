import assert from 'node:assert/strict'
import { reactive } from 'vue'
import { test } from 'node:test'
import { useMonitorController } from '../src/lib/monitorController.js'

function makeController() {
  const workflow = reactive({
    geometry: { case_path: '/cases/demo' },
    monitors: {
      cross_sections: [],
      patch_monitors: [],
      volume_monitors: [],
      cloud_monitors: [],
      derived_fields: [],
      probes: [],
      iso_surfaces: [],
    },
  })
  const emitted = []
  const calls = []
  const axios = {
    post: async (url, payload, options) => {
      calls.push({ url, payload, options })
      if (url.endsWith('/probes/validate')) {
        return { data: {
          all_valid: true,
          valid_count: payload.probes.length,
          invalid_count: 0,
          probes: payload.probes.map(probe => ({ name: probe.name, nearest_cell: { position: [1, 2, 3] } })),
        } }
      }
      if (url.endsWith('/monitor/apply')) {
        return { data: { n_cross_sections: 1, n_patch_monitors: 0, n_volume_monitors: 0, n_cloud_monitors: 0, n_probes: 1 } }
      }
      return { data: { datasets: [{ name: 'T_probe', rows: 2 }] } }
    },
  }
  const controller = useMonitorController({
    workflow,
    emit: (...args) => emitted.push(args),
    axios,
    pickError: error => String(error?.message || error),
  })
  return { controller, workflow, emitted, calls }
}

test('monitor controller normalizes draft forms into workflow definitions', () => {
  const { controller, workflow, emitted } = makeController()
  controller.newXs.name = 'midplane'
  controller.newXs.origin = [0, 0, 1]
  controller.newXs.normal = [0, 0, 1]
  controller.newXs.fields = 'T U'
  controller.addXs()
  workflow.monitors = emitted.at(-1)[1].monitors
  assert.deepEqual(workflow.monitors.cross_sections[0], {
    name: 'midplane',
    origin: [0, 0, 1],
    normal: [0, 0, 1],
    fields: ['T', 'U'],
  })
  assert.equal(controller.newXs.name, '')

  controller.newVm.name = 'heat'
  controller.newVm.fields = 'Qdot T'
  controller.newVm.region_type = 'cellZone'
  controller.newVm.region_name = 'solid'
  controller.newVm.operation = 'weightedVolIntegrate'
  controller.newVm.weight_field = 'rho'
  controller.addVm()
  const volume = emitted.at(-1)[1].monitors.volume_monitors[0]
  assert.deepEqual(volume, {
    name: 'heat',
    operation: 'weightedVolIntegrate',
    fields: ['Qdot', 'T'],
    region_type: 'cellZone',
    region_name: 'solid',
    box_min: null,
    box_max: null,
    weight_field: 'rho',
    write_interval: 1,
  })
})

test('monitor controller validates probes and owns monitor service state', async () => {
  const { controller, workflow, emitted, calls } = makeController()
  controller.newProbe.name = 'T_probe'
  controller.newProbe.position = [0, 0, 0]
  controller.newProbe.fields = 'T'
  controller.addProbe()
  workflow.monitors = emitted.at(-1)[1].monitors

  await controller.validateProbeLocations()
  assert.equal(controller.probeValidation.value.all_valid, true)
  assert.equal(calls[0].url, '/api/monitor/probes/validate')
  assert.equal(calls[0].payload.case_path, '/cases/demo')

  await controller.applyMonitorsToCase()
  assert.match(controller.monitorsMessage.value, /Applied: 1 xs/)
  await controller.collectMonitorResults()
  assert.equal(controller.monitorResults.value.datasets[0].name, 'T_probe')
  assert.match(controller.monitorsMessage.value, /Collected 1 numeric monitor dataset/)
})
