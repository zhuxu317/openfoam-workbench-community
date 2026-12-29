const PATCH_PALETTE = [
  [0.231, 0.510, 0.965],
  [0.925, 0.286, 0.286],
  [0.063, 0.725, 0.506],
  [0.961, 0.620, 0.043],
  [0.545, 0.361, 0.965],
  [0.925, 0.392, 0.659],
  [0.024, 0.714, 0.831],
  [0.518, 0.573, 0.651],
]

const MATERIAL_COLORS = [
  [/(^|[_\s-])cardboard([_\s-]|$)/i, [0.72, 0.52, 0.27]],
  [/(^|[_\s-])wood([_\s-]|$)/i, [0.55, 0.30, 0.12]],
  [/(^|[_\s-])steel([_\s-]|$)/i, [0.14, 0.16, 0.18]],
  [/(^|[_\s-])aluminum([_\s-]|$)/i, [0.68, 0.71, 0.74]],
  [/(^|[_\s-])concrete([_\s-]|$)|floor|ceiling/i, [0.58, 0.60, 0.62]],
  [/(^|[_\s-])glass([_\s-]|$)/i, [0.52, 0.75, 0.84]],
  [/(^|[_\s-])hdpe([_\s-]|$)/i, [0.16, 0.42, 0.68]],
  [/(^|[_\s-])polystyrene([_\s-]|$)/i, [0.90, 0.84, 0.62]],
  [/(^|[_\s-])pvc([_\s-]|$)/i, [0.72, 0.75, 0.78]],
  [/(^|[_\s-])rubber([_\s-]|$)/i, [0.12, 0.13, 0.14]],
  [/corrugated/i, [0.72, 0.52, 0.27]],
  [/pallet/i, [0.55, 0.30, 0.12]],
  [/rack|sprinkler|pipe/i, [0.14, 0.16, 0.18]],
  [/floor|ceiling/i, [0.58, 0.60, 0.62]],
  [/atmosphere|inlet|outlet|open/i, [0.38, 0.67, 0.88]],
]

export function patchColor(name) {
  const semantic = MATERIAL_COLORS.find(([pattern]) => pattern.test(String(name)))
  if (semantic) return semantic[1]
  let hash = 2166136261
  for (const char of String(name)) {
    hash ^= char.charCodeAt(0)
    hash = Math.imul(hash, 16777619)
  }
  return PATCH_PALETTE[(hash >>> 0) % PATCH_PALETTE.length]
}

export function patchColorCss(name) {
  return `rgb(${patchColor(name).map((value) => Math.round(value * 255)).join(', ')})`
}

export function geometryGroupColors(ids) {
  const used = new Set()
  return Object.fromEntries([...new Set(ids)].sort().map(id => {
    let hash = 2166136261
    for (const char of String(id)) hash = Math.imul(hash ^ char.charCodeAt(0), 16777619)
    let index = (hash >>> 0) % PATCH_PALETTE.length
    if (used.size < PATCH_PALETTE.length) {
      while (used.has(index)) index = (index + 1) % PATCH_PALETTE.length
    }
    used.add(index)
    return [id, [...PATCH_PALETTE[index]]]
  }))
}
