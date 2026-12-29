import test from 'node:test'
import assert from 'node:assert/strict'
import { inletMeanAt, inletPreviewTime, supportedInletDefinition, insertInletKnot, inletPlotRange, inletPlotTick, inletPlotScale, inletPlotTicks } from '../src/utils/inletPreview.js'

const definition = { field: 'U', direction: 'positive_x', spatial_profile: 'parabolic_y',
  temporal_profile: 'table', origin_y_m: 0, height_m: 0.04,
  time_values_s_mps: [[0, 0], [0.01, 0], [0.02, 0.02], [0.04, 0.02]] }

test('ramp preview selects a nonzero profile and interpolates real mean/peak', () => {
  assert.equal(supportedInletDefinition(definition), true)
  assert.equal(inletPreviewTime(definition), 0.02)
  for (const [time, mean] of [[0, 0], [0.015, 0.01], [0.02, 0.02], [0.05, 0.02]]) {
    assert.ok(Math.abs(inletMeanAt(definition.time_values_s_mps, time) - mean) < 1e-12)
    assert.ok(Math.abs(1.5 * inletMeanAt(definition.time_values_s_mps, time) - 1.5 * mean) < 1e-12)
  }
})
test('unsupported and malformed definitions cannot become an invented preview', () => {
  for (const changes of [{ direction: 'negative_x' }, { height_m: 0 }, { temporal_profile: 'coded' },
    { time_values_s_mps: [[0, 0], [0, 1]] }, { time_values_s_mps: [[0, 0], [1, NaN]] },
    { temporal_profile: 'constant' }, { time_values_s_mps: [[0, 0]] }])
    assert.equal(supportedInletDefinition({ ...definition, ...changes }), false)
})
test('adding a knot inside the seeded table preserves end time and the curve', () => {
  const rows = definition.time_values_s_mps
  const next = insertInletKnot(rows)
  assert.equal(next.length, 5)
  assert.deepEqual(next.at(-1), [0.04, 0.02])
  for (const time of [0, 0.005, 0.015, 0.025, 0.035, 0.04])
    assert.ok(Math.abs(inletMeanAt(rows, time) - inletMeanAt(next, time)) < 1e-12)
  assert.equal(rows.length, 4)
  const full = Array.from({ length: 16 }, (_, i) => [i, i / 100])
  assert.equal(insertInletKnot(full), full)
})

test('scientific plot range contains zero, constant, signed and tiny actual velocities', () => {
  for (const values of [[0, 0], [.02, .03], [-.03, -.02], [-.01, .01], [1e-12, 1.5e-12]]) {
    const [low, high] = inletPlotRange(values)
    assert.ok(high > low)
    assert.ok(low <= 0 && high >= 0)
    for (const value of values) assert.ok(value >= low && value <= high)
  }
  assert.equal(inletPlotTick(0), '0')
  assert.match(inletPlotTick(1e-12), /e-12/)
  assert.notEqual(inletPlotTick(2, 1e-6), inletPlotTick(2 + 1e-6, 1e-6))
})

test('nice physical ticks use 1/2/5 powers of ten and cover actual signed/zero/tiny values', () => {
  assert.deepEqual(inletPlotScale([0, .02, .03]), { range: [0, .04], ticks: [0, .01, .02, .03, .04] })
  for (const values of [[0], [.02], [-.03, -.02], [-.01, .01], [1e-12, 1.5e-12]]) {
    const { range: [low, high], ticks } = inletPlotScale(values)
    assert.ok(high > low && low <= 0 && high >= 0)
    for (const value of values) assert.ok(value >= low && value <= high)
    assert.ok(ticks.length >= 3 && ticks.length <= 6)
    const step = ticks[1] - ticks[0], normalized = step / 10 ** Math.floor(Math.log10(step))
    assert.ok([1, 2, 5, 10].some(nice => Math.abs(normalized - nice) < 1e-10))
    assert.ok(ticks.includes(0))
  }
  assert.deepEqual(inletPlotTicks(0, .04), [0, .01, .02, .03, .04])
  assert.deepEqual(inletPlotTicks(2, 2.000001), [2, 2.0000005, 2.000001])
})
