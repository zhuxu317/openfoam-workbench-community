import { ref } from 'vue'

/**
 * Owns initial-condition editing for the Properties panel.
 *
 * The controller keeps all mutations immutable at the workflow boundary so
 * callers can reuse the same update contract as the rest of Properties.
 */
export function useInitialConditionsController({ workflow, emit, initialClient, solidInitialTargetRegions }) {
  function ensureIC() {
    if (!workflow.initial) {
      emit('update', { initial: { uniform_defaults: [], regions: [] } })
    }
  }

  function patchIC(patch) {
    const ic = workflow.initial || { uniform_defaults: [], regions: [] }
    const next = {
      uniform_defaults: [...(ic.uniform_defaults || [])],
      regions: [...(ic.regions || [])],
      ...patch,
    }
    emit('update', { initial: next })
  }

  const icDefaultsBusy = ref(false)

  async function loadIcDefaults() {
    icDefaultsBusy.value = true
    try {
      const solver = workflow.solverConfig?.application || 'fireFoam'
      const res = await initialClient.defaults(solver)
      ensureIC()
      patchIC({ uniform_defaults: res.data.uniform_defaults || [] })
    } catch (e) {
      /* non-fatal — user can add rows by hand */
    } finally {
      icDefaultsBusy.value = false
    }
  }

  function icAddDefault() {
    ensureIC()
    const ic = workflow.initial || { uniform_defaults: [] }
    patchIC({ uniform_defaults: [...(ic.uniform_defaults || []), { field: '', value: '' }] })
  }

  function icRemoveDefault(i) {
    const ic = workflow.initial
    patchIC({ uniform_defaults: ic.uniform_defaults.filter((_, idx) => idx !== i) })
  }

  function icUpdateDefault(i, patch) {
    const ic = workflow.initial
    const rows = ic.uniform_defaults.map((row, idx) => idx === i ? { ...row, ...patch } : row)
    patchIC({ uniform_defaults: rows })
  }

  function hotSpotPreset() {
    const dom = workflow.geometry?.domain ?? [5, 5, 5]
    const stack = workflow.geometry?.stack ?? [2.15, 2.15, 3]
    const baseZ = workflow.geometry?.params?.base_z ?? 0.33
    const x0 = (dom[0] - stack[0]) / 2
    const y0 = (dom[1] - stack[1]) / 2
    const radius = 0.20
    const cx = +x0.toFixed(2)
    const cy = +(y0 - 0.15).toFixed(2)
    const cz = +(baseZ + radius).toFixed(2)
    return {
      name: 'numerical_hot_spot',
      role: 'hot_spot',
      target_region: 'region0',
      shape: 'sphere',
      box_min: null,
      box_max: null,
      sphere_center: [cx, cy, cz],
      sphere_radius: radius,
      field_values: [{ field: 'T', value: '1200' }],
    }
  }

  function icAddHotSpot() {
    ensureIC()
    const ic = workflow.initial || { regions: [] }
    const preset = hotSpotPreset()
    let n = 2
    let name = preset.name
    while ((ic.regions || []).some(region => region.name === name)) {
      name = `numerical_hot_spot_${n++}`
    }
    preset.name = name
    patchIC({ regions: [...(ic.regions || []), preset] })
  }

  function icAddCustomRegion() {
    ensureIC()
    const ic = workflow.initial || { regions: [] }
    const dom = workflow.geometry?.domain ?? [5, 5, 5]
    const cx = dom[0] / 2
    const cy = dom[1] / 2
    const cz = dom[2] / 2
    let n = 1
    let name = 'region_1'
    while ((ic.regions || []).some(region => region.name === name)) {
      n += 1
      name = `region_${n}`
    }
    patchIC({
      regions: [...(ic.regions || []), {
        name,
        role: 'custom',
        target_region: 'region0',
        shape: 'box',
        box_min: [+(cx - 0.3).toFixed(2), +(cy - 0.3).toFixed(2), +(cz - 0.3).toFixed(2)],
        box_max: [+(cx + 0.3).toFixed(2), +(cy + 0.3).toFixed(2), +(cz + 0.3).toFixed(2)],
        sphere_center: null,
        sphere_radius: null,
        field_values: [{ field: 'T', value: '400' }],
      }],
    })
  }

  function icAddSolidPreheat() {
    ensureIC()
    const target = solidInitialTargetRegions?.value?.[0]?.value
    if (!target) return
    const ic = workflow.initial || { regions: [] }
    const bounds = workflow.geometry?.params?.preview_bounds
      || workflow.geometry?.params?.domain_bounds
      || { min: [-0.5, -0.5, 0], max: [0.5, 0.5, 1] }
    const min = bounds.min || [-0.5, -0.5, 0]
    const max = bounds.max || [0.5, 0.5, 1]
    const cx = (Number(min[0]) + Number(max[0])) * 0.5
    const cy = (Number(min[1]) + Number(max[1])) * 0.5
    const z0 = Number(min[2])
    let index = 1
    let name = `solid_preheat_${index}`
    while ((ic.regions || []).some(region => region.name === name)) {
      index += 1
      name = `solid_preheat_${index}`
    }
    patchIC({
      regions: [...(ic.regions || []), {
        name,
        role: 'hot_spot',
        target_region: target,
        shape: 'box',
        box_min: [cx - 0.3, cy - 0.3, z0 + 0.05],
        box_max: [cx + 0.3, cy + 0.3, Math.min(z0 + 0.65, Number(max[2]))],
        sphere_center: null,
        sphere_radius: null,
        field_values: [{ field: 'T', value: '450' }],
      }],
    })
  }

  function icRemoveRegion(i) {
    const ic = workflow.initial
    patchIC({ regions: ic.regions.filter((_, idx) => idx !== i) })
  }

  function icUpdateRegion(i, patch) {
    const ic = workflow.initial
    const regions = ic.regions.map((region, idx) => idx === i ? { ...region, ...patch } : region)
    patchIC({ regions })
  }

  function icAddRegionField(i) {
    const region = workflow.initial.regions[i]
    icUpdateRegion(i, { field_values: [...(region.field_values || []), { field: '', value: '' }] })
  }

  function icRemoveRegionField(i, j) {
    const region = workflow.initial.regions[i]
    icUpdateRegion(i, { field_values: region.field_values.filter((_, idx) => idx !== j) })
  }

  function icUpdateRegionField(i, j, patch) {
    const region = workflow.initial.regions[i]
    const fieldValues = region.field_values.map((row, idx) => idx === j ? { ...row, ...patch } : row)
    icUpdateRegion(i, { field_values: fieldValues })
  }

  return {
    icDefaultsBusy,
    loadIcDefaults,
    icAddDefault,
    icRemoveDefault,
    icUpdateDefault,
    icAddHotSpot,
    icAddCustomRegion,
    icAddSolidPreheat,
    icRemoveRegion,
    icUpdateRegion,
    icAddRegionField,
    icRemoveRegionField,
    icUpdateRegionField,
  }
}
