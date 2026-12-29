import assert from 'node:assert/strict'
import test from 'node:test'

import {
  buildGeometryTargets,
  GEOMETRY_SELECTION_STYLE,
  normalizeGeometrySelectionMode,
  selectionForTarget,
  showAllTargets,
  toggleTargetVisibility,
  visibilityForTargets,
} from '../src/utils/geometrySelection.js'

test('selection appearance uses an opaque high-contrast surface replacement', () => {
  assert.equal(GEOMETRY_SELECTION_STYLE.color, 0xff6b00)
  assert.equal(GEOMETRY_SELECTION_STYLE.opacity, 1)
  assert.ok(GEOMETRY_SELECTION_STYLE.emissiveIntensity >= 0.7)
  assert.ok(Object.isFrozen(GEOMETRY_SELECTION_STYLE))
})

test('selection modes reject unknown values and default to pointer', () => {
  assert.equal(normalizeGeometrySelectionMode('face'), 'face')
  assert.equal(normalizeGeometrySelectionMode('body'), 'body')
  assert.equal(normalizeGeometrySelectionMode('measure'), 'pointer')
})

test('explicit body IDs group multiple stable patches without triangle indices', () => {
  const targets = buildGeometryTargets([
    { name: 'door_front', patch_id: 'door-front', body_id: 'door' },
    { name: 'door_reveal', patch_id: 'door-reveal', body_id: 'door' },
    { name: 'wall', patch_id: 'wall', body_id: 'room-shell' },
  ])
  assert.deepEqual(targets[0].bodyPatchIds, ['door-front', 'door-reveal'])
  assert.deepEqual(selectionForTarget(targets[0], 'face').patchIds, ['door-front'])
  assert.deepEqual(selectionForTarget(targets[0], 'body').patchIds, ['door-front', 'door-reveal'])
})

test('module-name fallback remains stable for current OpenSCAD module patches', () => {
  const targets = buildGeometryTargets(
    [{ name: 'Solid_Wall' }, { name: 'Fuel_Bed' }],
    [{ name: 'Solid_Wall' }, { name: 'Fuel_Bed' }],
  )
  assert.deepEqual(targets.map(target => target.bodyId), ['Solid_Wall', 'Fuel_Bed'])
})

test('visibility state is immutable, case-local, and show-all is complete', () => {
  const targets = buildGeometryTargets([{ name: 'a' }, { name: 'b' }])
  const initial = visibilityForTargets(targets, { a: false })
  assert.deepEqual(initial, { a: false, b: true })
  const toggled = toggleTargetVisibility(initial, 'a')
  assert.deepEqual(toggled, { a: true, b: true })
  assert.notEqual(toggled, initial)
  assert.deepEqual(showAllTargets(targets), { a: true, b: true })
})

test('OpenFOAM blockMesh patch IDs stay stable and empty patches default hidden', () => {
  const targets = buildGeometryTargets([
    { name: 'inlet', patch_id: 'openfoam-patch:region0:inlet' },
    { name: 'frontAndBack', patch_id: 'openfoam-patch:region0:frontAndBack', default_visible: false },
  ])
  assert.deepEqual(targets.map(target => target.patchId), [
    'openfoam-patch:region0:inlet',
    'openfoam-patch:region0:frontAndBack',
  ])
  assert.deepEqual(visibilityForTargets(targets), {
    'openfoam-patch:region0:inlet': true,
    'openfoam-patch:region0:frontAndBack': false,
  })
  assert.equal(showAllTargets(targets)['openfoam-patch:region0:frontAndBack'], true)
})
