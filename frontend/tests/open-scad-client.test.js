import assert from 'node:assert/strict'
import { test } from 'node:test'
import { createOpenScadClient } from '../src/lib/openScadClient.js'

test('OpenSCAD client centralizes geometry and mesh job endpoints', () => {
  const calls = []
  const http = {
    post(url, payload, config) {
      calls.push({ method: 'post', url, payload, config })
      return { data: payload }
    },
    get(url, config) {
      calls.push({ method: 'get', url, config })
      return { data: {} }
    },
  }
  const client = createOpenScadClient(http)
  client.meshStatus('job-1')
  client.meshLog('job-1')
  client.applyParameters({ case_name: 'demo' })
  client.parameterize({ case_name: 'demo' })
  client.previewStl({ case_name: 'demo' })
  client.startMesh({ case_name: 'demo' })
  client.harnesses()
  client.selectHarness({ case_name: 'demo' })
  client.devicePresets()

  assert.deepEqual(calls.map(call => call.url), [
    '/api/openscad/mesh/status/job-1',
    '/api/openscad/mesh/log/job-1',
    '/api/openscad/parameters',
    '/api/openscad/parameterize',
    '/api/openscad/preview_stl',
    '/api/openscad/mesh/start',
    '/api/openscad/harnesses',
    '/api/openscad/harness/select',
    '/api/openscad/device-presets',
  ])
  assert.deepEqual(calls.slice(0, 6).map(call => call.config.timeout), [
    10_000, 10_000, 60_000, 300_000, 300_000, 30_000,
  ])
  assert.deepEqual(calls.slice(6).map(call => call.config), [{}, {}, {}])
})

test('OpenSCAD client allows per-request config overrides', () => {
  const calls = []
  const http = {
    post(url, payload, config) {
      calls.push({ method: 'post', url, config })
      return { data: payload }
    },
    get(url, config) {
      calls.push({ method: 'get', url, config })
      return { data: {} }
    },
  }
  const client = createOpenScadClient(http)
  client.meshStatus('job-2', { timeout: 1_000, signal: 'abort' })
  client.parameterize({ case_name: 'demo' }, { timeout: 2_000, headers: { 'X-Test': '1' } })

  assert.deepEqual(calls, [
    {
      method: 'get',
      url: '/api/openscad/mesh/status/job-2',
      config: { timeout: 1_000, signal: 'abort' },
    },
    {
      method: 'post',
      url: '/api/openscad/parameterize',
      config: { timeout: 2_000, headers: { 'X-Test': '1' } },
    },
  ])
})
