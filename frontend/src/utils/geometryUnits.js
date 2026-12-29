export function geometryMeasure(value, units, power) {
  if (value == null || !Number.isFinite(Number(value))) return 'Unavailable'
  const unit = ['m', 'cm', 'mm'].includes(units) ? units + (power === 2 ? '²' : '³') : 'units unknown'
  return `${Number(value).toPrecision(5)} ${unit}`
}
