import test from 'node:test'
import assert from 'node:assert/strict'
import {createRenderer,h,nextTick,reactive,ref} from 'vue'
import axios from 'axios'
import {modelDesign,copy} from '../src/lib/planDesign.js'
import {usePlanDraft} from '../src/lib/usePlanDraft.js'

const path='/cases/ventola', key='ofw:plan-design:v1:'+path
function context(revision='pre-mesh',shared='s1'){
  return {case_path:path,case_revision:revision,shared:{revision:shared,design:null},review:{changes:[]},
    catalog:{models:{cooling:{fields:[],kinds:[]}}},plan:{revision:'p1',document:{design:null}},
    observed:{initial:{...modelDesign('cooling'),brief:'Test '+revision}}}
}
function fixture(t){
  const storage=new Map(),props=reactive({context:context(),guided:true}),drawing=ref(false)
  globalThis.localStorage={getItem:k=>storage.get(k)??null,setItem:(k,v)=>storage.set(k,v),removeItem:k=>storage.delete(k)}
  globalThis.window=new EventTarget()
  const renderer=createRenderer({createElement:()=>({}),insert(){},remove(){}})
  let draft
  const app=renderer.createApp({setup(){
    draft=usePlanDraft(props,(_,data)=>{props.context=data},()=>'',drawing)
    return ()=>h('div')
  }})
  app.mount({})
  let mounted=true
  const unmount=()=>{if(mounted)app.unmount();mounted=false}
  t.after(()=>{unmount();delete globalThis.localStorage;delete globalThis.window})
  return {draft,storage,props,drawing,unmount}
}

test('mesh, then shared-only refresh updates the pins used to share, save, review and apply',async t=>{
  const {props,draft,storage}=fixture(t)
  props.context=context('meshed')
  await nextTick()
  assert.equal(draft.design.value.brief,'Test meshed')
  assert.equal(draft.dirty.value,false)
  assert(!storage.has(key))
  props.context=context('meshed','s2')
  await nextTick()
  draft.design.value.brief='Measure heat loss'
  const put=t.mock.method(axios,'put',async()=>({data:{revision:'s3',design:copy(draft.design.value)}}))
  await draft.share()
  assert.equal(put.mock.calls[0].arguments[1].expected_revision,'s2')
  assert.deepEqual(JSON.parse(storage.get(key)).base,{case:'meshed',plan:'p1',shared:'s3'})
  const saved=context('meshed','s3')
  saved.plan={revision:'p2',document:copy(draft.local.value)}
  const get=t.mock.method(axios,'get',async()=>({data:copy(saved)}))
  draft.review.value=true
  await draft.confirm()
  await nextTick()
  const save=put.mock.calls[1].arguments[1]
  assert.deepEqual([save.case_revision,save.shared_revision],['meshed','s3'])
  assert(!storage.has(key))
  assert(!draft.blocked.value)
  assert(!draft.dirty.value)
  const post=t.mock.method(axios,'post',async(_,body)=>({data:body.confirm?
    {case_revision:'prepared'}:{preview_hash:'hash',changes:[{name:'0/air/U'}]}}))
  await draft.prepare()
  assert.deepEqual(post.mock.calls[0].arguments[1],{case_path:path,case_revision:'meshed',plan_revision:'p2',shared_revision:'s3'})
  saved.case_revision='prepared'
  await draft.prepare(true)
  await nextTick()
  assert.equal(get.mock.callCount(),2)
  assert.equal(post.mock.calls[1].arguments[1].preview_hash,'hash')
  assert.equal(draft.ctx.value.case_revision,'prepared')
  assert(!draft.blocked.value)
})

for(const state of ['draft','drawing','review','proposal','nativePreview']){
  test('external input change preserves '+state+' and blocks stale actions',async t=>{
    const {props,draft,storage,drawing}=fixture(t)
    if(state==='draft')draft.design.value.brief='My draft'
    if(state==='drawing')drawing.value=true
    if(state==='review')draft.review.value=true
    if(state==='proposal')draft.preview.value={doc:copy(draft.local.value)}
    if(state==='nativePreview')draft.nativePreview.value={preview_hash:'hash',changes:[{}]}
    await nextTick()
    const initial=storage.get(key),doc=draft.doc.value
    props.context.case_revision='meshed'
    await nextTick()
    assert(draft.blocked.value)
    assert.equal(draft.ctx.value.case_revision,'pre-mesh')
    assert.equal(draft.doc.value,doc)
    assert.equal(storage.get(key),initial)
    if(state==='nativePreview')assert.equal(draft.nativePreview.value.preview_hash,'hash')
    if(state==='review')assert(draft.review.value)
    if(state==='drawing')assert(drawing.value)
  })
}

test('another tab can claim a clean draft before the storage event is received',async t=>{
  const {props,draft,storage}=fixture(t)
  storage.set(key,'other tab')
  props.context=context('meshed')
  await nextTick()
  assert(draft.blocked.value)
  assert.equal(storage.get(key),'other tab')
})

test('save readback never overwrites a draft written by another tab during the request',async t=>{
  const {draft,storage}=fixture(t)
  draft.design.value.brief='local edit'
  draft.review.value=true
  t.mock.method(axios,'put',async()=>({}))
  t.mock.method(axios,'get',async()=>{storage.set(key,'other tab');return {data:context('other')}})
  await draft.confirm()
  assert(draft.blocked.value)
  assert.equal(draft.design.value.brief,'local edit')
  assert.equal(storage.get(key),'other tab')
})

test('an obsolete save cannot update a reopened editor after switching cases',async t=>{
  const {draft,storage,props,unmount}=fixture(t)
  draft.design.value.brief='retain me'
  draft.review.value=true
  t.mock.method(axios,'put',async()=>({}))
  t.mock.method(axios,'get',async()=>{
    unmount()
    props.context={...context(),case_path:'/cases/other'}
    return {data:context('obsolete')}
  })
  await draft.confirm()
  assert.equal(props.context.case_path,'/cases/other')
  assert.equal(JSON.parse(storage.get(key)).document.design.brief,'retain me')
})
