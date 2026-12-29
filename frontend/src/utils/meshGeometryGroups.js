// Conservative visual association, never a physical Patch or cellZone export.
export function rectangularGeometryFaces(workflow, tolerance = 1e-5) {
  return (workflow.geometry?.params?.modules || []).flatMap(body => (body.faces || []).flatMap(face => {
    if (face.surface_type !== 'Plane') return []
    const min = face.bbox_min, max = face.bbox_max, normal = face.normal
    if (![min, max, normal].every(vector => Array.isArray(vector) && vector.length === 3 && vector.every(Number.isFinite))) return []
    const axes = [0, 1, 2].filter(axis => Math.abs(max[axis] - min[axis]) <= tolerance)
    if (axes.length !== 1) return []
    const axis = axes[0]
    if (Math.abs(Math.abs(normal[axis]) - 1) > 1e-6 || Math.abs(Math.hypot(...normal) - 1) > 1e-6) return []
    const tangent = [0, 1, 2].filter(value => value !== axis)
    const area = tangent.reduce((value, index) => value * (max[index] - min[index]), 1)
    // A bounding box alone is not enough for holed/trimmed/curved CAD faces.
    if (!(area > 0) || Math.abs(area - face.area_m2) > Math.max(area * 1e-6, tolerance ** 2)) return []
    return [{ id: face.face_id, axis, position: (min[axis] + max[axis]) / 2, min, max, tolerance }]
  }))
}

export function matchBoundaryCells(points, polys, faces) {
  const cells = []
  for (let offset = 0; offset < polys.length;) {
    const size = polys[offset]
    const min = [Infinity, Infinity, Infinity], max = [-Infinity, -Infinity, -Infinity]
    for (let vertex = offset + 1; vertex <= offset + size; vertex++) {
      for (let axis = 0; axis < 3; axis++) {
        const value = points[polys[vertex] * 3 + axis]
        min[axis] = Math.min(min[axis], value)
        max[axis] = Math.max(max[axis], value)
      }
    }
    const candidates = size < 3 || ![...min, ...max].every(Number.isFinite) ? [] : faces.filter(face =>
      Math.abs(min[face.axis] - face.position) <= face.tolerance
        && Math.abs(max[face.axis] - face.position) <= face.tolerance
        && min.every((value, axis) => value >= face.min[axis] - face.tolerance && max[axis] <= face.max[axis] + face.tolerance))
    cells.push({ offset, size, faceId: candidates.length === 1 ? candidates[0].id : '', ambiguous: candidates.length > 1 })
    offset += size + 1
  }
  return cells
}

export function filterGroupedCells(polys, cells, groups, hidden, isolated, colors, selected, fallback, hiddenFaces = [], hiddenCells = [], selectedCells = []) {
  const hiddenSet = new Set(hidden)
  const selection = new Set(selectedCells)
  const faceMask = new Set(hiddenFaces), cellMask = new Set(hiddenCells)
  const memberships = new Map()
  for (const group of groups) for (const id of group.face_ids) {
    if (!memberships.has(id)) memberships.set(id, [])
    memberships.get(id).push(group.group_id)
  }
  const output = [], rgb = [], sourceCellIds = []
  for (const [sourceIndex, cell] of cells.entries()) {
    if (cellMask.has(sourceIndex) || (cell.faceId && faceMask.has(cell.faceId))) continue
    const memberOf = memberships.get(cell.faceId) || []
    if (memberOf.some(id => hiddenSet.has(id)) || (isolated && !memberOf.includes(isolated))) continue
    for (let index = cell.offset; index <= cell.offset + cell.size; index++) output.push(polys[index])
    const color = selection.has(sourceIndex) || (selected && memberOf.includes(selected)) ? [1, 0.26, 0.03] : colors[cell.faceId] || fallback
    rgb.push(...color.map(value => Math.round(value * 255)))
    sourceCellIds.push(sourceIndex)
  }
  return { polys: new Uint32Array(output), colors: new Uint8Array(rgb), count: rgb.length / 3, sourceCellIds }
}

// Mesh-only inspection: no inferred CAD identity or physical Patch assignment.
export function buildSurfaceTopology(points, polys, cells) {
  const edges = new Map()
  const pointKeys = new Map()
  const vertexKey = id => {
    if (!pointKeys.has(id)) pointKeys.set(id, `${points[id * 3]},${points[id * 3 + 1]},${points[id * 3 + 2]}`)
    return pointKeys.get(id)
  }
  const surfaces = cells.map((cell, index) => {
    const vertices = Array.from(polys.subarray(cell.offset + 1, cell.offset + cell.size + 1))
    const normal = [0, 0, 0]
    for (let i = 0; i < vertices.length; i++) {
      const a = vertices[i], b = vertices[(i + 1) % vertices.length]
      const ka = vertexKey(a), kb = vertexKey(b)
      const key = ka < kb ? `${ka}|${kb}` : `${kb}|${ka}`
      if (!edges.has(key)) edges.set(key, [])
      edges.get(key).push(index)
      for (let axis = 0; axis < 3; axis++) {
        const j = (axis + 1) % 3, k = (axis + 2) % 3
        normal[axis] += (points[a * 3 + j] - points[b * 3 + j]) * (points[a * 3 + k] + points[b * 3 + k])
      }
    }
    const length = Math.hypot(...normal)
    return { vertices, normal: length > 0 ? normal.map(value => value / length) : null, neighbors: [] }
  })
  for (const members of edges.values()) {
    // Do not cross a non-manifold junction or jump between disconnected coplanar sheets.
    if (members.length !== 2 || members[0] === members[1]) continue
    surfaces[members[0]].neighbors.push(members[1])
    surfaces[members[1]].neighbors.push(members[0])
  }
  return surfaces
}

export function connectedSurfaceCells(points, topology, seedIndex, visibleIndices, tolerance = 1e-5) {
  const seed = topology[seedIndex]
  const allowed = new Set(visibleIndices)
  if (!seed?.normal || !allowed.has(seedIndex)) return []
  const origin = seed.vertices[0] * 3
  const inSeedPlane = cell => cell.normal
    && cell.normal.reduce((sum, value, axis) => sum + value * seed.normal[axis], 0) >= Math.cos(Math.PI / 180)
    && cell.vertices.every(id => Math.abs(seed.normal.reduce((sum, value, axis) =>
      sum + value * (points[id * 3 + axis] - points[origin + axis]), 0)) <= tolerance)
  if (!inSeedPlane(seed)) return [seedIndex]
  const queue = [seedIndex], visited = new Set(queue), selected = []
  for (let cursor = 0; cursor < queue.length; cursor++) {
    const index = queue[cursor], cell = topology[index]
    if (!allowed.has(index) || !inSeedPlane(cell)) continue
    selected.push(index)
    for (const neighbor of cell.neighbors) if (!visited.has(neighbor)) {
      visited.add(neighbor)
      queue.push(neighbor)
    }
  }
  return selected.sort((a, b) => a - b)
}

export function meshGroupCoverage(groups, cellLists) {
  const counts = new Map()
  for (const cells of cellLists) for (const cell of cells) if (cell.faceId) counts.set(cell.faceId, (counts.get(cell.faceId) || 0) + 1)
  return groups.map(group => ({
    ...group,
    matchedFaces: group.face_ids.filter(id => counts.has(id)).length,
    meshCells: group.face_ids.reduce((count, id) => count + (counts.get(id) || 0), 0),
  }))
}

export function meshBodySelection(workflow, hit, entries) {
  const modules = workflow.geometry?.params?.modules || []
  const candidates = hit.faceId
    ? modules.filter(body => (body.faces || []).some(face => face.face_id === hit.faceId))
    : modules.filter(body => (body.patch_id || body.name) === hit.patch)
  const body = candidates.length === 1 ? candidates[0] : null
  const ids = new Set((body?.faces || []).map(face => face.face_id))
  const cellsByPatch = {}
  for (const entry of entries) {
    const wholePatch = body ? (body.patch_id || body.name) === entry.patch : entry.patch === hit.patch
    const selected = entry.visibleIndices.filter(index => wholePatch || ids.has(entry.cells[index].faceId))
    if (selected.length) cellsByPatch[entry.patch] = selected
  }
  return {
    bodyId: body ? body.entity_id || body.body_id || body.name : '',
    name: body?.display_name || body?.name || hit.patch,
    cellsByPatch,
  }
}
