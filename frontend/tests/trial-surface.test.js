import test from 'node:test'
import assert from 'node:assert/strict'
import {trialSurface} from '../src/lib/trialSurface.js'

const surface = {kind:'rotor',points:[[0,0,0],[1,0,0],[1,1,0],[0,1,0],[2,.5,0]],
  faces:[[0,1,2,3],[1,4,2]], values:[.07,.15]}

test('both triangles in a quad report one owner value and adjoining cells do not share colors',()=>{
  const {geometry,faceValues,low,high}=trialSurface(surface,'rotor')
  assert.deepEqual([...faceValues],[.07,.07,.15])
  assert.equal(low,.07)
  assert.equal(high,.15)
  assert.equal(geometry.attributes.position.count,9)
  const c=geometry.attributes.color.array
  assert.deepEqual(c.slice(0,3),c.slice(15,18))
  assert.notDeepEqual(c.slice(0,3),c.slice(18,21))
  geometry.dispose()
})

test('no results from another field, bad indexing, invalid scalar or empty surface',()=>{
  for(const invalid of [{kind:'ventola'},{values:[NaN,0]},{faces:[[5,4,3],[0,1,2]]},
    {points:[[0,1,NaN]]},{faces:[],values:[]}]){
    assert.throws(()=>trialSurface({...surface,...invalid},'rotor'))
  }
})
