export function blockMeshDimensionPayload(geometry, values) {
  const params = geometry?.params || {}
  if (!geometry?.case_path || params.source !== 'openfoam-blockmesh') {
    throw new Error('current geometry is not an OpenFOAM blockMesh case')
  }
  const dimensions = params.blockmesh_summary?.editable_dimensions || []
  const available = new Map(dimensions.map(row => [row.key, row]))
  const entries = Object.entries(values || {})
  if (!entries.length) throw new Error('no blockMesh dimension values supplied')
  const unknown = entries.map(([key]) => key).filter(key => !available.has(key))
  if (unknown.length) throw new Error(`unknown blockMesh dimension(s): ${unknown.join(', ')}`)
  const numericValues = Object.fromEntries(entries.map(([key, value]) => [key, Number(value)]))
  if (Object.values(numericValues).some(value => !Number.isFinite(value))) {
    throw new Error('blockMesh dimensions must be finite numbers')
  }
  for (const [key, value] of Object.entries(numericValues)) {
    const contract = available.get(key)
    if (value < contract.min || value > contract.max) {
      throw new Error(`${contract.label || key} must be between ${contract.min} and ${contract.max} ${contract.unit || ''}`.trim())
    }
  }
  return {
    case_path: geometry.case_path,
    source_fingerprint: params.source_fingerprint,
    values: numericValues,
  }
}


export function blockMeshGenerationPayload(geometry) {
  if (!geometry?.case_path || geometry.params?.source !== 'openfoam-blockmesh') {
    throw new Error('current geometry is not an OpenFOAM blockMesh case')
  }
  return { case_path: geometry.case_path, confirm: true, force: false }
}


export function meshPatchTypeMap(geometry, labels = []) {
  const catalog = geometry?.patch_catalog || []
  const rows = catalog.length ? catalog : labels
  const normalized = {
    wall: 'wall',
    patch: 'patch',
    symmetry: 'symmetry',
    symmetryPlane: 'symmetry',
    empty: 'empty',
  }
  return Object.fromEntries(
    rows
      .map(row => [row.name || row.patch, normalized[row.mesh_patch_type]])
      .filter(([patch, type]) => patch && type),
  )
}
