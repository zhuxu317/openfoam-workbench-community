const KNOWN = new Set(['paper', 'derived', 'user', 'example'])

export function componentIdentity(item, kind) {
  return item.object_id || `legacy_${kind}_${item.name}`
}

function parameter(item, name) {
  const entry = item.parameters?.[name]
  return entry && KNOWN.has(entry.status) && entry.value !== null && entry.value !== undefined ? entry : null
}

function vector(item, name, unit) {
  const entry = parameter(item, name)
  if (!entry || (unit && entry.unit !== unit) || !Array.isArray(entry.value) || entry.value.length !== 3
      || !entry.value.every(value => typeof value === 'number' && Number.isFinite(value))) return null
  return [...entry.value]
}

function positive(item, name, unit) {
  const entry = parameter(item, name)
  return entry && entry.unit === unit && typeof entry.value === 'number' && Number.isFinite(entry.value)
    && entry.value > 0 ? entry.value : null
}

function direction(item, name) {
  const values = vector(item, name, '1')
  if (!values) return null
  const length = Math.hypot(...values)
  return length > 1e-10 ? values.map(value => value / length) : null
}

function base(item, kind) {
  const position = vector(item, 'position', 'm')
  return {
    id: componentIdentity(item, kind), kind, name: item.name, stage: 'draft',
    position, positionEvidence: item.parameters?.position || null,
    missing: position ? [] : ['position'],
    provenance: Object.fromEntries(Object.entries(item.parameters || {}).map(([key, entry]) =>
      [key, { status: entry.status, source: entry.source, page: entry.page, unit: entry.unit }])),
  }
}

function sprinkler(item) {
  const marker = base(item, 'sprinklers')
  marker.symbol = 'sprinkler'
  marker.direction = direction(item, 'direction')
  if (!marker.direction) marker.missing.push('direction')
  const angle = positive(item, 'cone_outer_angle', 'deg')
  const range = positive(item, 'spray_range', 'm')
  if (marker.direction && angle && angle < 90 && range) marker.cone = { angleDeg: angle, lengthM: range }
  return marker
}

function ignitor(item) {
  const marker = base(item, 'ignitors')
  marker.symbol = 'ignitor'
  marker.direction = direction(item, 'normal')
  if (!marker.direction) marker.missing.push('normal')
  const shape = parameter(item, 'patch_shape')?.value
  const dimensions = parameter(item, 'patch_dimensions')
  const radius = positive(item, 'radius', 'm')
  if (marker.direction && shape === 'rectangle' && dimensions?.unit === 'm'
      && Array.isArray(dimensions.value) && dimensions.value.length === 2
      && dimensions.value.every(value => typeof value === 'number' && Number.isFinite(value) && value > 0)) {
    marker.footprint = { shape, dimensionsM: [...dimensions.value] }
  } else if (marker.direction && (shape === 'circle' || shape === 'disc') && radius) {
    marker.footprint = { shape: 'circle', radiusM: radius }
  } else {
    if (!shape) marker.missing.push('patch_shape')
    if (!radius && !dimensions) marker.missing.push('patch_dimensions / radius')
  }
  return marker
}

const adapters = { sprinklers: sprinkler, ignitors: ignitor }

export function engineeringMarkers(workflow = {}) {
  const draft = workflow.configurationDraft
  if (!draft) return []
  return Object.entries(adapters).flatMap(([kind, adapt]) => (draft[kind] || []).map(adapt))
}
