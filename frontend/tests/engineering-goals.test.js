import test from 'node:test'
import assert from 'node:assert/strict'
import { goalIssues, linkedGoal, readGoal, readingText } from '../src/lib/engineeringGoals.js'
import { modelDesign, planDiff } from '../src/lib/planDesign.js'
import { cellCount, meshLevels } from '../src/lib/meshResolution.js'
import { changeBoxSetting } from '../src/utils/nativeBoxSetup.js'

const en=s=>s
const metric={id:'q',name:'Outlet',unit:'L/min',lower:.45,goal:'observe'}
const current={
  case_path:'/a',requested_case_path:'/a',instance_id:'study',document_revision:'d',input_revision:'i',
  definition:{metrics:[metric]},baseline_current:true,summary:{},
  rows:[.24,.45,.72].map((value,i)=>({id:String(i),name:'DP'+(i+1),state:'done',comparable:true,screening_only:true,
    metrics:{q:{evidence:'verified',current:true,value}}})),
}
const goal=linkedGoal({...current,revision:'d'},metric)
const read=(changes={},g=goal)=>readGoal(g,{...current,...changes},'/a','i')

test('goal comparisons check source, exact case, currency and units and preserve screening scope',()=>{
  assert.equal(goal.mode,'gte')
  assert.deepEqual(read().map(r=>r.met),[false,true,true])
  assert.ok(read().every(r=>r.screening))
  assert.equal(read({}, {...goal,mode:'gt'})[1].met,false)
  assert.equal(read({}, {...goal,mode:'minimize',limit:null})[1].met,undefined)
  for(const change of [{baseline_current:false},{case_path:'/b'},{requested_case_path:'/b'},{instance_id:'other'},
    {input_revision:'changed'},{document_revision:'changed'},{summary:{coordinate_mismatch:true}}])
    assert.deepEqual(read(change),[])
  assert.deepEqual(read({}, {...goal,unit:'m³/s'}),[])
  assert.deepEqual(read({}, {...goal,source:null}),[])
  const rows=structuredClone(current.rows)
  rows[0].state='stale'
  rows[1].metrics.q.current=false
  rows[2].metrics.q.evidence='unverified'
  assert.ok(read({rows}).every(r=>r.value===null && r.met===undefined))
  assert.equal(readingText(read({rows})[0],goal,en),'Stale')
  assert.equal(readingText({value:.44999999},goal,en),'0.44999999 L/min')
  assert.equal(readingText({value:.239999999999},goal,en),'0.24 L/min')
})
test('goal thresholds remain visible in the diff, including zero and source-only edits',()=>{
  assert.ok(goalIssues([goal,{...goal,name:'outlet '}],en).length)
  assert.ok(goalIssues([{...goal,limit:null}],en).length)
  const after={...goal,limit:0}
  assert.deepEqual(goalIssues([after],en),[])
  function doc(g){return {design:{...modelDesign('channel'),goals:[g]}}}
  const diff=g=>planDiff(doc(goal),doc(g),{models:{channel:'channel'}},en,en)
  assert.equal(diff(after)[0].after,'≥ 0 L/min')
  assert.match(diff({...goal,source:{...goal.source,revision:'new'}})[0].after,/new$/)
})
test('resolution honors six step blocks, sampled inlets, background caps and single layers',()=>{
  const base=[48,44,44]
  const levels=meshLevels('cad',base,150000)
  assert.deepEqual(levels.map(l=>l.reason),['','','','limit','limit'])
  assert.equal(levels[2].count,92928)
  assert.equal(meshLevels('cad',base,92928)[2].reason,'limit')
  assert.deepEqual(base,[48,44,44])
  assert.equal(cellCount('step',[1,2,3,4,5,6]),92)
  assert.equal(meshLevels('step',[80,80,80,80,200,200])[3].reason,'limit')
  assert.equal(meshLevels('box',[5,32,32],null,true)[3].reason,'inlet')
  assert.equal(meshLevels('box',[100,40,40])[3].reason,'limit')
  assert.equal(meshLevels('box',[12,8,1])[4].cells[2],1)
  assert.equal(cellCount('box',[null,5,4]),null)
  const original={profile:'pimpleFoam-v2206',nx:64,ny:24,nz:4}
  const next=changeBoxSetting(original,'mesh_cells',meshLevels('box',[64,24,4])[3].cells)
  assert.deepEqual([next.nx,next.ny,next.nz],[80,30,5])
  assert.equal(original.nx,64)
})
