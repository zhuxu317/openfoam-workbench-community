import { setupText as tr } from './guidedSetup.js'

const fields = {
  turbulence_model: ['Model', '模型', null],
  inlet_k: ['Inlet k', '入口 k', 'm2/s2'],
  inlet_omega: ['Inlet ω', '入口 ω', '1/s'],
  inlet_epsilon: ['Inlet ε', '入口 ε', 'm2/s3'],
  inlet_intensity: ['Intensity', '湍流强度', '%'],
  inlet_length_scale: ['Length scale', '湍流长度尺度', 'm'],
  les_delta_coeff: ['Filter coefficient', '滤波系数', '1'],
  delta_t: ['Time step', '时间步长', 's'],
  kinematic_viscosity: ['Kinematic viscosity', '运动黏度', 'm2/s'],
  density: ['Density', '密度', 'kg/m3'],
  dynamic_viscosity: ['Dynamic viscosity', '动力黏度', 'Pa s'],
  molecular_weight: ['Molar mass', '摩尔质量', 'kg/kmol'],
  specific_heat_cp: ['Heat capacity', '比热容', 'J/(kg K)'],
  prandtl_number: ['Prandtl number', '普朗特数', '1'],
  initial_temperature: ['Initial temperature', '初温', 'K'],
  hot_temperature: ['Hot wall', '热壁', 'K'],
  cold_temperature: ['Cold wall', '冷壁', 'K'],
  heat_source_power: ['Wall power', '壁面功率', 'W'],
  rack_heat_load: ['Power per rack', '每机架功率', 'W'],
  rho: ['Density ρ', '密度 ρ', 'kg/m3'],
  Cp: ['Heat capacity Cp', '比热容 Cp', 'J/(kg K)'],
  kappa: ['Conductivity κ', '导热系数 κ', 'W/(m K)'],
  mu: ['Viscosity μ', '动力黏度 μ', 'Pa s'],
  Pr: ['Prandtl number', '普朗特数', '1'],
}
export const physicsUnits = unit => ({ 'kg/m3':'kg/m³', 'm2/s':'m²/s', 'm2/s2':'m²/s²', 'm2/s3':'m²/s³' })[unit] || unit || ''
export function physicsLabel(key) {
  const label = fields[key] || {
    laminar: ['Laminar', '层流'], kOmegaSST: ['RANS · k–ω SST', 'RANS · k–ω SST'],
    kEpsilon: ['RANS · k–ε', 'RANS · k–ε'], WALE: ['LES · WALE', 'LES · WALE'],
    Smagorinsky: ['LES · Smagorinsky', 'LES · Smagorinsky'],
    isothermal: ['Isothermal', '等温流动'], single: ['Single-region heat transfer', '单区传热'],
    conjugate: ['Conjugate heat transfer', '流固共轭传热'], heat_source: ['Wall heat source', '壁面热源'],
  }[key]
  return label ? tr(label[0], label[1]) : key
}
export function currentPreset(config, group, region) {
  return group === 'flow' ? config?.parameters?.turbulence_model?.value ?? region.native.model ??
    (region.flow.length === 1 ? region.flow[0] : '') : region[group][0] || ''
}

function parameterMap(config, target, name) {
  if (target === 'region') return config.region_model?.regions?.find(row => row.name === name)?.properties
  if (target === 'material') return config.materials?.find(row => row.name === name)?.parameters
  return config.parameters
}

const cMu = 0.09
const positive = value => Number.isFinite(value) && value > 0
const ras = model => ['kOmegaSST','kEpsilon'].includes(model)
const les = model => ['Smagorinsky','WALE'].includes(model)

export function physicsDraft(config, catalog, group, region, preset, edits = {}) {
  const { adapter } = catalog
  const native = region.native
  const rows = [], errors = []
  const active = currentPreset(config, group, region)
  const checks = [], required = []
  function add(key, fallback, { target = 'parameter', name = '', readOnly = false, derived = false } = {}) {
    const unit = fields[key][2]
    const parameter = parameterMap(config, target, name)?.[key]
    const initial = parameter?.value ?? fallback ?? null
    if (parameter && ((parameter.unit ?? null) !== unit || (key !== 'turbulence_model' && parameter.value != null && !Number.isFinite(parameter.value))))
      errors.push('units')
    const value = derived ? fallback : Object.hasOwn(edits, key) ? edits[key] : initial
    const changed = !readOnly && value !== initial
    if (key !== 'turbulence_model' && !readOnly && (!positive(value) || (key === 'inlet_intensity' && value > 100)
        || (adapter === 'step' && key === 'kinematic_viscosity' && value > 1))) errors.push('range')
    rows.push({ key, value, initial, unit, changed, target, name, readOnly, derived })
    return value
  }
  if (!region[group].includes(preset)) return { rows, changes: [], checks, required, errors: ['preset'] }
  if (group === 'flow') {
    required.push('U', 'p')
    if (['plate','ventola'].includes(adapter) || catalog.profile === 'buoyantPimpleFoam-v2206') required.push('p_rgh', 'T', 'alphat')
    if (adapter === 'planning') {
      rows.push({ key: 'turbulence_model', unit: null, target: 'parameter', value: preset, initial: active || null,
        changed: preset !== active, derived: true })
    }
    if (ras(preset)) {
      const sst = preset === 'kOmegaSST'
      required.push('k', sst ? 'omega' : 'epsilon', 'nut')
      checks.push(sst ? 'sst' : 'epsilon')
      if (adapter === 'step') {
        add('inlet_k')
        add('inlet_omega')
      } else {
        const plannedSpeed = config.parameters?.inlet_speed ?? config.parameters?.supply_speed
        const speed = native.speed ?? (plannedSpeed?.unit === 'm/s' ? plannedSpeed.value : null)
        const k0 = config.parameters?.inlet_k?.value ?? native.inlet.k
        const omega0 = config.parameters?.inlet_omega?.value ?? native.inlet.omega
        const epsilon0 = config.parameters?.inlet_epsilon?.value ?? native.inlet.epsilon
        if (positive(speed)) {
          const intensity = add('inlet_intensity', positive(k0) ? Math.sqrt(2 * k0 / 3) * 100 / speed : null)
          const length = add('inlet_length_scale', !positive(k0) ? null :
            sst && positive(omega0) ? Math.sqrt(k0) / (cMu ** .25 * omega0)
              : !sst && positive(epsilon0) ? cMu ** .75 * k0 ** 1.5 / epsilon0 : null)
          // Do not create an edit from round-off when reading native values.
          const recompute = rows.some(row => row.changed) || !positive(k0)
          const k = positive(intensity) ? 1.5 * (speed * intensity / 100) ** 2 : null
          const dissipation = positive(length) && positive(k) ?
            sst ? Math.sqrt(k) / (cMu ** .25 * length) : cMu ** .75 * k ** 1.5 / length : null
          for (const [key, before, after] of [['inlet_k', k0, k], [sst ? 'inlet_omega' : 'inlet_epsilon', sst ? omega0 : epsilon0, dissipation]]) {
            const row = add(key, before, { readOnly: true })
            if (recompute) {
              Object.assign(rows.at(-1), { value: after, changed: after !== row, derived: true })
              if (!positive(after)) errors.push('range')
            }
          }
          checks.push('intensity')
        } else {
          add('inlet_k', k0)
          add(sst ? 'inlet_omega' : 'inlet_epsilon', sst ? omega0 : epsilon0)
          checks.push('no_speed')
        }
      }
    } else if (les(preset)) {
      required.push('nut')
      checks.push('les')
      add('delta_t')
      add('les_delta_coeff')
    } else checks.push('laminar')
    if (active && preset !== active) checks.push('inactive')
  } else if (group === 'thermal') {
    if (preset !== 'isothermal') required.push('T')
    checks.push(preset)
    if (adapter === 'plate') {
      const cold = add('cold_temperature'), hot = add('hot_temperature')
      if (!(250 <= cold && cold < hot && hot <= 600)) errors.push('plate')
      checks.push('fixed')
    }
    if (preset === 'conjugate') {
      for (const key of region.kind === 'fluid' ? ['rho', 'Cp', 'mu', 'Pr'] : ['rho', 'Cp', 'kappa']) {
        if (adapter === 'plate' && !parameterMap(config, 'region', region.name)?.[key]) continue
        add(key, native.properties[key]?.value, { target: 'region', name: region.name, readOnly: adapter === 'plate' })
      }
    } else if (adapter === 'box' && preset === 'single') {
      for (const key of ['initial_temperature','molecular_weight','specific_heat_cp','dynamic_viscosity','prandtl_number']) add(key)
    } else {
      for (const key of ['density','kinematic_viscosity','specific_heat_cp','initial_temperature']) {
        if (config.parameters?.[key]) add(key)
      }
      const material = config.materials?.length === 1 && config.materials[0]
      if (material) for (const key of ['density', 'specific_heat_cp']) {
        if (material.parameters?.[key] && !config.parameters?.[key]) add(key, null, {target:'material', name:material.name})
      }
    }
  } else {
    required.push('T')
    checks.push(preset)
    if (preset === 'heat_source') add('heat_source_power', native.power)
    if (preset === 'rack_heat_load') add('rack_heat_load')
  }
  const changes = rows.filter(row => row.changed)
  return { rows, changes, checks, required, errors: [...new Set(errors)] }
}

export function applyPhysics(config, draft) {
  if (draft.errors.length || !draft.changes.length) throw new Error(tr('Review the physics changes first.', '请先检查物理设置修改。'))
  const next = JSON.parse(JSON.stringify(config))
  next.parameters ||= {}
  for (const row of draft.changes) {
    const {key, unit, value, target, name} = row
    if (target === 'region') next.region_model.regions.find(r => r.name === name).properties ||= {}
    const parameters = parameterMap(next, target, name)
    const source = config.editor_origin === 'manual_box_v1' ? 'Workbench manual form · Physics' : 'Workbench Physics'
    parameters[key] = target === 'region' ? {value, unit, source} :
      {value, unit, source, status: row.derived && key !== 'turbulence_model' ? 'derived' : 'user'}
  }
  return next
}

export function physicsDetails(catalog, group, region, preset, draft, dirty) {
  return {
    setup_task: group, section: 'physics', browser_draft: dirty || draft.changes.length > 0, base_revision: catalog.revision,
    profile: catalog.profile, mode: catalog.mode, region: region.name, region_kind: region.kind,
    draft_dirty: dirty || draft.changes.length > 0, preset,
    values: Object.fromEntries(draft.rows.map(row => [row.key, {value:row.value, unit:row.unit, target:row.name || row.target}])),
    changes: draft.changes.map(row => ({key:row.key, from:row.initial, to:row.value, unit:row.unit})),
    fields: draft.required, checks: draft.checks, issues: [...catalog.issues,...draft.errors],
    native_model: region.native.model,
  }
}
