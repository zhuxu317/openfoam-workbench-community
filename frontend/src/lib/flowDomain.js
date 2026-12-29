export const faces = ['-X', '+X', '-Y', '+Y', '-Z', '+Z']
export const opposite = face => (face[0] === '+' ? '-' : '+') + face[1]
export const millimetres = n => Number((n * 1000).toPrecision(8))
export const sizes = (lo, hi) => hi.map((n, i) => millimetres(n - lo[i])).join(' × ')
export function unit(vector) {
  if (!Array.isArray(vector) || vector.length !== 3 || !vector.every(Number.isFinite)) return null
  const length = Math.hypot(...vector)
  return length > 0 && Number.isFinite(length) ? vector.map(x => x / length) : null
}
export function inletFor(vector) {
  const magnitude = vector.map(Math.abs)
  const axis = magnitude.indexOf(Math.max(...magnitude))
  return (vector[axis] > 0 ? '-' : '+') + 'XYZ'[axis]
}
export function directionFor(face) {
  return [...'XYZ'].map(axis => axis === face[1] ? (face[0] === '+' ? 1 : -1) : 0)
}
export function domain(body, draft) {
  const v = unit(draft?.direction)
  if (!body || !v || !faces.includes(draft.inlet_face)) return null
  const axis = 'XYZ'.indexOf(draft.inlet_face[1])
  const positive = draft.inlet_face[0] === '-'
  if (v[axis] * (positive ? 1 : -1) <= 1e-9) return null
  if (![draft.upstream, draft.downstream, draft.clearance].every(x => Number.isFinite(x) && x > 0 && x <= 10000)) return null
  const rounded = value => Number(value.toPrecision(10))
  const lo = body.bbox_min.map((x, i) => rounded(x - (i !== axis ? draft.clearance : positive ? draft.upstream : draft.downstream)))
  const hi = body.bbox_max.map((x, i) => rounded(x + (i !== axis ? draft.clearance : positive ? draft.downstream : draft.upstream)))
  const location = lo.map((x, i) => (x + body.bbox_min[i]) / 2)
  return { domain_min: lo, domain_max: hi, location, inlet_face: draft.inlet_face, bodies: [body.body_id] }
}

export function startFlow(params, body, velocity) {
  const history = params.geometry_mesh_evidence?.evidence?.plan
  const matches = history?.bodies?.length === 1 && history.bodies[0] === body.body_id
  const inlet = matches ? history.inlet_face || '-X' : '-X'
  const axis = 'XYZ'.indexOf(inlet[1])
  const gaps = matches ? faces.map((name, i) => {
    const j = Math.floor(i / 2)
    return millimetres(i % 2 ? history.domain_max[j] - body.bbox_max[j] : body.bbox_min[j] - history.domain_min[j]) / 1000
  }) : []
  const sides = gaps.filter((_, i) => Math.floor(i / 2) !== axis)
  const usable = gaps.length && gaps.every(x => x > 0) && sides.every(x => x === sides[0])
  const size = Math.max(...body.bbox_max.map((x, i) => x - body.bbox_min[i]))
  return { historical: !!usable, draft: {
    body_id: body.body_id, revision: params.studio_revision, geometry_hash: params.studio_geometry_hash,
    inlet_face: inlet, direction: unit(velocity) || directionFor(opposite(inlet)),
    speed: unit(velocity) ? Math.hypot(...velocity) : null,
    upstream: usable ? gaps[faces.indexOf(inlet)] : size,
    downstream: usable ? gaps[faces.indexOf(opposite(inlet))] : size * 2,
    clearance: usable ? sides[0] : size,
  } }
}
