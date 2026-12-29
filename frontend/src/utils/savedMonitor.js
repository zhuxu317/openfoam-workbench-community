export function monitorNodeId(item) {
  return `draft_monitor:${item.object_id || item.name}`
}

export function selectedSavedMonitor(workflow, node) {
  if (!node?.startsWith('draft_monitor:')) return null
  const id = node.slice('draft_monitor:'.length)
  return (workflow.configurationDraft?.monitors || []).find(item => (item.object_id || item.name) === id) || null
}

function value(item, key) {
  return item.parameters?.[key]?.value ?? null
}

function point(row) {
  return Array.isArray(row) && row.length === 3 && row.every(n => typeof n === 'number' && Number.isFinite(n))
}

export function monitorLocation(item, meshPatches = []) {
  if (!item) return { kind: 'none', description: 'No monitor selected' }
  const positions = value(item, 'positions_m')
  if (Array.isArray(positions) && positions.length && positions.every(point)) {
    return { kind: 'points', points: positions, description: `${positions.length} saved probe point(s) in metres` }
  }
  const single = value(item, 'position_m')
  if (point(single)) return { kind: 'points', points: [single], description: 'Saved point in metres' }
  const target = typeof item.target === 'string' ? item.target : ''
  const patch = value(item, 'patch_name') || value(item, 'patch') || (target.startsWith('patch:') ? target.slice(6) : null)
  if (typeof patch === 'string') {
    return meshPatches.some(row => row.name === patch)
      ? { kind: 'patch', patch, description: `Exact mesh patch: ${patch}` }
      : { kind: 'unresolved', description: `Patch ${patch} is not in the current mesh` }
  }
  const bounds = value(item, 'bounds_m')
  if (bounds && point(bounds.min) && point(bounds.max) && bounds.min.every((n, i) => n < bounds.max[i])) {
    return { kind: 'bounds', bounds, description: 'Saved volume bounds in metres' }
  }
  const regions = value(item, 'regions')
  if (Array.isArray(regions) && regions.length) {
    return { kind: 'region', description: `Regions: ${regions.join(', ')}. No spatial bounds saved for highlighting.` }
  }
  if (target.startsWith('region:')) return { kind: 'region', description: `Region: ${target.slice(7)}. No spatial bounds saved for highlighting.` }
  const operation = value(item, 'operation')
  if (['volIntegrate', 'fieldMinMax', 'solverInfo'].includes(operation)) {
    return { kind: 'global', description: 'Whole field or solver; no single spatial point' }
  }
  return { kind: 'none', description: 'No explicit spatial target saved' }
}
