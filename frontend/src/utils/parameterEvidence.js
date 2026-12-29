const ORDER = { required: 0, review: 1, sourced: 2 }

export function parameterEvidenceState(parameter) {
  if (!parameter || parameter.value == null || parameter.status === 'unknown') return 'required'
  if (parameter.status === 'user') return 'sourced'
  if (['paper', 'derived'].includes(parameter.status) && String(parameter.source || '').trim()) return 'sourced'
  return 'review'
}

export function parameterEvidenceRows(parameters) {
  return Object.entries(parameters || {}).map(([name, parameter]) => ({
    name, parameter, state: parameterEvidenceState(parameter),
  })).sort((a, b) => ORDER[a.state] - ORDER[b.state] || a.name.localeCompare(b.name))
}

function evidenceGroup(id, name, parameters, target = null) {
  const rows = parameterEvidenceRows(parameters)
  const counts = { required: 0, review: 0, sourced: 0 }
  for (const row of rows) counts[row.state]++
  return { id, name, target, rows, counts }
}

export function parameterEvidenceGroups(configuration) {
  if (!configuration) return []
  const groups = []
  if (Object.keys(configuration.parameters || {}).length) {
    groups.push(evidenceGroup('case', 'Case parameters', configuration.parameters))
  }
  for (const section of ['materials', 'ignitors', 'sprinklers', 'monitors']) {
    for (const item of configuration[section] || []) {
      groups.push(evidenceGroup(`${section}:${item.object_id || item.name}`, item.name, item.parameters, item.target))
    }
  }
  return groups
}
