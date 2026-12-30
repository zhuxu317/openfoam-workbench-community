import test from 'node:test'
import assert from 'node:assert/strict'
import { clock,diffPlan,progressLabel,progressState,libraryUrl,savedId,reviewKey,draftKey } from '../src/lib/briefReview.js'
const t=(_,zh)=>zh
const plan={title:'Rotor 37',dimension:'3D',parameters:[{id:'speed',label:'转速',group:'flow',unit:'rpm',value:17188.7}],
  boundaries:[{id:'inlet',label:'入口',detail:'总压待核对'}],targets:[],questions:['叶顶间隙'],next_step:'核对'}
test('progress comes only from real events, with a quiet warning and a stopped clock after receipt',()=>{
  const e=[{kind:'shared',at:1000},{kind:'read',at:3000}]
  assert.equal(progressState([],0),null)
  assert.match(progressLabel(e[1],t),/已读取/)
  assert.equal(progressState(e,62999).quiet,false)
  assert.equal(progressState(e,63000).quiet,true)
  e.push({kind:'needs_input',message:'哪些工况？',at:64000})
  assert.equal(progressState(e,130000).quiet,false)
  assert.equal(progressLabel(e.at(-1),t),'哪些工况？')
  e.push({kind:'received',at:70000})
  assert.equal(clock(progressState(e,200000).duration),'01:09')
})
test('a geometry attachment is a single change, no phantom section or data changes',()=>{
  const v2={...plan,section:null,targets:[{id:'geometry_view',label:'三维几何核对',detail:'附件'}]}
  assert.deepEqual(diffPlan(plan,v2,t),[{key:'targets.geometry_view',label:'三维几何核对',from:'—',to:'附件'}])
  assert.deepEqual(diffPlan(plan,structuredClone(plan),t),[])
  assert.equal(diffPlan(v2,plan,t)[0].to,'—')
})
test('diff matches identifiers and keeps zero, fractional values and units',()=>{
  const edit={...plan,parameters:[{...plan.parameters[0],value:0,unit:'rad/s'}]}
  const [delta]=diffPlan(plan,edit,t)
  assert.equal(delta.from,'17188.7 rpm')
  assert.equal(delta.to,'0 rad/s')
})
test('confirmed links cannot overwrite the original tab keys',t=>{
  const id='ccfd3243-2795-407c-9179-c6708436be24'
  globalThis.location={search:'?plan=tutorials'}
  t.after(()=>delete globalThis.location)
  const original=[draftKey(),reviewKey('ws')]
  assert.deepEqual(original,['ofw:unbound-plan:v1','ofw:brief-review:1ws'])
  location.search=libraryUrl(id)
  assert.equal(savedId(),id)
  assert.deepEqual([draftKey(),reviewKey('ws')],original.map(key=>key+':'+id))
  assert.notEqual(reviewKey('other'),reviewKey('ws'))
})
