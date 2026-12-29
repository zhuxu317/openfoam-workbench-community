import assert from 'node:assert/strict'
import test from 'node:test'
import { scadParameterHint } from '../src/lib/scadParameterHints.js'

test('OpenSCAD parameter hints preserve count, size, and angle semantics', () => {
  assert.equal(scadParameterHint(null), null)
  assert.deepEqual(scadParameterHint({ name: 'ROWS', value: 2 }), {
    name: 'ROWS', label: 'Storage rows', description: 'Number of rack rows along Y · Y direction',
    value: 2, unit: '', axis: 'y', kind: 'count',
    targetTokens: ['BOX', 'CARTON', 'CARDBOARD', 'PALLET', 'WOOD', 'RACK'],
  })
  const carton = scadParameterHint({ name: 'BOX_X', value: 1.05 })
  assert.equal(carton.axis, 'x')
  assert.equal(carton.unit, 'm')
  assert.deepEqual(carton.targetTokens, ['BOX', 'CARTON'])
  const roof = scadParameterHint({ name: 'ROOF_PITCH_DEG', value: 12 })
  assert.equal(roof.kind, 'angle')
  assert.equal(roof.unit, '°')
})
