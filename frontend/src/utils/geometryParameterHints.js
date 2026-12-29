const AXES = ['x', 'y', 'z']

function validVector(value) {
  return Array.isArray(value) && value.length === 3 && value.every(Number.isFinite)
}

function validBounds(module) {
  return validVector(module.bbox_min) && validVector(module.bbox_max)
    && module.bbox_max.every((value, axis) => value > module.bbox_min[axis])
}

function dimension(name, label, value, axis, start, end, module, description, kind = 'dimension') {
  return {
    name, label, value: Number(value.toFixed(6)), axis, kind,
    unit: kind === 'count' ? '' : 'm', description,
    targetModuleIds: [module.entity_id || module.name],
    segment: [start, end],
  }
}

// These are recorded source parameters, not defaults or editable CAD controls.
function recordedRackDimensions(params, modules) {
  const interpretation = params.demo?.interpretation
  const confirmed = interpretation?.confirmed
  const preview = interpretation?.approximated_for_preview
  const box = modules.find(item => item.name === params.demo?.cad_validation?.boxes?.assembly_name)
  const pallet = modules.find(item => item.name === params.demo?.cad_validation?.pallets?.assembly_name)
  if (!box || !pallet || !validVector(confirmed?.box_size_m)
      || !validVector(confirmed?.array)) return []
  const counts = [confirmed.array[1], confirmed.array[0], confirmed.array[2]]
  const sizes = confirmed.box_size_m
  const gap = confirmed.horizontal_flue_m
  const tierPitch = preview?.tier_pitch_m
  if (!counts.every(value => Number.isInteger(value) && value > 0)
      || !sizes.every(value => value > 0)
      || !Number.isFinite(gap) || gap < 0 || !Number.isFinite(tierPitch) || tierPitch <= 0) return []
  const pitches = [sizes[0] + gap, sizes[1] + gap, tierPitch]
  // Do not locate old source dimensions on geometry whose bounds no longer agree.
  if (AXES.some((_, axis) => Math.abs(box.bbox_max[axis] - box.bbox_min[axis]
      - (sizes[axis] + (counts[axis] - 1) * pitches[axis])) > 1e-4)) return []
  const rows = []
  const reference = interpretation.reference || 'Recorded CAD build'
  for (const [axis, key] of AXES.entries()) {
    const start = [...box.bbox_min]
    const end = [...start]
    end[axis] += sizes[axis]
    rows.push(dimension(`source:box_${key}`, `Box ${['width', 'depth', 'height'][axis]}`,
      sizes[axis], key, start, end, box, reference))
    const countEnd = [...start]
    countEnd[axis] = box.bbox_max[axis]
    rows.push(dimension(`source:count_${key}`, ['Columns (X)', 'Rows (Y)', 'Tiers (Z)'][axis],
      counts[axis], key, start, countEnd, box, reference, 'count'))
    if (axis < 2 && counts[axis] > 1) {
      const gapStart = [...end]
      const gapEnd = [...gapStart]
      gapEnd[axis] += gap
      rows.push(dimension(`source:flue_${key}`, `Flue gap (${key.toUpperCase()})`,
        gap, key, gapStart, gapEnd, box, reference, 'gap'))
    }
  }
  const tierStart = [...box.bbox_min]
  const tierEnd = [...tierStart]
  tierEnd[2] += tierPitch
  if (counts[2] > 1) rows.push(dimension('source:tier_pitch', 'Tier pitch', tierPitch,
    'z', tierStart, tierEnd, box, 'CAD build approximation: distance between tier bases.', 'pitch'))
  const palletSizes = Array.isArray(confirmed.pallet_plan_m)
    ? [...confirmed.pallet_plan_m, confirmed.pallet_height_m] : []
  if (validVector(palletSizes) && palletSizes.every(value => value > 0)
      && AXES.every((_, axis) => Math.abs(pallet.bbox_max[axis] - pallet.bbox_min[axis]
        - (palletSizes[axis] + (counts[axis] - 1) * pitches[axis])) < 1e-4)) {
    AXES.forEach((key, axis) => {
      const start = [...pallet.bbox_min]
      const end = [...start]
      end[axis] += palletSizes[axis]
      rows.push(dimension(`source:pallet_${key}`, `Pallet ${['width', 'depth', 'height'][axis]}`,
        palletSizes[axis], key, start, end, pallet, `${reference}; board construction is approximate.`))
    })
  }
  return rows
}

export function importedGeometryParameters(geometry) {
  const params = geometry?.params || {}
  if (params.source !== 'hybrid_imported_cad_openscad') return []
  const modules = (params.modules || []).filter(module => validBounds(module)
    && module.enabled !== false && !module.display_only && module.role !== 'Visual')
  const sourceDimensions = recordedRackDimensions(params, modules)
  const measuredDimensions = modules.flatMap(module => AXES.map((axis, index) => {
    const start = [...module.bbox_min]
    const end = [...start]
    end[index] = module.bbox_max[index]
    return dimension(`bounds:${module.entity_id || module.name}:${axis}`,
      `${module.display_name || module.label || module.name} ${axis.toUpperCase()}`,
      end[index] - start[index], axis, start, end, module, 'Imported body bounding-box extent.')
  }))
  return [...sourceDimensions, ...measuredDimensions]
}
