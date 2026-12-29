import { test } from 'node:test'
import assert from 'node:assert/strict'
import { layoutViewportLabels, surfaceLabelAnchor } from '../src/utils/viewportLabels.js'

const row = (id, x=200, y=220) => ({ id, text:id, x, y, anchorX:x, anchorY:y, width:100, height:20 })
const box = label => ({ x:label.x-label.width/2, y:label.y-label.height/2, width:label.width, height:label.height })
const overlap = (a,b) => a.x<b.x+b.width && b.x<a.x+a.width && a.y<b.y+b.height && b.y<a.y+a.height

test('coincident patch/dimension labels separate without moving anchors or overlapping controls',()=>{
  const obstacles=[{x:12,y:12,width:150,height:120},{x:350,y:12,width:140,height:200}]
  const labels=[row('inlet'),row('base'),row('dimension'),row('top',70,70)]
  const placed=layoutViewportLabels(labels,500,400,obstacles)
  assert.equal(placed.length,4)
  for(const [index,label] of placed.entries()) {
    assert.ok([...placed.slice(0,index).map(box),...obstacles].every(other=>!overlap(box(label),other)))
    assert.equal(label.anchorX,labels.find(x=>x.id===label.id).anchorX)
    assert.equal(label.anchorY,labels.find(x=>x.id===label.id).anchorY)
  }
  assert.deepEqual(placed,layoutViewportLabels([...labels].reverse(),500,400,obstacles))
})

test('camera translation follows anchors; invalid/offscreen labels or overcrowding never stack text',()=>{
  const before=layoutViewportLabels([row('inlet')],500,400)
  const after=layoutViewportLabels([row('inlet',230,260)],500,400)
  assert.equal(after[0].x-before[0].x,30)
  assert.equal(after[0].y-before[0].y,40)
  assert.deepEqual(layoutViewportLabels([row('off',-10,20),row('invalid',NaN,0)],500,400),[])
  const placed=layoutViewportLabels([row('normal',50,18),{...row('selected',50,18),priority:2}],116,36)
  assert.equal(placed.length,1)
  assert.equal(placed[0].id,'selected')
})

test('boundary anchors use actual visible faces, not the bounding-box centre inside an inlet hole',()=>{
  const points=[-.5,0,-.01, -.05,0,-.01, -.05,0,.01, -.5,0,.01, .05,0,-.01, .5,0,-.01, .5,0,.01, .05,0,.01]
  const faces=[4,0,1,2,3,4,4,5,6,7]
  const anchor=surfaceLabelAnchor(points,faces,[0,0,0])
  assert.ok(Math.abs(anchor[0])>.05)
  assert.deepEqual(surfaceLabelAnchor(points,faces.slice(5),[0,0,0]),[.275,0,0])
  assert.equal(surfaceLabelAnchor(points,[],[0,0,0]),null)
})
