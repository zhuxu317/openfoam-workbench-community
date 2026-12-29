export const BOX_SIDES = ['xmin', 'xmax', 'ymin', 'ymax', 'zmin', 'zmax']
export const BOX_SCALAR_SETTINGS = Object.freeze([
  'fluid', 'length', 'width', 'height', 'nx', 'ny', 'nz', 'initialPressure', 'viscosity',
  'endTime', 'deltaT', 'writeInterval', 'initialTemperature', 'molecularWeight',
  'specificHeat', 'dynamicViscosity', 'prandtl',
])

export function changeBoxSetting(form, key, value) {
  if (!['pimpleFoam-v2206', 'buoyantPimpleFoam-v2206'].includes(form?.profile))
    throw new Error('This form has no managed box adapter.')
  if (key === 'mesh_cells') {
    const [nx,ny,nz] = value
    return { ...form, nx, ny, nz }
  }
  const axis = /^initialU:([012])$/.exec(key)
  if (axis) {
    const initialU = [...form.initialU]
    initialU[Number(axis[1])] = value
    return { ...form, initialU }
  }
  if (!BOX_SCALAR_SETTINGS.includes(key)) throw new Error('This setting belongs in its dedicated editor.')
  return { ...form, [key]: value }
}
const inletShape = inlet => inlet ? [inlet.patch, inlet.field, inlet.direction, inlet.spatial_profile,
  inlet.temporal_profile, inlet.time_values_s_mps, inlet.origin_y_m, inlet.height_m] : null

export function nativeFilesPending(document) {
  return (['pimpleFoam-v2206', 'buoyantPimpleFoam-v2206'].includes(document?.configuration?.solver_profile) || Boolean(document?.configuration?.backward_step))
    && document?.preparation?.status !== 'native_generated'
}

export function starterBoxForm() {
  return {
    profile: '', fluid: 'water', length: 1, width: 0.2, height: 0.2,
    nx: 10, ny: 4, nz: 4, inletSpeed: 0.02, inletVector: [0.02, 0, 0], outletPressure: 0,
    initialU: [0, 0, 0], initialPressure: 0, viscosity: 1e-6,
    endTime: 0.002, deltaT: 0.001, writeInterval: 0.001,
    inletMode: 'fixed', inletSchedule: [[0, 0.02]],
    initialTemperature: 293, inletTemperature: 293, backflowTemperature: 293,
    wallTemperature: 323, molecularWeight: 28.97, specificHeat: 1005,
    dynamicViscosity: 1.81e-5, prandtl: 0.71,
    boundaries: Object.fromEntries(BOX_SIDES.map(side => [side, {
      role: side === 'xmin' ? 'inlet' : side === 'xmax' ? 'outlet' : 'wall',
      thermalCondition: 'adiabatic',
    }])) ,
  }
}

const parameter = (value, unit = null) => ({
  value: value === '' || value == null ? null : value,
  unit,
  status: value === '' || value == null ? 'unknown' : 'example',
  source: null,
})

function inletVelocity(value) {
  if (Array.isArray(value)) return value.length === 3 ? [...value] : null
  return typeof value === 'number' && Number.isFinite(value) ? [value, 0, 0] : null
}

export function boxConfiguration(form, baseline = null) {
  const thermal = form.profile === 'buoyantPimpleFoam-v2206'
  if (!thermal && form.profile !== 'pimpleFoam-v2206') throw new Error('Select a supported v2206 box profile.')
  const physics = ['heat_transfer', 'buoyancy', 'combustion', 'pyrolysis', 'droplets', 'surface_film',
    'multi_region', 'phase_change', 'free_surface', 'particles', 'moving_boundaries']
  const intent = Object.fromEntries(physics.map(field => [field, parameter(thermal && ['heat_transfer', 'buoyancy'].includes(field))]))
  Object.assign(intent, {
    fluid: parameter(form.fluid), time_mode: parameter('transient'),
    density_assumption: parameter(thermal ? 'variable' : 'constant'),
    predicted_quantities: parameter(thermal ? ['velocity', 'pressure', 'temperature'] : ['velocity', 'pressure']),
  })
  const parameters = {
    initial_velocity: parameter(form.initialU, 'm/s'),
    initial_pressure: parameter(form.initialPressure, thermal ? 'Pa' : 'm2/s2'),
    end_time: parameter(form.endTime, 's'), delta_t: parameter(form.deltaT, 's'),
    write_interval: parameter(form.writeInterval, 's'), turbulence_model: parameter('laminar'),
    mesh_cells: parameter([form.nx, form.ny, form.nz], '1'),
  }
  if (thermal) Object.assign(parameters, {
    initial_temperature: parameter(form.initialTemperature, 'K'), gravity: parameter([0, 0, -9.81], 'm/s2'),
    reference_height: parameter(0, 'm'), molecular_weight: parameter(form.molecularWeight, 'kg/kmol'),
    specific_heat_cp: parameter(form.specificHeat, 'J/(kg K)'), formation_enthalpy: parameter(0, 'J/kg'),
    dynamic_viscosity: parameter(form.dynamicViscosity, 'Pa s'), prandtl_number: parameter(form.prandtl, '1'),
    radiation_model: parameter('none'), thermodynamic_model: parameter('perfect_gas_constant_cp'),
  })
  else parameters.kinematic_viscosity = parameter(form.viscosity, 'm2/s')
  const boundaries = BOX_SIDES.map(side => {
    const role = form.boundaries[side].role
    const values = { role: parameter(role) }
    if (role === 'inlet') {
      const finalSpeed = form.inletMode === 'fixed' ? form.inletSpeed : form.inletSchedule.at(-1)?.[1]
      const vector = form.inletMode === 'fixed' && Array.isArray(form.inletVector) && form.inletVector.length === 3
        ? [...form.inletVector] : [finalSpeed, 0, 0]
      if (form.inletMode === 'fixed' && vector[0] !== form.inletSpeed) vector[0] = form.inletSpeed
      values.velocity = parameter(vector, 'm/s')
      if (thermal) values.temperature = parameter(form.inletTemperature, 'K')
    }
    if (role === 'outlet') {
      values.pressure = parameter(form.outletPressure, thermal ? 'Pa' : 'm2/s2')
      if (thermal) values.backflow_temperature = parameter(form.backflowTemperature, 'K')
    }
    if (thermal && role === 'wall') {
      values.thermal_condition = parameter(form.boundaries[side].thermalCondition)
      if (form.boundaries[side].thermalCondition === 'fixed_temperature')
        values.temperature = parameter(form.wallTemperature, 'K')
    }
    return { name: 'boundary_' + side, target: side, parameters: values }
  })
  if (thermal && !boundaries.some(row => row.parameters.role.value === 'outlet')) {
    parameters.reference_pressure = parameter(form.initialPressure, 'Pa')
    parameters.reference_cell = parameter(0, '1')
  }
  const configuration = {
    schema_version: 2, solver_profile: form.profile, editor_origin: 'manual_box_v1',
    ...(baseline?.run_execution ? { run_execution: { ...baseline.run_execution } } : {}),
    ...(baseline?.field_output ? { field_output: { ...baseline.field_output } } : {}),
    geometry: { units: 'm', domain_min_m: [0, 0, 0], domain_max_m: [form.length, form.width, form.height], boxes: [] },
    intent, parameters, boundaries,
    notes: ['Workbench starter values are examples. Review physical inputs before using results.'],
  }
  if (form.inletMode !== 'fixed') {
    configuration.inlet_function = {
      patch: 'boundary_xmin', field: 'U', direction: 'positive_x',
      spatial_profile: form.inletMode === 'ramp_parabolic' ? 'parabolic_y' : 'uniform',
      temporal_profile: form.inletMode === 'constant_uniform' ? 'constant' : 'table',
      time_values_s_mps: form.inletSchedule.map(([time, speed]) => [time, speed]),
      origin_y_m: 0, height_m: form.width, source: 'user',
    }
    if (baseline?.inlet_function && JSON.stringify(inletShape(baseline.inlet_function)) === JSON.stringify(inletShape(configuration.inlet_function)))
      configuration.inlet_function.source = baseline.inlet_function.source
  }
  if (baseline) {
    const retain = (next, previous) => {
      for (const [key, parameter] of Object.entries(next)) {
        if (previous?.[key] && JSON.stringify(previous[key].value) === JSON.stringify(parameter.value)) next[key] = previous[key]
        else if (previous?.[key]) next[key] = { ...parameter, status: 'user', source: 'Workbench manual form' }
      }
    }
    retain(configuration.parameters, baseline.parameters)
    retain(configuration.intent, baseline.intent)
    for (const row of configuration.boundaries) {
      const old = baseline.boundaries?.find(item => item.name === row.name && item.target === row.target)
      retain(row.parameters, old?.parameters)
    }
  }
  return configuration
}

export function boxFormFromConfiguration(configuration) {
  const form = starterBoxForm()
  const legacy = configuration?.notes?.includes('Workbench starter values are examples. Review physical inputs before using results.')
  if (configuration?.editor_origin !== 'manual_box_v1' && !legacy) return null
  if (!['pimpleFoam-v2206', 'buoyantPimpleFoam-v2206'].includes(configuration.solver_profile)) return null
  if (['materials', 'ignitors', 'sprinklers', 'monitors', 'geometry_groups'].some(key => configuration[key]?.length)
      || configuration.surface_film || configuration.solver_selection || configuration.geometry?.boxes?.length) return null
  if (JSON.stringify(configuration.geometry?.domain_min_m) !== JSON.stringify([0, 0, 0])) return null
  form.profile = configuration.solver_profile || ''
  if (configuration.inlet_function) {
    const inlet = configuration.inlet_function
    if (inlet.patch !== 'boundary_xmin' || inlet.direction !== 'positive_x' || inlet.field !== 'U'
        || inlet.origin_y_m !== 0 || inlet.height_m !== configuration.geometry?.domain_max_m?.[1]) return null
    form.inletMode = inlet.temporal_profile === 'constant' ? 'constant_uniform'
      : inlet.spatial_profile === 'parabolic_y' ? 'ramp_parabolic' : 'ramp_uniform'
    form.inletSchedule = inlet.time_values_s_mps.map(row => [...row])
  }
  form.fluid = configuration.intent?.fluid?.value ?? form.fluid
  const high = configuration.geometry?.domain_max_m
  if (high) [form.length, form.width, form.height] = high
  const p = configuration.parameters || {}
  for (const [key, source] of Object.entries({ nx: 'mesh_cells', initialU: 'initial_velocity', initialPressure: 'initial_pressure',
    viscosity: 'kinematic_viscosity', endTime: 'end_time', deltaT: 'delta_t', writeInterval: 'write_interval',
    initialTemperature: 'initial_temperature', molecularWeight: 'molecular_weight', specificHeat: 'specific_heat_cp',
    dynamicViscosity: 'dynamic_viscosity', prandtl: 'prandtl_number' })) {
    if (p[source]?.value != null) form[key] = p[source].value
  }
  if (Array.isArray(form.nx)) [form.nx, form.ny, form.nz] = form.nx
  for (const row of configuration.boundaries || []) {
    if (!form.boundaries[row.target]) continue
    form.boundaries[row.target].role = row.parameters?.role?.value || 'wall'
    form.boundaries[row.target].thermalCondition = row.parameters?.thermal_condition?.value || 'adiabatic'
    if (row.parameters?.velocity?.value != null) {
      const velocity = inletVelocity(row.parameters.velocity.value)
      if (!velocity) return null
      form.inletVector = velocity
      form.inletSpeed = velocity[0]
    }
    if (row.parameters?.pressure?.value != null) form.outletPressure = row.parameters.pressure.value
    if (row.parameters?.temperature?.value != null) {
      if (form.boundaries[row.target].role === 'inlet') form.inletTemperature = row.parameters.temperature.value
      else form.wallTemperature = row.parameters.temperature.value
    }
    if (row.parameters?.backflow_temperature?.value != null) form.backflowTemperature = row.parameters.backflow_temperature.value
  }
  const expected = boxConfiguration(form)
  if (JSON.stringify(inletShape(configuration.inlet_function)) !== JSON.stringify(inletShape(expected.inlet_function))) return null
  if (Object.keys(configuration.parameters || {}).some(key => !Object.hasOwn(expected.parameters, key))
      || Object.keys(configuration.intent || {}).some(key => !Object.hasOwn(expected.intent, key))
      || (configuration.boundaries || []).length !== expected.boundaries.length
      || (configuration.boundaries || []).some(row => {
        const known = expected.boundaries.find(item => item.name === row.name && item.target === row.target)
        return !known || Object.keys(row.parameters || {}).some(key => !Object.hasOwn(known.parameters, key))
      })) return null
  const allParameters = [
    ...Object.values(configuration.parameters || {}), ...Object.values(configuration.intent || {}),
    ...(configuration.boundaries || []).flatMap(row => Object.values(row.parameters || {})),
  ]
  if (allParameters.some(value => value.status !== 'example' &&
      !(value.status === 'user' && ['Workbench manual form', 'Adopted from native input ', 'Workbench AI suggestion '].some(prefix => value.source?.startsWith(prefix))))) return null
  const sameValues = (actual, generated) => Object.keys(actual || {}).length === Object.keys(generated || {}).length
    && Object.entries(actual || {}).every(([key, value]) => {
      const actualValue = key === 'velocity' ? inletVelocity(value.value) : value.value
      return JSON.stringify(actualValue) === JSON.stringify(generated[key]?.value)
    })
  if (!sameValues(configuration.parameters, expected.parameters) || !sameValues(configuration.intent, expected.intent)
      || (configuration.boundaries || []).some(row => !sameValues(row.parameters,
        expected.boundaries.find(item => item.name === row.name)?.parameters))) return null
  return form
}
