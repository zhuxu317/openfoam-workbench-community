import definition from '../../../harness/tutorials/pool_fire_2d.json' with { type: 'json' }

export const poolFireTutorial = definition

export function tutorialCaseIssue(workflow) {
  const geometry = workflow?.geometry
  if (!geometry?.case_path) return 'Create or load an editable Tutorial copy first.'
  if (geometry.params?.source !== 'openfoam-blockmesh'
      || geometry.params?.dimensionality?.dimensionality !== 2
      || String(geometry.params?.dimensionality?.empty_axis).toLowerCase() !== 'z') {
    return 'This lesson requires a 2D blockMesh Case with Z as the empty direction.'
  }
  for (const key of ['min', 'max']) {
    if (!Array.isArray(geometry.bounds?.[key]) || geometry.bounds[key].length !== 3
        || geometry.bounds[key].some((value, axis) => typeof value !== 'number'
          || !Number.isFinite(value) || Math.abs(value - definition.bounds[key][axis]) > 1e-6)) {
      return 'Case bounds differ from the lesson. Review dimensions before using these coordinates.'
    }
  }
  return ''
}

export function tutorialPrompt(stepId) {
  const step = definition.steps.find(item => item.id === stepId)
  if (!step) throw new Error('Unknown tutorial step')
  return step.prompt.replace(/\{\{([a-z_.]+)\}\}/g, (_, key) => {
    if (key === 'probe_table') return definition.probes.map(probe => `${probe.name}: (${probe.position.join(', ')}), field T`).join('\n')
    const value = key.split('.').reduce((current, part) => current?.[part], definition)
    if (value === undefined) throw new Error(`Unknown tutorial parameter: ${key}`)
    return Array.isArray(value) ? `(${value.join(', ')})` : String(value)
  })
}
