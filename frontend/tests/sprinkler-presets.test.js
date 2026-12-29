import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import { reactive } from 'vue'
import { buildSprinklerArray } from '../src/utils/sprinklerPresets.js'

const collection = JSON.parse(readFileSync(new URL('../../harness/common/sprinkler_presets.json', import.meta.url)))
const preset = collection.presets[0]

test('array preset preserves historical values but is explicitly illustrative', () => {
  const heads = buildSprinklerArray(reactive(preset), preset.layout, [], 3.66, 'hash')
  assert.equal(heads.length, 9)
  assert.deepEqual(heads[4].position, [0, 0, 3.66 - .032])
  assert.equal(heads[0].mass_flow_rate, .418 / 9)
  assert.equal(heads[0].activation_time, 210)
  assert.equal(heads[0].parameter_status, 'illustrative_default')
  assert.match(heads[0].profile_provenance, /SHA-256 hash/)
  assert.equal(heads[0].droplet_min_diameter, 88e-6 * .35)
  heads[0].direction[0] = 1
  assert.deepEqual(preset.defaults.direction, [0, 0, -1])
  assert.deepEqual(heads[1].direction, [0, 0, -1])
})

test('zero height is explicit, names remain unique and missing preset is rejected', () => {
  const heads = buildSprinklerArray(preset, { ...preset.layout, rows: 1, columns: 1, z: 0 }, [{ name: 'sprinkler_2' }], 5, 'hash')
  assert.equal(heads[0].position[2], 0)
  assert.equal(heads[0].name, 'sprinkler_3')
  assert.throws(() => buildSprinklerArray(null, {}, [], 5, ''), /available/)
  assert.throws(() => buildSprinklerArray(preset, { ...preset.layout, spacing_x: 0 }, [], 5, ''), /positive/)
  assert.throws(() => buildSprinklerArray(preset, { ...preset.layout, z: Infinity }, [], 5, ''), /finite/)
})

test('K-factor preset keeps its calculation and reference scope visible', () => {
  const rack = collection.presets.find(p => p.id === 'rack_k160')
  const [head] = buildSprinklerArray(rack, { ...rack.layout, rows: 1, columns: 1 }, [], 5, 'hash')
  assert.equal(head.mass_flow_rate, 160 * Math.sqrt(1.31) / 60)
  assert.equal(head.activation_time, 0)
  assert.equal(head.response_time_index, 112)
  assert.match(rack.derivations.mass_flow_rate, /approximation/)
})
