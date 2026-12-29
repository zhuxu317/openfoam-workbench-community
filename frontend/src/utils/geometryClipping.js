const AXIS_INDEX = { x: 0, y: 1, z: 2 }

export function normalizeGeometryClip(value = {}) {
  const axis = String(value.axis || 'x').toLowerCase()
  const position = Number(value.position)
  return {
    enabled: value.enabled === true && axis in AXIS_INDEX && Number.isFinite(position),
    axis: axis in AXIS_INDEX ? axis : 'x',
    axisIndex: AXIS_INDEX[axis] ?? 0,
    keep: value.keep === 'positive' ? 'positive' : 'negative',
    position: Number.isFinite(position) ? position : 0,
  }
}

export function pointPassesGeometryClip(point, value, tolerance = 1e-9) {
  const clip = normalizeGeometryClip(value)
  if (!clip.enabled) return true
  const coordinate = Number(point?.[clip.axisIndex])
  if (!Number.isFinite(coordinate)) return false
  return clip.keep === 'positive'
    ? coordinate >= clip.position - tolerance
    : coordinate <= clip.position + tolerance
}
