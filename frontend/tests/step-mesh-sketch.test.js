import test from 'node:test'
import assert from 'node:assert/strict'
import reference from '../../harness/common/backward_step_reference.json' with {type:'json'}
import { stepPreview, stepWindow, gridSegments } from '../src/lib/stepMeshSketch.js'

const plan = {model:'backward_step', values:{step_height_m:0.0127,inlet_speed_m_s:44.2}}

test('the v2206 template has six source polygons with uniform one-layer teaching cuts', () => {
  const model = stepPreview(plan)
  assert.equal(model.template, true)
  assert.equal(model.total, 2544)
  assert.deepEqual(model.size, [2.286,0.1143,0.0127])
  assert.deepEqual(model.blocks.map(b=>b.subdivisions),
    [[4,16,1],[44,16,1],[32,8,1],[42,8,1],[32,16,1],[42,16,1]])
  assert.deepEqual(model.blocks.map(b=>b.corners),
    reference.blocks.map(ids=>ids.slice(4).map(id=>reference.vertices_h[id].slice(0,2))))
  assert.equal(model.blocks.reduce((sum,b)=>sum+b.count,0),model.total)
})

test('patch coverage counts mesh faces and retains two distinct empty planes', () => {
  const {patches} = stepPreview(plan)
  assert.deepEqual(patches.map(p=>[p.name,p.type,p.count]), [
    ['inlet','patch',16],['outlet','patch',24],['lowerWallStartup','symmetryPlane',4],
    ['upperWallStartup','symmetryPlane',4],['upperWall','wall',118],['lowerWall','wall',126],
    ['front','empty',2544],['back','empty',2544],
  ])
  assert.deepEqual(patches.find(p=>p.name==='lowerWall').segments[1], [[0,1],[0,0]])
  assert.equal(patches.filter(p=>p.type==='empty').every(p=>p.segments.length===0),true)
  assert.equal(patches.flatMap(p=>p.segments).length,12)
})

test('saved cuts drive the drawn grid, including the slanted outlet interface', () => {
  const cells = Object.freeze([3,40,16,21,8,4])
  const model = stepPreview({...plan,values:{step_height_m:.01}},cells)
  assert.equal(model.template,false)
  assert.equal(model.total,788)
  assert.deepEqual(model.size,[1.8,.09,.01])
  const [,,,lower,,upper] = model.blocks
  const lowLines = gridSegments(lower), highLines = gridSegments(upper)
  assert.equal(lowLines.length,20+3)
  assert.equal(highLines.length,20+7)
  assert.deepEqual(lowLines.slice(0,20).map(line=>line[1]),highLines.slice(0,20).map(line=>line[0]))
  assert.deepEqual(lowLines.at(-2),[[8,.5],[50,1.5625]])
  assert.deepEqual(highLines.at(-4),[[8,5],[50,6.0625]])
})

test('a missing or invalid dimension cannot silently become the default height or mesh', () => {
  assert.equal(stepPreview({model:'channel'}),null)
  for (const step_height_m of [undefined,0,Infinity,11,'0.0127']) {
    const model=stepPreview({model:'backward_step',values:{step_height_m}})
    assert.equal(model.height,null)
    assert.equal(model.size,null)
  }
  for (const cells of [[],[2,3,4],[1,2,3,4,5,0],[4,2.5,3,4,5,6],[201,1,1,1,1,1],Array(6).fill(200)]) {
    assert.equal(stepPreview(plan,cells),null)
  }
})

test('step detail preserves XY scale and the full view declares the exact vertical stretch', () => {
  const detail = stepWindow(true), full = stepWindow(false)
  assert.equal(detail.stretch,1)
  assert.deepEqual(detail.project([0,0]),[144,162])
  assert.deepEqual(detail.project([0,1]),[144,144])
  assert.equal(full.stretch,6)
  assert.deepEqual(full.project([-130,9]),[0,0])
  assert.deepEqual(full.project([50,0]),[540,162])
})
