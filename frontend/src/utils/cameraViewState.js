const EPSILON = 1e-12

function finiteVector(value, fallback) {
  return Array.isArray(value) && value.length === 3 && value.every(item => Number.isFinite(Number(item)))
    ? value.map(Number)
    : [...fallback]
}

function subtract(a, b) { return a.map((value, index) => value - b[index]) }
function add(a, b) { return a.map((value, index) => value + b[index]) }
function scale(a, value) { return a.map(item => item * value) }
function dot(a, b) { return a.reduce((sum, value, index) => sum + value * b[index], 0) }
function cross(a, b) {
  return [
    a[1] * b[2] - a[2] * b[1],
    a[2] * b[0] - a[0] * b[2],
    a[0] * b[1] - a[1] * b[0],
  ]
}
function length(a) { return Math.hypot(...a) }
function normalize(a, fallback = [1, 0, 0]) {
  const magnitude = length(a)
  return magnitude > EPSILON ? scale(a, 1 / magnitude) : [...fallback]
}

export function normalizeCameraState(state) {
  if (!state) return null
  const position = finiteVector(state.position, [3, -3, 2])
  const focalPoint = finiteVector(state.focalPoint, [0, 0, 0])
  const viewUp = normalize(finiteVector(state.viewUp, [0, 0, 1]), [0, 0, 1])
  const distance = Math.max(length(subtract(position, focalPoint)), 1e-6)
  const viewAngle = Number.isFinite(Number(state.viewAngle)) ? Number(state.viewAngle) : 45
  const parallelScale = Number.isFinite(Number(state.parallelScale)) && Number(state.parallelScale) > 0
    ? Number(state.parallelScale)
    : distance * Math.tan(viewAngle * Math.PI / 360)
  return {
    position,
    focalPoint,
    viewUp,
    parallelProjection: Boolean(state.parallelProjection),
    parallelScale,
    viewAngle,
  }
}

export function workflowGeometryBounds(geometry) {
  if (!geometry) return null
  const params = geometry.params || {}
  for (const candidate of [geometry.bounds, params.domain_bounds, params.preview_bounds]) {
    if (
      candidate?.min?.length === 3 && candidate?.max?.length === 3
      && candidate.min.every((value, index) => Number.isFinite(Number(value)) && Number(candidate.max[index]) > Number(value))
    ) return { min: candidate.min.map(Number), max: candidate.max.map(Number) }
  }
  const modules = Array.isArray(params.modules) ? params.modules : []
  const usable = modules.filter(module => module.bbox_min?.length === 3 && module.bbox_max?.length === 3)
  if (usable.length) {
    return {
      min: [0, 1, 2].map(axis => Math.min(...usable.map(module => Number(module.bbox_min[axis])))),
      max: [0, 1, 2].map(axis => Math.max(...usable.map(module => Number(module.bbox_max[axis])))),
    }
  }
  if (Array.isArray(geometry.domain) && geometry.domain.length === 3) {
    const max = geometry.domain.map(value => Math.abs(Number(value) || 0))
    if (max.some(value => value > 0)) return { min: [0, 0, 0], max }
  }
  return null
}

function validBounds(bounds) {
  return bounds?.min?.length === 3 && bounds?.max?.length === 3
    && [...bounds.min, ...bounds.max].every(Number.isFinite)
    && bounds.min.every((value, axis) => bounds.max[axis] >= value)
    && bounds.min.some((value, axis) => bounds.max[axis] > value)
}

export function geometryPreviewBounds(geometry, modules = geometry?.params?.modules || []) {
  const boxes = modules.map(module => ({ min: module.bbox_min, max: module.bbox_max }))
  if (boxes.length && boxes.every(validBounds)) {
    return {
      min: [0, 1, 2].map(axis => Math.min(...boxes.map(box => box.min[axis]))),
      max: [0, 1, 2].map(axis => Math.max(...boxes.map(box => box.max[axis]))),
    }
  }
  // Draft primitives may omit per-module bounds. Never substitute zero boxes.
  for (const bounds of [geometry?.params?.preview_bounds, workflowGeometryBounds(geometry)]) {
    if (validBounds(bounds)) return { min: [...bounds.min], max: [...bounds.max] }
  }
  return { min: [0, 0, 0], max: [1, 1, 1] }
}

export function previewClippingRange(bounds, position, target) {
  const distance = Math.max(length(subtract(position, target)), 1e-6)
  const valid = validBounds(bounds)
  const span = valid ? Math.max(...subtract(bounds.max, bounds.min)) : distance
  const center = valid ? scale(add(bounds.min, bounds.max), 0.5) : target
  const radius = valid ? length(subtract(bounds.max, bounds.min)) * 0.5 : distance
  const near = Math.max(Math.min(distance * 0.01, span * 0.02), span * 1e-5, 1e-7)
  const far = Math.max(length(subtract(position, center)) + radius * 2, near * 100)
  return { near, far }
}

export function fitCameraState(bounds, aspect = 1.6) {
  if (!bounds?.min || !bounds?.max) return null
  const center = bounds.min.map((value, index) => (Number(value) + Number(bounds.max[index])) * 0.5)
  const dims = bounds.min.map((value, index) => Math.max(Number(bounds.max[index]) - Number(value), 1e-6))
  const radius = Math.max(Math.hypot(...dims) * 0.5, 1e-3)
  const viewAngle = 45
  const verticalFit = radius / Math.sin(viewAngle * Math.PI / 360)
  const horizontalFit = verticalFit / Math.max(Number(aspect) || 1, 0.25)
  const distance = Math.max(verticalFit, horizontalFit) * 1.18
  const direction = normalize([1, -1, 0.72])
  return normalizeCameraState({
    position: add(center, scale(direction, distance)),
    focalPoint: center,
    viewUp: [0, 0, 1],
    parallelProjection: false,
    parallelScale: radius * 1.1,
    viewAngle,
  })
}

const AXIS_DIRECTIONS = {
  '+X': { direction: [1, 0, 0], up: [0, 0, 1] },
  '-X': { direction: [-1, 0, 0], up: [0, 0, 1] },
  '+Y': { direction: [0, 1, 0], up: [0, 0, 1] },
  '-Y': { direction: [0, -1, 0], up: [0, 0, 1] },
  '+Z': { direction: [0, 0, 1], up: [0, 1, 0] },
  '-Z': { direction: [0, 0, -1], up: [0, 1, 0] },
}

export function axisCameraState(state, axis) {
  const current = normalizeCameraState(state)
  const preset = AXIS_DIRECTIONS[axis]
  if (!current || !preset) return current
  const distance = Math.max(length(subtract(current.position, current.focalPoint)), 1e-6)
  return normalizeCameraState({
    ...current,
    position: add(current.focalPoint, scale(preset.direction, distance)),
    viewUp: preset.up,
  })
}

export function interpolateCameraState(from, to, amount) {
  const a = normalizeCameraState(from)
  const b = normalizeCameraState(to)
  if (!a) return b
  if (!b) return a
  const t = Math.min(1, Math.max(0, Number(amount) || 0))
  const mix = (left, right) => left + (right - left) * t
  return normalizeCameraState({
    position: a.position.map((value, index) => mix(value, b.position[index])),
    focalPoint: a.focalPoint.map((value, index) => mix(value, b.focalPoint[index])),
    viewUp: normalize(a.viewUp.map((value, index) => mix(value, b.viewUp[index])), b.viewUp),
    parallelProjection: t < 0.5 ? a.parallelProjection : b.parallelProjection,
    parallelScale: mix(a.parallelScale, b.parallelScale),
    viewAngle: mix(a.viewAngle, b.viewAngle),
  })
}

export function orientationAxes(state) {
  const camera = normalizeCameraState(state)
  if (!camera) return []
  const forward = normalize(subtract(camera.focalPoint, camera.position), [0, 1, 0])
  const right = normalize(cross(forward, camera.viewUp), [1, 0, 0])
  const up = normalize(cross(right, forward), [0, 0, 1])
  return [
    { axis: 'X', color: '#ef4444', x: dot([1, 0, 0], right), y: -dot([1, 0, 0], up), depth: dot([1, 0, 0], forward) },
    { axis: 'Y', color: '#22c55e', x: dot([0, 1, 0], right), y: -dot([0, 1, 0], up), depth: dot([0, 1, 0], forward) },
    { axis: 'Z', color: '#3b82f6', x: dot([0, 0, 1], right), y: -dot([0, 0, 1], up), depth: dot([0, 0, 1], forward) },
  ]
}
