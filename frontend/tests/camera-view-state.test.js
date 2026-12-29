import assert from 'node:assert/strict'
import test from 'node:test'

import {
  axisCameraState,
  fitCameraState,
  geometryPreviewBounds,
  previewClippingRange,
  interpolateCameraState,
  orientationAxes,
  workflowGeometryBounds,
} from '../src/utils/cameraViewState.js'

test('draft modules without individual bounds retain the saved preview extent', () => {
  const bounds = { min: [-3, -2, 0], max: [3, 2, 8] }
  const geometry = { params: { modules: [{ name: 'box', primitives: [{}] }], preview_bounds: bounds } }
  const snapshot = JSON.stringify(geometry)
  assert.deepEqual(geometryPreviewBounds(geometry), bounds)
  assert.notEqual(geometryPreviewBounds(geometry).min, bounds.min)
  assert.equal(JSON.stringify(geometry), snapshot)
  geometry.params.modules.push({ name: 'partial', bbox_min: [0, 0, 0], bbox_max: [1, 1, 1] })
  assert.deepEqual(geometryPreviewBounds(geometry), bounds)
  delete geometry.params.preview_bounds
  geometry.params.domain_bounds = bounds
  assert.deepEqual(geometryPreviewBounds(geometry), bounds)
})

test('complete module bounds including planar faces win over saved bounds', () => {
  const bounds = geometryPreviewBounds({ params: { preview_bounds: { min: [-99, -99, -99], max: [99, 99, 99] } } }, [
    { bbox_min: [-2, 0, 1], bbox_max: [2, 3, 1] },
    { bbox_min: [-1, -2, 0], bbox_max: [1, 2, 2] },
  ])
  assert.deepEqual(bounds, { min: [-2, -2, 0], max: [2, 3, 2] })
  assert.deepEqual(geometryPreviewBounds(null), { min: [0, 0, 0], max: [1, 1, 1] })
})

test('preview clipping never derives a submicron near plane from zero or invalid draft bounds', () => {
  for (const bounds of [null, { min: [0, 0, 0], max: [0, 0, 0] },
    { min: [NaN, 0, 0], max: [1, 1, 1] }, { min: [-7.5, -5, 0], max: [7.5, 5, 8] }]) {
    const range = previewClippingRange(bounds, [20, -20, 18], [0, 0, 4])
    assert.ok(range.near > 0.1)
    assert.ok(range.far / range.near < 1000)
  }
})

test('preview clipping keeps distant geometry in range after panning and works at millimetre scale', () => {
  const range = previewClippingRange({ min: [-1, -1, -1], max: [1, 1, 1] }, [100, 100, 100], [99, 99, 99])
  assert.ok(range.far > Math.hypot(101, 101, 101))
  const small = previewClippingRange({ min: [0, 0, 0], max: [0.001, 0.001, 0.001] }, [0.003, -0.003, 0.003], [0, 0, 0])
  assert.ok(small.near < 0.001 && small.near > 0)
  assert.ok(small.far / small.near < 1000)
})

test('workflow bounds preserve real OpenFOAM world coordinates', () => {
  const bounds = workflowGeometryBounds({
    domain: [99, 99, 99],
    params: { domain_bounds: { min: [-4, 2, -1], max: [6, 10, 7] } },
  })
  assert.deepEqual(bounds, { min: [-4, 2, -1], max: [6, 10, 7] })
})

test('blockMesh-derived bounds are preferred over origin-based domain fallback', () => {
  const bounds = workflowGeometryBounds({
    bounds: { min: [-0.0206, -0.0254, -0.0005], max: [0.29, 0.0254, 0.0005] },
    domain: [0.3106, 0.0508, 0.001],
    params: { source: 'openfoam-blockmesh' },
  })
  assert.deepEqual(bounds, { min: [-0.0206, -0.0254, -0.0005], max: [0.29, 0.0254, 0.0005] })
})

test('fit camera targets case bounds without sharing renderer-specific clipping planes', () => {
  const state = fitCameraState({ min: [-4, 2, -1], max: [6, 10, 7] }, 1.6)
  assert.deepEqual(state.focalPoint, [1, 6, 3])
  assert.equal(state.parallelProjection, false)
  assert.equal('clippingRange' in state, false)
})

test('six axis views preserve target, distance and projection', () => {
  const base = fitCameraState({ min: [0, 0, 0], max: [4, 3, 2] })
  const distance = Math.hypot(...base.position.map((value, index) => value - base.focalPoint[index]))
  const expected = {
    '+X': [1, 0, 0], '-X': [-1, 0, 0],
    '+Y': [0, 1, 0], '-Y': [0, -1, 0],
    '+Z': [0, 0, 1], '-Z': [0, 0, -1],
  }
  for (const [axis, direction] of Object.entries(expected)) {
    const state = axisCameraState(base, axis)
    assert.deepEqual(state.focalPoint, base.focalPoint)
    assert.equal(state.parallelProjection, base.parallelProjection)
    const delta = state.position.map((value, index) => (value - state.focalPoint[index]) / distance)
    delta.forEach((value, index) => assert.ok(Math.abs(value - direction[index]) < 1e-10))
  }
})

test('camera interpolation and gizmo axes remain finite', () => {
  const base = fitCameraState({ min: [0, 0, 0], max: [4, 3, 2] })
  const top = axisCameraState(base, '+Z')
  const halfway = interpolateCameraState(base, top, 0.5)
  assert.ok(halfway.position.every(Number.isFinite))
  assert.equal(orientationAxes(halfway).length, 3)
  assert.ok(orientationAxes(halfway).every(axis => Number.isFinite(axis.x) && Number.isFinite(axis.y)))
})
