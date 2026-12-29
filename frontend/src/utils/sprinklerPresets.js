export function buildSprinklerArray(preset, layout, existing, maximumZ, definitionHash) {
  if (!preset?.defaults || !preset?.layout) throw new Error('Select an available device preset.')
  const rows = Math.max(1, Math.min(20, Math.floor(Number(layout.rows) || 1)))
  const columns = Math.max(1, Math.min(20, Math.floor(Number(layout.columns) || 1)))
  const z = layout.z == null || layout.z === ''
    ? Number(maximumZ) - preset.layout.ceiling_clearance_m : Number(layout.z)
  const coordinates = [layout.center_x, layout.center_y, layout.spacing_x, layout.spacing_y].map(Number)
  if (![z, ...coordinates].every(Number.isFinite) || coordinates[2] <= 0 || coordinates[3] <= 0) {
    throw new Error('Array coordinates must be finite and spacing must be positive.')
  }
  const names = new Set(existing.map(head => head.name))
  let nextNumber = existing.length + 1
  const heads = []
  for (let row = 0; row < rows; row += 1) {
    for (let column = 0; column < columns; column += 1) {
      let name
      do { name = `sprinkler_${nextNumber++}` } while (names.has(name))
      names.add(name)
      heads.push({
        ...JSON.parse(JSON.stringify(preset.defaults)), name,
        position: [coordinates[0] + (column - (columns - 1) / 2) * coordinates[2],
          coordinates[1] + (row - (rows - 1) / 2) * coordinates[3], z],
        parameter_status: 'illustrative_default',
        profile_id: preset.profile_id,
        profile_provenance: `${preset.provenance} Preset ${preset.id}@${preset.version}; SHA-256 ${definitionHash}. ${preset.reference}`,
        source_fields: [],
        defaulted_fields: Object.keys(preset.defaults).sort(),
      })
    }
  }
  return heads
}
