import test from 'node:test'
import assert from 'node:assert/strict'
import { geometryMeasure } from '../src/utils/geometryUnits.js'

test('CAD measures keep native values with explicit squared/cubed units without a second conversion', () => {
  for (const unit of ['m', 'cm', 'mm']) {
    assert.equal(geometryMeasure(24, unit, 2), `24.000 ${unit}²`)
    assert.equal(geometryMeasure(120, unit, 3), `120.00 ${unit}³`)
  }
  assert.equal(geometryMeasure(0, 'm', 3), '0.0000 m³')
  assert.equal(geometryMeasure(24, null, 2), '24.000 units unknown')
  assert.equal(geometryMeasure(undefined, 'mm', 3), 'Unavailable')
})
