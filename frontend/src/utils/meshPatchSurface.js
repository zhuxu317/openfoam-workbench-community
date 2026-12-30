export function meshPatchSurface(polydata, name) {
  const points = polydata?.getPoints?.()?.getData?.()
  const polygons = polydata?.getPolys?.()?.getData?.()
  if (!points?.length || points.length % 3 || !polygons?.length) return null
  const indices = []
  const pointCount = points.length / 3
  for (let offset = 0; offset < polygons.length;) {
    const count = polygons[offset++]
    if (!Number.isInteger(count) || count < 3 || offset + count > polygons.length) return null
    const first = polygons[offset]
    for (let corner = 1; corner < count - 1; corner++) {
      const triangle = [first, polygons[offset + corner], polygons[offset + corner + 1]]
      if (triangle.some(index => !Number.isInteger(index) || index < 0 || index >= pointCount)) return null
      indices.push(...triangle)
    }
    offset += count
  }
  if (!indices.length) return null
  return { name, positions: Float32Array.from(points), indices: Uint32Array.from(indices), triangleCount: indices.length / 3 }
}

// Each reference names one side of a validated, axis-aligned block in metres.
export function declaredPatchSurface(review, row) {
  const refs = review?.block_sides?.[row.id]
  if (review?.issues?.length || !refs?.length || refs.length !== row.source_face_count) return null
  const positions = [], indices = []
  for (const [index, axis, high] of refs) {
    const block = review.blocks?.[index]
    if (block?.region !== row.region || ![0, 1, 2].includes(axis) || ![0, 1].includes(high)) return null
    const origin = positions.length / 3
    for (const [u, v] of [[0, 0], [1, 0], [1, 1], [0, 1]]) {
      const point = []
      for (const [i, side] of [high, u, v].entries()) {
        const dim = (axis + i) % 3
        point[dim] = block[side ? 'max' : 'min'][dim]
      }
      if (!point.every(Number.isFinite)) return null
      positions.push(...point)
    }
    for (const i of (high ? [0, 1, 2, 0, 2, 3] : [0, 2, 1, 0, 3, 2])) indices.push(origin + i)
  }
  return { name: row.id, positions: Float32Array.from(positions), indices: Uint32Array.from(indices), triangleCount: indices.length / 3 }
}

export function combinePatchSurfaces(surfaces, source) {
  if (!surfaces.length || surfaces.some(s => !s)) return null
  if (surfaces.length === 1) return { ...surfaces[0], source }
  const positions = new Float32Array(surfaces.reduce((n, s) => n + s.positions.length, 0))
  const indices = new Uint32Array(surfaces.reduce((n, s) => n + s.indices.length, 0))
  let offset = 0, cursor = 0
  for (const surface of surfaces) {
    positions.set(surface.positions, offset)
    for (const i of surface.indices) indices[cursor++] = i + offset / 3
    offset += surface.positions.length
  }
  return { name: surfaces.map(s => s.name).join('|'), positions, indices, triangleCount: indices.length / 3, source }
}
