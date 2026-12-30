import test from 'node:test'
import assert from 'node:assert/strict'
import {readFileSync} from 'node:fs'
import {airfoilPlan,rotorExamplePlan} from '../src/lib/sectionExample.js'
import {sectionAxes,sectionKey,sectionValue,withSectionValues} from '../src/lib/sectionParameters.js'
import {bladeMilestone,bladeValues,matchesReference} from '../src/lib/rotorDesign.js'
import {bladeSession,parameterSession} from '../src/lib/bladeSession.js'
import {readSections,bladeStack,adjustedStack,developedSection} from '../src/lib/rotorSections.js'

test('the 2D example is a symmetric finite-edge section with three independent controls',()=>{
  const plan=airfoilPlan()
  const {points}=plan.section
  const axes=sectionAxes(plan)
  assert.deepEqual(axes.map(a=>[a.value,a.unit]),[[1,'m'],[30,'m/s'],[5,'°']])
  assert.deepEqual(plan.targets.map(t=>t.id),['Cl','Cd','Cp'])
  assert.deepEqual(points[0],[1,.00126])
  assert.deepEqual(points.at(-1),[1,-.00126])
  assert.equal(points.length,193)
  assert.ok(Math.abs(2*Math.max(...points.map(p=>p[1]))-.12)<.001)
  for(const [i,[x,y]] of points.entries()){
    const opposite=points.at(-i-1)
    assert.equal(x,opposite[0])
    assert.equal(y+opposite[1],0)
  }
  const draft=withSectionValues(plan,axes,[.675,35,-2])
  assert.deepEqual(draft.parameters.map(p=>p.value),[.675,35,-2])
  assert.deepEqual(plan,airfoilPlan())
  assert.throws(()=>withSectionValues(plan,axes,[0,35,-2]))
  assert.throws(()=>withSectionValues(plan,axes,[1,Infinity,-2]))
})

test('generic sections use linked IDs only and reject layout or unit changes during takeover',()=>{
  const p=airfoilPlan()
  p.parameters[0].id=p.section.length='width'
  p.parameters[0].value=25
  p.parameters[0].unit='mm'
  p.section.points=[[0,0],[1,0],[0,.1]]
  p.parameters[1].value=null
  const axes=sectionAxes(p)
  const key=sectionKey(p,axes)
  assert.deepEqual(axes.map(a=>a.id),['width','alpha'])
  const update=message=>bladeMilestone({kind:'working',message},axes,sectionValue)
  assert.deepEqual(update('@width=20.25'),{i:0,value:20.25})
  for(const ignored of ['@width=0','@width=-20','@velocity=5','@chord=1','@alpha=10000000000000'])assert.equal(update(ignored),null)
  p.parameters[0].value=20
  assert.equal(sectionKey(p,sectionAxes(p)),key)
  p.parameters[0].unit='m'
  assert.notEqual(sectionKey(p,sectionAxes(p)),key)
  p.parameters[0].unit='mm'
  p.section.points[1][1]=.2
  assert.notEqual(sectionKey(p,sectionAxes(p)),key)
  assert.deepEqual(sectionAxes({...p,dimension:'3D'}),[])
})

test('section takeover holds the manual value through resume and reopening',t=>{
  const axes=sectionAxes(airfoilPlan())
  const trial=parameterSession(()=>axes,sectionValue)
  t.after(()=>trial.discard())
  const base=axes.map(a=>a.value)
  trial.reset(base)
  trial.queue(2,8)
  trial.move(2,6.5)
  trial.end()
  trial.stage([1,35,8])
  assert.deepEqual(trial.state.values,[1,30,6.5])
  trial.resume()
  assert.deepEqual(trial.state.values,[1,35,6.5])
  trial.restore(trial.snapshot(),base)
  assert.equal(trial.state.paused,true)
  assert.deepEqual(trial.state.locks,[2])
  trial.undo()
  assert.deepEqual(trial.state.values,base)
})

test('A and B recalls are single undo operations. Recalled values cannot be updated by late events',t=>{
  const trial=bladeSession()
  t.after(()=>trial.discard())
  const a=[.7,0,0,0], b=[.7,0,.2,0]
  trial.recall(a)
  trial.recall(b)
  trial.recall([.7,0,10,0])
  assert.deepEqual(trial.state.values,b)
  trial.queue(0,-1)
  trial.resume()
  assert.deepEqual(trial.state.values,b)
  trial.undo()
  assert.deepEqual(trial.state.values,a)
  trial.undo()
  assert.deepEqual(trial.state.values,[0,0,0,0])
  trial.undo(true)
  assert.deepEqual(trial.state.values,a)
})

test('public blade reconstruction keeps radii and root fixed throughout all corner offsets',()=>{
  const plan=rotorExamplePlan()
  assert.ok(matchesReference(plan,.356))
  assert.equal(matchesReference(plan,.4),false)
  const source=readFileSync(new URL('../public/demos/sections.js',import.meta.url),'utf8')
  assert.throws(()=>readSections(source+'; other()'))
  const stack=bladeStack(readSections(source))
  assert.equal(stack.length,9)
  const baseline=adjustedStack(stack,bladeValues(plan))
  assert.equal(baseline.max,0)
  assert.deepEqual(baseline.rows,stack)
  for(const span of [.5,.9,1]){
    const {points}=stack.find(r=>r.span===span)
    const projected=developedSection(points,points)
    assert.equal(projected[0][0],0)
    assert.ok(Math.abs(projected[points.length/2][1])<1e-10)
  }
  const radius=p=>Math.hypot(p[1],p[2])
  for(const angle of [-1,0,1])for(const aft of [-.3,0,.3])
    for(const mid of [-.3,0,.3])for(const tip of [-2,0,2]){
      const offsets=[angle,aft,mid,tip]
      const {rows,max}=adjustedStack(stack,offsets)
      assert.deepEqual(rows[0],stack[0])
      assert.equal(max>0,offsets.some(Boolean))
      for(const [i,r] of rows.entries())for(const [j,p] of r.points.entries()){
        assert.ok(p.every(Number.isFinite))
        assert.ok(Math.abs(radius(p)-radius(stack[i].points[j]))<1e-9)
      }
    }
})
