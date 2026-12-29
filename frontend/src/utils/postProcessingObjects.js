import { fieldUnits } from '../lib/boundaryPresentation.js'

export function fieldUnit(field) {
  const key = field?.dimensions?.replace(/[\[\]]/g,'').trim().split(/\s+/).join(' ')
  return fieldUnits[key] || ''
}

export function objectUnit(object, source) {
  if (!['surfaceFieldValue','volFieldValue'].includes(object.type) ||
      !['sum','min','max','average','areaAverage','volAverage'].includes(object.operation)) return ''
  const field = /^\(?\s*(\w+)\s*\)?$/.exec(object.fields)?.[1]
  if (!field) return ''
  const units = new Set(source.fields
    .filter(f=>f.name===field && (f.region || '')===(object.region || ''))
    .map(fieldUnit))
  return units.size===1 ? [...units][0] : ''
}

export function finitePoint(value) {
  return Array.isArray(value) && value.length === 3 && value.every(v => typeof v === 'number' && Number.isFinite(v))
}

export function locationSourceState(location, sources = []) {
  const source = sources.find(row => row.id === location?.source_id)
  if (!source) return 'sourceMissing'
  if (location.mesh_basis && source.mesh_bases?.[location.region] !== location.mesh_basis) return 'meshChanged'
  if (location.kind === 'patch' && (!location.patches?.length || location.patches.some(name => !(source.patches || []).some(patch => patch.name === name && (patch.region || '') === (location.region || ''))))) return 'patchUnresolved'
  if (source.current === false) return 'historicalLocation'
  return 'locationIntent'
}

export function validNormal(normal) {
  return finitePoint(normal) && Number.isFinite(Math.hypot(...normal)) && Math.hypot(...normal) >= 1e-12
}

export function samplingIssue(location) {
  if (location.kind !== 'patch' && !finitePoint(location.origin)) return 'invalidPosition'
  if (location.kind === 'plane' && !validNormal(location.normal))
    return 'invalidNormal'
  return ''
}

export function samplingPreview(payload, casePath, sourceId = 'case', region = null) {
  const location = payload?.location
  if (!location || payload.visible === false || payload.casePath !== casePath) return { status: 'noLocation', location: null }
  if (location.source_id !== sourceId) return { status: 'differentSource', location: null }
  if (region !== null && (location.region || 'region0') !== (region || 'region0'))
    return { status: 'differentRegion', location: null }
  if (['sourceMissing', 'meshChanged', 'inputChanged', 'patchUnresolved'].includes(payload.status)) return { status: payload.status, location: null }
  if (payload.spatialIssue) return { status: ['outside','noIntersection'].includes(payload.spatialIssue) ? 'referenceUnavailable' : payload.spatialIssue, location:null }
  const issue = samplingIssue(location)
  if (issue) return { status: issue, location: null }
  return { status: 'referenceOnly', location }
}

export function quantityTable(quantity, locations, sources) {
  const location = locations.find(row => row.id === quantity?.location_id)
  const candidates = sources.filter(source => !location || source.id === location.source_id)
    .flatMap(source => (source.tables || []).filter(table => table.id === quantity?.table_id)
      .map(table => ({ ...table, source_id: source.id })))
  return candidates.length === 1 ? candidates[0] : null
}

const subtract = (a, b) => a.map((v, i) => v - b[i])
const dot = (a, b) => a.reduce((sum, v, i) => sum + v * b[i], 0)
const cross = (a, b) => [a[1]*b[2]-a[2]*b[1], a[2]*b[0]-a[0]*b[2], a[0]*b[1]-a[1]*b[0]]

export function samplingGeometry(location, bounds) {
  if (!location || !finitePoint(bounds?.min) || !finitePoint(bounds?.max)
    || bounds.min.some((v, i) => v > bounds.max[i])) return null
  const scale = Math.hypot(...subtract(bounds.max, bounds.min))
  if (!(scale > 0)) return null
  if (location.kind === 'point' && finitePoint(location.origin)) return { kind: 'point', points: [location.origin], scale }
  if (location.kind !== 'plane' || !finitePoint(location.origin) || !finitePoint(location.normal)) return null
  const length = Math.hypot(...location.normal)
  if (!Number.isFinite(length) || length < 1e-12) return null
  const normal = location.normal.map(v => v / length), epsilon = scale * 1e-8
  const corners = bounds.hexCorners ?? Array.from({length:8}, (_, index) => bounds.min.map((v, axis) => index & (1 << axis) ? bounds.max[axis] : v))
  const points = []
  const add = point => { if (!points.some(row => Math.hypot(...subtract(row, point)) < epsilon)) points.push(point) }
  for (let index = 0; index < 8; index++) for (let axis = 0; axis < 3; axis++) {
    const other = index ^ (1 << axis)
    if (index >= other) continue
    const a = corners[index], b = corners[other]
    const da = dot(subtract(a, location.origin), normal), db = dot(subtract(b, location.origin), normal)
    if (Math.abs(da) <= epsilon) add(a)
    if (Math.abs(db) <= epsilon) add(b)
    if (da * db < 0) add(a.map((v, i) => v + (b[i] - v) * da / (da - db)))
  }
  if (points.length < 2) return null
  const center = [0,1,2].map(axis => points.reduce((sum, point) => sum + point[axis], 0) / points.length)
  const u = cross(normal, Math.abs(normal[0]) < .9 ? [1,0,0] : [0,1,0]), v = cross(normal, u)
  points.sort((a,b) => Math.atan2(dot(subtract(a,center),v),dot(subtract(a,center),u)) - Math.atan2(dot(subtract(b,center),v),dot(subtract(b,center),u)))
  return { kind: 'plane', points, scale }
}

export function sourcePaths(source) {
  return [...new Set([...(source.fields || []).map(f=>f.path), ...(source.tables || []).map(t=>t.path),
    ...(source.objects || []).map(o=>o.source), ...(source.logs || []), ...(source.convergence?.files || [])].filter(Boolean))]
}
