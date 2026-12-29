export function interactionReference(target, workflow, saved, dirty = false) {
  const casePath = workflow.geometry?.case_path
  if (!casePath || !target?.id) throw new Error('Load a Case and select an identifiable target first.')
  const binding = saved?.case_path === casePath ? saved : null
  return {
    schema_version: 1,
    case_path: casePath,
    case_name: workflow.caseName || casePath.split('/').at(-1),
    case_id: binding?.case_id || null,
    input_revision: binding?.revision || null,
    captured_at: new Date().toISOString(),
    state: dirty ? 'browser_draft' : 'browser_observation',
    source: target.source || workflow.geometry?.params?.source || 'geometry',
    kind: target.kind,
    id: String(target.id),
    label: target.label || String(target.id),
    value: target.value ?? null,
    unit: target.unit ?? null,
    details: target.details || {},
  }
}

export function referenceKey(reference) {
  return JSON.stringify([reference.case_path, reference.kind, reference.id])
}

export function referenceText(reference) {
  return `Workbench reference (context only; verify saved state before editing):\n${JSON.stringify(reference, null, 2)}`
}

export function upsertReference(references, reference) {
  const kept = references.filter(item => referenceKey(item) !== referenceKey(reference))
  if (kept.length >= 16) throw new Error('Remove a reference before adding another (maximum 16).')
  return [...kept, reference]
}

export function treeSuggestionTarget(kind, id, label, workflow) {
  const config = workflow.configurationDraft || {}
  const sections = { sprinklers: 'sprinklers', ignition: 'ignitors', materials: 'materials', monitor: 'monitors', initial: 'initial_conditions', boundaries: 'boundaries' }
  const items = config[sections[kind]] || []
  const selected = Array.isArray(items) ? items.find(row => [row.object_id, row.name, row.patch].includes(id.split(':').at(-1))) : null
  const files = { geometry: 'freeform.scad', mesh: 'system/blockMeshDict', boundaries: '0/', initial: '0/',
    solver: id === 'solver_schemes' ? 'system/fvSchemes' : id === 'solver_solution' ? 'system/fvSolution' : 'system/controlDict',
    materials: 'constant/thermophysicalProperties', sprinklers: 'constant/reactingCloud1Properties', ignition: 'system/fvOptions',
    film: 'constant/regionProperties', monitor: 'system/controlDict', results: 'postProcessing/' }
  const details = { file: files[kind] || null, count: Array.isArray(items) ? items.length : null,
    fields: selected?.fields || selected?.parameters?.fields?.value || null,
    position_m: selected?.position || selected?.parameters?.position?.value || null,
    has_mesh: Boolean(workflow.meshReady || workflow.caseStatus?.has_mesh),
    has_results: Boolean(workflow.caseStatus?.has_results), observation: 'Browser observation; resolver supplies saved canonical context' }
  return { kind, id, label, source: files[kind] || null, value: selected?.value ?? null, unit: selected?.unit ?? null, details }
}
