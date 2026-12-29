const PARAMETER_DESCRIPTIONS = {
  ROWS: ['Storage rows', 'Number of rack rows along Y'],
  COLS: ['Storage columns', 'Number of storage columns along X'],
  COLUMNS: ['Storage columns', 'Number of storage columns along X'],
  TIERS: ['Vertical tiers', 'Number of storage levels along Z'],
  LEVELS: ['Vertical levels', 'Number of stacked levels along Z'],
  PALLET_X: ['Pallet width', 'Single pallet size along X'],
  PALLET_Y: ['Pallet depth', 'Single pallet size along Y'],
  PALLET_Z: ['Pallet height', 'Single pallet thickness along Z'],
  BOX_X: ['Carton width', 'Single carton size along X'],
  BOX_Y: ['Carton depth', 'Single carton size along Y'],
  BOX_Z: ['Carton height', 'Single carton size along Z'],
  COL_PITCH: ['Column pitch', 'Centre-to-centre spacing between columns'],
  COLUMN_PITCH: ['Column pitch', 'Centre-to-centre spacing between columns'],
  ROW_PITCH: ['Row pitch', 'Centre-to-centre spacing between rows'],
  TIER_PITCH: ['Tier pitch', 'Centre-to-centre spacing between tiers'],
  VERTICAL_FLUE: ['Vertical flue', 'Clear vertical air gap between stacked loads'],
  FLUE: ['Flue clearance', 'Clear air channel between adjacent fuel loads'],
  FLUE_WIDTH: ['Flue width', 'Clear air channel between adjacent fuel loads'],
  RACK_HEIGHT: ['Rack height', 'Overall steel rack height'],
  ROOF_HEIGHT: ['Roof height', 'Overall roof or ceiling elevation'],
  CEILING_HEIGHT: ['Ceiling height', 'Overall ceiling elevation'],
  ROOF_PITCH: ['Roof pitch', 'Slope angle of the roof'],
  ROOF_PITCH_DEG: ['Roof pitch', 'Slope angle of the roof'],
}

export function scadParameterHint(parameter) {
  if (!parameter) return null
  const name = String(parameter.name || '')
  const upper = name.toUpperCase()
  const [label, knownDescription] = PARAMETER_DESCRIPTIONS[upper] || [
    name.replaceAll('_', ' ').toLowerCase().replace(/^\w/, character => character.toUpperCase()),
    'OpenSCAD top-level parameter',
  ]

  let kind = 'dimension'
  if (/^(ROWS?|COLS?|COLUMNS?|TIERS?|LEVELS?|COUNT|N[XYZ])$/.test(upper)) kind = 'count'
  else if (upper.includes('PITCH')) kind = upper.includes('ROOF') ? 'angle' : 'pitch'
  else if (upper.includes('FLUE') || upper.includes('GAP') || upper.includes('CLEARANCE')) kind = 'gap'
  else if (upper.includes('ANGLE') || upper.endsWith('_DEG')) kind = 'angle'

  let axis = null
  if (/(_X|WIDTH)$/.test(upper) || upper.startsWith('COL_') || upper.startsWith('COLUMN_')
      || /^(COLS?|COLUMNS?)$/.test(upper)) axis = 'x'
  else if (/(_Y|DEPTH|LENGTH)$/.test(upper) || upper.startsWith('ROW_') || /^ROWS?$/.test(upper)) axis = 'y'
  else if (/(_Z|HEIGHT|THICKNESS)$/.test(upper) || upper.startsWith('TIER_')
      || /^(TIERS?|LEVELS?)$/.test(upper) || upper.includes('VERTICAL')) axis = 'z'

  let targetTokens = []
  if (upper.includes('PALLET')) targetTokens = ['PALLET']
  else if (upper.includes('BOX') || upper.includes('CARTON')) targetTokens = ['BOX', 'CARTON']
  else if (upper.includes('RACK')) targetTokens = ['RACK']
  else if (upper.includes('ROOF') || upper.includes('CEILING')) targetTokens = ['ROOF', 'CEILING']
  else if (kind === 'count' || kind === 'pitch' || kind === 'gap') {
    targetTokens = ['BOX', 'CARTON', 'CARDBOARD', 'PALLET', 'WOOD', 'RACK']
  }

  const unit = kind === 'count' ? '' : kind === 'angle' ? '°' : 'm'
  const axisDescription = axis ? ` · ${axis.toUpperCase()} direction` : ''
  return {
    name,
    label,
    description: `${knownDescription}${axisDescription}`,
    value: Number(parameter.value),
    unit,
    axis,
    kind,
    targetTokens,
  }
}
