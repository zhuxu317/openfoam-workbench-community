import test from 'node:test'
import assert from 'node:assert/strict'
import * as THREE from 'three'

import {
  createFuelInletOverlayGroup,
  describeFuelInlet,
  disposeFuelInletOverlayGroup,
} from '../src/utils/fuelInletOverlays.js'

test('planned ignitor renders a face normal to its injection arrow', () => {
  const source = {
    name: 'pilot_x',
    delivery_mode: 'surface_patch',
    patch_name: 'Pilot_X_Inlet',
    patch_creation: {
      center: [1, 2, 3],
      normal: [1, 0, 0],
      radius: 0.025,
    },
  }
  const descriptor = describeFuelInlet(source)
  assert.deepEqual(descriptor.center.toArray(), [1, 2, 3])
  assert.deepEqual(descriptor.direction.toArray(), [1, 0, 0])
  assert.equal(descriptor.faceKind, 'planned-disc')

  const group = createFuelInletOverlayGroup([source], {
    min: [0, 0, 0], max: [10, 10, 10],
  })
  assert.equal(group.userData.sourceCount, 1)
  const overlay = group.children[0]
  assert.equal(overlay.userData.faceKind, 'planned-disc')
  assert.equal(overlay.children.filter(child => child.type === 'Mesh').length, 4)
  assert.ok(overlay.children.some(child => child.geometry?.type === 'RingGeometry'))
  assert.ok(overlay.children.some(child => child.geometry?.type === 'CylinderGeometry'))
  assert.ok(overlay.children.some(child => child.geometry?.type === 'ConeGeometry'))
  disposeFuelInletOverlayGroup(group)
})

test('resolved inlet patch is highlighted and arrowed opposite its outward normal', () => {
  const geometry = new THREE.BufferGeometry()
  geometry.setAttribute('position', new THREE.Float32BufferAttribute([
    0, 0, 0,
    1, 0, 0,
    1, 1, 0,
    0, 1, 0,
  ], 3))
  geometry.setIndex([0, 1, 2, 0, 2, 3])
  const descriptor = describeFuelInlet(
    { name: 'existing', patch_name: 'Pilot', delivery_mode: 'surface_patch' },
    { geometry, matrixWorld: new THREE.Matrix4() },
  )
  assert.equal(descriptor.faceKind, 'resolved-patch')
  assert.ok(descriptor.center.distanceTo(new THREE.Vector3(0.5, 0.5, 0)) < 1e-12)
  assert.ok(descriptor.direction.distanceTo(new THREE.Vector3(0, 0, -1)) < 1e-12)
  descriptor.geometry.dispose()
  geometry.dispose()
})
