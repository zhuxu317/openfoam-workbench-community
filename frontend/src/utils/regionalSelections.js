import { reviewedPatches } from './regionalBoundaries.js'

const incompatible = new Set(['duplicate_patch', 'incomplete_mesh', 'missing_mesh_patch', 'mesh_mismatch', 'undeclared', 'interface_pair', 'face_coverage'])

export function regionalInventory(workflow) {
  const status = workflow.caseStatus || {}
  const evidence = status.mesh_evidence
  const preview = evidence?.preview
  const patches = reviewedPatches(workflow)
  const invalid = patches.some(p => !p.region || !p.name || p.id !== p.region + '/' + p.name)
  const rows = invalid || new Set(patches.map(p => p.id)).size !== patches.length ? [] : patches
  const index = new Map(rows.map(p => [p.id, p]))
  const surfaces = new Map((preview?.patches || []).map(p => [p.name, p]))
  const blocked = status.mesh_synchronization === 'stale' || evidence?.freshness === 'stale' ||
    [...(status.boundary_review?.issues || []), ...rows.flatMap(p => p.issues || [])].some(k => incompatible.has(k))
  const complete = !!rows.length && rows.every(p => p.generated && p.mesh_face_count > 0)
  const validated = complete && !blocked && !!preview?.revision && evidence.freshness === 'recorded_inputs_current' &&
    rows.length === surfaces.size && rows.length === preview.patches.length &&
    rows.every(p => surfaces.get(p.id)?.static_url)
  const pending = !status.has_mesh && !blocked && !preview && rows.every(p => !p.generated)
  const source = validated ? 'mesh' : pending ? 'plan' : 'review'
  const peers = new Map()
  for (const p of rows) {
    if (!p.sample_region || !p.sample_patch) continue
    const q = index.get(p.sample_region + '/' + p.sample_patch)
    if (q?.sample_region === p.region && q.sample_patch === p.name &&
        ![...(p.issues || []), ...(q.issues || [])].includes('interface_pair')) peers.set(p.id, q.id)
  }
  const identity = rows.map(p => [p.id, p.mesh_patch_type, p.mesh_face_count, peers.get(p.id),
    p.source_face_count, validated ? new URL(surfaces.get(p.id).static_url, 'http://localhost').searchParams.get('sha') : null])
  const stamp = JSON.stringify([source, validated ? preview.revision : null, identity])
  return { rows, index, peers, source, stamp, surfaces }
}

export function selectionSets(workflow, inventory) {
  return (workflow.geometryGroups || []).filter(g => g.entity_kind === 'surface').map(g => ({
    ...g, needsReview: inventory.source === 'review' || inventory.stamp !== g.surface_basis ||
      !g.member_ids?.length || g.member_ids.some(id => !inventory.index.has(id)),
  }))
}

export function proposeSurfaceSets(inventory, text, requestId) {
  if (text.length > 16384 || inventory.source === 'review') throw Error('invalid')
  const proposed = JSON.parse(text)
  if (!requestId || proposed.request !== requestId || !Array.isArray(proposed.groups) ||
      !proposed.groups.length || proposed.groups.length > 20) throw Error('invalid')
  const names = new Set()
  return proposed.groups.map(entry => {
    const name = typeof entry.name === 'string' && entry.name.trim()
    if (!name || name.length > 80 || names.has(name.toLowerCase()) || !Array.isArray(entry.members) ||
        entry.members.length > inventory.rows.length || !entry.members.length ||
        entry.members.some(id => !inventory.index.has(id)) || typeof entry.basis !== 'string' ||
        !entry.basis.trim() || entry.basis.length > 400) throw Error('invalid')
    const unresolved = entry.unresolved ?? ''
    if (typeof unresolved !== 'string' || unresolved.length > 400) throw Error('invalid')
    names.add(name.toLowerCase())
    return { name, member_ids: [...new Set(entry.members)], basis: entry.basis.trim(), unresolved:unresolved.trim() }
  })
}
