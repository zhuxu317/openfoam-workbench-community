export const ENGINEERING_MARKER_DEFAULTS = Object.freeze({
  sprinklers: Object.freeze({ color: '#0284c7', size: 1 }),
  ignitors: Object.freeze({ color: '#e11d48', size: 1 }),
})

export function markerStyle(kind, value) {
  const fallback = ENGINEERING_MARKER_DEFAULTS[kind]
  if (!fallback) return { color: '#64748b', size: 1 }
  const color = typeof value?.color === 'string' && /^#[0-9a-fA-F]{6}$/.test(value.color)
    ? value.color.toLowerCase() : fallback.color
  const rawSize = Number(value?.size)
  const size = Number.isFinite(rawSize) && rawSize >= 0.5 && rawSize <= 2.5
    ? Math.round(rawSize * 10) / 10 : fallback.size
  return { color, size }
}

export function normalizeMarkerStyles(value) {
  return Object.fromEntries(Object.keys(ENGINEERING_MARKER_DEFAULTS).map(kind => [kind, markerStyle(kind, value?.[kind])]))
}

export function markerStyleStorageKey(caseKey) {
  return caseKey ? `ofw:engineering-marker-style:v1:${encodeURIComponent(caseKey)}` : ''
}
