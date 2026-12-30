<script setup>
import SettingsPage from './SettingsPage.vue'
import SectionHelp from './SectionHelp.vue'
import {computed,ref,watch,onBeforeUnmount,markRaw} from 'vue'
import axios from 'axios'
import {uiText as t} from '../i18n/index.js'
import {boundaryRegionColors as palette} from '../lib/boundaryRegionColors.js'
import BoundaryRegionViewport from './BoundaryRegionViewport.vue'
const props=defineProps({casePath:String,bodies:Array,initialBody:String,previewTarget:Object})
const page=ref(null)
defineExpose({show:()=>page.value?.show(), active:computed(()=>page.value?.current)})
const emit=defineEmits(['close','saved'])
const initial=props.bodies.find(b=>b.name===props.initialBody||b.body_id===props.initialBody)
const body=ref(initial?.name||props.bodies[0]?.name||'')
const proposals=ref([])
const context=ref(null),revision=ref(''),regions=ref([]),remainder=ref({name:'walls',role:'wall'}),domain=ref('unknown'),selection=ref([]),mode=ref('plane'),name=ref(''),role=ref('wall'),intent=ref(''),preview=ref(null),busy=ref(false),error=ref(''),focused=ref(-1),isolated=ref(false),history=ref([]),bounds=ref(null),saved=ref(false),pendingApply=ref(null),saveOutcome=ref(''),savedObservation=ref(null),selectionBusy=ref(false)
let generation=0
const copy=v=>JSON.parse(JSON.stringify(v))
const visualRegions=computed(()=>preview.value?.regions||regions.value)
const available=computed(()=>context.value && !context.value.stale && !context.value.legacy)
const interactionDisabled=computed(()=>busy.value||!available.value||saveOutcome.value==='unknown')
const draftDisabled=computed(()=>interactionDisabled.value||selectionBusy.value)
const requestDisabled=computed(()=>busy.value||selectionBusy.value||saveOutcome.value==='unknown')
function readRemainder(record){const r=record.regions.find(r=>r.remainder);return r?{name:r.name,role:r.role}:{name:'',role:'wall'}}
function changed(){preview.value=null;saved.value=false;pendingApply.value=null;saveOutcome.value='';savedObservation.value=null}
function checkpoint(){history.value.push(copy({regions:regions.value,remainder:remainder.value,domain:domain.value}));if(history.value.length>20)history.value.shift();changed()}
async function load(){
 const token=++generation;context.value=null;regions.value=[];remainder.value={name:'walls',role:'wall'};domain.value='unknown';proposals.value=[];selection.value=[];focused.value=-1;isolated.value=false;name.value='';intent.value='';preview.value=null;history.value=[];error.value='';busy.value=true;pendingApply.value=null;saveOutcome.value='';savedObservation.value=null
 try{
  const {data}=await axios.get('/api/surface-regions/context',{params:{case_path:props.casePath,body_name:body.value}})
  if(token!==generation)return
  data.result.triangles=markRaw(data.result.triangles)
  revision.value=data.revision;context.value=data.result;proposals.value=data.result.proposals||[]
  const record=data.result.saved
  if(record){
   context.value.legacy=record.regions.some(r=>!Array.isArray(r.triangles))
   regions.value=record.regions.filter(r=>!r.remainder).map(r=>({...r,selector:r.selector||{mode:'triangles',indices:r.triangles||[]}}))
   remainder.value=readRemainder(record);domain.value=record.domain_kind||'unknown'
  }
  bounds.value={lower:[...data.result.bounds.min],upper:[...data.result.bounds.max]}
 }catch(e){if(token===generation)error.value=e.response?.data?.detail||e.message}
 finally{if(token===generation)busy.value=false}
}
watch(()=>[props.casePath,body.value],load,{immediate:true});onBeforeUnmount(()=>generation++)
async function findProposals(id){
 if(requestDisabled.value)return
 const token=generation;error.value='';busy.value=true
 try{
  const {data}=await axios.get('/api/surface-regions/proposals',{params:{case_path:props.casePath,body_name:body.value,...(id?{preview_id:id}:{})}})
  if(token!==generation)return
  if(!id){proposals.value=data.proposals;return}
  const record=data.proposals
  if(record.case_revision!==revision.value)throw new Error('Case changed; close and reopen this editor before reviewing the proposal')
  checkpoint();regions.value=record.regions.filter(r=>!r.remainder);remainder.value=readRemainder(record);domain.value=record.domain_kind;preview.value=record;selection.value=[]
 }catch(e){if(token===generation)error.value=e.response?.data?.detail||e.message}
 finally{if(token===generation)busy.value=false}
}

function selectSurface(hit){
 if(draftDisabled.value||hit.mode==='orbit')return
 const ids=new Set(selection.value)
 if(focused.value>=0 && ['add','remove'].includes(hit.mode)){
  const r=regions.value[focused.value],current=new Set(r.triangles),other=new Set(regions.value.flatMap((g,i)=>i===focused.value?[]:g.triangles||[]))
  if(hit.mode==='add'&&other.has(hit.triangle))return
  checkpoint();if(hit.mode==='remove')current.delete(hit.triangle);else current.add(hit.triangle)
  r.triangles=[...current];r.selector={mode:'triangles',indices:[...current]};return
 }
 if(hit.mode==='remove'){ids.delete(hit.triangle);selection.value=[...ids];return}
 if(hit.mode==='add'){ids.add(hit.triangle);selection.value=[...ids];return}
 const triangles=context.value.triangles,seed=triangles[hit.triangle]
 const a=seed[0],u=seed[1].map((v,i)=>v-a[i]),v=seed[2].map((v,i)=>v-a[i]);const n=[u[1]*v[2]-u[2]*v[1],u[2]*v[0]-u[0]*v[2],u[0]*v[1]-u[1]*v[0]];const length=Math.hypot(...n);const normal=n.map(x=>x/length)
 const scale=Math.hypot(...context.value.bounds.max.map((x,i)=>x-context.value.bounds.min[i]));const used=new Set(regions.value.flatMap(r=>r.triangles||[]))
 selection.value=triangles.flatMap((triangle,i)=>{
  if(used.has(i))return []
  const uu=triangle[1].map((x,d)=>x-triangle[0][d]),vv=triangle[2].map((x,d)=>x-triangle[0][d]);const nn=[uu[1]*vv[2]-uu[2]*vv[1],uu[2]*vv[0]-uu[0]*vv[2],uu[0]*vv[1]-uu[1]*vv[0]]
  return nn.reduce((s,x,d)=>s+x*normal[d],0)/Math.hypot(...nn)>.996 && triangle.every(p=>Math.abs(p.reduce((s,x,d)=>s+(x-a[d])*normal[d],0))<=Math.max(scale*1e-6,1e-10))?[i]:[]
 });focused.value=-1
}
function boxSelect(ids){if(draftDisabled.value)return;const used=new Set(regions.value.flatMap(r=>r.triangles||[]));selection.value=ids.filter(i=>!used.has(i));focused.value=-1}
function add(){
 if(draftDisabled.value||!selection.value.length||!name.value)return
 checkpoint();regions.value.push({name:name.value,role:role.value,intent:intent.value,selector:{mode:'triangles',indices:[...selection.value]},triangles:[...selection.value]});selection.value=[];name.value='';intent.value='';focused.value=regions.value.length-1
}
function remove(i){if(draftDisabled.value)return;checkpoint();regions.value.splice(i,1);focused.value=-1}
function undo(){if(!draftDisabled.value&&history.value.length){const prior=history.value.pop();regions.value=prior.regions;remainder.value=prior.remainder;domain.value=prior.domain;changed();selection.value=[];focused.value=-1}}
function restore(){if(!draftDisabled.value&&context.value?.previous){checkpoint();regions.value=copy(context.value.previous.regions.filter(r=>!r.remainder));domain.value=context.value.previous.domain_kind||'unknown';remainder.value=readRemainder(context.value.previous)}}
function setRemainderRole(next){if(draftDisabled.value||next===remainder.value.role)return;checkpoint();remainder.value.role=next}
function trim(){if(draftDisabled.value)return;selection.value=selection.value.filter(i=>context.value.triangles[i][0].map((_,d)=>context.value.triangles[i].reduce((s,p)=>s+p[d],0)/3).every((x,d)=>x>=bounds.value.lower[d]&&x<=bounds.value.upper[d]))}
async function refreshSaved(){
 if(busy.value)return
 const token=generation;busy.value=true;error.value=''
 try{
  const {data}=await axios.get('/api/surface-regions/context',{params:{case_path:props.casePath,body_name:body.value}})
  if(token===generation)savedObservation.value={revision:data.revision,regions:data.result.saved?.regions||[]}
 }catch(e){if(token===generation)error.value=e.response?.data?.detail||e.message}
 finally{if(token===generation)busy.value=false}
}
async function run(apply=false){
 if(busy.value||selectionBusy.value||!available.value||(!apply&&saveOutcome.value==='unknown'))return
 if(apply&&!pendingApply.value&&!preview.value)return
 const token=generation;busy.value=true;error.value='';saved.value=false
 if(!apply){pendingApply.value=null;saveOutcome.value='';savedObservation.value=null}
 const request=apply&&pendingApply.value?pendingApply.value:{case_path:props.casePath,expected_revision:revision.value,request_id:crypto.randomUUID().replaceAll('-',''),confirm:apply,
  command:apply?{mode:'apply',body_name:body.value,preview_id:preview.value.preview_id}:{mode:'preview',include_triangles:true,body_name:body.value,source_hash:context.value.source_hash,domain_kind:domain.value,regions:regions.value.map(({name,role,intent,selector})=>({name,role,intent,selector})),remainder:remainder.value.name?copy(remainder.value):null}}
 if(apply)pendingApply.value=request
 try{
  const {data}=await axios.post('/api/surface-regions/command',request)
  if(token!==generation)return
  if(apply){
   if(data.status!=='applied'||typeof data.revision!=='string'||!/^[a-f0-9]{64}$/.test(data.revision)){
    saveOutcome.value=data.status==='failed'?'failed':'unknown';error.value=data.error||'';return
   }
   revision.value=data.revision;pendingApply.value=null;saveOutcome.value='';emit('saved',{case_path:request.case_path,revision:data.revision})
   const readback=load(),readbackGeneration=generation;await readback;if(generation===readbackGeneration)saved.value=true
  }else preview.value=data.result
 }catch(e){
  if(token===generation){error.value=e.response?.data?.detail||e.message;if(apply)saveOutcome.value=e.response?.status>=400&&e.response?.status<500?'failed':'unknown'}
 }
 finally{if(token===generation)busy.value=false}
}
</script>
<template>
 <SettingsPage ref="page" auto-show panel-role="dialog" class="boundary-editor"
   :aria-label="t('geometry.boundaryRegions_title')" :resume-label="t('geometry.boundaryRegions_title')"
   @close="emit('close')">
 <section class="region-editor" :class="{'region-controls':previewTarget}" @keydown.esc.stop.prevent="!busy && emit('close')">
  <header><div><div class="flex items-center gap-1"><h2>{{t('geometry.boundaryRegions_title')}}</h2><SectionHelp :label="t('geometry.boundaryRegions_title')" :summary="t('geometry.boundaryRegions_subtitle')" :details="[t('geometry.boundaryRegions_precision')]" /></div></div><button type="button" :disabled="busy" @click="emit('close')">{{t('common.close')}}</button></header>
  <div class="region-layout">
   <Teleport :to="previewTarget || 'body'" :disabled="!previewTarget">
   <div v-show="!previewTarget || page?.current" class="region-visual" :class="{'region-editor region-preview':previewTarget}"><div class="region-tools"><button v-for="key in ['orbit','plane','box','add','remove']" :key="key" :disabled="draftDisabled" :aria-pressed="mode===key" @click="mode=key">{{t('geometry.boundaryRegions_'+key)}}</button><label><input v-model="isolated" :disabled="draftDisabled" type="checkbox" />{{t('geometry.boundaryRegions_isolate')}}</label></div>
   <BoundaryRegionViewport v-if="context" :triangles="context.triangles" :regions="visualRegions" :selection="selection" :mode="mode" :disabled="interactionDisabled" @selecting="selectionBusy=$event" :focused="focused" :isolated="isolated" @pick="selectSurface" @box="boxSelect" />
   </div>
   </Teleport>
   <aside>
    <label>{{t('geometry.boundaryRegions_body')}}<select v-model="body" :disabled="requestDisabled"><option v-for="b in bodies" :key="b.name" :value="b.name">{{b.display_name||b.name}}</option></select></label>
    <p v-if="context?.stale||context?.legacy" role="alert">{{t('geometry.boundaryRegions_stale')}}</p>
    <button type="button" :disabled="requestDisabled" @click="findProposals()">{{t('geometry.boundaryRegions_findProposals')}}</button>
    <button v-for="proposal in proposals" :key="proposal.preview_id" :data-preview-id="proposal.preview_id" type="button" :disabled="requestDisabled" @click="findProposals(proposal.preview_id)">{{t('geometry.boundaryRegions_review')}} · {{proposal.names.join(', ')}}</button>
    <fieldset :disabled="draftDisabled">
     <label>{{t('geometry.boundaryRegions_domain')}}<select v-model="domain" @change="changed"><option value="unknown">{{t('geometry.boundaryRegions_unknown')}}</option><option value="fluid_boundary">{{t('geometry.boundaryRegions_fluid')}}</option><option value="solid_surface">{{t('geometry.boundaryRegions_solid')}}</option></select></label>
     <p>{{t('geometry.boundaryRegions_selection',{count:selection.length})}}</p>
     <label>{{t('geometry.boundaryRegions_name')}}<input v-model="name" :placeholder="t('geometry.boundaryRegions_nameExample')" /></label>
     <label>{{t('geometry.boundaryRegions_role')}}<select v-model="role"><option v-for="r in ['wall','inlet','outlet','symmetry']" :key="r" :value="r">{{t('geometry.boundaryRegions_'+r)}}</option></select></label>
     <label>{{t('geometry.boundaryRegions_intent')}}<input v-model="intent" /></label>
     <button type="button" :disabled="!selection.length||!name" @click="add">{{t('geometry.boundaryRegions_addRegion')}}</button><button type="button" @click="selection=[];focused=-1">{{t('geometry.boundaryRegions_clear')}}</button>
     <details><summary>{{t('geometry.boundaryRegions_range')}}</summary><template v-if="bounds"><label v-for="(axis,d) in ['X','Y','Z']" :key="axis">{{axis}}<input v-model.number="bounds.lower[d]" type="number" step="any" /><input v-model.number="bounds.upper[d]" type="number" step="any" /></label><button type="button" @click="trim">{{t('geometry.boundaryRegions_trim')}}</button></template></details>
     <h3>{{t('geometry.boundaryRegions_regions')}}</h3>
     <article v-for="(r,i) in regions" :key="i" :class="{focused:focused===i}" :style="{borderColor:palette[i%palette.length]}"><button type="button" @click="focused=i;selection=[]" :style="{color:palette[i%palette.length]}">● {{r.name}}</button><input v-model="r.name" @focus="checkpoint" :aria-label="t('geometry.boundaryRegions_rename')" @input="changed" /><select v-model="r.role" :aria-label="t('geometry.boundaryRegions_role')+' '+r.name" @change="changed"><option v-for="value in ['wall','inlet','outlet','symmetry']" :key="value" :value="value">{{t('geometry.boundaryRegions_'+value)}}</option></select><small>{{r.triangles?.length}} {{t('geometry.boundaryRegions_triangles')}}</small><button type="button" @click="remove(i)">{{t('geometry.boundaryRegions_removeRegion')}}</button></article>
     <label>{{t('geometry.boundaryRegions_remainder')}}<input v-model="remainder.name" @focus="checkpoint" @input="changed" /></label>
     <label>{{t('geometry.boundaryRegions_remainderRole')}}<select :value="remainder.role" @change="setRemainderRole($event.target.value)"><option v-for="value in ['wall','symmetry']" :key="value" :value="value">{{t('geometry.boundaryRegions_'+value)}}</option></select></label>
     <button type="button" :disabled="!history.length" @click="undo">{{t('geometry.boundaryRegions_undo')}}</button><button v-if="context?.previous" type="button" @click="restore">{{t('geometry.boundaryRegions_restore')}}</button>
    </fieldset>
    <div v-if="saveOutcome" role="alert"><p>{{t('geometry.boundaryRegions_save_'+saveOutcome)}}</p><code>{{pendingApply?.request_id}}</code><button type="button" :disabled="busy" @click="refreshSaved">{{t('geometry.boundaryRegions_refreshSaved')}}</button></div>
    <div v-if="savedObservation" role="status"><p>{{t('geometry.boundaryRegions_savedReadback',{revision:savedObservation.revision})}}</p><p v-for="r in savedObservation.regions" :key="r.name">{{r.name}} · {{t('geometry.boundaryRegions_'+r.role)}}</p></div>
    <p v-if="error" role="alert" class="region-error">{{error}}</p><p v-if="saved" role="status">{{t('geometry.boundaryRegions_saved')}}</p>
    <div v-if="preview" class="region-summary"><p v-for="r in preview.regions" :key="r.name">{{r.name}} · {{r.triangle_count}} · {{r.area.toPrecision(5)}} · {{t('geometry.boundaryRegions_'+r.role)}}<br/><small>{{JSON.stringify(r.bounds)}}</small></p><p v-if="preview.pending_intent" role="alert">{{t('geometry.boundaryRegions_pending')}}</p></div>
   </aside>
  </div>
  <footer><span>{{t('geometry.boundaryRegions_fields')}}</span><button type="button" :disabled="draftDisabled" @click="run(false)">{{t('geometry.boundaryRegions_preview')}}</button><button type="button" :disabled="busy||selectionBusy||(!preview&&!pendingApply)||preview?.pending_intent" @click="run(true)">{{t('geometry.boundaryRegions_'+(saveOutcome?'checkSave':'apply'))}}</button><button type="button" :disabled="busy" @click="emit('close')">{{t('common.cancel')}}</button></footer>
 </section></SettingsPage>
</template>
<style scoped>
.region-editor{width:min(1200px,100%);height:min(850px,96dvh);background:white;display:flex;flex-direction:column;border-radius:8px;overflow:hidden;font-size:var(--wb-text-body,13px);color:#243247}.region-editor header,.region-editor footer{display:flex;gap:12px;align-items:center;padding:12px 16px;flex-wrap:wrap;background:#f4f7fa}.region-editor header>div,.region-editor footer>span{flex:1}.region-editor h2{font-size:18px;font-weight:600}.region-editor h3{font-weight:600;margin-top:14px}.region-editor header p,.region-note,.region-editor small{font-size:12px;color:#54657b}.region-layout{display:grid;grid-template-columns:minmax(0,1fr) 320px;flex:1;min-height:0}.region-visual{display:flex;flex-direction:column;min-height:0;min-width:0}.region-tools{display:flex;gap:6px;flex-wrap:wrap;padding:10px}.region-tools button[aria-pressed=true]{background:#dbeafe;border-color:#2563eb}.region-note{padding:10px;background:#fff8e5}.region-editor aside{padding:12px;overflow:auto;border-left:1px solid #dce3eb}.region-editor label{display:flex;gap:5px;flex-direction:column;margin:9px 0}.region-tools label{flex-direction:row;margin:0}.region-editor input,.region-editor select{min-width:0;border:1px solid #c1cede;border-radius:4px;padding:6px;background:white}.region-editor button{border:1px solid #c1cede;border-radius:4px;padding:6px 9px;background:white}.region-editor button:disabled{opacity:.45}.region-editor article{border-left:4px solid #5288bd;padding:6px;margin:6px 0;display:flex;gap:5px;flex-wrap:wrap}.region-editor article.focused{background:#e8f1fe}.region-editor article input{width:100%}.region-error{background:#fff1ef;color:#9d2525;padding:10px;overflow-wrap:anywhere}.region-summary{padding:8px;background:#eef7f3;overflow-wrap:anywhere}.region-summary p{margin:8px 0}@media(max-width:700px){.region-layout{display:flex;flex-direction:column;overflow:auto}.region-visual{height:380px;flex:none}.region-editor aside{overflow:visible;border-left:0}.region-editor footer>span{flex-basis:100%;font-size:12px}.region-backdrop{padding:4px}}
 .region-editor.region-preview{pointer-events:auto;width:100%;height:100%;border-radius:0}
.region-controls{width:100%;height:100%;border-radius:0}
.region-controls .region-layout{display:flex;overflow:auto}
.region-controls aside{flex:1;min-width:0;padding:8px;border:0}
.region-controls :is(header,footer){gap:6px;padding:6px}
.region-controls footer>span{flex-basis:100%;font-size:12px}
</style>
<style>
dialog.boundary-editor{width:min(1200px,96vw);max-height:96dvh;margin:auto;padding:0}
dialog.boundary-editor::backdrop{background:#15233888}
.settings-pages > section.settings-page.boundary-editor:not([hidden]){padding:0}
</style>
