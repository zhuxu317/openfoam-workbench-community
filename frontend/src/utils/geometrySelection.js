export const GEOMETRY_SELECTION_MODES = Object.freeze(['pointer', 'face', 'body'])

export const GEOMETRY_SELECTION_STYLE = Object.freeze({
  color: 0xff6b00,
  emissive: 0xff3d00,
  emissiveIntensity: 0.72,
  opacity: 1,
})

export function normalizeGeometrySelectionMode(mode) {
  return GEOMETRY_SELECTION_MODES.includes(mode) ? mode : 'pointer'
}

function stableId(value, fallback) {
  const text = String(value ?? '').trim()
  return text || fallback
}

export function buildGeometryTargets(patches = [], modules = []) {
  const moduleIds = new Set(modules.map(module => stableId(module.id || module.name, '')).filter(Boolean))
  const targets = patches.map((patch, index) => {
    const patchId = stableId(patch.patch_id || patch.patchId || patch.id || patch.name, `patch-${index}`)
    const explicitBody = patch.body_id || patch.bodyId || patch.module_name || patch.moduleName
    const bodyId = stableId(explicitBody || (moduleIds.has(patchId) ? patchId : patchId), patchId)
    return {
      patchId,
      bodyId,
      name: stableId(patch.name, patchId),
      color: patch.color || [0.55, 0.55, 0.55],
      defaultVisible: patch.default_visible !== false,
    }
  })
  const patchIdsByBody = new Map()
  for (const target of targets) {
    const ids = patchIdsByBody.get(target.bodyId) || []
    ids.push(target.patchId)
    patchIdsByBody.set(target.bodyId, ids)
  }
  return targets.map(target => ({ ...target, bodyPatchIds: [...patchIdsByBody.get(target.bodyId)] }))
}

export function selectionForTarget(target, mode) {
  if (!target || normalizeGeometrySelectionMode(mode) === 'pointer') return null
  const kind = mode === 'body' ? 'body' : 'face'
  return {
    kind,
    patchId: target.patchId,
    bodyId: target.bodyId,
    patchIds: kind === 'body' ? [...target.bodyPatchIds] : [target.patchId],
  }
}

export function visibilityForTargets(targets, current = {}) {
  return Object.fromEntries(targets.map(target => [
    target.patchId,
    target.patchId in current ? current[target.patchId] !== false : target.defaultVisible !== false,
  ]))
}

export function toggleTargetVisibility(current, patchId) {
  return { ...current, [patchId]: current[patchId] === false }
}

export function showAllTargets(targets) {
  return Object.fromEntries(targets.map(target => [target.patchId, true]))
}
