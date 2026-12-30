import test from 'node:test'
import assert from 'node:assert/strict'
import * as THREE from 'three'
import { layerOptions, projectLabels, planPorts } from '../src/lib/planLayers.js'

test('Labels follow the camera, protect the selection and stay inside narrow panes',()=>{
  const camera=new THREE.OrthographicCamera(-1,1,1,-1,.01,10)
  camera.position.z=2
  camera.updateMatrixWorld()
  const options=layerOptions()
  const anchors=new Map(options.map(row=>[row.id,new THREE.Vector3(0,0,0)]))
  const labels=()=>projectLabels(camera,anchors,254,230,options,'air/outlet')
  const before=labels()
  assert.equal(before[0].id,'air/outlet')
  for(const [i,row] of before.entries()){
    assert.ok(row.left>=0&&row.left+92<=254&&row.top>=0&&row.top+26<=230)
    for(const earlier of before.slice(0,i))assert.ok(Math.abs(earlier.top-row.top)>=32)
  }
  camera.position.x=.4
  camera.updateMatrixWorld()
  assert.notEqual(labels()[0].x,before[0].x)
  options[1].named=false
  assert.equal(options[1].visible,true)
  assert.ok(!labels().some(l=>l.id==='air/outlet'))
  options[0].visible=false
  assert.ok(!labels().some(l=>l.id==='air/inlet'))
})

test('Domain planes use derived positions independently of the solid centre',()=>{
  const ports=[{name:'inlet',min:[-1,-.3,0],max:[-1,.3,.4]},{name:'outlet',min:[2,-.3,0],max:[2,.3,.4]}]
  const layers=planPorts(new THREE.Scene(),{ports},layerOptions())
  assert.deepEqual(layers.center.toArray(),[.5,0,.2])
  assert.equal(layers.objects.get('air/inlet').position.x,-1)
  assert.equal(layers.objects.get('air/outlet').position.x,2)
  layers.dispose()
})
