export const stepPatchNames = ['inlet', 'outlet', 'lowerWallStartup', 'upperWallStartup', 'upperWall', 'lowerWall', 'front', 'back']
export const stepMonitorNames = ['residuals', 'inletFlow', 'outletFlow', 'downstream']
export const stepFields = {
  kinematic_viscosity: ['Kinematic viscosity', 'm²/s', 'material'],
  inlet_velocity: ['Inlet Ux', 'm/s', 'inlet'],
  inlet_k: ['Inlet turbulent kinetic energy k', 'm²/s²', 'inlet'],
  inlet_omega: ['Inlet specific dissipation ω', '1/s', 'inlet'],
  outlet_pressure: ['Outlet kinematic pressure', 'm²/s²', 'outlet'],
  initial_velocity: ['Initial Ux', 'm/s', 'initial'],
  initial_pressure: ['Initial kinematic pressure', 'm²/s²', 'initial'],
  initial_k: ['Initial k', 'm²/s²', 'initial'],
  initial_omega: ['Initial ω', '1/s', 'initial'],
  max_iterations: ['Maximum SIMPLE iterations', 'iterations', 'control'],
  write_interval: ['Write fields every', 'iterations', 'control'],
  residual_tolerance: ['Residual stop tolerance', '1', 'solution'],
  velocity_relaxation: ['Velocity relaxation', '1', 'solution'],
  turbulence_relaxation: ['Turbulence relaxation', '1', 'solution'],
}
export function changeStepSetting(configuration, key, value) {
  if (!configuration?.backward_step || configuration.solver_profile !== 'simpleFoam-v2206') throw new Error('Select the supported steady step setup.')
  const result = JSON.parse(JSON.stringify(configuration))
  if (key === 'step_height_m') result.backward_step.step_height_m = value
  else if (key.startsWith('cells:')) result.backward_step.cells[Number(key.slice(6))] = value
  else if (key === 'fluid') result.intent.fluid = { ...result.intent.fluid, value, status: 'user', source: 'Manual Properties input' }
  else {
    if (!stepFields[key]) throw new Error('Unsupported step setting.')
    result.parameters[key] = { ...result.parameters[key], value: value === '' ? null : value,
      status: value === '' ? 'unknown' : 'user', source: 'Manual Properties input', page: null }
  }
  return result
}
