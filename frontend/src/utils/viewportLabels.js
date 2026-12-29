const overlaps = (a, b, gap = 4) => a.x < b.x + b.width + gap && a.x + a.width + gap > b.x
  && a.y < b.y + b.height + gap && a.y + a.height + gap > b.y

// Screen-space labels share one collision budget; physical anchors never move.
export function layoutViewportLabels(labels, width, height, obstacles = []) {
  const occupied = [...obstacles], placed = []
  const ordered = [...labels].sort((a, b) => (b.priority || 0) - (a.priority || 0)
    || (a.id < b.id ? -1 : a.id > b.id ? 1 : 0))
  for (const label of ordered) {
    const { anchorX, anchorY } = label
    const w = Math.min(label.width, width - 16), h = label.height
    if (![anchorX, anchorY, w, h, label.x, label.y].every(Number.isFinite)
        || anchorX < 0 || anchorX > width || anchorY < 0 || anchorY > height
        || w < 20 || h > height - 16) continue
    const offsets = [[0, 0]]
    for (let ring = 1; ring <= 16; ring++) {
      for (const [dx, dy] of [[0, -1], [0, 1], [-1, 0], [1, 0], [-1, -1], [1, -1], [-1, 1], [1, 1]]) {
        offsets.push([dx * ring * 24, dy * ring * 24])
      }
    }
    for (const [dx, dy] of offsets) {
      const x = Math.max(8, Math.min(width - w - 8, label.x + dx - w / 2))
      const y = Math.max(8, Math.min(height - h - 8, label.y + dy - h / 2))
      const box = { x, y, width: w, height: h }
      if (occupied.some(item => overlaps(box, item))) continue
      occupied.push(box)
      placed.push({ ...label, width: w, x: x + w / 2, y: y + h / 2,
        leaderX: Math.max(x, Math.min(x + w, anchorX)),
        leaderY: Math.max(y, Math.min(y + h, anchorY)) })
      break
    }
  }
  return placed
}

export function surfaceLabelAnchor(points, polys, target) {
  let nearest = null, distance = Infinity
  for (let offset = 0; offset < polys.length;) {
    const count = polys[offset], centre = [0, 0, 0]
    if (count < 3 || offset + count >= polys.length) break
    for (let i = 1; i <= count; i++) {
      for (let axis = 0; axis < 3; axis++) centre[axis] += points[polys[offset + i] * 3 + axis] / count
    }
    const d = centre.reduce((sum, value, axis) => sum + (value - target[axis]) ** 2, 0)
    if (d < distance) { nearest = centre; distance = d }
    offset += count + 1
  }
  return nearest
}
