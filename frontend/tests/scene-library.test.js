import test from 'node:test'
import assert from 'node:assert/strict'
import {createRenderer,h,nextTick,ref} from 'vue'
import {useSceneLibrary} from '../src/lib/sceneLibrary.js'

const clone=value=>JSON.parse(JSON.stringify(value))
const empty=()=>({revision:'0'.repeat(64),input_revision:'a'.repeat(64),document:{schema_version:1,locations:[],quantities:[],scenes:[]}})
function fixture(t){
  const storage=new Map();globalThis.sessionStorage={getItem:k=>storage.get(k),setItem:(k,v)=>storage.set(k,v),removeItem:k=>storage.delete(k)}
  const path=ref('/cases/a'),plan=empty(),observed=[]
  let release,controller
  const client={get:async()=>({data:clone(plan)}),put:async(url,body)=>{
    if(release)await new Promise(resolve=>release(resolve))
    plan.revision='b'.repeat(64)
    plan.document.scenes=plan.document.scenes.filter(row=>row.id!==(body.scene?.id || body.remove_id))
    if(body.scene)plan.document.scenes.push(clone(body.scene))
    return {data:clone(plan)}
  }}
  const renderer=createRenderer({createElement:()=>({}),insert:()=>{},remove:()=>{},setElementText:()=>{},patchProp:()=>{}})
  const app=renderer.createApp({setup(){controller=useSceneLibrary(()=>path.value,value=>observed.push(value),client);return()=>h('div')}})
  app.mount({});t.after(()=>app.unmount())
  return {get controller(){return controller},path,plan,observed,client,storage,gate:fn=>{release=fn}}
}
async function ready(){await nextTick();await nextTick()}
test('scene-only save preserves the current saved plan and edits made while the request is in flight',async t=>{
  const f=fixture(t);await ready();const c=f.controller
  f.plan.document.quantities.push({id:'q',name:'Existing quantity'})
  const row=c.create({mode:'geometry',settings:{}})
  let resume;f.gate(resolve=>{resume=resolve})
  const saving=c.persist(row.id);await ready();row.name='Edited during save';resume();await saving
  assert.equal(c.state.items[0].name,'Edited during save');assert.equal(c.dirty(row.id),true)
  assert.equal(c.state.plan.document.quantities[0].id,'q');assert.equal(f.observed.length,1)
})
test('a late scene save cannot adopt a scene into another Case',async t=>{
  const f=fixture(t);await ready();const c=f.controller,row=c.create({mode:'mesh',settings:{}})
  let resume;f.gate(resolve=>{resume=resolve});const saving=c.persist(row.id);await ready()
  f.path.value='/cases/b';await ready();resume();await saving
  assert.equal(c.state.path,'/cases/b');assert.deepEqual(c.state.items,[]);assert.deepEqual(f.observed,[])
})
test('conflicting shared plan changes retain a scene draft and require explicit saved replacement',async t=>{
  const f=fixture(t);await ready();const c=f.controller,row=c.create({mode:'geometry',settings:{}})
  c.observe({...empty(),revision:'c'.repeat(64)})
  assert.equal(c.state.conflict,true);assert.equal(c.state.items[0].id,row.id)
  assert.equal(await c.persist(row.id),false)
  await c.load(true);assert.equal(c.state.conflict,false);assert.deepEqual(c.state.items,[])
})
test('scene delete undo retains the newest local edits and duplicate owns a separate view',async t=>{
  const f=fixture(t);await ready();const c=f.controller,row=c.create({mode:'geometry',settings:{clip:{enabled:false}}})
  await c.persist(row.id);const duplicate=c.duplicate(row.id)
  duplicate.view.settings.clip.enabled=true;assert.equal(row.view.settings.clip.enabled,false)
  let resume;f.gate(resolve=>{resume=resolve});const deleting=c.persist(row.id,true);await ready()
  c.state.items.find(r=>r.id===row.id).name='Last local name';resume();await deleting;c.undo()
  assert.equal(c.state.items.find(r=>r.id===row.id).name,'Last local name');assert.equal(c.dirty(row.id),true)
})
