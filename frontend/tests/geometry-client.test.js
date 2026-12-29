import assert from 'node:assert/strict'
import { test } from 'node:test'
import { createGeometryClient } from '../src/lib/geometryClient.js'

test('geometry client centralizes OpenFOAM geometry endpoints and timeouts', () => {
  const calls = []
  const http = {
    post(url, payload, config) {
      calls.push({ url, payload, config })
      return { data: payload }
    },
  }
  const client = createGeometryClient(http)
  const dimensions = { case_path: '/cases/demo', values: { nx: 4 } }
  const preview = { case_path: '/cases/demo', force: false }
  const tutorial = { case_path: '/cases/demo', build_mesh: true }
  const parametric = { case_name: 'demo' }

  client.applyBlockMeshDimensions(dimensions)
  client.meshPreview(preview)
  client.applyTutorialGeometry(tutorial)
  client.generate(parametric)

  assert.deepEqual(calls.map(call => call.url), [
    '/api/blockmesh/dimensions',
    '/api/blockmesh/mesh-preview',
    '/api/geometry/tutorial/apply_geometry',
    '/api/geometry/generate',
  ])
  assert.deepEqual(calls.map(call => call.config.timeout), [
    120_000,
    300_000,
    600_000,
    600_000,
  ])
  assert.deepEqual(calls.map(call => call.payload), [
    dimensions,
    preview,
    tutorial,
    parametric,
  ])
})
