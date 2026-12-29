export function supportedInletDefinition(definition) {
  const rows = definition?.time_values_s_mps
  return definition?.field === 'U' && definition.direction === 'positive_x'
    && ['uniform', 'parabolic_y'].includes(definition.spatial_profile)
    && ['constant', 'table'].includes(definition.temporal_profile)
    && Number.isFinite(definition.origin_y_m) && Number.isFinite(definition.height_m) && definition.height_m > 0
    && Array.isArray(rows) && rows.length > 0 && rows.length <= 16
    && (definition.temporal_profile === 'constant' ? rows.length === 1 : rows.length >= 2)
    && rows.every((row, i) => Array.isArray(row) && row.length === 2 && row.every(Number.isFinite)
      && row[0] >= 0 && row[1] >= 0 && row[1] <= 10 && (!i || row[0] > rows[i - 1][0]))
    && rows[0][0] === 0
}

export function inletMeanAt(rows, time) {
  if (!rows?.length) return 0
  if (time <= rows[0][0]) return rows[0][1]
  for (let i = 1; i < rows.length; i++) {
    if (time <= rows[i][0]) {
      const [start, speed] = rows[i - 1], [end, next] = rows[i]
      return speed + (next - speed) * (time - start) / (end - start)
    }
  }
  return rows.at(-1)[1]
}

export function inletPreviewTime(definition) {
  return definition?.time_values_s_mps?.find(row => row[1] > 0)?.[0] || 0
}

export function insertInletKnot(rows) {
  if (!Array.isArray(rows) || rows.length < 2 || rows.length >= 16) return rows
  let interval = 1
  for (let i = 2; i < rows.length; i++)
    if (rows[i][0] - rows[i - 1][0] > rows[interval][0] - rows[interval - 1][0]) interval = i
  const time = (rows[interval - 1][0] + rows[interval][0]) / 2
  if (!(time > rows[interval - 1][0] && time < rows[interval][0])) return rows
  return [...rows.slice(0, interval).map(row => [...row]), [time, inletMeanAt(rows, time)],
    ...rows.slice(interval).map(row => [...row])]
}

export function inletPlotRange(values) {
  const low = Math.min(0, ...values), high = Math.max(0, ...values)
  if (low === high) return [0, 1]
  const padding = (high - low) * 0.08
  return [low < 0 ? low - padding : 0, high > 0 ? high + padding : 0]
}

export function inletPlotTick(value, span = Math.abs(value)) {
  if (value === 0) return '0'
  const magnitude = Math.abs(value)
  const precision = Math.min(15, Math.max(4, Math.ceil(Math.log10(magnitude / Math.abs(span || magnitude))) + 2))
  return magnitude < 0.001 || magnitude >= 10000
    ? value.toExponential(precision - 1).replace(/(\.\d*?[1-9])0+e/, '$1e').replace(/\.0+e/, 'e')
    : String(Number(value.toPrecision(precision)))
}


function inletTickStep(low, high) {
  const raw = (high - low) / 4
  const power = 10 ** Math.floor(Math.log10(raw))
  const fraction = raw / power
  return (fraction <= 1 ? 1 : fraction <= 2 ? 2 : fraction <= 5 ? 5 : 10) * power
}

export function inletPlotTicks(low, high) {
  const step = inletTickStep(low, high)
  const first = Math.ceil(low / step - 1e-9), last = Math.floor(high / step + 1e-9)
  return Array.from({ length: Math.max(0, last - first + 1) }, (_, i) => Number(((first + i) * step).toPrecision(15)))
}

export function inletPlotScale(values) {
  const [low, high] = inletPlotRange(values)
  const step = inletTickStep(low, high)
  const range = [Number((Math.floor(low / step) * step).toPrecision(15)), Number((Math.ceil(high / step) * step).toPrecision(15))]
  return { range, ticks: inletPlotTicks(...range) }
}
