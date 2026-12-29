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
