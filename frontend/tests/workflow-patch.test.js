import assert from 'node:assert/strict'
import { test } from 'node:test'
import { prepareWorkflowPatch } from '../src/lib/workflowPatch.js'

test('workflow patch preparation keeps focus separate from workflow data', () => {
  const result = prepareWorkflowPatch({ _focusNode: 'solver_select' }, { caseName: 'demo' })
  assert.equal(result.focusNode, 'solver_select')
  assert.deepEqual(result.patch, {})
})

test('workflow patch preparation normalizes suppression and materials before diffing', () => {
  const workflow = {
    suppression: { enabled: true, sprinklers: [] },
    materials: { assignments: [] },
  }
  const result = prepareWorkflowPatch({
    suppression: { sprinklers: [{ name: 'head', droplet_min_diameter: 0.002, droplet_max_diameter: 0.001 }] },
    materials: { assignments: [{ patch: 'wall', material: 'steel' }] },
  }, workflow)
  assert.equal(result.patch.suppression.sprinklers[0].droplet_min_diameter, 0.001)
  assert.equal(result.patch.suppression.sprinklers[0].droplet_max_diameter, 0.002)
  assert.deepEqual(result.patch.materials.assignments, [{ patch: 'wall', material: 'steel' }])
})

test('CAD workflow patches keep scene settings synchronized with active devices', () => {
  const workflow = {
    geometry: {
      params: {
        source: 'freecad',
        scene_settings: { background: 'dark', probes: ['old'] },
      },
    },
    suppression: { sprinklers: [] },
    initial: { regions: [] },
    monitors: { probes: [] },
  }
  const result = prepareWorkflowPatch({
    suppression: { sprinklers: [{ name: 'spray' }] },
    initial: { regions: [{ role: 'ignition' }, { role: 'measurement' }] },
    monitors: { probes: [{ name: 'T_probe' }] },
  }, workflow)
  assert.equal(result.patch.geometry.params.scene_settings.background, 'dark')
  assert.equal(result.patch.geometry.params.scene_settings.sprinklers[0].name, 'spray')
  assert.deepEqual(result.patch.geometry.params.scene_settings.initial_regions, [{ role: 'ignition' }])
  assert.deepEqual(result.patch.geometry.params.scene_settings.probes, [{ name: 'T_probe' }])
})