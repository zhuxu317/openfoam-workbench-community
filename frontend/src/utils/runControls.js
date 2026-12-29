export const RUN_CONTROL_KEYS = ['end_time', 'delta_t', 'write_interval', 'max_iterations']

export function runControlFields(workflow = {}, configuration = workflow.configurationDraft) {
  const mode = configuration?.backward_step ? 'steady' : configuration?.intent?.time_mode?.value
    || (workflow.solverConfig?.transient === false ? 'steady' : workflow.solverConfig?.transient === true ? 'transient' : '')
  const native = workflow.controlDict || {}
  const steady = mode === 'steady'
  const field = (key, label, inputLabel, nativeKey, unit, min = 0, step = 'any') => {
    const parameter = configuration?.parameters?.[key]
    const value = parameter ? parameter.value : native[nativeKey] ?? null
    return {key, label, inputLabel, value, unit:parameter?.unit || unit, min, step,
      nativeKey, hint:parameter ? 'Versioned Case setting; native file preparation is separate.'
        : value == null ? 'Not set in saved inputs.' : 'Read from saved controlDict; editing stages a Case setting.'}
  }
  return [
    steady ? field('max_iterations','Maximum iterations','Maximum iterations','end_time','iterations',1,1)
      : field('end_time',mode ? 'End time' : 'endTime','endTime','end_time',mode ? 's' : ''),
    ...(!steady ? [field('delta_t',native.adjust_time_step === true ? 'Initial time step' : mode ? 'Time step' : 'deltaT','deltaT','delta_t',mode ? 's' : '')] : []),
    field('write_interval','Output interval','writeInterval','write_interval',steady ? 'iterations' : native.write_control === 'timeStep' ? 'steps' : mode ? 's' : ''),
    ...(native.adjust_time_step === true && native.max_co != null ? [{...field('max_co','Maximum Courant','maxCo','max_co','1'),readOnly:true}] : []),
  ]
}

export function runControlIssues(configuration = {}) {
  return RUN_CONTROL_KEYS.flatMap(key => {
    const value = configuration?.parameters?.[key]?.value
    if (value == null) return []
    const valid = typeof value === 'number' && Number.isFinite(value) && (key === 'end_time' ? value >= 0 : value > 0)
      && (key !== 'max_iterations' || Number.isSafeInteger(value))
    return valid ? [] : [`${key}: enter ${key === 'end_time' ? 'a non-negative number' : key === 'max_iterations' ? 'a positive integer' : 'a positive number'}.`]
  })
}

export function onlyRunControlsChanged(configuration, baseline) {
  if (!configuration || !baseline) return false
  const copies=[configuration,baseline].map(value=>JSON.parse(JSON.stringify(value)))
  for (const copy of copies) {
    copy.parameters ||= {}
    for (const key of RUN_CONTROL_KEYS) delete copy.parameters[key]
  }
  return JSON.stringify(copies[0]) === JSON.stringify(copies[1])
}

export function sameRunControls(left, right) {
  return RUN_CONTROL_KEYS.every(key=>['value','unit','status'].every(field=>(left?.parameters?.[key]?.[field] ?? null) === (right?.parameters?.[key]?.[field] ?? null)))
}
