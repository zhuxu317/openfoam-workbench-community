import assert from 'node:assert/strict'
import test from 'node:test'

import { normalizeGeometryClip, pointPassesGeometryClip } from '../src/utils/geometryClipping.js'

test('section clipping normalizes axes and keeps the requested half-space', () => {
  assert.deepEqual(normalizeGeometryClip({ enabled: true, axis: 'Y', keep: 'positive', position: 3.5 }), {
    enabled: true, axis: 'y', axisIndex: 1, keep: 'positive', position: 3.5,
  })
  assert.equal(pointPassesGeometryClip([1, 4, 2], { enabled: true, axis: 'y', keep: 'positive', position: 3.5 }), true)
  assert.equal(pointPassesGeometryClip([1, 3, 2], { enabled: true, axis: 'y', keep: 'positive', position: 3.5 }), false)
  assert.equal(pointPassesGeometryClip([1, 3, 2], { enabled: true, axis: 'y', keep: 'negative', position: 3.5 }), true)
})

test('disabled and malformed section definitions cannot hide valid points', () => {
  assert.equal(pointPassesGeometryClip([1, 2, 3], { enabled: false, axis: 'z', position: 1 }), true)
  assert.equal(normalizeGeometryClip({ enabled: true, axis: 'diagonal', position: 1 }).enabled, false)
  assert.equal(normalizeGeometryClip({ enabled: true, axis: 'x', position: 'unknown' }).enabled, false)
})
