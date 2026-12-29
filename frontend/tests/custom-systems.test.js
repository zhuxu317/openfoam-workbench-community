import test from 'node:test'
import assert from 'node:assert/strict'
import {createRenderer,h,nextTick,ref} from 'vue'
import {useCustomSystems,emptySystems,customManifest,systemJson} from '../src/lib/customSystems.js'
import {customSchematicSystems,restoreSchematicLayout,schematicConnectionValid,allocateSystemPosition} from '../src/utils/projectSchematic.js'
import {workspaceTabName,workspaceTabUrl,workspaceEntryFromLocation} from '../src/lib/workspaceNavigation.js'
const clone=value=>JSON.parse(JSON.stringify(value))
const ready=async()=>{await nextTick();await nextTick()}
test('new System placement avoids existing cards and expands the canvas without moving their pixels',()=>{
  let positions={analysis:[50,3]},height=840;const bounds=[{id:'analysis',w:228,h:350}]
  for(let i=0;i<12;i++){
    const before=positions.analysis[1]/100*height,result=allocateSystemPosition(positions,bounds,1000,height)
    height=result.height;positions=result.positions;positions['custom_'+i]=result.point;bounds.push({id:'custom_'+i,w:228,h:160})
    assert.ok(Math.abs(positions.analysis[1]/100*height-before)<1e-7)
  }
  for(const a of bounds)for(const b of bounds)if(a.id!==b.id){
    const dx=Math.abs(positions[a.id][0]-positions[b.id][0])/100*1000,ay=positions[a.id][1]/100*height,by=positions[b.id][1]/100*height
    assert.ok(dx>=(a.w+b.w)/2 || ay+a.h<=by || by+b.h<=ay)
  }
})
function fixture(t){
  const storage=new Map();globalThis.sessionStorage={getItem:k=>storage.get(k),setItem:(k,v)=>storage.set(k,v),removeItem:k=>storage.delete(k)}
  const path=ref('/cases/a'),saved={document:emptySystems(),revision:'0'.repeat(64),input_revision:'a'.repeat(64),artifact_states:{}}
  let c,release,reject=false
  const client={get:async()=>({data:{project:clone(saved)}}),put:async(url,body)=>{if(release)await new Promise(r=>release(r));if(reject)throw {response:{status:409,data:{detail:'Changed elsewhere'}}};saved.document=clone(body.document);saved.revision='b'.repeat(64);return {data:clone(saved)}}}
  const renderer=createRenderer({createElement:()=>({}),insert:()=>{},remove:()=>{},setElementText:()=>{},patchProp:()=>{}})
  const app=renderer.createApp({setup(){c=useCustomSystems(()=>path.value,client);return()=>h('div')}});app.mount({});t.after(()=>app.unmount())
  return {get c(){return c},path,saved,client,storage,gate:fn=>release=fn,reject:()=>reject=true}
}
test('System save preserves edits made during a request and scoped recovery survives conflicts',async t=>{
  const f=fixture(t);await ready();const row=f.c.add({manifest:customManifest(),origin:'local',commit:''},'Body A')
  assert.deepEqual(row.values,{});assert.deepEqual(row.design_variables,[])
  let resume;f.gate(r=>resume=r);const saving=f.c.save();await ready();row.title='New title';resume();assert.equal(await saving,true)
  assert.equal(f.c.state.document.instances[0].title,'New title');assert.equal(f.c.dirty.value,true)
  f.gate(null);f.reject();assert.equal(await f.c.save(),false);assert.equal(f.c.state.conflict,true)
  await f.c.load();assert.equal(f.c.state.document.instances[0].title,'New title');assert.equal(f.c.state.conflict,true)
  await f.c.load(true);assert.equal(f.c.state.document.instances[0].title,'Body A');assert.equal(f.c.dirty.value,false)
})
test('late System save cannot cross Cases and file upload retains concurrent parameter edits',async t=>{
  const f=fixture(t);await ready();f.c.add({manifest:customManifest(),origin:'local',commit:''},'Body A')
  let resume;f.gate(r=>resume=r);const saving=f.c.save();await ready();f.path.value='/cases/b';await ready();resume();assert.equal(await saving,false)
  assert.equal(f.c.state.path,'/cases/b');assert.deepEqual(f.c.state.document.instances,[])
  await f.c.load(true);f.gate(null)
  // The separate Case loaded the server document; a delayed upload must keep its local edits.
  const row=f.c.state.document.instances[0]
  f.client.post=async()=>{await new Promise(r=>resume=r);const doc=clone(f.saved.document);doc.artifacts=[{id:'receipt',instance_id:row.id}];return {data:{...clone(f.saved),document:doc}}}
  const uploading=f.c.receive(row.id,'geometry',new Blob(['solid fixture']),'mm',true);await ready();row.title='During upload';resume();assert.equal(await uploading,true)
  assert.equal(row.title,'During upload');assert.equal(f.c.state.document.artifacts.length,1);assert.equal(f.c.dirty.value,true)
})
test('typed System ports and repeated instances survive layout and own separate reusable tabs',()=>{
  const document=emptySystems();document.plugins=[{manifest:customManifest()}]
  document.instances=Array.from({length:12},(_,i)=>({id:'body_'+i,type_id:'local.geometry',title:'Body '+i,values:{},archived:false}))
  const nodes=customSchematicSystems(document),ports=nodes.flatMap(n=>n.ports)
  const link={source:'body_0:geometry',target:'body_1:source'}
  assert.equal(schematicConnectionValid(link,ports),true)
  assert.equal(schematicConnectionValid({source:link.source,target:'report-results-in'},ports),false)
  const layout=restoreSchematicLayout({connections:[link]},'simplefoam',nodes.map(n=>n.id),ports)
  assert.equal(layout.connections.length,1);assert.ok(layout.positions.body_11)
  const first={id:'custom-system',instanceId:'body_0',bound:true},second={...first,instanceId:'body_1'},href='http://localhost:8771/'
  assert.notEqual(workspaceTabName(href,'/cases/a',first),workspaceTabName(href,'/cases/a',second))
  const url=new URL(workspaceTabUrl(href,'/cases/a',first));assert.equal(workspaceEntryFromLocation(url.search).system.instanceId,'body_0')
  assert.equal(workspaceEntryFromLocation('?workspace=custom-system&case_path=/cases/a&system_id=../bad'),null)
  assert.equal(systemJson({b:2,a:1}),systemJson({a:1,b:2}))
})

test('deleting a System persists its archive and connections with undo and retains export history',async t=>{
  const f=fixture(t);await ready();const a=f.c.add({manifest:customManifest(),origin:'local',commit:''},'Body A'),b=f.c.add({manifest:customManifest(),origin:'local',commit:''},'Body B')
  f.c.state.document.links=[{source:a.id+':geometry',target:b.id+':source'}]
  f.c.state.document.artifacts=[{id:'receipt',instance_id:a.id}];await f.c.save()
  assert.equal(await f.c.remove(a.id),true);assert.equal(f.c.dirty.value,false)
  assert.equal(f.saved.document.instances[0].archived,true);assert.equal(f.saved.document.artifacts[0].id,'receipt');assert.deepEqual(f.saved.document.links,[])
  assert.equal(await f.c.undoRemove(),true);assert.equal(f.saved.document.instances[0].archived,false);assert.equal(f.saved.document.links.length,1)
  await f.c.remove(a.id);await f.c.load(true);assert.equal(f.c.state.document.instances[0].archived,true)
  assert.equal(await f.c.restore(a.id),true);assert.equal(f.c.state.document.instances[0].archived,false)
  assert.equal(await f.c.remove('geometry',true),true);assert.deepEqual(f.saved.document.hidden_systems,['geometry'])
  await f.c.load(true);assert.deepEqual(f.c.state.document.hidden_systems,['geometry'])
  await f.c.restore('geometry',true);assert.deepEqual(f.saved.document.hidden_systems,[])
})
test('failed and obsolete System deletion leave the current Case intact',async t=>{
  const f=fixture(t);await ready();const row=f.c.add({manifest:customManifest(),origin:'local',commit:''},'Body A');await f.c.save()
  f.reject();assert.equal(await f.c.remove(row.id),false);assert.equal(f.c.state.document.instances[0].archived,false);assert.equal(f.c.state.conflict,true)
})
test('removal saves only its selected System while unrelated parameter drafts remain local',async t=>{
  const f=fixture(t);await ready();const a=f.c.add({manifest:customManifest(),origin:'local',commit:''},'Body A');f.c.add({manifest:customManifest(),origin:'local',commit:''},'Body B');await f.c.save()
  f.c.state.document.instances[1].notes='Unsaved dimensions'
  assert.equal(await f.c.remove(a.id),true);assert.equal(f.saved.document.instances[1].notes,'');assert.equal(f.c.state.document.instances[1].notes,'Unsaved dimensions')
  assert.equal(f.c.canUndoRemove.value,true);assert.equal(await f.c.undoRemove(),true);assert.equal(f.c.state.document.instances[1].notes,'Unsaved dimensions');assert.equal(f.c.dirty.value,true)
})
test('older System recovery documents gain visibility defaults without losing local changes',async t=>{
  const f=fixture(t);await ready();const row=f.c.add({manifest:customManifest(),origin:'local',commit:''},'Body A');await f.c.save()
  f.c.state.document.instances[0].notes='Retained old draft';delete f.c.state.document.hidden_systems
  assert.equal(Object.hasOwn(JSON.parse(f.storage.get('ofw:systems:v1:'+encodeURIComponent(f.path.value))).document,'hidden_systems'),false)
  await f.c.load();assert.deepEqual(f.c.state.document.hidden_systems,[]);assert.equal(f.c.state.document.instances[0].notes,'Retained old draft');assert.equal(f.c.dirty.value,true)
})
test('a late removal cannot adopt its Case into another workspace or discard concurrent draft edits',async t=>{
  const f=fixture(t);await ready();const row=f.c.add({manifest:customManifest(),origin:'local',commit:''},'Body A');await f.c.save()
  let resume;f.gate(r=>resume=r);const deleting=f.c.remove(row.id);await ready();f.c.state.document.instances[0].notes='Edit during deletion';resume();assert.equal(await deleting,true)
  assert.equal(f.c.state.document.instances[0].notes,'Edit during deletion');assert.equal(f.c.dirty.value,true)
  await f.c.load(true);const removing=f.c.restore(row.id);await ready();f.path.value='/cases/b';await ready();resume();assert.equal(await removing,false)
  assert.equal(f.c.state.path,'/cases/b');assert.equal(f.c.state.undoRemoval,null)
})

test('drops keep empty locations and take the nearest unobstructed edge on repeated collisions',()=>{
  let positions={solver:[50,20]}, height=840
  const bounds=[{id:'solver',w:228,h:300}]
  const exact=allocateSystemPosition(positions,bounds,1000,height,[82,22])
  assert.deepEqual(exact.point,[82,22])
  const first=allocateSystemPosition(positions,bounds,1000,height,[51,20],304)
  assert.ok(Math.abs(first.point[0]-75.2)<1e-8)
  assert.equal(first.point[1],20)
  for(let i=0;i<12;i++){
    const h=i%2 ? 304 : 160
    const prev=positions, prevHeight=height
    const result=allocateSystemPosition(positions,bounds,1000,height,[51,20],h)
    height=result.height
    positions=result.positions
    const x=result.point[0]*10, y=result.point[1]/100*height
    for(const card of bounds){
      const [oldX,oldY]=positions[card.id]
      const top=oldY/100*height
      assert.equal(oldX,prev[card.id][0])
      assert.ok(Math.abs(top-prev[card.id][1]/100*prevHeight)<1e-7)
      assert.ok(Math.abs(x-oldX*10)>=251.99 || y+h+23.99<=top || y>=top+card.h+23.99)
    }
    const id='new'+i
    bounds.push({id,h,w:228})
    positions[id]=result.point
  }
})
