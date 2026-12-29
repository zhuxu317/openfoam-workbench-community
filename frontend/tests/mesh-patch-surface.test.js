import { describe, it } from 'node:test'
import assert from 'node:assert/strict'
import { meshPatchSurface } from '../src/utils/meshPatchSurface.js'

function polydata(points, polygons) {
  return {
    getPoints: () => ({ getData: () => points }),
    getPolys: () => ({ getData: () => polygons }),
  }
}

describe('mesh patch surface overlay', () => {
  it('triangulates only the exact supplied boundary cells and preserves coordinates', () => {
    const surface = meshPatchSurface(polydata(
      Float64Array.from([0, 0, 0, 1, 0, 0, 1, 1, 0, 0, 1, 0]),
      Uint32Array.from([4, 0, 1, 2, 3]),
    ), 'floor')
    assert.equal(surface.name, 'floor')
    assert.equal(surface.triangleCount, 2)
    assert.deepEqual([...surface.positions], [0, 0, 0, 1, 0, 0, 1, 1, 0, 0, 1, 0])
    assert.deepEqual([...surface.indices], [0, 1, 2, 0, 2, 3])
  })

  it('rejects empty or malformed data instead of drawing a guessed location', () => {
    assert.equal(meshPatchSurface(null, 'floor'), null)
    assert.equal(meshPatchSurface(polydata(Float32Array.from([0, 0, 0]), Uint32Array.from([])), 'floor'), null)
    assert.equal(meshPatchSurface(polydata(Float32Array.from([0, 0, 0]), Uint32Array.from([3, 0, 1, 2])), 'floor'), null)
  })
})
