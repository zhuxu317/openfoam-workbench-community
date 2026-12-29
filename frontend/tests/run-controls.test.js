import assert from 'node:assert/strict'
import test from 'node:test'
import {runControlFields,runControlIssues,onlyRunControlsChanged,sameRunControls} from '../src/utils/runControls.js'

test('missing saved time inputs remain unset instead of borrowing form defaults',()=>{
  const workflow={solverConfig:{transient:true},configurationDraft:{parameters:{}}}
  const before=JSON.stringify(workflow),fields=runControlFields(workflow)
  assert.deepEqual(fields.map(field=>field.value),[null,null,null])
  assert.deepEqual(fields.map(field=>field.unit),['s','s','s'])
  assert.equal(JSON.stringify(workflow),before)
})
test('known native values retain cadence and adaptive semantics while a declared unknown stays unknown',()=>{
  const workflow={solverConfig:{transient:true},controlDict:{end_time:2,delta_t:.001,write_control:'timeStep',write_interval:20,adjust_time_step:true,max_co:.6},
    configurationDraft:{parameters:{end_time:{value:null,status:'unknown',unit:'s'}}}}
  const fields=runControlFields(workflow)
  assert.equal(fields[0].value,null)
  assert.equal(fields[1].value,.001)
  assert.equal(fields[1].label,'Initial time step')
  assert.equal(fields[2].unit,'steps')
  assert.equal(fields[3].readOnly,true)
  assert.equal(fields[3].value,.6)
})
test('steady controls expose iteration limits without pretending deltaT is physical time',()=>{
  const fields=runControlFields({solverConfig:{transient:false},configurationDraft:{parameters:{max_iterations:{value:2000,unit:'iterations'}}}})
  assert.deepEqual(fields.map(field=>field.key),['max_iterations','write_interval'])
  assert.equal(fields[0].value,2000)
  assert.equal(fields[0].unit,'iterations')
  assert.equal(runControlFields({})[0].unit,'')
})
test('invalid time controls are retained for correction and rejected before save',()=>{
  assert.equal(runControlIssues({parameters:{delta_t:{value:-1},write_interval:{value:0},max_iterations:{value:2.5}}}).length,3)
  assert.deepEqual(runControlIssues({parameters:{end_time:{value:0},delta_t:{value:1e-30},write_interval:{value:null}}}),[])
  assert.deepEqual(runControlIssues(null),[])
})
test('only temporal changes may join a resource save and scientific context remains unchanged',()=>{
  const base={solver_profile:'x',parameters:{custom:{value:42}},geometry:{boxes:[]}}
  const draft=structuredClone(base);draft.parameters.end_time={value:1,unit:'s',status:'user'}
  assert.equal(onlyRunControlsChanged(draft,base),true)
  const mutated=structuredClone(draft);mutated.geometry.boxes=[{}]
  assert.equal(onlyRunControlsChanged(mutated,base),false)
  assert.equal(sameRunControls(draft,structuredClone(draft)),true)
  assert.equal(sameRunControls(draft,base),false)
  assert.deepEqual(base.parameters,{custom:{value:42}})
})
