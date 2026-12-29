const quantityOrder = [
  'U', 'p', 'p_rgh', 'T', 'D', 'DD', 'pointD', 'pointDD', 'rho', 'phi',
  'k', 'omega', 'epsilon', 'nuTilda', 'nut', 'alphat',
]

export const fieldUnits = {
  '0 1 -1 0 0 0 0': 'm/s',
  '1 -1 -2 0 0 0 0': 'Pa',
  '0 2 -2 0 0 0 0': 'm²/s²',
  '0 0 0 1 0 0 0': 'K',
  '0 1 0 0 0 0 0': 'm',
  '1 -3 0 0 0 0 0': 'kg/m³',
  '0 0 -1 0 0 0 0': 's⁻¹',
  '0 2 -3 0 0 0 0': 'm²/s³',
  '0 2 -1 0 0 0 0': 'm²/s',
  '0 3 -1 0 0 0 0': 'm³/s',
  '1 0 -1 0 0 0 0': 'kg/s',
}

// These entries prescribe the condition. The inherited "value" in derived
// conditions can be initialization storage, so only summarize it for known types.
const parametersByType = {
  fixedValue: [['value', 'prescribed', 'field']],
  fixedDisplacement: [['value', 'prescribed', 'field']],
  uniformFixedValue: [['uniformValue', 'prescribed', 'field']],
  fixedGradient: [['gradient', 'normalGradient']],
  inletOutlet: [['inletValue', 'backflowValue', 'field']],
  freestream: [['freestreamValue', 'freeStreamValue', 'field']],
  totalPressure: [['p0', 'totalPressure', 'field']],
  totalTemperature: [['T0', 'totalTemperature', 'field']],
  flowRateInletVelocity: [['volumetricFlowRate', 'volumeFlow', 'm³/s'], ['massFlowRate', 'massFlow', 'kg/s']],
  pressureInletOutletVelocity: [['tangentialVelocity', 'tangentVelocity', 'field']],
  turbulentIntensityKineticEnergyInlet: [['intensity', 'turbulenceIntensity']],
  turbulentMixingLengthDissipationRateInlet: [['mixingLength', 'mixingLength', 'm']],
  turbulentMixingLengthFrequencyInlet: [['mixingLength', 'mixingLength', 'm']],
  solidTraction: [['traction', 'traction', 'Pa'], ['pressure', 'normalPressure', 'Pa']],
}

const externalHeatParameters = {
  power: [['Q', 'heatPower', 'W']],
  flux: [['q', 'heatFlux', 'W/m²']],
  coefficient: [['h', 'heatTransferCoefficient', 'W/(m²·K)'], ['Ta', 'ambientTemperature', 'K']],
}

const number = '[+-]?(?:\\d+(?:\\.\\d*)?|\\.\\d+)(?:[Ee][+-]?\\d+)?'
const scalar = new RegExp(`^${number}$`)
const tuple = new RegExp(`^\\(\\s*(${number}(?:\\s+${number}){0,8})\\s*\\)$`)

function compactValue(raw) {
  const value = raw.trim()
  if (/^nonuniform\b/.test(value)) return { message: 'nonuniform' }
  if (value.length > 160) return { message: 'definedInSource' }
  const literal = value.replace(/^(?:uniform|constant)\s+/, '')
  const vector = literal.match(tuple)
  if (vector) return { text: `(${vector[1].split(/\s+/).join(', ')})` }
  return scalar.test(literal) ? { text: literal } : { message: 'definedInSource' }
}

function conditionParameters(row) {
  if (row.patch_type === 'externalWallHeatFluxTemperature') {
    const mode = row.entries?.find(({ key }) => key === 'mode')?.value.trim()
    return Object.hasOwn(externalHeatParameters, mode) ? externalHeatParameters[mode] : []
  }
  return Object.hasOwn(parametersByType, row.patch_type) ? parametersByType[row.patch_type] : []
}

function quantityRank(name) {
  const index = quantityOrder.indexOf(name)
  if (index >= 0) return index
  return /^(alpha\.|Y[._])/.test(name) ? quantityOrder.indexOf('rho') : quantityOrder.length
}

export function describeBoundaryFields(fields) {
  return fields.map(row => {
    const name = row.field
    const quantity = quantityOrder.includes(name) ? name : name.startsWith('alpha.') ? 'phaseFraction' : ''
    const phase = quantity === 'phaseFraction' ? name.slice('alpha.'.length) : ''
    const dimensions = row.dimensions?.trim().match(/^\[\s*(.*?)\s*\]$/)?.[1].split(/\s+/).join(' ')
    const parameters = conditionParameters(row)
      .flatMap(([key, label, unit]) => {
        const entry = row.entries?.find(item => item.key === key)
        if (!entry?.value?.trim()) return []
        const value = compactValue(entry.value)
        const units = unit === 'field' ? fieldUnits[dimensions] : unit
        return [{ key, label, ...value, unit: value.text ? units : undefined }]
      })
    return { row, quantity, phase, parameters }
  }).sort((a, b) => quantityRank(a.row.field) - quantityRank(b.row.field))
}
