export function mergeBoundaryLabels(proposals, requestedLabels, currentLabels) {
  const initial = new Map((requestedLabels || []).map(row => [row.patch, row]))
  const merged = new Map((proposals || []).map(row => [row.patch, row]))
  for (const row of currentLabels || []) {
    if (JSON.stringify(row) !== JSON.stringify(initial.get(row.patch))) merged.set(row.patch, row)
  }
  return [...merged.values()]
}

export function boundaryLabelSource(label) {
  return {
    existing: 'Existing', manual: 'User', metadata: 'Metadata',
    source_analysis: 'Source analysis', vision: 'Vision', unresolved: 'Unresolved',
  }[label?.label_source] || 'Existing'
}

export function boundaryAssignmentStatus(label) {
  const role = label?.semantic_role || (label?.role !== 'OpenFOAM boundary' ? label?.role : '') || ''
  const conditions = label?.field_boundary_conditions || {}
  const fields = Object.values(conditions)
  return {
    role: role && role !== 'Unassigned' ? role : '',
    meshType: label?.mesh_patch_type || '',
    fields: !fields.length ? 'Field BCs not inspected' : fields.some(value => !value)
      ? 'Missing field entries' : 'Field entries present; not validated',
  }
}

export function savedBoundaryRole(workflow, patch) {
  if (!patch || !Array.isArray(workflow?.configurationDraft?.boundaries)) return ''
  const matches = workflow.configurationDraft.boundaries.filter(row => row.name === patch || row.target === patch)
  if (matches.length !== 1) return ''
  const role = matches[0].parameters?.role
  return role?.status === 'unknown' || typeof role?.value !== 'string' ? '' : role.value
}

const boundaryCategories = ['inlet', 'outlet', 'wall', 'movingWall', 'interface', 'symmetry', 'empty', 'wedge', 'unclassified']
const nativeCategories = {
  wall: 'wall',
  mappedWall: 'wall',
  symmetry: 'symmetry',
  symmetryPlane: 'symmetry',
  empty: 'empty',
  wedge: 'wedge',
  cyclic: 'interface',
  cyclicAMI: 'interface',
  cyclicACMI: 'interface',
  cyclicSlip: 'interface',
  cyclicRepeatAMI: 'interface',
  regionCoupled: 'interface',
  regionCoupledWall: 'interface',
}
const inletVelocityTypes = ['flowRateInletVelocity', 'swirlFlowRateInletVelocity', 'variableHeightFlowRateInletVelocity']
const outletVelocityTypes = ['matchedFlowRateOutletVelocity', 'outletPhaseMeanVelocity']

function hasOutletName(name) {
  const words = name.toLowerCase().split(/[^a-z0-9]+/)
  return words.includes('outlet') && !words.includes('inlet')
}

function pressureType(fields) {
  const type = fields?.p_rgh?.type || fields?.p?.type
  return type === 'unknown' ? '' : type
}

// Navigation labels describe the intended role of a boundary. They are not
// written back to the Case and do not replace the patch or field types.
export function boundaryTreeCategory(name, role, topology, fields) {
  const declared = role === 'symmetryPlane' ? 'symmetry' : role
  if (declared !== 'unclassified' && boundaryCategories.includes(declared)) return declared

  const meshType = topology?.mesh_patch_type
  if (['mappedWall', 'mappedPatch'].includes(meshType) && topology.sample_region && topology.sample_patch) return 'interface'
  if (Object.hasOwn(nativeCategories, meshType)) return nativeCategories[meshType]
  if (meshType !== 'patch') return 'unclassified'

  const velocity = fields?.U?.type
  if (inletVelocityTypes.includes(velocity)) return 'inlet'
  if (outletVelocityTypes.includes(velocity)) return 'outlet'

  // A pressure inlet/outlet velocity can accommodate both flow directions.
  // Require both a pressure boundary and an explicit outlet name token.
  if (velocity === 'pressureInletOutletVelocity' && pressureType(fields) === 'fixedValue' && hasOutletName(name)) return 'outlet'
  return 'unclassified'
}

export function needsOutletPressureEvidence(name, role, topology, fields) {
  return topology?.mesh_patch_type === 'patch'
    && fields?.U?.type === 'pressureInletOutletVelocity'
    && !pressureType(fields) && hasOutletName(name)
    && boundaryTreeCategory(name, role, topology, fields) === 'unclassified'
}

export function sortBoundaryRows(rows) {
  return [...rows].sort((a, b) => boundaryCategories.indexOf(a.category) - boundaryCategories.indexOf(b.category))
}
