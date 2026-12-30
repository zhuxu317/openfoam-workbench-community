import test from 'node:test'
import assert from 'node:assert/strict'
import { bladeAxes, bladeMilestone, bladeValues, matchesReference, validValues, withBladeValues } from '../src/lib/rotorDesign.js'
import { bladeSession } from '../src/lib/bladeSession.js'
import { diffPlan,progressLabel } from '../src/lib/briefReview.js'

const tr=(_,zh)=>zh
const zero=[0,0,0,0]
const p={title:'C',dimension:'3D',parameters:[['blade_count',36,''],['pitch',10,'°'],['tip_gap',.4,'mm']].map(([id,value,unit])=>({id,value,unit,group:'geometry'})),
  targets:[{id:'optimization',detail:'retain'}],questions:['verify'],boundaries:[]}

test('stable ID offsets use the original geometry on older plans and round-trip without extra changes',()=>{
  assert.ok(matchesReference(p))
  assert.deepEqual(bladeValues(p),zero)
  const adjusted=withBladeValues(p,[.6,-.15,0,0],tr)
  assert.equal(adjusted.parameters.length,5)
  assert.deepEqual(diffPlan(p,adjusted,tr).map(c=>c.key),['parameters.delta_beta1_90','parameters.delta_camber_90'])
  const edited=withBladeValues(adjusted,[-.4,-.15,.15,-2],tr)
  assert.deepEqual(bladeValues(edited),[-.4,-.15,.15,-2])
  assert.equal(edited.parameters.length,7)
  assert.deepEqual(edited.targets,p.targets)
  assert.equal(p.parameters.length,3)
  assert.equal(adjusted.parameters[3].value,.6)
  assert.equal(matchesReference({...p,parameters:p.parameters.slice(0,2)}),false)
  edited.parameters[4].unit='mm'
  assert.equal(validValues(bladeValues(edited)),false)
  assert.throws(()=>withBladeValues(edited,zero,tr))
})
test('only valid single, scoped working instructions move a slider',()=>{
  const event={kind:'working',message:'@delta_beta1_90=0.6'}
  assert.deepEqual(bladeMilestone(event),{i:0,value:.6})
  assert.match(progressLabel(event,tr),/前缘角.*0.6 °/)
  for(const kind of ['received','needs_input','blocked','read'])assert.equal(bladeMilestone({...event,kind}),null)
  for(const a of bladeAxes){
    for(const v of [-a.max,0,a.step,a.max])assert.equal(bladeMilestone({...event,message:'@'+a.id+'='+v}).value,v)
    for(const v of [null,Infinity,a.max+1,a.step/2,'1e2','0 other','0; eval()'])assert.equal(bladeMilestone({...event,message:'@'+a.id+'='+v}),null)
  }
  assert.equal(bladeMilestone({...event,message:'@rpm=0'}),null)
})
test('takeover supersedes late updates, resume applies only remaining fields',t=>{
  const session=bladeSession()
  t.after(()=>session.discard())
  session.queue(0,.6)
  session.move(0,-.2)
  session.move(0,-.35)
  session.end()
  session.queue(0,.7)
  session.stage([.6,-.15,0,0])
  assert.deepEqual([...session.state.values],[-.35,0,0,0])
  session.resume()
  assert.deepEqual([...session.state.values],[-.35,-.15,0,0])
  assert.deepEqual([...session.state.locks],[0])
  session.undo()
  assert.deepEqual([...session.state.values],[-.35,0,0,0])
  session.undo()
  assert.deepEqual([...session.state.values],[.6,0,0,0])
  session.undo(true)
  assert.deepEqual([...session.state.values],[-.35,0,0,0])
  const copy=bladeSession()
  copy.restore(session.snapshot(),zero)
  assert.equal(copy.state.paused,true)
  copy.stage([.1,0,0,0])
  copy.resume()
  assert.equal(copy.state.values[0],-.35)
  copy.reset(zero)
  assert.equal(copy.state.undo.length,0)
  assert.equal(copy.state.locks.length,0)
})
test('pause freezes interpolated values, avoids replay after cancellation and ignores invalid inputs',t=>{
  const session=bladeSession()
  t.after(()=>session.discard())
  session.queue(0,.6)
  session.pause([.25,0,0,0])
  assert.equal(session.state.values[0],.25)
  session.resume()
  assert.equal(session.state.values[0],.6)
  session.reset(zero)
  session.queue(1,3)
  session.move(0,NaN)
  session.restore({values:[1,0,0,99],locks:[1]},zero)
  assert.deepEqual([...session.state.values],zero)
  assert.equal(session.state.cursor,null)
})
