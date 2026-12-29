const EPSILON = 1e-12

function finiteVector(value, size, fallback) {
  if (!Array.isArray(value) || value.length !== size) return [...fallback]
  const numbers = value.map(Number)
  return numbers.every(Number.isFinite) ? numbers : [...fallback]
}

export function normalizeQuaternion(value) {
  const quaternion = finiteVector(value, 4, [0, 0, 0, 1])
  const length = Math.hypot(...quaternion)
  if (length <= EPSILON) return [0, 0, 0, 1]
  const normalized = quaternion.map(component => component / length)
  return normalized[3] < 0 ? normalized.map(component => -component) : normalized
}

export function quaternionFromAxisAngle(axis, angleDegrees) {
  const vector = finiteVector(axis, 3, [0, 0, 1])
  const magnitude = Math.hypot(...vector)
  const angle = Number(angleDegrees)
  if (!Number.isFinite(angle) || (magnitude <= EPSILON && Math.abs(angle) > EPSILON)) {
    throw new Error('Rotation requires a finite angle and non-zero axis.')
  }
  if (magnitude <= EPSILON || Math.abs(angle) <= EPSILON) return [0, 0, 0, 1]
  const half = angle * Math.PI / 360
  const scale = Math.sin(half) / magnitude
  return normalizeQuaternion([
    vector[0] * scale,
    vector[1] * scale,
    vector[2] * scale,
    Math.cos(half),
  ])
}

export function axisAngleFromQuaternion(value) {
  const [x, y, z, w] = normalizeQuaternion(value)
  const angle = 2 * Math.acos(Math.max(-1, Math.min(1, w)))
  const denominator = Math.sqrt(Math.max(0, 1 - w * w))
  return {
    axis: denominator <= 1e-8 ? [0, 0, 1] : [x / denominator, y / denominator, z / denominator],
    angleDegrees: angle * 180 / Math.PI,
  }
}

export function canonicalTransform(value = {}) {
  return {
    schema_version: 1,
    translation_m: finiteVector(value.translation_m, 3, [0, 0, 0]),
    quaternion_xyzw: normalizeQuaternion(value.quaternion_xyzw),
    center_m: finiteVector(value.center_m, 3, [0, 0, 0]),
  }
}

export function transformPoint(value, point) {
  const transform = canonicalTransform(value)
  const [qx, qy, qz, qw] = transform.quaternion_xyzw
  const relative = finiteVector(point, 3, [0, 0, 0]).map(
    (component, index) => component - transform.center_m[index],
  )
  const [x, y, z] = relative
  const tx = 2 * (qy * z - qz * y)
  const ty = 2 * (qz * x - qx * z)
  const tz = 2 * (qx * y - qy * x)
  const rotated = [
    x + qw * tx + (qy * tz - qz * ty),
    y + qw * ty + (qz * tx - qx * tz),
    z + qw * tz + (qx * ty - qy * tx),
  ]
  return rotated.map((component, index) => (
    component + transform.center_m[index] + transform.translation_m[index]
  ))
}

function rotateVector(quaternionValue, vector) {
  const [qx, qy, qz, qw] = normalizeQuaternion(quaternionValue)
  const [x, y, z] = finiteVector(vector, 3, [0, 0, 0])
  const tx = 2 * (qy * z - qz * y)
  const ty = 2 * (qz * x - qx * z)
  const tz = 2 * (qx * y - qy * x)
  return [
    x + qw * tx + (qy * tz - qz * ty),
    y + qw * ty + (qz * tx - qx * tz),
    z + qw * tz + (qx * ty - qy * tx),
  ]
}

function multiplyQuaternions(leftValue, rightValue) {
  const [lx, ly, lz, lw] = normalizeQuaternion(leftValue)
  const [rx, ry, rz, rw] = normalizeQuaternion(rightValue)
  return normalizeQuaternion([
    lw * rx + lx * rw + ly * rz - lz * ry,
    lw * ry - lx * rz + ly * rw + lz * rx,
    lw * rz + lx * ry - ly * rx + lz * rw,
    lw * rw - lx * rx - ly * ry - lz * rz,
  ])
}

function rigidOffset(value) {
  const transform = canonicalTransform(value)
  const rotatedCenter = rotateVector(transform.quaternion_xyzw, transform.center_m)
  return transform.center_m.map((component, index) => (
    component - rotatedCenter[index] + transform.translation_m[index]
  ))
}

export function composeWorldTransforms(currentValue, deltaValue) {
  const current = canonicalTransform(currentValue)
  const delta = canonicalTransform(deltaValue)
  const currentOffset = rigidOffset(current)
  const deltaOffset = rigidOffset(delta)
  const rotatedOffset = rotateVector(delta.quaternion_xyzw, currentOffset)
  return canonicalTransform({
    translation_m: rotatedOffset.map((component, index) => component + deltaOffset[index]),
    quaternion_xyzw: multiplyQuaternions(delta.quaternion_xyzw, current.quaternion_xyzw),
    center_m: [0, 0, 0],
  })
}

function inverseTransformPoint(value, point) {
  const transform = canonicalTransform(value)
  const offset = rigidOffset(transform)
  const shifted = finiteVector(point, 3, [0, 0, 0]).map(
    (component, index) => component - offset[index],
  )
  const [x, y, z, w] = transform.quaternion_xyzw
  return rotateVector([-x, -y, -z, w], shifted)
}

function finiteBounds(value) {
  const min = finiteVector(value?.min, 3, [NaN, NaN, NaN])
  const max = finiteVector(value?.max, 3, [NaN, NaN, NaN])
  if (![...min, ...max].every(Number.isFinite)) return null
  if (min.some((component, index) => component > max[index])) return null
  return { min, max }
}

export function transformBoundsBetween(boundsValue, fromValue, toValue) {
  const bounds = finiteBounds(boundsValue)
  if (!bounds) throw new Error('Body bounds must contain finite min/max vectors.')
  const points = []
  for (const x of [bounds.min[0], bounds.max[0]]) {
    for (const y of [bounds.min[1], bounds.max[1]]) {
      for (const z of [bounds.min[2], bounds.max[2]]) {
        points.push(transformPoint(toValue, inverseTransformPoint(fromValue, [x, y, z])))
      }
    }
  }
  return {
    min: [0, 1, 2].map(axis => Math.min(...points.map(point => point[axis]))),
    max: [0, 1, 2].map(axis => Math.max(...points.map(point => point[axis]))),
  }
}

export function boundsCenter(boundsValue) {
  const bounds = finiteBounds(boundsValue)
  if (!bounds) throw new Error('Body bounds must contain finite min/max vectors.')
  return bounds.min.map((component, index) => (component + bounds.max[index]) * 0.5)
}

function overlapDepth(leftValue, rightValue, tolerance) {
  const left = finiteBounds(leftValue)
  const right = finiteBounds(rightValue)
  if (!left || !right) return null
  const depth = left.min.map((component, axis) => (
    Math.min(left.max[axis], right.max[axis]) - Math.max(component, right.min[axis])
  ))
  return depth.every(value => value > tolerance) ? depth : null
}

function penetrationScore(depth) {
  return depth ? depth.reduce((sum, value) => sum + value, 0) : 0
}

export function aabbCollisionDecision(currentBounds, candidateBounds, obstacles = [], tolerance = 1e-6) {
  const safeTolerance = Number.isFinite(Number(tolerance)) ? Math.max(0, Number(tolerance)) : 1e-6
  const collisions = []
  for (const obstacle of obstacles) {
    const candidateDepth = overlapDepth(candidateBounds, obstacle.bounds, safeTolerance)
    if (!candidateDepth) continue
    const currentDepth = overlapDepth(currentBounds, obstacle.bounds, safeTolerance)
    if (!currentDepth
        || penetrationScore(candidateDepth) > penetrationScore(currentDepth) + safeTolerance) {
      collisions.push({ id: obstacle.id, label: obstacle.label || obstacle.id, depth: candidateDepth })
    }
  }
  return { blocked: collisions.length > 0, collisions }
}

export function steppedBodyTransform({
  transform, mode, axis, direction, moveStepM, rotationStepDeg, centerM,
}) {
  const axisIndex = { x: 0, y: 1, z: 2 }[String(axis).toLowerCase()]
  const sign = Number(direction) < 0 ? -1 : 1
  if (axisIndex === undefined) throw new Error('Transform axis must be X, Y or Z.')
  if (mode === 'move') {
    const step = Number(moveStepM)
    if (!Number.isFinite(step) || step <= 0) throw new Error('Move step must be greater than zero.')
    const translation = [0, 0, 0]
    translation[axisIndex] = sign * step
    return composeWorldTransforms(transform, { translation_m: translation })
  }
  if (mode === 'rotate') {
    const step = Number(rotationStepDeg)
    if (!Number.isFinite(step) || step <= 0) throw new Error('Rotation step must be greater than zero.')
    const rotationAxis = [0, 0, 0]
    rotationAxis[axisIndex] = 1
    return composeWorldTransforms(transform, {
      quaternion_xyzw: quaternionFromAxisAngle(rotationAxis, sign * step),
      center_m: finiteVector(centerM, 3, [0, 0, 0]),
    })
  }
  throw new Error('Transform mode must be move or rotate.')
}

export function transformFromEditor(value = {}) {
  return {
    schema_version: 1,
    translation_m: finiteVector(value.translation_m, 3, [0, 0, 0]),
    quaternion_xyzw: quaternionFromAxisAngle(value.rotation_axis, value.rotation_angle_deg),
    center_m: finiteVector(value.rotation_center_m, 3, [0, 0, 0]),
  }
}

export function editorFromTransform(value = {}) {
  const transform = canonicalTransform(value)
  const rotation = axisAngleFromQuaternion(transform.quaternion_xyzw)
  return {
    translation_m: [...transform.translation_m],
    rotation_axis: rotation.axis,
    rotation_angle_deg: rotation.angleDegrees,
    rotation_center_m: [...transform.center_m],
  }
}
