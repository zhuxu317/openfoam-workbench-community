import { normalizeRunExecution } from './solverExecution.js'

const DEFAULT_SPRINKLER = Object.freeze({
  enabled: true,
  direction: [0, 0, -1],
  activation_mode: 'scheduled',
  activation_time: 0,
  duration: 30,
  mass_flow_rate: 0.1,
  response_time_index: 50,
  activation_temperature: 341.15,
  ambient_temperature: 293.15,
  conduction_factor: 0,
  predicted_activation_time: null,
  feedback_interval: 1,
  triggered_activation_time: null,
  flow_input_mode: 'mass_flow',
  operating_pressure_bar: null,
  k_factor_lpm_bar_sqrt: null,
  injection_velocity: 8,
  cone_inner_angle: 0,
  cone_outer_angle: 55,
  volume_median_diameter: null,
  droplet_min_diameter: 0.0002,
  droplet_mean_diameter: 0.0005,
  droplet_max_diameter: 0.0012,
  distribution_spread: 2.5,
  parcels_per_injector: 4000,
  water_temperature: 300,
  parameter_status: 'unknown',
  profile_id: '',
  profile_provenance: '',
})

function finiteVector(value, fallback) {
  if (!Array.isArray(value) || value.length < 3) return [...fallback]
  return fallback.map((defaultValue, index) => {
    const number = Number(value[index])
    return Number.isFinite(number) ? number : defaultValue
  })
}

function positive(value, fallback) {
  const number = Number(value)
  return Number.isFinite(number) && number > 0 ? number : fallback
}

export function normalizeSprinklerHead(head = {}) {
  const source = head && typeof head === 'object' && !Array.isArray(head) ? head : {}
  let minimum = positive(source.droplet_min_diameter, DEFAULT_SPRINKLER.droplet_min_diameter)
  let maximum = positive(source.droplet_max_diameter, DEFAULT_SPRINKLER.droplet_max_diameter)
  if (minimum > maximum) [minimum, maximum] = [maximum, minimum]
  const requestedMean = positive(source.droplet_mean_diameter, DEFAULT_SPRINKLER.droplet_mean_diameter)

  return {
    ...DEFAULT_SPRINKLER,
    ...source,
    position: finiteVector(source.position, [0, 0, 0]),
    direction: finiteVector(source.direction, DEFAULT_SPRINKLER.direction),
    droplet_min_diameter: minimum,
    droplet_mean_diameter: Math.min(maximum, Math.max(minimum, requestedMean)),
    droplet_max_diameter: maximum,
  }
}

export function normalizeWorkflowState(snapshot = {}) {
  const source = snapshot && typeof snapshot === 'object' && !Array.isArray(snapshot) ? snapshot : {}
  const suppression = source.suppression && typeof source.suppression === 'object'
    ? source.suppression
    : {}
  const materials = source.materials && typeof source.materials === 'object'
    ? source.materials
    : {}

  return {
    ...source,
    runExecution: normalizeRunExecution(source.runExecution),
    suppression: {
      enabled: true,
      wall_interaction: 'rebound',
      surface_film: false,
      ...suppression,
      sprinklers: Array.isArray(suppression.sprinklers)
        ? suppression.sprinklers.map(normalizeSprinklerHead)
        : [],
    },
    materials: {
      library_schema: 1,
      ...materials,
      assignments: Array.isArray(materials.assignments) ? materials.assignments : [],
    },
  }
}
