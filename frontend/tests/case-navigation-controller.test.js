import assert from 'node:assert/strict'
import { effectScope, ref } from 'vue'
import { test } from 'node:test'
import { useCaseNavigation } from '../src/lib/caseNavigationController.js'

test('case navigation normalizes server nodes and clears on an empty Case path', async () => {
  const activePath = ref('/cases/demo')
  const calls = []
  const api = {
    get: async (url, config) => {
      calls.push({ url, config })
      return { data: { schemaVersion: 1, nodes: [{ id: 'geometry' }] } }
    },
  }
  const scope = effectScope()
  let controller
  scope.run(() => {
    controller = useCaseNavigation({ api, casePath: () => activePath.value })
  })
  await new Promise(resolve => setTimeout(resolve, 0))
  assert.deepEqual(controller.navigation.value.nodes, [{ id: 'geometry' }])
  assert.equal(calls[0].config.params.case_path, '/cases/demo')
  activePath.value = ''
  await new Promise(resolve => setTimeout(resolve, 0))
  assert.equal(controller.navigation.value, null)
  scope.stop()
})

test('a slower response from a previous Case cannot overwrite the current registry', async () => {
  const activePath = ref('/cases/first')
  const pending = []
  const api = {
    get: (url, config) => new Promise(resolve => pending.push({ path: config.params.case_path, resolve })),
  }
  const scope = effectScope()
  let controller
  scope.run(() => {
    controller = useCaseNavigation({ api, casePath: () => activePath.value })
  })
  await new Promise(resolve => setTimeout(resolve, 0))
  activePath.value = '/cases/second'
  await new Promise(resolve => setTimeout(resolve, 0))
  pending.find(item => item.path === '/cases/second').resolve({
    data: { nodes: [{ id: 'second' }] },
  })
  await new Promise(resolve => setTimeout(resolve, 0))
  pending.find(item => item.path === '/cases/first').resolve({
    data: { nodes: [{ id: 'first' }] },
  })
  await new Promise(resolve => setTimeout(resolve, 0))
  assert.deepEqual(controller.navigation.value.nodes, [{ id: 'second' }])
  scope.stop()
})