import { regionalInventory } from './regionalSelections.js'
import { geometryGroupColors, patchColor } from './patchColors.js'
import { savedBoxPreviewModules } from './draftGeometryPreview.js'

function displayModules(workflow) {
  return workflow.geometry?.params?.modules?.length
    ? workflow.geometry.params.modules : savedBoxPreviewModules(workflow)
}

const GENERIC_SOURCE_LABEL = /^(?:body|part|box|face|solid|object|shape|feature)[ _.-]*\d*$/i

function text(value) {
  return String(value ?? '').trim()
}

function conciseNumber(value) {
  const number = Number(value)
  if (!Number.isFinite(number)) return '?'
  if (Math.abs(number) < 1e-12) return '0'
  return Number(number.toPrecision(4)).toString()
}

export function isMeaningfulCadLabel(value) {
  const label = text(value)
  return Boolean(label) && !GENERIC_SOURCE_LABEL.test(label)
}

function dominantDirection(normal) {
  if (!Array.isArray(normal) || normal.length !== 3) return null
  const values = normal.map(Number)
  if (!values.every(Number.isFinite)) return null
  const axis = values.reduce((best, value, index) => (
    Math.abs(value) > Math.abs(values[best]) ? index : best
  ), 0)
  if (Math.abs(values[axis]) < 0.9) return null
  return [
    values[axis] < 0 ? ['west', 'x'] : ['east', 'x'],
    values[axis] < 0 ? ['south', 'y'] : ['north', 'y'],
    values[axis] < 0 ? ['bottom', 'z'] : ['top', 'z'],
  ][axis]
}

function bodyGeometryName(body, index) {
  const faces = Array.isArray(body.faces) ? body.faces : []
  const size = [0, 1, 2].map(axis => (
    Number(body.bbox_max?.[axis]) - Number(body.bbox_min?.[axis])
  ))
  if (faces.length === 6 && faces.every(face => String(face.surface_type).toLowerCase() === 'plane')
      && size.every(value => Number.isFinite(value) && value > 0)) {
    return `Rectangular body ${String(index + 1).padStart(2, '0')} · ${size.map(conciseNumber).join(' × ')} m`
  }
  const types = [...new Set(faces.map(face => text(face.surface_type)).filter(Boolean))].sort()
  const shape = types.length === 1 ? types[0] : 'CAD'
  return `${shape} body ${String(index + 1).padStart(2, '0')}`
}

export function bodyDisplayMetadata(body, index = 0) {
  if (body.name_origin === 'user' && text(body.display_name)) {
    return { displayName: text(body.display_name), nameOrigin: 'user', confidence: 1 }
  }
  const sourceLabel = text(body.source_label || body.label)
  if (isMeaningfulCadLabel(sourceLabel)) {
    return { displayName: sourceLabel, nameOrigin: 'source', confidence: 1 }
  }
  return {
    displayName: bodyGeometryName(body, index),
    nameOrigin: 'inferred',
    confidence: 0.82,
  }
}

export function faceDisplayMetadata(body, face, index = 0) {
  if (face.name_origin === 'user' && text(face.display_name)) {
    return { displayName: text(face.display_name), nameOrigin: 'user', confidence: 1 }
  }
  const surface = text(face.surface_type || 'surface').replace(/^Geom/i, '').toLowerCase()
  const direction = dominantDirection(face.normal)
  if (direction) {
    const [side] = direction
    return {
      displayName: `${side} ${surface}`,
      nameOrigin: 'inferred',
      confidence: 0.9,
    }
  }
  return {
    displayName: `${surface} ${String(index + 1).padStart(2, '0')}`,
    nameOrigin: 'inferred',
    confidence: 0.72,
  }
}

export function isEffectivelyVisibleObject(object, root) {
  let current = object
  while (current && current !== root) {
    if (current.visible === false) return false
    current = current.parent
  }
  return current === root && root?.visible !== false
}

function providerLabel(provider) {
  return {
    freecad: 'Imported CAD',
    imported_cad: 'Imported CAD',
    openscad: 'OpenSCAD',
    room_capture: 'Room Capture',
    'openfoam-blockmesh': 'OpenFOAM',
    openfoam_tutorial: 'OpenFOAM Tutorial',
  }[provider] || 'Geometry'
}

function sourceIdentity(params) {
  const provider = text(params.source || 'geometry')
  const filename = text(
    params.freecad_source_name
      || params.source_file
      || params.scad_path?.split('/').pop()
      || params.room_capture_source_name
      || 'geometry',
  )
  return {
    sourceId: `geometry-source:${provider}:${filename}`,
    provider,
    providerLabel: providerLabel(provider),
    filename,
  }
}

export function geometryCfdPatchGroups(workflow = {}) {
  const params = workflow.geometry?.params || {}
  const editable = params.cad_patch_manifest?.groups || []
  return editable.length ? editable : (params.geometry_inspection?.cfd_patch_groups || [])
}

export function geometryDisplayGroups(workflow = {}) {
  return paramsInspection(workflow).display_groups || []
}

export function physicalBoundaryPatches(workflow = {}) {
  if (workflow.configurationDraft) {
    return (workflow.caseStatus?.mesh_boundary_patches || []).map(patch => patch.name)
  }
  return workflow.geometry?.patches || []
}

/** Named selections organize geometry; they never define solver regions or BCs. */
export function geometryGroupMembers(workflow, kind) {
  if (kind === 'surface') return regionalInventory(workflow).rows.map(({ id, region, name }) => ({ id, region, name }))
  return (workflow.geometry?.params?.modules || []).flatMap(body => {
    const id = body.entity_id || body.body_id || body.name
    if (kind === 'body') return [{ id, name: body.display_name || body.source_label || body.name || id, bodyId: id }]
    return (body.faces || []).map(face => ({
      id: face.face_id, name: faceDisplayMetadata(body, face).displayName,
      bodyId: id, bodyName: body.display_name || body.source_label || body.name || id,
    }))
  })
}

export function semanticBodyGroups(workflow = {}) {
  const modules = displayModules(workflow)
  const known = new Set(modules.map(body => body.entity_id || body.body_id || body.name))
  const config = workflow.configurationDraft || {}
  const managed = workflow.managedGeometryGroups?.length
    ? workflow.managedGeometryGroups : (config.geometry_groups || [])
  const manual = (workflow.geometryGroups || []).filter(group => group.entity_kind === 'body')
  const materialTargets = (config.schema_version === 2 ? [] : (config.materials || [])).map(material => ({
    group_id: `material:${material.name}`, name: material.name,
    semantic_role: null, kind: 'semantic', entity_kind: 'body',
    member_ids: material.parameters?.geometry_targets?.status !== 'unknown'
      && Array.isArray(material.parameters?.geometry_targets?.value)
      ? material.parameters.geometry_targets.value : material.target ? [material.target] : [],
    inferred: true,
  }))
  const materialCount = new Map()
  for (const group of materialTargets) for (const id of new Set(group.member_ids)) {
    materialCount.set(id, (materialCount.get(id) || 0) + 1)
  }
  const candidates = [
    ...managed.map(group => ({ ...group, kind: 'semantic', entity_kind: 'body' })),
    ...manual.map(group => ({ ...group, kind: 'selection' })),
    ...materialTargets.map(group => ({ ...group,
      member_ids: group.member_ids.filter(id => materialCount.get(id) === 1) })),
  ]
  const assigned = new Set()
  return candidates.map(group => {
    const members = [...new Set(group.member_ids || [])]
    const usable = members.filter(id => known.has(id) && !assigned.has(id))
    for (const id of usable) assigned.add(id)
    return { ...group, member_ids: usable, missing_ids: members.filter(id => !known.has(id)),
      face_ids: modules.filter(body => usable.includes(body.entity_id || body.body_id || body.name))
        .flatMap(body => body.faces?.length ? body.faces.map(face => face.face_id) : [body.patch_id || body.name]) }
  }).filter(group => group.member_ids.length || group.missing_ids.length)
}

export function draftSurfaceGroups(workflow = {}) {
  if (!workflow.configurationDraft) return []
  const bodies = buildGeometryBrowser(workflow).flatMap(source => source.bodies)
  const byId = new Map(bodies.map(body => [body.stableId, body]))
  const assigned = new Set()
  const groups = semanticBodyGroups(workflow).filter(group => group.kind === 'semantic').map(group => {
    const members = group.member_ids.map(id => byId.get(id)).filter(Boolean)
    for (const body of members) assigned.add(body.stableId)
    const sourceNames = new Set(members.map(body =>
      /^([A-Za-z][A-Za-z0-9]*)Envelope(?:_|$)/.exec(body.sourceLabel)?.[1] || null))
    const inferredName = group.inferred && sourceNames.size === 1 && !sourceNames.has(null)
      ? `${[...sourceNames][0].replace(/([a-z])([A-Z])/g, '$1 $2')} surfaces`
      : group.name
    return { ...group, displayName: inferredName, bodies: members }
  }).filter(group => group.bodies.length || group.missing_ids.length)
  const other = bodies.filter(body => !assigned.has(body.stableId))
  if (other.length) groups.push({ group_id: 'ungrouped', displayName: 'Other surfaces', bodies: other, missing_ids: [] })
  return groups
}

export function saveGeometryGroup(workflow, draft) {
  if (!['body', 'face', 'surface'].includes(draft.entity_kind)) throw new Error('Choose one member type.')
  const name = String(draft.name || '').trim()
  if (!name || name.length > 80) throw new Error('Group name must contain 1 to 80 characters.')
  const groups = workflow.geometryGroups || []
  if (groups.some(group => group.group_id !== draft.group_id && group.name.toLowerCase() === name.toLowerCase())) {
    throw new Error('A named group already uses this name.')
  }
  const members = [...new Set(draft.member_ids || [])].sort()
  const known = new Set(geometryGroupMembers(workflow, draft.entity_kind).map(member => member.id))
  if (!members.length) throw new Error('Select at least one member.')
  if (members.some(id => !known.has(id))) throw new Error('Group contains missing or incompatible members. Review the selection.')
  const existing = groups.find(group => group.group_id === draft.group_id)
  if (existing && existing.entity_kind !== draft.entity_kind) throw new Error('An existing group cannot change entity kind.')
  const id = existing?.group_id || `selection:${Array.from(crypto.getRandomValues(new Uint8Array(16)), value => value.toString(16).padStart(2, '0')).join('')}`
  const saved = { group_id: id, name, entity_kind: draft.entity_kind, member_ids: members }
  if (draft.entity_kind === 'surface') {
    const inventory = regionalInventory(workflow)
    if (inventory.source === 'review' || inventory.stamp !== draft.surface_basis) throw new Error('Review changed regional surfaces.')
    saved.surface_basis = inventory.stamp
  }
  return [...groups.filter(group => group.group_id !== saved.group_id), saved]
}

export function geometrySourceColors(workflow = {}, fallback = {}) {
  const colors = { ...fallback }
  const valid = value => Array.isArray(value) && value.length === 3 && value.every(channel => typeof channel === 'number' && Number.isFinite(channel) && channel >= 0 && channel <= 1)
  // Source swatches are sRGB; Three.js material RGB inputs use linear values.
  const linear = value => value.map(channel => channel <= 0.04045 ? channel / 12.92 : ((channel + 0.055) / 1.055) ** 2.4)
  for (const body of workflow.geometry?.params?.modules || []) {
    if (valid(body.display_color)) colors[body.patch_id || body.name] = linear(body.display_color)
    for (const face of body.faces || []) {
      const color = valid(face.display_color) ? face.display_color : body.display_color
      if (valid(color)) colors[face.face_id] = linear(color)
    }
  }
  return colors
}

export function geometryMaterialColors(workflow = {}) {
  const modules = displayModules(workflow)
  const bodyGroups = new Map(semanticBodyGroups(workflow).map(group => [group.group_id, group.member_ids]))
  const targets = new Map()
  for (const material of workflow.configurationDraft?.materials || []) {
    const parameter = material.parameters?.geometry_targets
    const groupId = material.target?.startsWith('group:') ? material.target.slice(6) : null
    const ids = groupId
      ? bodyGroups.get(groupId) || []
      : [material.target, ...(parameter?.status !== 'unknown' && Array.isArray(parameter?.value) ? parameter.value : [])]
    for (const id of new Set(ids.filter(id => typeof id === 'string' && id))) {
      if (!targets.has(id)) targets.set(id, new Set())
      targets.get(id).add(material.name)
    }
  }
  const colors = {}
  for (const module of modules) {
    const names = new Set([module.name, module.entity_id, module.body_id]
      .flatMap(id => [...(targets.get(id) || [])]))
    // This is display grouping, not region generation or a physical assignment.
    const material = names.size === 1 ? [...names][0] : names.size === 0 ? module.material : null
    if (!material) continue
    const color = patchColor(material)
    for (const id of module.faces?.length ? module.faces.map(face => face.face_id) : [module.patch_id || module.name]) colors[id] = color
  }
  return colors
}

export function geometryPreviewColors(workflow = {}, mode = 'groups') {
  const materials = geometryMaterialColors(workflow)
  const groups = geometryGroupAppearance(workflow).faceColors
  return mode === 'source'
    ? geometrySourceColors(workflow, { ...materials, ...groups })
    : { ...geometrySourceColors(workflow, materials), ...groups }
}

export function geometryGroupAppearance(workflow = {}) {
  const signature = group => JSON.stringify([...new Set(group.face_ids || [])].sort())
  const groups = geometryDisplayGroups(workflow).map(group => ({
    ...group, kind: 'display', entity_kind: 'face', patch_ids: [],
  })).sort((a, b) => a.group_id.localeCompare(b.group_id))
  for (const patch of [...geometryCfdPatchGroups(workflow)].sort((a, b) => a.patch_id.localeCompare(b.patch_id))) {
    const display = groups.find(group => group.kind === 'display' && signature(group) === signature(patch))
    if (display) display.patch_ids.push(patch.patch_id)
    else groups.push({ ...patch, kind: 'patch', entity_kind: 'face', group_id: `cfd:${patch.patch_id}`, patch_ids: [patch.patch_id] })
  }
  const modules = workflow.geometry?.params?.modules || []
  for (const group of [...semanticBodyGroups(workflow),
    ...(workflow.geometryGroups || []).filter(item => item.entity_kind === 'face').map(item => ({ ...item, kind: 'selection' }))]) {
    const known = new Set(geometryGroupMembers(workflow, group.entity_kind).map(member => member.id))
    const missing = group.member_ids.filter(id => !known.has(id))
    const renderIds = group.entity_kind === 'body'
      ? modules.filter(body => group.member_ids.includes(body.entity_id || body.body_id || body.name))
        .flatMap(body => body.faces?.length ? body.faces.map(face => face.face_id) : [body.patch_id || body.name])
      : group.member_ids.filter(id => known.has(id))
    groups.push({ ...group, patch_ids: [], face_ids: renderIds, missing_ids: [...(group.missing_ids || []), ...missing] })
  }
  const colors = geometryGroupColors(groups.map(group => group.group_id))
  const faceColors = {}
  const patchGroups = {}
  for (const group of groups) {
    group.color = colors[group.group_id]
    group.patches = geometryCfdPatchGroups(workflow).filter(patch => group.patch_ids.includes(patch.patch_id))
    group.member_ids ||= [...group.face_ids]
    group.missing_ids ||= []
    for (const patchId of group.patch_ids) patchGroups[patchId] = group
  }
  // Face selections override coarse display groups; body selections are fallback.
  const priority = group => group.kind === 'selection' ? (group.entity_kind === 'face' ? 0 : 3) : group.kind === 'display' ? 1 : 2
  for (const group of [...groups].sort((a, b) => priority(a) - priority(b) || a.group_id.localeCompare(b.group_id))) {
    for (const faceId of group.face_ids) faceColors[faceId] ??= group.color
  }
  return { groups, faceColors, patchGroups }
}

function paramsInspection(workflow) {
  return workflow.geometry?.params?.geometry_inspection || {}
}

export function hasGeometryInspectionFaces(workflow = {}) {
  return (workflow.geometry?.params?.modules || []).some(module => module.faces?.length)
}

export function buildGeometryBrowser(workflow = {}) {
  const params = workflow.geometry?.params || {}
  const fallbackSource = sourceIdentity(params)
  const assignments = new Map()
  for (const group of geometryCfdPatchGroups(workflow)) {
    for (const faceId of group.face_ids || []) assignments.set(faceId, group)
  }
  const bodies = displayModules(workflow).map((module, bodyIndex) => {
    const stableId = text(module.entity_id || module.body_id || module.name || `body-${bodyIndex}`)
    const hybridProvider = text(module.source_provider || module.source_kind || 'geometry')
    const hybridLabel = text(module.source_label || module.label || module.name || 'geometry')
    const sourceId = text(module.source_id || (
      params.source === 'hybrid_imported_cad_openscad'
        ? `geometry-source:${hybridProvider}:${hybridLabel}`
        : fallbackSource.sourceId
    ))
    const bodyName = bodyDisplayMetadata(module, bodyIndex)
    const faces = (module.faces || []).map((face, faceIndex) => {
      const stableFaceId = text(face.face_id || face.patch_id || face.name || `${stableId}:face-${faceIndex}`)
      const name = faceDisplayMetadata({ ...module, ...bodyName, display_name: bodyName.displayName }, face, faceIndex)
      const assignment = assignments.get(stableFaceId)
      return {
        stableId: stableFaceId,
        bodyId: stableId,
        sourceId,
        sourceLabel: text(face.source_label || ''),
        displayName: name.displayName,
        nameOrigin: face.name_origin || name.nameOrigin,
        confidence: Number(face.name_confidence ?? name.confidence),
        cfdRole: assignment?.semantic || '',
        patchId: assignment?.patch_id || '',
        patchName: assignment?.name || '',
        metadata: face,
      }
    })
    return {
      stableId,
      sourceId,
      sourceLabel: text(module.source_label || module.label || module.name),
      displayName: module.display_name || bodyName.displayName,
      nameOrigin: module.name_origin || bodyName.nameOrigin,
      confidence: Number(module.name_confidence ?? bodyName.confidence),
      metadata: module,
      faces,
      renderIds: faces.length ? faces.map(face => face.stableId) : [text(module.patch_id || module.name || stableId)],
    }
  })
  const configuredSources = paramsInspection(workflow).sources || []
  const sources = configuredSources.map(source => {
    const sourceId = text(source.source_id)
    const provider = text(source.provider || 'geometry')
    const filename = text(source.label || 'geometry')
    return {
      sourceId,
      provider,
      providerLabel: providerLabel(provider),
      filename,
      displayName: `${providerLabel(provider)} · ${filename}`,
      bodies: bodies.filter(body => body.sourceId === sourceId),
      metadata: source,
    }
  })
  if (!sources.length && params.source === 'hybrid_imported_cad_openscad') {
    for (const body of bodies) {
      if (sources.some(source => source.sourceId === body.sourceId)) continue
      const provider = text(body.metadata.source_provider || body.metadata.source_kind || 'geometry')
      const filename = text(body.metadata.source_label || body.sourceLabel || 'geometry')
      sources.push({
        sourceId: body.sourceId,
        provider,
        providerLabel: providerLabel(provider),
        filename,
        displayName: `${providerLabel(provider)} · ${filename}`,
        bodies: bodies.filter(candidate => candidate.sourceId === body.sourceId),
        metadata: { inferred: true },
      })
    }
  }
  const configuredIds = new Set(sources.map(source => source.sourceId))
  const unconfigured = bodies.filter(body => !configuredIds.has(body.sourceId))
  if (unconfigured.length || !sources.length) {
    sources.push({
      ...fallbackSource,
      displayName: `${fallbackSource.providerLabel} · ${fallbackSource.filename}`,
      bodies: sources.length ? unconfigured : bodies,
      metadata: params.freecad_source || {},
    })
  }
  const displayGroups = geometryGroupAppearance(workflow).groups
  const openEnclosureFaceIds = paramsInspection(workflow).open_enclosure_face_ids || []
  return sources.filter(source => source.bodies.length).map(source => ({
    ...source,
    displayGroups: displayGroups.filter(group => (group.face_ids || []).some(faceId => (
      source.bodies.some(body => body.renderIds.includes(faceId))
    ))),
    openEnclosureFaceIds: openEnclosureFaceIds.filter(faceId => (
      source.bodies.some(body => body.faces.some(face => face.stableId === faceId))
    )),
  }))
}

export function cadPatchGroupForFace(workflow = {}, faceId = '') {
  const groups = geometryCfdPatchGroups(workflow)
  return groups.find(group => (group.face_ids || []).includes(faceId)) || null
}

export function emptyGeometryVisibility() {
  return {
    faceVisibility: {}, hiddenBodyIds: [], hiddenSourceIds: [], isolatedBodyId: '',
    hiddenDisplayGroupIds: [], isolatedDisplayGroupId: '', openEnclosure: false,
  }
}

export function applyGeometryVisibilityCommand(state, sources, command) {
  const next = {
    faceVisibility: { ...(state?.faceVisibility || {}) },
    hiddenBodyIds: [...new Set(state?.hiddenBodyIds || [])],
    hiddenSourceIds: [...new Set(state?.hiddenSourceIds || [])],
    isolatedBodyId: text(state?.isolatedBodyId),
    hiddenDisplayGroupIds: [...new Set(state?.hiddenDisplayGroupIds || [])],
    isolatedDisplayGroupId: text(state?.isolatedDisplayGroupId),
    openEnclosure: state?.openEnclosure === true,
  }
  const toggleSet = (key, id, hidden) => {
    const values = new Set(next[key])
    if (hidden) values.add(id)
    else values.delete(id)
    next[key] = [...values].sort()
  }
  if (command.type === 'face') next.faceVisibility[command.faceId] = command.visible !== false
  if (command.type === 'body') toggleSet('hiddenBodyIds', command.bodyId, command.visible === false)
  if (command.type === 'source') toggleSet('hiddenSourceIds', command.sourceId, command.visible === false)
  if (command.type === 'isolate') next.isolatedBodyId = command.bodyId || ''
  if (command.type === 'clear-isolate') next.isolatedBodyId = ''
  if (command.type === 'display-group') toggleSet('hiddenDisplayGroupIds', command.groupId, command.visible === false)
  if (command.type === 'isolate-display-group') next.isolatedDisplayGroupId = command.groupId || ''
  if (command.type === 'clear-display-group-isolate') next.isolatedDisplayGroupId = ''
  if (command.type === 'open-enclosure') next.openEnclosure = command.enabled !== false
  if (command.type === 'show-all') {
    next.hiddenBodyIds = []
    next.hiddenSourceIds = []
    next.isolatedBodyId = ''
    next.hiddenDisplayGroupIds = []
    next.isolatedDisplayGroupId = ''
    next.openEnclosure = false
    next.faceVisibility = Object.fromEntries(
      sources.flatMap(source => source.bodies.flatMap(body => body.faces.map(face => [face.stableId, true]))),
    )
  }
  return next
}

export function reconcileGeometryVisibility(state, sources) {
  const sourceIds = new Set(sources.map(source => source.sourceId))
  const bodies = sources.flatMap(source => source.bodies)
  const bodyIds = new Set(bodies.map(body => body.stableId))
  const faceIds = new Set(bodies.flatMap(body => body.renderIds || body.faces.map(face => face.stableId)))
  const displayGroupIds = new Set(sources.flatMap(source => (source.displayGroups || []).map(group => group.group_id)))
  return {
    faceVisibility: Object.fromEntries(
      Object.entries(state?.faceVisibility || {}).filter(([faceId]) => faceIds.has(faceId)),
    ),
    hiddenBodyIds: [...new Set(state?.hiddenBodyIds || [])].filter(bodyId => bodyIds.has(bodyId)).sort(),
    hiddenSourceIds: [...new Set(state?.hiddenSourceIds || [])].filter(sourceId => sourceIds.has(sourceId)).sort(),
    isolatedBodyId: bodyIds.has(text(state?.isolatedBodyId)) ? text(state.isolatedBodyId) : '',
    hiddenDisplayGroupIds: [...new Set(state?.hiddenDisplayGroupIds || [])]
      .filter(groupId => displayGroupIds.has(groupId)).sort(),
    isolatedDisplayGroupId: displayGroupIds.has(text(state?.isolatedDisplayGroupId))
      ? text(state.isolatedDisplayGroupId) : '',
    openEnclosure: state?.openEnclosure === true,
  }
}

export function effectiveFaceVisibility(sources, state) {
  const hiddenBodies = new Set(state?.hiddenBodyIds || [])
  const hiddenSources = new Set(state?.hiddenSourceIds || [])
  const isolatedBody = text(state?.isolatedBodyId)
  const hiddenDisplayGroups = new Set(state?.hiddenDisplayGroupIds || [])
  const isolatedDisplayGroup = text(state?.isolatedDisplayGroupId)
  const explicit = state?.faceVisibility || {}
  const faceDisplayGroups = new Map()
  const openEnclosureFaces = new Set()
  for (const source of sources) {
    for (const faceId of source.openEnclosureFaceIds || []) openEnclosureFaces.add(faceId)
    for (const group of source.displayGroups || []) {
      for (const faceId of group.face_ids || []) {
        if (!faceDisplayGroups.has(faceId)) faceDisplayGroups.set(faceId, [])
        faceDisplayGroups.get(faceId).push(group.group_id)
      }
    }
  }
  return Object.fromEntries(sources.flatMap(source => source.bodies.flatMap(body => (
    (body.renderIds || body.faces.map(face => face.stableId)).map(renderId => [
      renderId,
      !hiddenSources.has(source.sourceId)
        && !hiddenBodies.has(body.stableId)
        && (!isolatedBody || isolatedBody === body.stableId)
        && !(faceDisplayGroups.get(renderId) || []).some(groupId => hiddenDisplayGroups.has(groupId))
        && (!isolatedDisplayGroup || (faceDisplayGroups.get(renderId) || []).includes(isolatedDisplayGroup))
        && !(state?.openEnclosure === true && openEnclosureFaces.has(renderId))
        && explicit[renderId] !== false,
    ])
  ))))
}

function aggregateVisibility(values) {
  if (!values.length || values.every(Boolean)) return 'visible'
  if (values.every(value => !value)) return 'hidden'
  return 'mixed'
}

export function geometryVisibilitySummary(sources, state) {
  const effective = effectiveFaceVisibility(sources, state)
  const bodyStates = {}
  const sourceStates = {}
  const displayGroupStates = {}
  for (const source of sources) {
    for (const body of source.bodies) {
      bodyStates[body.stableId] = aggregateVisibility(
        (body.renderIds || body.faces.map(face => face.stableId)).map(renderId => effective[renderId] !== false),
      )
    }
    sourceStates[source.sourceId] = aggregateVisibility(source.bodies.map(body => bodyStates[body.stableId] !== 'hidden'))
    if (source.bodies.some(body => bodyStates[body.stableId] === 'mixed')) sourceStates[source.sourceId] = 'mixed'
    for (const group of source.displayGroups || []) {
      displayGroupStates[group.group_id] = aggregateVisibility(
        (group.face_ids || []).map(faceId => effective[faceId] !== false),
      )
    }
  }
  return { effectiveFaceVisibility: effective, bodyStates, sourceStates, displayGroupStates }
}

export function cadPatchGroupReadiness(group, diagnostics = {}) {
  const conflicts = new Set((diagnostics.conflicts || []).flatMap(item => item.patch_ids?.includes(group.patch_id) ? [item.face_id] : []))
  const unresolved = new Set((diagnostics.unresolved_assignments || []).filter(item => item.patch_id === group.patch_id).map(item => item.face_id))
  const stale = (diagnostics.ambiguous_rematches || []).some(item => item.patch_id === group.patch_id)
    || (diagnostics.unresolved_rematches || []).some(item => item.patch_id === group.patch_id)
  if (conflicts.size) return { status: 'conflict', label: 'Conflict' }
  if (unresolved.size || stale) return { status: 'stale', label: 'Needs review' }
  return { status: 'ready', label: 'Ready' }
}
