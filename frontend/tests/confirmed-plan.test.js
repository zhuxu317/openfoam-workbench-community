import test from 'node:test'
import assert from 'node:assert/strict'
import {readFileSync} from 'node:fs'
import {startingPlan, handoff, readConfirmedSeed, writeConfirmedSeed, clearConfirmedSeed, creationInput} from '../src/lib/confirmedPlan.js'

const examples = JSON.parse(readFileSync(new URL('../src/lib/verified-trials.json', import.meta.url),'utf8'))
const record = model => ({
  version:3, planId:'7c61e596-88c6-40a9-8fc0-b943f8ceb680',brief:'Check all conditions',
  plan:startingPlan(model, en => en)
})

test('each recorded channel point maps one independent copy to its original SI values',()=>{
  for (const p of examples.channel.points) {
    const value=record('channel')
    value.plan.parameters.find(p=>p.id==='flow_m3_s').value=p.inlet_flow_m3_s*60000
    const {speed,seed}=handoff(value)
    assert.ok(Math.abs(speed-p.speed_m_s)<1e-12)
    assert.deepEqual(creationInput('example',seed.template),{name:'example',preset:'channel-teaching',teaching_variant:'constant_uniform'})
    assert.equal(seed.fields.width_m,.04)
    assert.equal(seed.fields.length_m,.3)
  }
})
test('temperature scope and signed rotor speed survive handoff',()=>{
  const value=record('cooling')
  assert.deepEqual(handoff(value).seed.goal,{target:0,limit:85})
  const limit=value.plan.parameters.at(-1)
  limit.id='heat_source_limit_c'
  assert.deepEqual(handoff(value).seed.goal,{target:1,limit:85})
  value.plan.parameters.pop()
  assert.equal(handoff(value).issue,'scope')
  const spin=handoff(record('mixer')).seed.fields.omega_rad_s
  assert.ok(Math.abs(spin+2*Math.PI)<1e-12)
})
test('never infer a Case from the brief, an unsupported model, an unreviewed parameter or a pending question',()=>{
  for (const [change,issue] of [
    [r=>r.plan.dimension='2D','model'],
    [r=>r.plan.boundaries[0].id='different_duct','model'],
    [r=>r.plan.boundaries.push({id:'extra_inlet'}),'model'],
    [r=>r.plan.targets.push({id:'custom_limit'}),'model'], [r=>r.plan.section={},'model'],
    [r=>r.plan.parameters.push({id:'unmapped',value:1,label:'unmapped'}),'extra'],
    [r=>r.plan.parameters[0].value=NaN,'fields'],
    [r=>r.plan.parameters[1].unit='kW','fields'],
    [r=>r.plan.questions.push('Check viscosity'),'questions'],
    [r=>r.plan.parameters[3].value=0,'fields'],
    [r=>r.plan.parameters[3].value=1000,'speed'],
    [r=>r.version=0,'version'],
  ]) {
    const r=record('channel')
    change(r)
    assert.equal(handoff(r).issue,issue)
    assert.equal(handoff(r).seed,undefined)
  }
})
test('a frozen proposal is scoped to its working copy and expires without changing saved files',()=>{
  const data=new Map(), storage={getItem:k=>data.get(k),setItem:(k,v)=>data.set(k,v),removeItem:k=>data.delete(k)}
  const {seed} = handoff(record('channel'))
  writeConfirmedSeed('/one',seed,storage)
  assert.equal(readConfirmedSeed('/other',storage),null)
  assert.deepEqual(readConfirmedSeed('/one',storage),seed)
  const [k,v]=[...data][0]
  data.set(k,JSON.stringify({...JSON.parse(v),expires:0}))
  assert.equal(readConfirmedSeed('/one',storage),null)
  writeConfirmedSeed('/two',seed,storage)
  clearConfirmedSeed('/two',storage)
  assert.equal(data.size,0)
})
