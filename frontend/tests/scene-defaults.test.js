import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'

const snapshot = JSON.parse(readFileSync(
  new URL('../../tests/fixtures/contracts/scene-defaults.characterization.json', import.meta.url),
  'utf8',
)).classification
const properties = readFileSync(new URL('../src/components/Properties.vue', import.meta.url), 'utf8')
const initialConditions = readFileSync(new URL('../src/lib/initialConditionsController.js', import.meta.url), 'utf8')

test('Properties source-level characterization keeps generic expressions separate from rack values', () => {
  const generic = snapshot.properties_ui
  const rack = snapshot.rack_harness_explicit

  assert.equal(generic.evidence_level, 'source_level_characterization')
  assert.match(properties, /activation_time: Number\(defaults\.activation_time\) \|\| 0/)
  assert.match(properties, /duration: Number\(defaults\.duration\) \|\| 30/)
  assert.match(initialConditions, /sphere_radius: radius/)
  assert.match(initialConditions, /\{ field: 'T', value: '1200' \}/)
  assert.equal(generic.generic_sprinkler_activation_time_s, 0)
  assert.equal(generic.generic_ignitor_duration_s, 30)
  assert.equal(rack.sprinkler_activation_time_s, 30)
  assert.notEqual(generic.generic_sprinkler_activation_time_s, rack.sprinkler_activation_time_s)
})
