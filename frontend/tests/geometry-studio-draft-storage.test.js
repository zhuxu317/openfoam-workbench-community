import assert from 'node:assert/strict'
import test from 'node:test'
import {readStudioDrafts,writeStudioDraft,dropStudioDraft} from '../src/lib/geometryStudioDraftStorage.js'
function storage(){
  const data=new Map()
  return {get length(){return data.size},key:index=>[...data.keys()][index],getItem:key=>data.get(key)||null,setItem:(key,value)=>data.set(key,value),removeItem:key=>data.delete(key)}
}
const draft=(tabId='tab-a')=>({casePath:'/case',sessionId:'gs_'+'a'.repeat(32),version:4,tabId,selected:'box',
  parameters:{sourceText:'result = {"box": Box(1, 2, 3)}'},transform:{type:'translate',translation:[0,2,0]}})
test('Studio recovery keeps tab and session edits separate and removes only an explicit draft',()=>{
  const store=storage()
  assert.equal(writeStudioDraft(store,draft()),'');writeStudioDraft(store,draft('tab-b'))
  writeStudioDraft(store,{...draft(),casePath:'/other'})
  const rows=readStudioDrafts(store,'/case');assert.equal(rows.length,2)
  assert.deepEqual(new Set(rows.map(row=>row.tabId)),new Set(['tab-a','tab-b']))
  assert.equal(rows[0].parameters.sourceText,draft().parameters.sourceText)
  dropStudioDraft(store,rows[0].key);assert.equal(readStudioDrafts(store,'/case').length,1)
  assert.equal(readStudioDrafts(store,'/other').length,1)
})
test('Studio recovery reports storage failures and ignores malformed or obsolete records',()=>{
  assert.match(writeStudioDraft(null,draft()),/unavailable/)
  assert.match(writeStudioDraft({setItem(){throw Error('full')}},draft()),/could not/)
  const store=storage();store.setItem('ofw:studio-edits:v1:bad','not JSON')
  writeStudioDraft(store,{...draft(),version:0})
  assert.deepEqual(readStudioDrafts(store,'/case'),[])
  assert.match(writeStudioDraft(store,{...draft(),parameters:{sourceText:'x'.repeat(190000)}}),/limits/)
})
