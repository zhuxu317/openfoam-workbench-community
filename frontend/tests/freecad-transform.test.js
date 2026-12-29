import assert from 'node:assert/strict'
import test from 'node:test'

import {
  aabbCollisionDecision,
  axisAngleFromQuaternion,
  boundsCenter,
  canonicalTransform,
  composeWorldTransforms,
  quaternionFromAxisAngle,
  steppedBodyTransform,
  transformBoundsBetween,
  transformPoint,
  transformFromEditor,
} from '../src/utils/freecadTransform.js'


test('legacy translation normalizes to an identity rotation', () => {
  assert.deepEqual(canonicalTransform({ translation_m: [1, 2, 3] }), {
    schema_version: 1,
    translation_m: [1, 2, 3],
    quaternion_xyzw: [0, 0, 0, 1],
    center_m: [0, 0, 0],
  })
})


test('axis-angle editor values normalize to a unit quaternion', () => {
  const transform = transformFromEditor({
    translation_m: [0.5, 0, 0],
    rotation_axis: [0, 0, 2],
    rotation_angle_deg: 90,
    rotation_center_m: [1, 1, 0],
  })
  assert.ok(Math.abs(transform.quaternion_xyzw[2] - Math.SQRT1_2) < 1e-12)
  assert.ok(Math.abs(transform.quaternion_xyzw[3] - Math.SQRT1_2) < 1e-12)
  assert.deepEqual(transform.center_m, [1, 1, 0])
  const point = transformPoint(transform, [2, 1, 0])
  assert.ok(Math.abs(point[0] - 1.5) < 1e-10)
  assert.ok(Math.abs(point[1] - 2) < 1e-10)
  const restored = axisAngleFromQuaternion(transform.quaternion_xyzw)
  assert.ok(Math.abs(restored.angleDegrees - 90) < 1e-10)
})


test('invalid non-zero rotation around a zero axis is rejected', () => {
  assert.throws(() => quaternionFromAxisAngle([0, 0, 0], 20), /non-zero axis/)
})


test('world transform composition matches sequential point transformation', () => {
  const current = transformFromEditor({
    translation_m: [1, 0, 0], rotation_axis: [0, 0, 1], rotation_angle_deg: 90,
    rotation_center_m: [0, 0, 0],
  })
  const delta = transformFromEditor({
    translation_m: [0, 2, 0], rotation_axis: [1, 0, 0], rotation_angle_deg: 30,
    rotation_center_m: [1, 1, 0],
  })
  const composed = composeWorldTransforms(current, delta)
  const point = [0.25, 0.5, 0.75]
  const sequential = transformPoint(delta, transformPoint(current, point))
  const actual = transformPoint(composed, point)
  actual.forEach((value, index) => assert.ok(Math.abs(value - sequential[index]) < 1e-10))
})


test('body step transforms move and rotate around an explicit world centre', () => {
  const moved = steppedBodyTransform({
    transform: {}, mode: 'move', axis: 'x', direction: 1,
    moveStepM: 0.1, rotationStepDeg: 5, centerM: [0.5, 0.5, 0.5],
  })
  assert.deepEqual(moved.translation_m, [0.1, 0, 0])
  const rotated = steppedBodyTransform({
    transform: moved, mode: 'rotate', axis: 'z', direction: 1,
    moveStepM: 0.1, rotationStepDeg: 90, centerM: [0.6, 0.5, 0.5],
  })
  const bounds = transformBoundsBetween(
    { min: [0.1, 0, 0], max: [1.1, 1, 1] }, moved, rotated,
  )
  assert.deepEqual(boundsCenter(bounds).map(value => Number(value.toFixed(10))), [0.6, 0.5, 0.5])
})


test('AABB collision blocks new penetration but permits separating pre-existing overlap', () => {
  const current = { min: [0, 0, 0], max: [1, 1, 1] }
  const obstacle = [{
    id: 'next', label: 'Next rack', bounds: { min: [1, 0, 0], max: [2, 1, 1] },
  }]
  const collision = aabbCollisionDecision(
    current, { min: [0.1, 0, 0], max: [1.1, 1, 1] }, obstacle,
  )
  assert.equal(collision.blocked, true)
  assert.equal(collision.collisions[0].label, 'Next rack')

  const overlapping = { min: [0.5, 0, 0], max: [1.5, 1, 1] }
  const separating = aabbCollisionDecision(
    overlapping, { min: [0.25, 0, 0], max: [1.25, 1, 1] }, obstacle,
  )
  assert.equal(separating.blocked, false)
})
