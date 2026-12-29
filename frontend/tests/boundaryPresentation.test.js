import assert from 'node:assert/strict'
import test from 'node:test'
import { describeBoundaryFields } from '../src/lib/boundaryPresentation.js'

function describe(field, patch_type, values, dimensions) {
  const entries = Object.entries(values).map(([key, value]) => ({ key, value }))
  return describeBoundaryFields([{ field, patch_type, dimensions, entries }])[0]
}

test('boundary quantities prioritize velocity and pressure and retain custom fields', () => {
  const fields = ['omega', 'myScalar', 'p', 'U', 'alpha.water'].map(field => ({ field }))
  const summary = describeBoundaryFields(fields)
  assert.deepEqual(summary.map(({ row }) => row.field), ['U', 'p', 'alpha.water', 'omega', 'myScalar'])
  assert.equal(summary[2].phase, 'water')
  assert.equal(summary[4].quantity, '')
})

test('fixed-value pressure uses the saved dimensions for units', () => {
  const values = { value: 'uniform 4.1e-3' }
  const kinematic = describe('p', 'fixedValue', values, '[0  2 -2 0 0 0 0]').parameters[0]
  const dynamic = describe('p', 'fixedValue', values, '[1 -1 -2 0 0 0 0]').parameters[0]
  assert.equal(kinematic.text, '4.1e-3')
  assert.equal(kinematic.unit, 'm²/s²')
  assert.equal(dynamic.unit, 'Pa')
  assert.equal(describe('p', 'fixedValue', values).parameters[0].unit, undefined)
})

test('conditions summarize their prescribed inputs and omit initialization values', () => {
  const values = { value: 'uniform 0', inletValue: 'uniform (0.02 -0.1 0)', p0: 'uniform 101325' }
  assert.deepEqual(describe('U', 'inletOutlet', values, '[0 1 -1 0 0 0 0]').parameters, [
    { key: 'inletValue', label: 'backflowValue', text: '(0.02, -0.1, 0)', unit: 'm/s' },
  ])
  assert.equal(describe('p', 'totalPressure', values).parameters[0].text, '101325')
  for (const type of ['zeroGradient', 'kqRWallFunction', 'calculated', 'pluginCondition']) {
    assert.deepEqual(describe('k', type, values).parameters, [])
  }
})

test('traction shows mechanical load terms and summarizes data defined outside a literal', () => {
  const values = { traction: 'nonuniform List<vector> 536 (...)', pressure: 'uniform $pInf', value: 'uniform (0 0 0)' }
  assert.deepEqual(describe('D', 'solidTraction', values, '[0 1 0 0 0 0 0]').parameters, [
    { key: 'traction', label: 'traction', message: 'nonuniform', unit: undefined },
    { key: 'pressure', label: 'normalPressure', message: 'definedInSource', unit: undefined },
  ])
})

test('external heat transfer only shows inputs for the active mode', () => {
  const values = { mode: 'coefficient', h: 'uniform 5', Ta: 'constant 293.15', q: 'uniform 500', value: 'uniform 300' }
  assert.deepEqual(describe('T', 'externalWallHeatFluxTemperature', values).parameters, [
    { key: 'h', label: 'heatTransferCoefficient', text: '5', unit: 'W/(m²·K)' },
    { key: 'Ta', label: 'ambientTemperature', text: '293.15', unit: 'K' },
  ])
})
