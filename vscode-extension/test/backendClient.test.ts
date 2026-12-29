import assert from 'node:assert/strict'
import { gunzipSync } from 'node:zlib'
import test from 'node:test'

import { encodeJsonForWebview } from '../src/backendClient'


test('large geometry JSON is compressed before crossing the Webview bridge', async () => {
  const payload = {
    patches: [{
      name: 'large-patch',
      vertices: Array.from({ length: 120_000 }, (_, index) => index * 0.001),
      indices: Array.from({ length: 120_000 }, (_, index) => index),
    }],
  }
  const encoded = await encodeJsonForWebview(payload)

  assert.equal(encoded.encoding, 'gzip-base64-json')
  assert.deepEqual(
    JSON.parse(gunzipSync(Buffer.from(String(encoded.data), 'base64')).toString('utf8')),
    payload,
  )
})


test('small API JSON stays structured', async () => {
  const payload = {
    status: 'ok',
    patches: ['inlet', 'outlet'],
    stl_url: '/results/static/demo/.prepfoam/geometry/Fuel.stl',
  }
  assert.deepEqual(await encodeJsonForWebview(payload), { data: payload, encoding: 'json' })
})
