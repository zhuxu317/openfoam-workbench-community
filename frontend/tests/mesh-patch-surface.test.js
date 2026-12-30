import { describe, it } from 'node:test'
import assert from 'node:assert/strict'
import { combinePatchSurfaces, declaredPatchSurface, meshPatchSurface } from '../src/utils/meshPatchSurface.js'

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

describe('regional surface overlay', () => {
  const air = { id: 'air/walls', region: 'air', source_face_count: 1 }
  const metal = { id: 'metal/walls', region: 'metal', source_face_count: 1 }
  const review = {
    blocks: [
      {region:'air', min:[-2, -1, 0], max:[4, 5, 6]},
      {region:'metal', min:[0, 0, -1], max:[1, 1, 0]},
    ],
    block_sides: { 'air/walls': [[0, 0, 0]], 'metal/walls': [[1, 2, 1]] },
  }

  it('keeps parallel names separate and rebases the second set of triangles on multi-select', () => {
    const a = declaredPatchSurface(review, air), b = declaredPatchSurface(review, metal)
    assert.deepEqual([...a.positions], [-2,-1,0, -2,5,0, -2,5,6, -2,-1,6])
    assert.deepEqual([...b.positions], [0,0,0, 1,0,0, 1,1,0, 0,1,0])
    const both = combinePatchSurfaces([a,b], 'plan')
    assert.equal(both.name, 'air/walls|metal/walls')
    assert.equal(both.source, 'plan')
    assert.equal(both.triangleCount, 4)
    assert.deepEqual([...both.indices], [0,2,1,0,3,2,4,5,6,4,6,7])
  })

  it('never paints a partial selection or guesses a side with conflicting evidence', () => {
    for (const change of [{issues:['face_coverage']}, {block_sides:{}}, {blocks:[]},
      {block_sides:{'air/walls':[[1,0,0]]}}, {block_sides:{'air/walls':[[0,3,0]]}}]) {
      assert.equal(declaredPatchSurface({...review,...change}, air), null)
    }
    assert.equal(declaredPatchSurface(review, {...metal, source_face_count:2}), null)
    assert.equal(combinePatchSurfaces([declaredPatchSurface(review, air), null], 'mesh'), null)
  })
})
