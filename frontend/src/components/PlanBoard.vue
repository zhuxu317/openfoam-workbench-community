<script setup>
import { onBeforeUnmount, onMounted, ref } from 'vue'
import axios from 'axios'
import { ClipboardPaste, FileImage, Box, ImagePlus, PenLine, X } from '@lucide/vue'
import { setupText as tr } from '../utils/guidedSetup'
import {openPads,padKey} from '../lib/planGallery'
import KonvaAnnotator from './KonvaAnnotator.vue'
import { validateAnnotationDocument } from '../lib/geometryAnnotation.js'

const props=defineProps({context:Object, sketchId:String,source:String, capture:Function,surface:Function,startOnSurface:Boolean,field:Boolean,blocks:Boolean})
const emit=defineEmits(['attach','close'])
const image=ref(''), doc=ref(null), input=ref(), err=ref(''), busy=ref(false), pending=ref(false), generation=ref(0)
const state=ref(''), replacing=ref(null),panel=ref()
const path=props.context.case_path
const key=padKey(path,props.sketchId)
const source=ref(props.source||'unknown')
const replaceSource=ref('')
let write=Promise.resolve()
async function keepLocal(){
  busy.value=true
  try{await write;if(!clash.value)emit('close')}
  catch{err.value=tr('Check local storage or export your drawing.','暂存失败，请先导出图稿。')}
  finally{busy.value=false}
}
let token=null
const clash=ref(false)
const revision=props.context.case_revision
const headers={'X-Workbench-UI':'1'}
let database,alive=true
function storage(){
  return database ||= openPads()
}
async function stored(mode,value){
  const db=await storage()
  return new Promise((resolve,reject)=>{
    const tx=db.transaction('sketch',mode==='get'?'readonly':'readwrite')
    const store=tx.objectStore('sketch')
    const r=store.get(key)
    r.onsuccess=()=>{
      const current=r.result?.token||null
      if(mode==='get'){token=current;return}
      if(token!==current){
        clash.value=true
        tx.abort()
        return
      }
      if(mode==='delete'){store.delete(key);return}
      token=crypto.randomUUID()
      store.put({...value,token},key)
    }
    tx.oncomplete=()=>resolve(r.result)
    tx.onabort=()=>reject(tx.error)
  })
}
function retain(drawing){
  pending.value=true
  const data={revision,source:source.value,image:image.value,drawing,base:props.sketchId||null}
  write=stored('put',data)
  write.catch(()=>err.value=tr('Cannot keep this drawing locally. Export a PNG.','本地暂存失败，请导出 PNG。'))
}
function setImage(bg,drawing=null){
  image.value=bg;doc.value=drawing;generation.value++;replacing.value=null
}
async function fromBlob(blob){
  if(!blob||!['image/png','image/jpeg','image/webp'].includes(blob.type)||blob.size>18000000)
    throw Error(tr('Choose a PNG, JPEG or WebP under 18 MB.','请选择 18 MB 以内的 PNG、JPEG 或 WebP。'))
  const url=URL.createObjectURL(blob)
  try{
    const img=new Image()
    img.src=url;await img.decode()
    const scale=Math.min(1,1920/Math.max(img.naturalWidth,img.naturalHeight))
    const canvas=document.createElement('canvas')
    canvas.width=Math.max(1,Math.round(scale*img.naturalWidth))
    canvas.height=Math.max(1,Math.round(scale*img.naturalHeight))
    canvas.getContext('2d').drawImage(img,0,0,canvas.width,canvas.height)
    return canvas.toDataURL('image/png')
  }finally{URL.revokeObjectURL(url)}
}
async function background(kind,file,initial=false){
  if(busy.value)return
  err.value='';busy.value=true
  try{
    let bg
    if(kind==='blank'){
      const canvas=document.createElement('canvas')
      canvas.width=1400;canvas.height=820
      const c=canvas.getContext('2d');c.fillStyle='#fff';c.fillRect(0,0,1400,820)
      bg=canvas.toDataURL()
    }else if(kind==='case'&&props.surface){
      bg=await props.surface()
    }else if(kind==='case'){
      const {data}=await axios.get('/api/case/diagrams',{params:{case_path:path}})
      const sha256=data.capture_images?.spatial_overview
      const view=data.views?.find(v=>v.id==='spatial_overview')
      if(!sha256||!view?.source_basis||view.source_basis!==view.generated_basis)throw Error(tr('No current spatial capture. Paste a screenshot.','没有当前几何图，可粘贴截图。'))
      const result=await axios.get('/api/case/diagrams/image',{params:{case_path:path,sha256},responseType:'blob'})
      bg=await fromBlob(result.data)
    }else if(kind==='sketch')bg=await props.capture()
    else bg=await fromBlob(file)
    if(!alive)return
    const next=kind==='case'?props.surface?props.source:'geometry':kind==='sketch'?'diagram':kind==='blank'?'blank':'image'
    if(image.value && (pending.value||props.sketchId)){replacing.value=bg;replaceSource.value=next}
    else {source.value=next;setImage(bg);state.value='';if(!initial)retain(null)}
  }catch(e){err.value=e.message}
  finally{busy.value=false}
}
async function attach({request}){
  if(busy.value||!alive||clash.value)return
  busy.value=true;err.value=''
  try{
    const {annotation_document,user_intent,image_data_url,original_image_data_url}=request
    validateAnnotationDocument(annotation_document)
    await write
    if(clash.value)return
    const {data}=await axios.post('/api/case/plan/sketch',{case_path:path,case_revision:revision,view_source:source.value,annotation_document,
      user_intent,image_data_url,original_image_data_url},{headers})
    if(!alive)return
    pending.value=false
    await stored('delete')
    if(!alive||clash.value)return
    emit('attach',data.annotation_id)
  }catch(e){err.value=e.response?.data?.detail?.message||e.response?.data?.detail||e.message}
  finally{busy.value=false}
}
function paste(e){
  if(!panel.value?.getClientRects().length||e.target?.matches?.('input,textarea,[contenteditable="true"]'))return
  const file=Array.from(e.clipboardData?.files||[]).find(f=>f.type.startsWith('image/'))
  if(!file)return
  e.preventDefault()
  background('upload',file)
}
async function restore(){
  busy.value=true
  try{
    const saved=await stored('get').catch(()=>null)
    if(saved && (saved.base||null)===(props.sketchId||null)){
      source.value=saved.source||'unknown'
      setImage(saved.image,saved.drawing)
      pending.value=true
      if(saved.revision!==revision)state.value=tr('Older drawing. Check the geometry.','旧草图，请核对几何。')
    } else if(props.sketchId){
      const {data}=await axios.get('/api/case/plan/sketch',{params:{case_path:path,annotation_id:props.sketchId},headers})
      source.value=data.packet.view_source||'unknown'
      setImage(data.packet.original_image_data_url,data.packet.annotation_document)
      if(!data.base_is_current)state.value=tr('Inputs changed. Review the sketch.','输入已改变，请核对图示。')
    }
  }catch(e){err.value=e.message}
  finally{busy.value=false}
  if(!image.value&&!err.value&&alive)await background(props.startOnSurface?'case':props.capture?'sketch':'blank',null,true)
}
onMounted(()=>{window.addEventListener('paste',paste);restore()})
onBeforeUnmount(()=>{alive=false;window.removeEventListener('paste',paste);database?.then(db=>db.close()).catch(()=>{})})
</script>
<template>
  <div ref="panel" class="drawing" data-testid="plan-board">
    <div class="actions">
      <strong>{{ tr('Drawing board','方案画板') }}</strong>
      <button v-if="capture" @click="background('sketch')"><Box :size="16"/>{{ tr('Diagram','示意图') }}</button>
      <button @click="background('case')"><FileImage :size="16"/>{{ field ? tr('Trial capture','试算截图') : blocks ? tr('Planned mesh','预计网格') : tr('Geometry capture','几何截图') }}</button>
      <button @click="input.click()"><ImagePlus :size="16"/>{{ tr('Import image','导入图片') }}</button>
      <input hidden ref="input" type="file" accept="image/png,image/jpeg,image/webp" @change="e=>{if(e.target.files[0])background('upload',e.target.files[0]);e.target.value=''}"/>
      <button @click="background('blank')"><PenLine :size="16"/>{{ tr('Blank','白板') }}</button>
      <span><ClipboardPaste :size="15"/> {{tr('Paste · ⌘ / Ctrl + V','粘贴 · ⌘ / Ctrl + V')}}</span>
      <button class="end" @click="keepLocal" :disabled="busy"><X :size="16"/>{{ pending?tr('Keep on this device','仅在本机暂存'):tr('Back to plan','返回方案') }}</button>
    </div>
    <div v-if="replacing" class="actions" role="alert">
      {{ tr('Replace the current drawing?','更换底图会清除当前草图上的笔迹。') }}
      <button @click="source=replaceSource;setImage(replacing);retain(null);state=''">{{ tr('Replace','更换') }}</button>
      <button @click="replacing=null">{{ tr('Cancel','取消') }}</button>
    </div>
    <p v-if="clash" role="alert">{{tr('Another tab changed this sketch. Export your copy, then reopen the drawing.','另一标签页已修改画板，请先导出自己的图稿再重新打开。')}}</p>
    <p v-else-if="err" role="alert">{{ err }}</p>
    <p v-if="state">{{ state }}</p>
    <KonvaAnnotator v-if="image" :key="generation" :inert="busy||!!replacing" inline open :saving="busy||clash" :case-path="path"
      :initial-document="doc" :screenshot="image" @draft="retain" @submit="attach"/>
    <div class="actions note">
      <span>{{ pending?tr('Local sketch · not attached','本机暂存 · 尚未附到方案'):tr('Pixel notes only','标注只表达意图') }}</span>
      <span>{{tr('Attach stores a copy in this Case. Marks do not select mesh faces.','附到草稿会在本算例保存一份图稿。笔迹不会选择网格面。')}}</span>
    </div>
  </div>
</template>
<style scoped>
.drawing{background:white;overflow-wrap:anywhere}
.actions,.actions button,.actions span{display:flex;align-items:center;gap:6px;flex-wrap:wrap}
.actions{gap:9px;padding:10px 0;font-size:13px}
.actions strong{font-size:16px;margin-right:8px}
.actions button{background:white;padding:6px 10px;border:1px solid #cbd7e6;border-radius:6px;color:#245089}
.actions button:hover{background:#eaf3ff}
.end{margin-left:auto}.note{justify-content:space-between;color:#556781}
[role=alert]{color:#a44811;padding:6px 0}
</style>
