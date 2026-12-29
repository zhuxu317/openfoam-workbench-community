import assert from 'node:assert/strict'
import test from 'node:test'

test('source appearance is optional, validates RGB and never mutates geometry or group colors', () => {
  const workflow = { geometry: { params: { modules: [
    { name: 'wall', display_color: [0.5, 0, 1], faces: [{ face_id: 'roof', display_color: [1, 1, 1] }, { face_id: 'side' }] },
    { name: 'invalid', display_color: [255, 0, 0] },
  ] } } }
  const snapshot = JSON.stringify(workflow)
  const fallback = { invalid: [0.1, 0.2, 0.3] }
  const colors = geometrySourceColors(workflow, fallback)
  assert.deepEqual(colors.roof, [1, 1, 1])
  assert.ok(Math.abs(colors.wall[0] - 0.21404114048) < 1e-8)
  assert.deepEqual(colors.side, colors.wall)
  assert.deepEqual(colors.invalid, fallback.invalid)
  assert.deepEqual(geometrySourceColors({}, fallback), fallback)
  assert.equal(JSON.stringify(workflow), snapshot)
  assert.deepEqual(fallback, { invalid: [0.1, 0.2, 0.3] })
})

import {
  applyGeometryVisibilityCommand,
  buildGeometryBrowser,
  draftSurfaceGroups,
  cadPatchGroupForFace,
  cadPatchGroupReadiness,
  effectiveFaceVisibility,
  faceDisplayMetadata,
  geometryCfdPatchGroups,
  geometryDisplayGroups,
  geometryGroupAppearance,
  geometrySourceColors,
  geometryMaterialColors,
  geometryPreviewColors,
  physicalBoundaryPatches,
  semanticBodyGroups,
  geometryGroupMembers,
  saveGeometryGroup,
  geometryVisibilitySummary,
  hasGeometryInspectionFaces,
  isEffectivelyVisibleObject,
  isMeaningfulCadLabel,
  reconcileGeometryVisibility,
} from '../src/utils/geometryBrowser.js'

test('managed visual bodies group from saved identity and never become BC patches', () => {
  const modules = [
    { name: 'Carton_1', entity_id: 'Carton_1', role: 'visual' },
    { name: 'Pallet_1', entity_id: 'Pallet_1', role: 'visual' },
    { name: 'Ceiling', entity_id: 'Ceiling', role: 'visual' },
  ]
  const saved = { configurationDraft: { schema_version: 2, materials: [
    { name: 'Cardboard', target: 'group:Cartons' }, { name: 'Wood', target: 'group:Pallets' },
  ] }, geometry: { patches: modules.map(x => x.name), params: { modules } },
    managedGeometryGroups: [
      { group_id: 'Cartons', name: 'Cartons', member_ids: ['Carton_1'], semantic_role: 'commodity' },
      { group_id: 'Pallets', name: 'Pallets', member_ids: ['Pallet_1'], semantic_role: 'commodity' },
    ], caseStatus: { mesh_boundary_patches: [] } }
  const before = JSON.stringify(saved)
  assert.deepEqual(physicalBoundaryPatches(saved), [])
  assert.deepEqual(semanticBodyGroups(saved).map(x => x.member_ids), [['Carton_1'], ['Pallet_1']])
  assert.ok(geometryMaterialColors(saved).Carton_1)
  assert.ok(geometryMaterialColors(saved).Pallet_1)
  assert.equal(geometryMaterialColors(saved).Ceiling, undefined)
  assert.deepEqual(buildGeometryBrowser(saved)[0].bodies.map(x => x.stableId), modules.map(x => x.name))
  assert.equal(JSON.stringify(saved), before)
  saved.caseStatus.mesh_boundary_patches = [{ name: 'realWall', mesh_patch_type: 'wall' }]
  assert.deepEqual(physicalBoundaryPatches(saved), ['realWall'])
})

test('draft boundary candidates use saved targets without inventing mesh patches', () => {
  const modules = [
    { name: 'CartonEnvelope_T1_R1_C1', role: 'visual' },
    { name: 'CartonEnvelope_T1_R1_C2', role: 'visual' },
    { name: 'PalletEnvelope_T1_R1_C1', role: 'visual' },
    { name: 'CeilingEnvelope', role: 'visual' },
  ]
  const workflow = { geometry: { params: { source: 'openscad', modules } },
    configurationDraft: { schema_version: 1, materials: [
      { name: 'CorrugatedCardboard', parameters: { geometry_targets: { status: 'example', value: modules.slice(0, 2).map(body => body.name) } } },
      { name: 'HardwoodPallet', parameters: { geometry_targets: { status: 'example', value: [modules[2].name] } } },
    ] }, caseStatus: { mesh_boundary_patches: [] } }
  const before = JSON.stringify(workflow)
  const groups = draftSurfaceGroups(workflow)
  assert.deepEqual(groups.map(group => [group.displayName, group.bodies.length]), [
    ['Carton surfaces', 2], ['Pallet surfaces', 1], ['Other surfaces', 1],
  ])
  assert.deepEqual(physicalBoundaryPatches(workflow), [])
  workflow.caseStatus.mesh_boundary_patches = [{ name: 'actualWall', mesh_patch_type: 'wall' }]
  assert.deepEqual(physicalBoundaryPatches(workflow), ['actualWall'])
  assert.deepEqual(draftSurfaceGroups(workflow).map(group => group.displayName),
    ['Carton surfaces', 'Pallet surfaces', 'Other surfaces'])
  workflow.caseStatus.mesh_boundary_patches = []
  assert.equal(JSON.stringify(workflow), before)
})

test('explicit draft group labels remain authoritative and unresolved targets stay visible', () => {
  const workflow = { geometry: { params: { modules: [{ name: 'Rack_01' }] } },
    configurationDraft: { schema_version: 2, geometry_groups: [
      { group_id: 'rack', name: 'Server rack faces', member_ids: ['Rack_01', 'MissingRack'] },
    ] } }
  const groups = draftSurfaceGroups(workflow)
  assert.deepEqual(groups.map(group => group.displayName), ['Server rack faces'])
  assert.deepEqual(groups[0].missing_ids, ['MissingRack'])
  assert.deepEqual(draftSurfaceGroups({ geometry: workflow.geometry }), [])
})

test('v1 material targets are read-only group hints; ambiguous bodies remain ungrouped', () => {
  const workflow = { configurationDraft: { schema_version: 1, materials: [
    { name: 'Cardboard', parameters: { geometry_targets: { status: 'paper', value: ['A', 'B'] } } },
    { name: 'Wood', parameters: { geometry_targets: { status: 'example', value: ['B', 'C'] } } },
  ] }, geometry: { params: { modules: ['A', 'B', 'C', 'D'].map(name => ({ name })) } } }
  const before = JSON.stringify(workflow)
  assert.deepEqual(semanticBodyGroups(workflow).map(group => [group.name, group.member_ids]),
    [['Cardboard', ['A']], ['Wood', ['C']]])
  assert.equal(JSON.stringify(workflow), before)
  workflow.configurationDraft.schema_version = 2
  workflow.configurationDraft.geometry_groups = []
  assert.deepEqual(semanticBodyGroups(workflow), [])
})

test('explicit draft material targets color bodies without changing geometry names or physics', () => {
  const workflow = { geometry: { params: { modules: [{ name: 'ObjectA' }, { name: 'ObjectB' }, { name: 'ObjectC' }] } },
    configurationDraft: { materials: [
      { name: 'CorrugatedCardboard', parameters: { geometry_targets: { status: 'example', value: ['ObjectA', 'ObjectB'] } } },
      { name: 'Wood', target: 'ObjectC' },
    ] } }
  const before = JSON.stringify(workflow)
  const colors = geometryMaterialColors(workflow)
  assert.deepEqual(colors.ObjectA, colors.ObjectB)
  assert.notDeepEqual(colors.ObjectA, colors.ObjectC)
  assert.equal(JSON.stringify(workflow), before)
  workflow.configurationDraft.materials[1].target = 'ObjectA'
  assert.equal(geometryMaterialColors(workflow).ObjectA, undefined)
  workflow.configurationDraft.materials[0].parameters.geometry_targets.status = 'unknown'
  assert.equal(geometryMaterialColors(workflow).ObjectB, undefined)
})

test('material display uses exact targets, no wildcards or fuzzy identity matching', () => {
  const workflow = { geometry: { params: { modules: [
    { name: 'Body', entity_id: 'stable-body', faces: [{ face_id: 'stable-face' }] },
    { name: 'Body_extra' }, { name: 'Imported', material: 'wood' },
  ] } }, configurationDraft: { materials: [{ name: 'Cardboard', target: 'stable-body' }, { name: 'Steel', target: 'Body*' }] } }
  const colors = geometryMaterialColors(workflow)
  assert.ok(colors['stable-face'])
  assert.ok(colors.Imported)
  assert.equal(colors.Body_extra, undefined)
})

test('explicit source and group colors override material display without changing assignments', () => {
  const workflow = { geometry: { params: { modules: [{ name: 'A', display_color: [1, 0, 0] }, { name: 'B' }] } },
    configurationDraft: { materials: [{ name: 'Wood', target: 'A' }] },
    geometryGroups: [{ group_id: 'selection:both', name: 'Both', entity_kind: 'body', member_ids: ['A', 'B'] }] }
  const before = JSON.stringify(workflow)
  const colors = geometryPreviewColors(workflow)
  assert.deepEqual(colors.A, colors.B)
  assert.deepEqual(geometryPreviewColors(workflow, 'source').A, [1, 0, 0])
  assert.equal(JSON.stringify(workflow), before)
})

const face = (id, normal, centroid) => ({
  face_id: id, surface_type: 'Plane', area_m2: 1,
  normal, centroid_m: centroid, bbox_min: [0, 0, 0], bbox_max: [1, 1, 1],
})

const workflow = {
  geometry: { params: {
    source: 'freecad', freecad_source_name: 'data_center.FCStd',
    modules: [{
      entity_id: 'cad_entity_0123456789abcdef', source_label: 'Body001',
      bbox_min: [0, 0, 0], bbox_max: [1, 1, 1],
      faces: [
        face('face-west', [-1, 0, 0], [0, 0.5, 0.5]),
        face('face-top', [0, 0, 1], [0.5, 0.5, 1]),
      ],
    }],
    cad_patch_manifest: { groups: [{
      patch_id: 'cad_patch_inlet', name: 'supply', semantic: 'inlet', face_ids: ['face-west'],
    }] },
  } },
}

test('group appearance merges equivalent display/CFD memberships without mutating physical state', () => {
  const grouped = structuredClone(workflow)
  grouped.geometry.params.geometry_inspection = { display_groups: [
    { group_id: 'envelope', name: 'Envelope', face_ids: ['face-west'] },
    { group_id: 'roof', name: 'Roof', face_ids: ['face-top'] },
  ] }
  const before = JSON.stringify(grouped)
  const appearance = geometryGroupAppearance(grouped)
  assert.equal(appearance.groups.length, 2)
  assert.deepEqual(appearance.patchGroups.cad_patch_inlet.color, appearance.faceColors['face-west'])
  assert.equal(appearance.patchGroups.cad_patch_inlet.group_id, 'envelope')
  assert.notDeepEqual(appearance.faceColors['face-west'], appearance.faceColors['face-top'])
  assert.equal(JSON.stringify(grouped), before)
  grouped.geometry.params.geometry_inspection.display_groups.reverse()
  grouped.geometry.params.geometry_inspection.display_groups[0].name = 'Renamed roof'
  assert.deepEqual(geometryGroupAppearance(grouped).faceColors, appearance.faceColors)
  assert.equal(appearance.faceColors.unassigned, undefined)
})

test('all group members share a base color and six disjoint groups have distinct colors', () => {
  const grouped = { geometry: { params: { geometry_inspection: { display_groups:
    Array.from({ length: 6 }, (_, i) => ({ group_id: `group-${i}`, name: `Group ${i}`, face_ids: [`${i}-a`, `${i}-b`] })),
  } } } }
  const appearance = geometryGroupAppearance(grouped)
  assert.equal(new Set(appearance.groups.map(group => JSON.stringify(group.color))).size, 6)
  for (const group of appearance.groups) {
    assert.deepEqual(appearance.faceColors[group.face_ids[0]], appearance.faceColors[group.face_ids[1]])
  }
})

test('CFD-only group visibility preserves individual masks and leaves other groups visible', () => {
  const sources = buildGeometryBrowser(workflow)
  const groupId = geometryGroupAppearance(workflow).patchGroups.cad_patch_inlet.group_id
  let state = applyGeometryVisibilityCommand({}, sources, { type: 'face', faceId: 'face-west', visible: false })
  state = applyGeometryVisibilityCommand(state, sources, { type: 'display-group', groupId, visible: false })
  assert.deepEqual(effectiveFaceVisibility(sources, state), { 'face-west': false, 'face-top': true })
  state = applyGeometryVisibilityCommand(state, sources, { type: 'display-group', groupId, visible: true })
  assert.equal(effectiveFaceVisibility(sources, state)['face-west'], false)
  state = applyGeometryVisibilityCommand(state, sources, { type: 'show-all' })
  assert.deepEqual(effectiveFaceVisibility(sources, state), { 'face-west': true, 'face-top': true })
  const removed = structuredClone(workflow)
  removed.geometry.params.cad_patch_manifest.groups = []
  assert.deepEqual(reconcileGeometryVisibility({ hiddenDisplayGroupIds: [groupId] }, buildGeometryBrowser(removed)).hiddenDisplayGroupIds, [])
})

test('overlapping memberships remain explicit and display color has deterministic precedence', () => {
  const grouped = structuredClone(workflow)
  grouped.geometry.params.geometry_inspection = { display_groups: [
    { group_id: 'display', name: 'Both faces', face_ids: ['face-top', 'face-west'] },
  ] }
  const appearance = geometryGroupAppearance(grouped)
  assert.equal(appearance.groups.length, 2)
  assert.equal(appearance.groups.filter(group => group.face_ids.includes('face-west')).length, 2)
  assert.deepEqual(appearance.faceColors['face-west'], appearance.faceColors['face-top'])
  assert.notEqual(appearance.patchGroups.cad_patch_inlet.group_id, 'display')
})

test('named selections keep Body and Face IDs typed and never assign a physical role', () => {
  const before = JSON.stringify(workflow)
  const bodyId = geometryGroupMembers(workflow, 'body')[0].id
  const bodies = saveGeometryGroup(workflow, { name: 'Equipment', entity_kind: 'body', member_ids: [bodyId, bodyId] })
  assert.equal(bodies.length, 1)
  assert.deepEqual(bodies[0].member_ids, [bodyId])
  assert.equal(bodies[0].semantic, undefined)
  assert.throws(() => saveGeometryGroup(workflow, { name: 'Mixed', entity_kind: 'body', member_ids: [bodyId, 'face-west'] }), /incompatible/)
  assert.throws(() => saveGeometryGroup(workflow, { name: 'Wrong kind', entity_kind: 'face', member_ids: [bodyId] }), /incompatible/)
  assert.throws(() => saveGeometryGroup(workflow, { name: 'Empty', entity_kind: 'face', member_ids: [] }), /at least one/)
  assert.equal(JSON.stringify(workflow), before)
  const grouped = { ...workflow, geometryGroups: bodies }
  assert.throws(() => saveGeometryGroup(grouped, { name: 'equipment', entity_kind: 'body', member_ids: [bodyId] }), /already uses/)
  const renamed = saveGeometryGroup(grouped, { ...bodies[0], name: 'Cooling equipment' })
  assert.equal(renamed[0].group_id, bodies[0].group_id)
})

test('a Body group masks all render faces including faceless STL modules without overriding face flags', () => {
  const grouped = structuredClone(workflow)
  grouped.geometry.params.modules.push({ name: 'STL_Body', entity_id: 'stl-body', faces: [] })
  grouped.geometryGroups = saveGeometryGroup(grouped, { name: 'Assembly', entity_kind: 'body', member_ids: [grouped.geometry.params.modules[0].entity_id, 'stl-body'] })
  const sources = buildGeometryBrowser(grouped)
  let state = applyGeometryVisibilityCommand({}, sources, { type: 'face', faceId: 'face-west', visible: false })
  state = applyGeometryVisibilityCommand(state, sources, { type: 'display-group', groupId: grouped.geometryGroups[0].group_id, visible: false })
  assert.deepEqual(effectiveFaceVisibility(sources, state), { 'face-west': false, 'face-top': false, STL_Body: false })
  state = applyGeometryVisibilityCommand(state, sources, { type: 'display-group', groupId: grouped.geometryGroups[0].group_id, visible: true })
  assert.deepEqual(effectiveFaceVisibility(sources, state), { 'face-west': false, 'face-top': true, STL_Body: true })
})

test('missing Face members stay visible as stale IDs, never rematched by display name', () => {
  const grouped = structuredClone(workflow)
  grouped.geometryGroups = saveGeometryGroup(grouped, { name: 'Monitor surfaces', entity_kind: 'face', member_ids: ['face-west'] })
  grouped.geometry.params.modules[0].faces[0].face_id = 'replacement-face'
  const group = geometryGroupAppearance(grouped).groups.find(group => group.kind === 'selection')
  assert.deepEqual(group.missing_ids, ['face-west'])
  assert.deepEqual(group.face_ids, [])
  assert.deepEqual(group.member_ids, ['face-west'])
  assert.throws(() => saveGeometryGroup(grouped, grouped.geometryGroups[0]), /missing/)
})

test('generic CAD labels are ignored and deterministic face names remain separate from CFD roles', () => {
  assert.equal(isMeaningfulCadLabel('Body001'), false)
  assert.equal(isMeaningfulCadLabel('Supply plenum'), true)
  const sources = buildGeometryBrowser(workflow)
  assert.equal(sources[0].displayName, 'Imported CAD · data_center.FCStd')
  assert.equal(sources[0].bodies[0].nameOrigin, 'inferred')
  assert.match(sources[0].bodies[0].displayName, /^Plane body 01/)
  assert.equal(sources[0].bodies[0].faces[0].displayName, 'west plane')
  assert.equal(sources[0].bodies[0].faces[0].cfdRole, 'inlet')
  assert.doesNotMatch(sources[0].bodies[0].faces[0].displayName, /inlet|wall/i)
})

test('explicit user names preserve stable identity and name origin', () => {
  const body = workflow.geometry.params.modules[0]
  const named = faceDisplayMetadata(body, {
    ...body.faces[0], display_name: 'Cold aisle supply face', name_origin: 'user',
  })
  assert.deepEqual(named, { displayName: 'Cold aisle supply face', nameOrigin: 'user', confidence: 1 })
})

test('a CAD face resolves to its authoritative patch group without using its display name', () => {
  const group = cadPatchGroupForFace(workflow, 'face-west')
  assert.equal(group.patch_id, 'cad_patch_inlet')
  assert.equal(group.semantic, 'inlet')
  assert.equal(cadPatchGroupForFace(workflow, 'face-top'), null)
})

test('parent hiding preserves child visibility and body state returns to mixed after restore', () => {
  const sources = buildGeometryBrowser(workflow)
  const bodyId = sources[0].bodies[0].stableId
  const sourceId = sources[0].sourceId
  let state = applyGeometryVisibilityCommand({}, sources, { type: 'face', faceId: 'face-top', visible: false })
  assert.equal(geometryVisibilitySummary(sources, state).bodyStates[bodyId], 'mixed')
  state = applyGeometryVisibilityCommand(state, sources, { type: 'body', bodyId, visible: false })
  assert.deepEqual(effectiveFaceVisibility(sources, state), { 'face-west': false, 'face-top': false })
  assert.equal(state.faceVisibility['face-top'], false)
  state = applyGeometryVisibilityCommand(state, sources, { type: 'body', bodyId, visible: true })
  assert.equal(geometryVisibilitySummary(sources, state).bodyStates[bodyId], 'mixed')
  state = applyGeometryVisibilityCommand(state, sources, { type: 'source', sourceId, visible: false })
  state = applyGeometryVisibilityCommand(state, sources, { type: 'source', sourceId, visible: true })
  assert.equal(state.faceVisibility['face-top'], false)
})

test('isolate and show-all are explicit view-only operations', () => {
  const sources = buildGeometryBrowser(workflow)
  let state = applyGeometryVisibilityCommand({}, sources, {
    type: 'isolate', bodyId: sources[0].bodies[0].stableId,
  })
  assert.equal(state.isolatedBodyId, sources[0].bodies[0].stableId)
  state = applyGeometryVisibilityCommand(state, sources, { type: 'show-all' })
  assert.equal(state.isolatedBodyId, '')
  assert.deepEqual(state.hiddenBodyIds, [])
  assert.ok(Object.values(state.faceVisibility).every(Boolean))
})

test('topology replacement drops stale visibility IDs without name-based inheritance', () => {
  const sources = buildGeometryBrowser(workflow)
  const oldFace = sources[0].bodies[0].faces[0].stableId
  const oldBody = sources[0].bodies[0].stableId
  const changedWorkflow = structuredClone(workflow)
  changedWorkflow.geometry.params.modules[0].entity_id = 'cad_entity_aaaaaaaaaaaaaaaa'
  changedWorkflow.geometry.params.modules[0].faces[0].face_id = 'cad_entity_aaaaaaaaaaaaaaaa_face_bbbbbbbbbbbbbbbb'
  const reconciled = reconcileGeometryVisibility({
    faceVisibility: { [oldFace]: false },
    hiddenBodyIds: [oldBody],
    hiddenSourceIds: [],
    isolatedBodyId: oldBody,
  }, buildGeometryBrowser(changedWorkflow))
  assert.deepEqual(reconciled.faceVisibility, {})
  assert.deepEqual(reconciled.hiddenBodyIds, [])
  assert.equal(reconciled.isolatedBodyId, '')
})

test('hidden faces and faces below hidden parents are excluded from picking', () => {
  const root = { visible: true, parent: null }
  const body = { visible: true, parent: root }
  const face = { visible: true, parent: body }
  assert.equal(isEffectivelyVisibleObject(face, root), true)
  face.visible = false
  assert.equal(isEffectivelyVisibleObject(face, root), false)
  face.visible = true
  body.visible = false
  assert.equal(isEffectivelyVisibleObject(face, root), false)
  body.visible = true
  root.visible = false
  assert.equal(isEffectivelyVisibleObject(face, root), false)
  root.visible = true
  assert.equal(isEffectivelyVisibleObject({ visible: true, parent: null }, root), false)
})

test('patch readiness exposes topology stale and conflict states', () => {
  const group = { patch_id: 'cad_patch_inlet', face_ids: ['face-west'] }
  assert.equal(cadPatchGroupReadiness(group, {}).status, 'ready')
  assert.equal(cadPatchGroupReadiness(group, {
    ambiguous_rematches: [{ patch_id: 'cad_patch_inlet', source_face_id: 'old-face' }],
  }).status, 'stale')
  assert.equal(cadPatchGroupReadiness(group, {
    conflicts: [{ face_id: 'face-west', patch_ids: ['cad_patch_inlet', 'cad_patch_other'] }],
  }).status, 'conflict')
})

test('hybrid geometry preserves source boundaries and keeps display groups separate from CFD roles', () => {
  const hybrid = structuredClone(workflow)
  hybrid.geometry.params.source = 'hybrid_imported_cad_openscad'
  hybrid.geometry.params.modules[0].source_id = 'source-cad'
  hybrid.geometry.params.modules[0].source_provider = 'imported_cad'
  hybrid.geometry.params.modules[0].source_label = 'model.step'
  hybrid.geometry.params.modules.push({
    name: 'Visual_Auxiliary', entity_id: 'visual-guide', source_id: 'source-scad',
    source_provider: 'openscad', source_label: 'auxiliary.scad', faces: [],
  })
  hybrid.geometry.params.cad_patch_manifest = { groups: [] }
  hybrid.geometry.params.geometry_inspection = {
    sources: [
      { source_id: 'source-cad', provider: 'imported_cad', label: 'model.step' },
      { source_id: 'source-scad', provider: 'openscad', label: 'auxiliary.scad' },
    ],
    display_groups: [{ group_id: 'display-room', name: 'Room envelope', face_ids: ['face-west'] }],
    cfd_patch_groups: [{
      patch_id: 'inspection-room', name: 'roomWalls', semantic: 'wall',
      face_ids: ['face-west'], read_only: true,
    }],
    open_enclosure_face_ids: ['face-top'],
  }

  const sources = buildGeometryBrowser(hybrid)
  assert.equal(sources.length, 2)
  assert.equal(sources[0].displayName, 'Imported CAD · model.step')
  assert.equal(sources[1].displayName, 'OpenSCAD · auxiliary.scad')
  assert.equal(sources[0].displayGroups[0].name, 'Room envelope')
  assert.equal(sources[0].bodies[0].faces[0].cfdRole, 'wall')
  assert.equal(geometryDisplayGroups(hybrid)[0].group_id, 'display-room')
  assert.equal(geometryCfdPatchGroups(hybrid)[0].patch_id, 'inspection-room')
  assert.equal(hasGeometryInspectionFaces(hybrid), true)
})

test('display-group isolation and open enclosure are reversible viewport-only state', () => {
  const grouped = structuredClone(workflow)
  grouped.geometry.params.geometry_inspection = {
    display_groups: [
      { group_id: 'display-room', name: 'Room', face_ids: ['face-west'] },
      { group_id: 'display-internal', name: 'Internal', face_ids: ['face-top'] },
    ],
    open_enclosure_face_ids: ['face-west'],
  }
  const sources = buildGeometryBrowser(grouped)
  let state = applyGeometryVisibilityCommand({}, sources, {
    type: 'isolate-display-group', groupId: 'display-internal',
  })
  assert.deepEqual(effectiveFaceVisibility(sources, state), { 'face-west': false, 'face-top': true })
  state = applyGeometryVisibilityCommand(state, sources, { type: 'clear-display-group-isolate' })
  state = applyGeometryVisibilityCommand(state, sources, { type: 'open-enclosure', enabled: true })
  assert.deepEqual(effectiveFaceVisibility(sources, state), { 'face-west': false, 'face-top': true })
  assert.equal(state.faceVisibility['face-west'], undefined)
  state = applyGeometryVisibilityCommand(state, sources, { type: 'open-enclosure', enabled: false })
  assert.deepEqual(effectiveFaceVisibility(sources, state), { 'face-west': true, 'face-top': true })
})
