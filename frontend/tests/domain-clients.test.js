import assert from 'node:assert/strict'
import { test } from 'node:test'
import { createVisionClient } from '../src/lib/visionClient.js'
import { createBenchmarkClient } from '../src/lib/benchmarkClient.js'
import { createPaperClient } from '../src/lib/paperClient.js'
import { createSuppressionClient } from '../src/lib/suppressionClient.js'
import { createWorkbenchClient } from '../src/lib/workbenchClient.js'
import { createMonitorClient } from '../src/lib/monitorClient.js'
import { createSolverClient } from '../src/lib/solverClient.js'
import { createInitialClient } from '../src/lib/initialClient.js'

function fakeHttp() {
  const calls = []
  return {
    calls,
    get(url, config) {
      calls.push({ method: 'get', url, config })
      return { data: {} }
    },
    post(url, payload, config) {
      calls.push({ method: 'post', url, payload, config })
      return { data: {} }
    },
  }
}

test('vision client keeps labeling cancellation and long-running request policy together', () => {
  const http = fakeHttp()
  const client = createVisionClient(http)
  client.autoLabel({ case_path: '/cases/demo' }, { signal: 'abort', headers: { 'X-Test': '1' } })
  client.cancelAutoLabel('/cases/demo')
  assert.deepEqual(http.calls, [
    {
      method: 'post',
      url: '/api/vision/auto-label',
      payload: { case_path: '/cases/demo' },
      config: { timeout: 720_000, signal: 'abort', headers: { 'X-Test': '1' } },
    },
    {
      method: 'post',
      url: '/api/vision/cancel_auto_label',
      payload: null,
      config: { params: { case_path: '/cases/demo' }, timeout: 5_000 },
    },
  ])
})

test('benchmark client exposes registry and import endpoints', () => {
  const http = fakeHttp()
  const client = createBenchmarkClient(http)
  client.list()
  client.import({ case_path: '/cases/demo', benchmark_id: 'rack' })
  assert.deepEqual(http.calls.map(call => call.url), [
    '/api/case/benchmark-seeds',
    '/api/case/benchmark-seed/import',
  ])
})

test('paper client preserves case query and operation timeout boundaries', () => {
  const http = fakeHttp()
  const client = createPaperClient(http)
  client.validationProfiles()
  client.prepareQuantitativeProfile({ case_path: '/cases/demo' })
  client.compare({ case_path: '/cases/demo' })
  client.specification('/cases/demo', { headers: { 'X-Test': '1' } })
  client.extract({ case_path: '/cases/demo' })
  assert.deepEqual(http.calls.map(call => call.url), [
    '/api/paper/validation-profiles',
    '/api/paper/prepare-quantitative-profile',
    '/api/paper/compare',
    '/api/paper/specification',
    '/api/paper/extract',
  ])
  assert.deepEqual(http.calls[3].config, {
    headers: { 'X-Test': '1' },
    params: { case_path: '/cases/demo' },
  })
  assert.equal(http.calls[4].config.timeout, 480_000)
})

test('suppression client centralizes case-scoped readiness and preparation calls', () => {
  const http = fakeHttp()
  const client = createSuppressionClient(http)
  client.capabilities('/cases/demo')
  client.prepareSurfaceFilm({ case_path: '/cases/demo' })
  client.predictRti({ samples: [] })
  assert.deepEqual(http.calls.map(call => call.url), [
    '/api/solver/suppression/capabilities',
    '/api/solver/suppression/surface-film/prepare',
    '/api/solver/suppression/rti-predict',
  ])
  assert.deepEqual(http.calls[0].config.params, { case_path: '/cases/demo' })
  assert.equal(http.calls[1].config.timeout, 480_000)
})


test('Workbench client keeps bridge observations and health checks explicit', () => {
  const http = fakeHttp()
  const client = createWorkbenchClient(http)
  client.binding('/cases/demo', { headers: { 'X-Workbench-UI': '1' } })
  client.execute({ action: { kind: 'save_case_configuration' } })
  client.caseById('case-1')
  client.editor('/cases/demo', { headers: { 'X-Workbench-UI': '1' } })
  client.health()
  client.bridgeInfo()
  assert.deepEqual(http.calls.map(call => call.url), [
    '/api/codex-bridge/binding',
    '/api/codex-bridge/execute',
    '/api/codex-bridge/cases/case-1',
    '/api/codex-bridge/editor',
    '/api/health',
    '/api/codex-bridge/info',
  ])
  assert.deepEqual(http.calls[0].config, {
    headers: { 'X-Workbench-UI': '1' },
    params: { case_path: '/cases/demo' },
  })
})

test('Monitor client isolates validation collection from component state', () => {
  const http = fakeHttp()
  const client = createMonitorClient(http)
  client.collect({ case_path: '/cases/demo' })
  assert.deepEqual(http.calls[0], {
    method: 'post',
    url: '/api/monitor/collect',
    payload: { case_path: '/cases/demo' },
    config: {},
  })
})


test('Solver client owns source catalog and field editor endpoints', () => {
  const http = fakeHttp()
  const client = createSolverClient(http)
  const payload = { case_path: '/cases/demo', context: 'bc:inlet' }
  client.navigation('/cases/demo')
  client.physicsModels()
  client.sourceFields(payload)
  client.sourceCatalog(payload)
  client.sourceFileRead({ ...payload, relative_path: '0/U' })
  client.sourceFileWrite({ ...payload, relative_path: '0/U', content: 'x', revision: 'r1' })
  assert.deepEqual(http.calls.map(call => call.url), [
    '/api/solver/navigation',
    '/api/solver/physics-models',
    '/api/solver/source/fields',
    '/api/solver/source/catalog',
    '/api/solver/source/file/read',
    '/api/solver/source/file/write',
  ])
  assert.equal(http.calls[5].config.timeout, 30_000)
})


test('Initial client keeps solver default discovery at the API boundary', () => {
  const http = fakeHttp()
  const client = createInitialClient(http)
  client.defaults('pimpleFoam', { headers: { 'X-Test': '1' } })
  assert.deepEqual(http.calls[0], {
    method: 'get',
    url: '/api/initial/defaults',
    config: { headers: { 'X-Test': '1' }, params: { solver: 'pimpleFoam' } },
  })
})
