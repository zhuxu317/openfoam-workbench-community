const TITLES = {
  'rans-input': 'Steady step settings need review',
  'rans_missing_native_file': 'Required SST field or dictionary is missing',
  'rans_native_entry_mismatch': 'SST saved values or boundary conditions differ',
  'rans_native_structure_mismatch': 'SST patch or model structure differs',
  'rans_advanced_native_input': 'Advanced native inputs need review',
  'rans-native-evidence-stale': 'Steady step native preparation needs review',
  'rans-mesh-evidence-stale': 'Steady step mesh evidence needs review',
  'configuration-native-generated': 'Native inputs are recorded',
  'configuration-draft-not-prepared': 'Engineering draft needs preparation',
  'mesh-published-evidence': 'Mesh publication is recorded',
  'mesh-pending-with-existing-mesh': 'Mesh needs a freshness review',
  'mesh-quality-not-certified': 'Mesh quality is not certified by this check',
  'suppression-disk-inventory': 'Suppression setup needs validation',
  'parameter-provenance-review': 'Parameter sources need review',
  'fvsolution-solvers-empty': 'Solver settings need review',
  'application-is-mesher': 'Simulation solver is not selected',
  'draft-unknown': 'Draft parameter is still unknown',
}

export function findingTitle(finding) {
  const key = String(finding?.id || '').split(':')[0]
  return TITLES[key] || key.replace(/-/g, ' ').replace(/^./, letter => letter.toUpperCase()) || 'Inspection finding'
}

export function findingSummary(finding) {
  if (String(finding?.id || '').startsWith('draft-unknown:')) return 'This saved component still has parameters without verified values.'
  switch (finding?.id) {
    case 'configuration-native-generated':
      return 'Native input preparation is recorded; full runtime validation is separate.'
    case 'configuration-draft-not-prepared':
      return 'Saved engineering settings are not prepared, or their preparation is outdated.'
    case 'mesh-published-evidence':
      return 'Recorded input and mesh hashes match; this check did not rerun mesh validation.'
    case 'suppression-disk-inventory':
      return 'This check cannot confirm sprinkler activation or coupling from files alone.'
    case 'mesh-quality-not-certified':
      return 'This static check read existing records; it did not run a new mesh-quality check.'
    case 'parameter-provenance-review':
      return 'Parameter sources have not been independently verified for predictive use.'
    case 'fvsolution-solvers-empty':
      return 'No solver entries were found in the saved solver settings.'
    case 'application-is-mesher':
      return 'The saved application is a mesh tool, not a simulation solver.'
  }
  const observed = finding?.observed
  return typeof observed === 'string' && observed.length <= 180 ? observed : finding?.basis || 'See technical details for the recorded observation.'
}

export function findingAction(finding) {
  if (String(finding?.id || '').startsWith('draft-unknown:')) return 'Add sourced values before preparing this component.'
  switch (finding?.id) {
    case 'configuration-native-generated':
      return 'Review mesh and runtime validation separately.'
    case 'configuration-draft-not-prepared':
      return 'Review saved settings and preparation evidence.'
    case 'mesh-published-evidence':
      return 'Review recorded mesh quality and interface checks before a full run.'
    case 'suppression-disk-inventory':
      return 'Verify sprinkler inputs, then validate activation and coupling in a separate run.'
    case 'mesh-quality-not-certified':
      return 'Run a separate mesh-quality check when needed.'
    case 'parameter-provenance-review':
      return 'Review cited sources and example assumptions before predictive use.'
    case 'fvsolution-solvers-empty':
      return 'Review or generate the solver settings before a run.'
    case 'application-is-mesher':
      return 'Select and configure a simulation solver after mesh review.'
  }
  return finding?.suggested_action || 'Review the evidence before proceeding.'
}

export function inspectionPresentation(report, stale = false) {
  if (!report) return null
  const findings = Array.isArray(report.findings) ? report.findings : []
  const priority = findings.filter(f => f.severity === 'error' || f.severity === 'warning')
    .sort((a, b) => (a.severity === 'error' ? 0 : 1) - (b.severity === 'error' ? 0 : 1))
  const observations = findings.filter(f => f.severity !== 'error' && f.severity !== 'warning')
  const mesh = report.mesh || {}
  const facts = []
  if (mesh.exists && mesh.publication_status === 'current' && mesh.synchronization === 'recorded_inputs_current') {
    facts.push('Mesh matches recorded inputs')
  } else if (mesh.exists) {
    facts.push('Mesh exists; freshness is not confirmed')
  } else {
    facts.push('No mesh is recorded')
  }
  if (mesh.smoke_status === 'current' && mesh.publication_status === 'current') facts.push('Short startup test recorded')
  if (findings.some(f => f.id === 'configuration-native-generated')) facts.push('Native inputs are recorded')
  if (report.overall?.qualified_to_run !== true) facts.push('Full simulation not yet validated')
  const headline = stale ? 'This inspection is out of date'
    : priority.some(f => f.severity === 'error') ? 'Saved Case has blocking findings'
      : priority.length ? 'Saved Case needs review'
        : 'No blocking findings in this static check'
  const next = stale ? 'Run a new static check on the saved Case.'
    : priority.length ? findingAction(priority[0]) : (report.overall?.qualified_to_run === true
      ? 'Review the recorded validation before proceeding.'
      : 'Review engineering inputs and complete separate runtime validation before a full simulation.')
  return { headline, facts: stale ? facts.map(fact => `At last check: ${fact}`) : facts, next, priority, observations }
}
