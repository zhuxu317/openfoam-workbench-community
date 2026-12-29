const EPSILON = 1e-12

function vector(value) {
  return [Number(value[0]), Number(value[1]), Number(value[2])]
}

function add(a, b) {
  return [a[0] + b[0], a[1] + b[1], a[2] + b[2]]
}

function subtract(a, b) {
  return [a[0] - b[0], a[1] - b[1], a[2] - b[2]]
}

function scale(a, factor) {
  return [a[0] * factor, a[1] * factor, a[2] * factor]
}

function dot(a, b) {
  return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]
}

function cross(a, b) {
  return [
    a[1] * b[2] - a[2] * b[1],
    a[2] * b[0] - a[0] * b[2],
    a[0] * b[1] - a[1] * b[0],
  ]
}

function magnitude(a) {
  return Math.hypot(a[0], a[1], a[2])
}

function transformed(point, elements) {
  if (!elements) return vector(point)
  const [x, y, z] = point
  const w = elements[3] * x + elements[7] * y + elements[11] * z + elements[15]
  const divisor = Math.abs(w) > EPSILON ? w : 1
  return [
    (elements[0] * x + elements[4] * y + elements[8] * z + elements[12]) / divisor,
    (elements[1] * x + elements[5] * y + elements[9] * z + elements[13]) / divisor,
    (elements[2] * x + elements[6] * y + elements[10] * z + elements[14]) / divisor,
  ]
}

export function trianglesFromBufferGeometry(geometry, matrixElements = null) {
  const position = geometry?.attributes?.position
  if (!position?.array || position.itemSize !== 3) return []
  const indices = geometry.index?.array || null
  const count = indices ? indices.length : position.count
  const pointAt = (index) => transformed([
    position.array[index * 3],
    position.array[index * 3 + 1],
    position.array[index * 3 + 2],
  ], matrixElements)
  const triangles = []
  for (let offset = 0; offset + 2 < count; offset += 3) {
    triangles.push([
      pointAt(indices ? indices[offset] : offset),
      pointAt(indices ? indices[offset + 1] : offset + 1),
      pointAt(indices ? indices[offset + 2] : offset + 2),
    ])
  }
  return triangles
}

export function triangleArea(triangle) {
  const [a, b, c] = triangle.map(vector)
  return magnitude(cross(subtract(b, a), subtract(c, a))) * 0.5
}

export function pointDistance(first, second) {
  const delta = subtract(vector(second), vector(first))
  return {
    first: vector(first),
    second: vector(second),
    delta,
    distance: magnitude(delta),
  }
}

export function polylineLengths(points) {
  const clean = (points || []).map(vector)
  const segments = []
  let total = 0
  for (let index = 1; index < clean.length; index += 1) {
    const length = magnitude(subtract(clean[index], clean[index - 1]))
    segments.push(length)
    total += length
  }
  return { points: clean, segments, total }
}

function quantizer(triangles) {
  let min = Infinity
  let max = -Infinity
  for (const triangle of triangles) {
    for (const point of triangle) {
      for (const value of point) {
        min = Math.min(min, value)
        max = Math.max(max, value)
      }
    }
  }
  const tolerance = Math.max((max - min) * 1e-8, 1e-9)
  return (point) => point.map(value => Math.round(value / tolerance)).join(',')
}

function volumeFailureReason(topology, volumeSafety) {
  if (!topology.checked) {
    return 'Volume unavailable: topology validation was skipped for this boundary-patch measurement.'
  }
  if (topology.nonManifoldEdges) {
    return `Volume unavailable: surface is non-manifold (${topology.nonManifoldEdges} non-manifold edges).`
  }
  if (topology.boundaryEdges) {
    return `Volume unavailable: surface is open (${topology.boundaryEdges} boundary edges).`
  }
  if (topology.orientationMismatches) {
    return `Volume unavailable: ${topology.orientationMismatches} shared edges have inconsistent orientation.`
  }
  if (topology.componentOrientationMismatches) {
    return 'Volume unavailable: disconnected closed shells use inconsistent normal orientation.'
  }
  if (volumeSafety !== 'compiled-solid') {
    return 'Volume unavailable: this triangulated preview is not a trusted compiled solid; overlapping or self-intersecting surfaces cannot be excluded.'
  }
  return 'Volume unavailable: the enclosed signed volume is zero or numerically unresolved.'
}

export function analyzeTriangleSurface(inputTriangles, options = {}) {
  const triangles = (inputTriangles || [])
    .map(triangle => triangle.map(vector))
    .filter(triangle => triangle.length === 3 && triangleArea(triangle) > EPSILON)
  if (!triangles.length) {
    return {
      triangleCount: 0,
      surfaceArea: 0,
      surfaceCentroid: null,
      volume: null,
      volumeCentroid: null,
      bounds: null,
      topology: {
        checked: options.topology !== 'skip',
        closed: false,
        manifold: false,
        consistentlyOriented: false,
        boundaryEdges: 0,
        nonManifoldEdges: 0,
        orientationMismatches: 0,
        componentOrientationMismatches: 0,
      },
      volumeReason: 'Volume unavailable: surface has no non-degenerate triangles.',
    }
  }

  const min = [Infinity, Infinity, Infinity]
  const max = [-Infinity, -Infinity, -Infinity]
  const checkTopology = options.topology !== 'skip'
  const edgeMap = new Map()
  const keyFor = checkTopology ? quantizer(triangles) : null
  let surfaceArea = 0
  let surfaceCentroidMoment = [0, 0, 0]
  let signedVolume = 0
  let volumeCentroidMoment = [0, 0, 0]
  const triangleVolumes = []

  for (let triangleIndex = 0; triangleIndex < triangles.length; triangleIndex += 1) {
    const triangle = triangles[triangleIndex]
    const [a, b, c] = triangle
    for (const point of triangle) {
      for (let axis = 0; axis < 3; axis += 1) {
        min[axis] = Math.min(min[axis], point[axis])
        max[axis] = Math.max(max[axis], point[axis])
      }
    }
    const area = triangleArea(triangle)
    surfaceArea += area
    surfaceCentroidMoment = add(surfaceCentroidMoment, scale(add(add(a, b), c), area / 3))

    const tetraVolume = dot(a, cross(b, c)) / 6
    if (checkTopology) triangleVolumes.push(tetraVolume)
    signedVolume += tetraVolume
    volumeCentroidMoment = add(volumeCentroidMoment, scale(add(add(a, b), c), tetraVolume / 4))

    if (checkTopology) {
      for (const [start, end] of [[a, b], [b, c], [c, a]]) {
        const startKey = keyFor(start)
        const endKey = keyFor(end)
        const forward = startKey < endKey
        const edgeKey = forward ? `${startKey}|${endKey}` : `${endKey}|${startKey}`
        const entry = edgeMap.get(edgeKey) || { count: 0, orientationBalance: 0, triangles: [] }
        entry.count += 1
        entry.orientationBalance += forward ? 1 : -1
        entry.triangles.push(triangleIndex)
        edgeMap.set(edgeKey, entry)
      }
    }
  }

  let boundaryEdges = 0
  let nonManifoldEdges = 0
  let orientationMismatches = 0
  const parents = checkTopology ? triangles.map((_, index) => index) : []
  const find = (index) => {
    let root = index
    while (parents[root] !== root) root = parents[root]
    while (parents[index] !== index) {
      const next = parents[index]
      parents[index] = root
      index = next
    }
    return root
  }
  const join = (first, second) => {
    const left = find(first)
    const right = find(second)
    if (left !== right) parents[right] = left
  }
  for (const edge of edgeMap.values()) {
    if (edge.count === 1) boundaryEdges += 1
    else if (edge.count > 2) nonManifoldEdges += 1
    else {
      join(edge.triangles[0], edge.triangles[1])
      if (edge.orientationBalance !== 0) orientationMismatches += 1
    }
  }
  const componentVolumes = new Map()
  if (checkTopology) {
    triangleVolumes.forEach((value, index) => {
      const root = find(index)
      componentVolumes.set(root, (componentVolumes.get(root) || 0) + value)
    })
  }
  const componentSigns = checkTopology ? new Set(
    [...componentVolumes.values()]
      .filter(value => Math.abs(value) > EPSILON)
      .map(value => Math.sign(value)),
  ) : new Set()
  const componentOrientationMismatches = componentSigns.size > 1 ? componentSigns.size - 1 : 0
  const topology = {
    checked: checkTopology,
    closed: checkTopology ? boundaryEdges === 0 : null,
    manifold: checkTopology ? nonManifoldEdges === 0 : null,
    consistentlyOriented: checkTopology ? orientationMismatches === 0 && componentOrientationMismatches === 0 : null,
    boundaryEdges,
    nonManifoldEdges,
    orientationMismatches,
    componentOrientationMismatches,
  }
  const volumeSafe = checkTopology
    && topology.closed
    && topology.manifold
    && topology.consistentlyOriented
    && options.volumeSafety === 'compiled-solid'
    && Math.abs(signedVolume) > EPSILON
  const volume = volumeSafe ? Math.abs(signedVolume) : null

  return {
    triangleCount: triangles.length,
    surfaceArea,
    surfaceCentroid: scale(surfaceCentroidMoment, 1 / surfaceArea),
    volume,
    volumeCentroid: volumeSafe ? scale(volumeCentroidMoment, 1 / signedVolume) : null,
    bounds: {
      min,
      max,
      size: subtract(max, min),
      centroid: scale(add(min, max), 0.5),
    },
    topology,
    volumeReason: volumeSafe ? '' : volumeFailureReason(topology, options.volumeSafety),
  }
}

export function nearestTriangleEdge(triangle, point) {
  const target = vector(point)
  const candidates = [[triangle[0], triangle[1]], [triangle[1], triangle[2]], [triangle[2], triangle[0]]]
  let best = null
  for (const [startValue, endValue] of candidates) {
    const start = vector(startValue)
    const end = vector(endValue)
    const direction = subtract(end, start)
    const lengthSquared = dot(direction, direction)
    const ratio = lengthSquared > EPSILON
      ? Math.max(0, Math.min(1, dot(subtract(target, start), direction) / lengthSquared))
      : 0
    const closest = add(start, scale(direction, ratio))
    const distance = magnitude(subtract(target, closest))
    if (!best || distance < best.pickDistance) {
      best = { points: [start, end], length: Math.sqrt(lengthSquared), pickDistance: distance }
    }
  }
  return best
}

export const UNIT_FACTORS = Object.freeze({ m: 1, mm: 1000 })

export function convertLength(valueMetres, unit) {
  return Number(valueMetres) * (UNIT_FACTORS[unit] || 1)
}

export function convertArea(valueSquareMetres, unit) {
  return Number(valueSquareMetres) * (UNIT_FACTORS[unit] || 1) ** 2
}

export function convertVolume(valueCubicMetres, unit) {
  return Number(valueCubicMetres) * (UNIT_FACTORS[unit] || 1) ** 3
}

export function formatMeasurementValue(value, dimension = 1, unit = 'm') {
  if (!Number.isFinite(Number(value))) return '—'
  const factor = UNIT_FACTORS[unit] || 1
  const raw = Number(value) * factor ** dimension
  const converted = Math.abs(raw) < 1e-9 ? 0 : raw
  const absolute = Math.abs(converted)
  const decimals = absolute === 0 ? 3 : absolute >= 1000 ? 1 : absolute >= 10 ? 2 : 3
  const suffix = dimension === 1 ? unit : `${unit}${dimension === 2 ? '²' : '³'}`
  return `${converted.toFixed(decimals)} ${suffix}`
}

export function measurementSummary(item, unit = 'm') {
  if (!item) return ''
  if (item.type === 'distance') return `Distance ${formatMeasurementValue(item.distance, 1, unit)}`
  if (item.type === 'polyline') return `Polyline ${formatMeasurementValue(item.total, 1, unit)}`
  if (item.type === 'edge') return `Mesh edge ${formatMeasurementValue(item.length, 1, unit)}`
  if (item.type === 'triangle-area') return `Triangle ${formatMeasurementValue(item.area, 2, unit)}`
  if (item.type === 'patch-area') return `${item.targetKind || 'Patch'} area ${formatMeasurementValue(item.area, 2, unit)}`
  if (item.type === 'body') {
    return item.volume == null
      ? `${item.targetName || 'Body'} · volume unavailable`
      : `${item.targetName || 'Body'} · ${formatMeasurementValue(item.volume, 3, unit)}`
  }
  if (item.type === 'bbox') {
    return `BBox ${item.size.map(value => formatMeasurementValue(value, 1, unit).replace(` ${unit}`, '')).join(' × ')} ${unit}`
  }
  return item.label || 'Measurement'
}

export function normalizeMeasurementState(value) {
  const input = value && typeof value === 'object' ? value : {}
  return {
    schema_version: 1,
    unit: input.unit === 'mm' ? 'mm' : 'm',
    items: Array.isArray(input.items) ? input.items.filter(item => item && typeof item === 'object') : [],
  }
}
