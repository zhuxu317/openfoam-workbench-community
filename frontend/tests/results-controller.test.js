import assert from 'node:assert/strict'
import { reactive } from 'vue'
import { test } from 'node:test'
import { useResultsController } from '../src/lib/resultsController.js'

test('results controller skips conversion without generated geometry', async () => {
  const workflow = reactive({ geometry: null })
  let requests = 0
  const controller = useResultsController({
    workflow,
    axios: { post: async () => { requests += 1 } },
    pickError: error => String(error),
  })
  await controller.convertVtk()
  assert.equal(requests, 0)
  assert.equal(controller.vtkBusy.value, false)
})

test('results controller requests VTK metadata and supports forced refresh', async () => {
  const workflow = reactive({ geometry: { case_path: '/cases/demo' } })
  const calls = []
  const controller = useResultsController({
    workflow,
    axios: {
      post: async (url, payload) => {
        calls.push([url, payload])
        return { data: { region: 'fluid', snapshots: [], fields_volume: [], series_url: '/results/demo.pvd' } }
      },
    },
    pickError: error => String(error),
  })
  await controller.convertVtk()
  await controller.convertVtk(true)
  assert.deepEqual(calls, [
    ['/api/results/vtk', { case_path: '/cases/demo', force: false }],
    ['/api/results/vtk', { case_path: '/cases/demo', force: true }],
  ])
  assert.equal(controller.vtkMeta.value.region, 'fluid')
  assert.equal(controller.vtkError.value, '')
  assert.equal(controller.vtkBusy.value, false)
})
