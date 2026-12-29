import { describe, it } from 'node:test'
import assert from 'node:assert/strict'
import { componentIdentity, engineeringMarkers } from '../src/utils/engineeringMarkers.js'
import { createEngineeringMarkerGroup, disposeEngineeringMarkerGroup } from '../src/utils/engineeringMarkerThree.js'
import { engineeringMarkerHit } from '../src/utils/engineeringMarkerThree.js'
import * as THREE from 'three'

const field = (value, unit, status = 'user', source = 'design note') => ({ value, unit, status, source })
const configurationDraft = (sprinklers, ignitors) => ({ configurationDraft: { sprinklers, ignitors } })

describe('saved engineering intent markers', () => {
  it('keeps a valid zero coordinate and does not invent direction or spray', () => {
    const [marker] = engineeringMarkers(configurationDraft([
      { name: 'Head', object_id: 'sprinklers_01', parameters: { position: field([0, 0, 0], 'm') } },
    ], []))
    assert.deepEqual(marker.position, [0, 0, 0])
    assert.equal(marker.direction, null)
    assert.equal(marker.cone, undefined)
    assert.deepEqual(marker.provenance.position, { status: 'user', source: 'design note', unit: 'm', page: undefined })
  })

  it('does not use unknown positions or proposed values as geometry', () => {
    const [marker] = engineeringMarkers(configurationDraft([], [
      { name: 'Pilot', parameters: {
        position: field(null, 'm', 'unknown'),
        previous_engineering_proposal: field([1, 2, 3], 'm', 'example'),
      } },
    ]))
    assert.equal(marker.position, null)
    assert.ok(marker.missing.includes('position'))
    assert.equal(marker.id, 'legacy_ignitors_Pilot')
  })

  it('requires explicit complete dimensions for a cone or inlet footprint', () => {
    const [sprinkler, ignitor] = engineeringMarkers(configurationDraft([
      { name: 'Head', parameters: {
        position: field([1, 2, 3], 'm'), direction: field([0, 0, -2], '1'),
        cone_outer_angle: field(45, 'deg'), spray_range: field(2, 'm'),
      } },
    ], [
      { name: 'Pilot', parameters: {
        position: field([0, 0, 0], 'm'), normal: field([1, 0, 0], '1'),
        patch_shape: field('circle', ''), radius: field(0.01, 'm'),
      } },
    ]))
    assert.deepEqual(sprinkler.direction, [0, 0, -1])
    assert.deepEqual(sprinkler.cone, { angleDeg: 45, lengthM: 2 })
    assert.deepEqual(ignitor.footprint, { shape: 'circle', radiusM: 0.01 })
  })

  it('keeps explicit identity through a rename and makes UI-only visibility orthogonal', () => {
    const item = { name: 'Head 1', object_id: 'sprinklers_01', parameters: { position: field([1, 2, 3], 'm') } }
    const before = engineeringMarkers(configurationDraft([item], []))[0]
    const after = engineeringMarkers(configurationDraft([{ ...item, name: 'Renamed head' }], []))[0]
    assert.equal(before.id, after.id)
    assert.equal(componentIdentity(item, 'sprinklers'), 'sprinklers_01')
    assert.equal('visible' in item, false)
  })

  it('builds only located viewport objects and keeps them outside CFD inputs', () => {
    const markers = engineeringMarkers(configurationDraft([
      { name: 'Head', parameters: { position: field([0, 0, 0], 'm') } },
    ], [{ name: 'Pilot', parameters: { position: field(null, 'm', 'unknown') } }]))
    const group = createEngineeringMarkerGroup(markers, { min: [0, 0, 0], max: [2, 2, 2] })
    assert.equal(group.children.length, 1)
    assert.equal(group.children[0].userData.engineeringMarkerId, markers[0].id)
    assert.equal(markers[1].position, null)
    disposeEngineeringMarkerGroup(group)
  })

  it('raycasts a visible marker to its stable object identity', () => {
    const [marker] = engineeringMarkers(configurationDraft([
      { name: 'Head', object_id: 'sprinklers_01', parameters: { position: field([0, 0, 0], 'm') } },
    ], []))
    const group = createEngineeringMarkerGroup([marker], { min: [-1, -1, -1], max: [1, 1, 1] })
    const raycaster = new THREE.Raycaster(new THREE.Vector3(0, 0, 2), new THREE.Vector3(0, 0, -1))
    assert.equal(engineeringMarkerHit(group, raycaster), 'sprinklers_01')
    disposeEngineeringMarkerGroup(group)
  })
})
