<script setup>
import WorkspaceIcon from './WorkspaceIcon.vue'
import { setupText as tr } from '../utils/guidedSetup'
import SectionHelp from './SectionHelp.vue'
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import axios from 'axios'
import { uiText, labelById } from '../i18n/index.js'
const props=defineProps({casePath:{type:String,default:''},observedRevision:{type:String,default:''},embedded:Boolean,locationDirty:Boolean})
const emit=defineEmits(['saved', 'runtime', 'location'])
const dialog=ref(null),opened=ref(false),tab=ref('runtime'),state=ref(null),busy=ref(false),error=ref(''),review=ref(null)
const savedState=ref(null),observationError=ref('')
const draft=ref({runtime_id:'',capabilities:['native-flow'],knowledge:[],accept_prerelease:false})
let generation=0,savedGeneration=0
const draftKey=path=>'ofw:project-environment:v1:'+encodeURIComponent(path)
const bindingState=computed(()=>savedState.value || state.value)
const savedRuntime=computed(()=>{
 const binding=bindingState.value?.record?.binding
 return bindingState.value?.status==='needs_review' ? '' : binding?.version ? binding.version+(binding.release_channel==='prerelease'?' · RC':'') : ''
})
const label=computed(()=>bindingState.value?.status==='needs_review'?tr('Review binding','绑定待核对'):bindingState.value?.status==='migration_required'?uiText('project.environmentMigrationStatus'):savedRuntime.value || uiText('project.environmentUnbound'))
const externalChange=computed(()=>Boolean(state.value && savedState.value && (state.value.revision!==savedState.value.revision || JSON.stringify(state.value.requirements)!==JSON.stringify(savedState.value.requirements) || JSON.stringify(state.value.target)!==JSON.stringify(savedState.value.target))))
const selectedRuntime=computed(()=>state.value?.inventory?.runtimes.find(row=>row.id===draft.value.runtime_id))
const version=computed(()=>selectedRuntime.value?.version || '')
const knowledge=computed(()=>state.value?.catalog?.knowledge.filter(p=>p.versions.includes(version.value)) || [])
const message=err=>{const detail=err.response?.data?.detail;return typeof detail==='string'?detail:detail?.message || err.message || uiText('project.environmentFailed')}
const inspected = ref(null), manualApplication = ref('')
const requirements = computed(() => state.value?.requirements)
const setup = computed(() => bindingState.value?.setup)
const target = computed(() => state.value?.target)
const expectedVersion = computed(() => requirements.value?.version || 'unknown')
const candidates = computed(() => (state.value?.inventory?.runtimes || [])
  .filter(r => r.configured && state.value.catalog.versions.includes(r.version)))
const manual = computed(() => !props.casePath || requirements.value?.issue === 'application_required')
const availableSolvers = computed(() => [...new Set(state.value?.catalog?.capabilities.flatMap(p => p.applications || []))])
const mismatch = computed(() => selectedRuntime.value && expectedVersion.value !== 'unknown'
  && selectedRuntime.value.version !== expectedVersion.value)
const blocked = computed(() => props.locationDirty || !!target.value?.blocker || !!requirements.value?.issue ||
  !props.casePath || mismatch.value || !selectedRuntime.value?.configured || state.value?.status === 'migration_required')
const next = computed(() => {
  if (props.locationDirty) return tr('Review the unsaved location in Compute or Case files first.', '请先核对「计算」或「算例文件」中未保存的位置。')
  if (target.value?.blocker === 'remote_workbench_required')
    return tr('This service cannot probe or run on SSH / Slurm targets. Connect to their Workbench and verify the Case there. No files transferred.',
      '当前服务不支持直接探测或运行 SSH / Slurm 任务。请连接目标 Workbench 核对算例。尚未传输文件。')
  if (target.value?.blocker) return tr('Files are not verified here. Open this Case at its saved location.', '尚未核实文件位置。请在文件所在的 Workbench 打开算例。')
  if (requirements.value?.issue && !manual.value)
    return tr('Review the application in system/controlDict and the saved solver profile.', '请核对 system/controlDict 与已保存的求解器配置。')
  if (!candidates.value.length) return tr('No supported installation detected on this host. Configure OpenFOAM or connect to another Workbench.',
    '当前主机未检测到支持的安装。请配置 OpenFOAM 或连接其他 Workbench。')
  if (expectedVersion.value !== 'unknown' && !candidates.value.some(r => r.version === expectedVersion.value))
    return tr('Required version not found on this host', '当前主机未找到所需版本')+' · '+expectedVersion.value
  if (mismatch.value) return tr('Choose the required version','请选择所需版本')+' '+expectedVersion.value
  if (setup.value?.status === 'needs_review') return setup.value.reason
  if (manual.value) return tr('Inspect only. Choose a Case and solver before binding.', '仅检查安装。选择算例和求解器后可绑定。')
  return ''
})
const toolResults = computed(() => {
  const result = inspected.value?.runtime || review.value?.tools
  if (!result) return []
  const app = inspected.value?.application || requirements.value?.application
  return [[app, result.solver_available], ['blockMesh', result.blockmesh_available],
    ['checkMesh', result.checkmesh_available], ['foamDictionary', result.dictionary_available]]
    .filter(([name]) => name && name !== 'unknown')
})
let reviewEpoch = 0
function invalidateReview() {
  reviewEpoch++
  review.value = null
  inspected.value = null
}
watch([manualApplication, () => draft.value.runtime_id, () => props.locationDirty], invalidateReview)
async function inspect() {
  const request = ++generation
  const params = {case_path:props.casePath, runtime_id:draft.value.runtime_id, application:manualApplication.value}
  busy.value = true
  invalidateReview()
  const epoch = reviewEpoch
  error.value = ''
  try {
    const {data} = await axios.get('/api/case/environment/inspect', {params,timeout:20000})
    if (request !== generation || epoch !== reviewEpoch || props.locationDirty || externalChange.value) return
    if (data.runtime.status !== 'identity_verified') error.value = data.runtime.reason
    else inspected.value = data
  } catch (err) {
    if (request === generation) error.value = message(err)
  } finally {
    if (request === generation) busy.value = false
  }
}
const referenceLabel=pack=>/^opencfd-reference-(2206|2306|2406|2506|2606)$/.test(pack.id)?uiText('project.environmentReferenceName',{version:pack.versions[0]}):pack.label
watch(opened,async show=>{if(show){dialog.value?.showModal?.();if(!state.value)await load()}else {invalidateReview();dialog.value?.close?.()}})
watch(savedRuntime,value=>emit('runtime',value),{immediate:true})
watch(draft, (value, previous) => {
  invalidateReview()
  if (props.casePath && value === previous) sessionStorage.setItem(draftKey(props.casePath), JSON.stringify(value))
}, {deep:true, flush:'sync'})
watch(()=>props.casePath,()=>{generation++;savedGeneration++;manualApplication.value='';inspected.value=null;state.value=null;savedState.value=null;review.value=null;error.value='';observationError.value='';busy.value=false;opened.value=false;tab.value='runtime';void load()},{immediate:true})
watch(()=>[props.casePath,props.observedRevision],([path,revision],[previousPath,previousRevision])=>{
 if(path===previousPath && revision && revision!==previousRevision && revision!==savedState.value?.case_revision)void observeSaved()
})
onBeforeUnmount(()=>{generation++;savedGeneration++})
function checked(data){
 if(!Array.isArray(data.inventory?.runtimes) || !Array.isArray(data.catalog?.versions))throw new Error(uiText('project.environmentCatalogUnavailable'))
 return data
}
async function observeSaved(){
 if(!props.casePath || busy.value)return
 const request=++savedGeneration,path=props.casePath
 observationError.value=''
 try{
  const {data}=await axios.get('/api/case/environment',{params:{case_path:path},timeout:20000})
  if(request!==savedGeneration)return
  savedState.value=checked(data)
  if (state.value && (externalChange.value || state.value.case_revision !== data.case_revision)) invalidateReview()
  if (!externalChange.value) state.value = data
 }catch(err){if(request===savedGeneration)observationError.value=message(err)}
}
async function load(){
 invalidateReview()
 const request=++generation,observation=++savedGeneration,path=props.casePath
 busy.value=true;error.value='';observationError.value=''
 try{
  const {data}=await axios.get('/api/case/environment',{params:{case_path:path},timeout:20000})
  if(request!==generation)return
  state.value=checked(data)
  if(observation===savedGeneration)savedState.value=data
  const saved=path && sessionStorage.getItem(draftKey(path))
  let restored
  try{restored=saved?JSON.parse(saved):null}catch{}
  const required=data.requirements?.capabilities || []
  const compatible=candidates.value.filter(row=>expectedVersion.value===row.version)
  draft.value=restored || structuredClone(data.record?.selection || {
    runtime_id:compatible.length===1 ? compatible[0].id : '',
    capabilities:required.length ? required : ['native-flow'],knowledge:[],accept_prerelease:false})
  review.value=null
 }catch(err){if(request===generation)error.value=message(err)}
 finally{if(request===generation)busy.value=false}
}
async function perform(mode){
 if(blocked.value || externalChange.value || (mode==='save' && !review.value))return
 const epoch=reviewEpoch
 const request=++generation,path=props.casePath,payload=JSON.parse(JSON.stringify(draft.value)),previous=review.value
 busy.value=true;error.value=''
 try{
  const {data}=await axios.post('/api/case/environment/'+mode,{case_path:path,selection:payload,
   expected_revision:state.value.revision,case_revision:previous?.case_revision || state.value.case_revision,preview_hash:previous?.preview_hash || ''},{timeout:25000})
  if(request!==generation)return
  if(mode==='preview'){
   if(epoch === reviewEpoch && !blocked.value && !externalChange.value && JSON.stringify(payload)===JSON.stringify(draft.value)){
    inspected.value=null
    review.value=data
   }
  }else{savedGeneration++;state.value=data;savedState.value=data;observationError.value='';review.value=null;sessionStorage.removeItem(draftKey(path));invalidateReview();emit('saved',path)}
 }catch(err){if(request===generation){error.value=message(err);review.value=null}}
 finally{if(request===generation)busy.value=false}
}
function toggle(kind,id,checked){draft.value[kind]=checked?[...new Set([...draft.value[kind],id])]:draft.value[kind].filter(key=>key!==id)}
function exportDraft(){const a=document.createElement('a');const url=URL.createObjectURL(new Blob([JSON.stringify(draft.value,null,2)],{type:'application/json'}));a.href=url;a.download='project-environment-draft.json';a.click();URL.revokeObjectURL(url)}
defineExpose({cancelPreview:invalidateReview, open:()=>{opened.value=true}, refresh:observeSaved, label, setup, reload:load})
</script>

<template>
 <button v-if="!embedded" type="button" class="toolbar-button" :aria-label="uiText('project.environmentActionLabel')" :title="observationError" @click="opened=true">{{uiText('project.environmentAction')}} · {{label}}</button>
 <component :is="embedded ? 'section' : 'dialog'" ref="dialog" :class="{ 'environment-dialog':!embedded }" :aria-label="uiText('project.environmentDialogLabel')" @cancel.prevent="opened=false" @close="opened=false">
  <header v-if="!embedded"><strong>{{uiText('project.environmentTitle')}}</strong><button type="button" :aria-label="uiText('project.environmentClose')" @click="opened=false">×</button></header>
  <p v-if="!embedded" class="environment-summary">{{casePath}} · {{uiText('project.environmentApplication',{application:state?.application || uiText('project.environmentUndeclared')})}}</p>
  <p v-if="error || observationError" role="alert" class="environment-error">{{error || observationError}}</p>
  <p v-if="externalChange" role="status" class="environment-error">{{uiText('project.environmentExternalUpdate')}}</p>
  <p v-if="state?.status==='migration_required'" class="environment-error">{{uiText('project.environmentMigrationHelp')}}</p>
  <div v-if="(embedded || opened) && state?.inventory" data-testid="project-environment-manager" data-local-plan>
   <div v-if="target" class="host-review" data-testid="environment-target">
    <dl>
     <dt>{{ tr('Workbench','服务主机') }}</dt><dd>{{ target.host }}</dd>
     <template v-if="casePath">
      <dt>{{ tr('Case files','算例文件') }}</dt>
      <dd :title="target.files_path">{{ target.files_host || (target.files_mode==='workbench' ? target.host : target.files_mode) }} · {{ target.files_path?.split('/').filter(Boolean).at(-1) }}</dd>
      <dt>{{ tr('Compute','计算位置') }}</dt><dd>{{ target.compute_host || tr('Host required','待选择主机') }}{{ target.compute_mode==='slurm'?' · Slurm':'' }}</dd>
     </template>
     <template v-if="requirements">
      <dt>{{ requirements.source==='template' ? tr('Saved template','已保存模板') : requirements.source==='controlDict' ? 'controlDict' : tr('Solver','求解器') }}</dt>
      <dd>{{ requirements.application==='unknown' ? tr('Select manually','手动选择') : requirements.application }} {{ expectedVersion!=='unknown' ? ' · '+expectedVersion : '' }}</dd>
     </template>
    </dl>
    <p v-if="next" class="next-step" role="status">{{ next }}</p>
    <div v-if="embedded && (locationDirty || target.blocker)" class="target-actions">
      <button v-if="locationDirty || target.blocker" type="button" @click="emit('location',target.blocker==='case_location_unverified'?'files':'compute')">{{ tr('Review location','核对位置') }}</button>
      <button type="button" @click="emit('location','workbench')">{{ tr('Connect to a Workbench','连接其他 Workbench') }}</button>
    </div>
   </div>
   <nav v-if="casePath && !target?.blocker && candidates.length && !manual" role="tablist" :aria-label="uiText('project.environmentSections')"><button v-for="[id,title] in [['runtime','environmentRuntime'],['capabilities','environmentCapabilities'],['knowledge','environmentKnowledge']]" :key="id" type="button" role="tab" :aria-selected="tab===id" @click="tab=id"><WorkspaceIcon :name="id"/>{{uiText('project.'+title)}}</button></nav>
   <section v-if="tab==='runtime' || manual || !candidates.length" v-show="!target?.blocker && candidates.length"  role="tabpanel" :aria-label="uiText('project.environmentRuntime')"><div v-if="!embedded" class="flex items-center gap-1"><strong>{{uiText('project.environmentRuntime')}}</strong><SectionHelp :label="uiText('project.environmentRuntime')" :summary="uiText('project.helpEnvironment')" :details="[uiText('project.environmentBindingHelp')]" /></div>
    <label v-if="manual">{{ tr('Solver to inspect','检查求解器') }}
     <select v-model="manualApplication" :disabled="busy"><option value="">{{ tr('Mesh tools only','只检查网格工具') }}</option>
     <option v-for="name in availableSolvers" :key="name">{{ name }}</option></select>
    </label>
    <label>{{uiText('project.environmentInstallation')}}<select v-model="draft.runtime_id" :disabled="busy"><option value="">{{uiText('project.environmentSelectInstallation')}}</option><option v-for="runtime in candidates" :key="runtime.id" :value="runtime.id">{{runtime.id}} · {{runtime.version}}{{runtime.release_channel==='prerelease'?' · '+uiText('project.environmentRcPackage'):''}}{{!runtime.configured?' · '+uiText('project.environmentUnavailable'):''}}</option></select></label>

    <button v-if="target && selectedRuntime?.configured" :disabled="busy || locationDirty || externalChange" type="button" @click="inspect">{{ tr('Check installation','检测安装') }}</button>
    <p v-if="selectedRuntime && !target">{{uiText('project.environmentPackageInfo',{package:selectedRuntime.package_version || (selectedRuntime.patch ? uiText('project.environmentPatch',{patch:selectedRuntime.patch}) : uiText('project.environmentBuildUnknown'))})}}</p>
    <label v-if="selectedRuntime?.release_channel==='prerelease'"><input v-model="draft.accept_prerelease" type="checkbox" :disabled="busy"> {{uiText('project.environmentAcceptRc')}}</label>
    <details v-if="selectedRuntime"><summary>{{uiText('project.environmentInstallationDetails')}}</summary><code>{{selectedRuntime.root}}</code></details>
   </section>
   <section v-else-if="tab==='capabilities'" role="tabpanel" :aria-label="uiText('project.environmentCapabilities')">
    <article v-for="p in state.catalog.capabilities" :key="p.id"><label><input type="checkbox" :checked="draft.capabilities.includes(p.id)" :disabled="busy" @change="toggle('capabilities',p.id,$event.target.checked)"> {{labelById('project','environmentCapability_'+p.id,p.label)}} · {{p.version}}</label><p>{{labelById('project','environmentCapabilityScope_'+p.id,p.scope)}}</p><small>{{labelById('project','environmentCapabilityQualification_'+p.id,p.qualification)}}</small></article>
   </section>
   <section v-else role="tabpanel" :aria-label="uiText('project.environmentKnowledge')">
    <p v-if="!version">{{uiText('project.environmentSelectForReferences')}}</p>
    <div class="flex items-center gap-1"><strong>{{uiText('project.environmentKnowledge')}}</strong><SectionHelp :label="uiText('project.environmentKnowledge')" :summary="uiText('project.helpEnvironmentKnowledge')" :details="[uiText('project.environmentReferencesHelp')]" /></div>
    <article v-for="p in knowledge" :key="p.id"><label><input type="checkbox" :checked="draft.knowledge.includes(p.id)" :disabled="busy" @change="toggle('knowledge',p.id,$event.target.checked)"> {{referenceLabel(p)}} · {{p.version}}</label><p v-for="entry in p.entries" :key="entry.url"><a :href="entry.url" target="_blank" rel="noopener noreferrer">{{entry.title}}</a><small v-if="entry.source_version"> {{uiText('project.environmentSourceVersion',{version:entry.source_version})}}</small> — {{entry.summary}}</p></article>
    <p v-if="draft.knowledge.some(id=>!knowledge.some(p=>p.id===id))" class="environment-error">{{uiText('project.environmentIncompatibleReferences')}}<button type="button" @click="draft.knowledge=draft.knowledge.filter(id=>knowledge.some(p=>p.id===id))">{{uiText('project.environmentRemoveReferences')}}</button></p>
   </section>
   <div v-if="toolResults.length" class="tool-results" data-testid="environment-tools">
    <span v-for="[name,found] in toolResults" :key="name" :class="{missing:!found}">{{found?'✓':'×'}} {{name}}</span>
   </div>
   <section v-if="review" class="environment-preview" :aria-label="uiText('project.environmentPreviewLabel')"><strong>{{uiText('project.environmentReady')}}</strong><p>{{review.binding.application}} · {{review.binding.version}} · {{review.binding.id}}</p>
    <p v-if="review.target">{{ tr('Only the Case binding will be saved. File preparation requires a separate review.', '只保存本算例的环境绑定。准备文件需另行核对。') }}</p><p>{{uiText('project.environmentPackageCounts',{capabilities:review.packages.capabilities.length,knowledge:review.packages.knowledge.length})}} {{review.target?'':review.scope}}</p></section>
   <footer><button type="button" :disabled="busy" @click="load">{{uiText('project.environmentRefresh')}}</button><button v-if="casePath && candidates.length && !target?.blocker" type="button" @click="exportDraft">{{uiText('project.environmentExport')}}</button><button type="button" v-if="!manual && !target?.blocker && candidates.length" class="primary" :disabled="busy || externalChange || blocked" @click="perform('preview')">{{uiText(busy?'project.environmentChecking':'project.environmentPreview')}}</button><button v-if="review" :disabled="busy" type="button" @click="invalidateReview">{{ tr('Cancel preview','取消预览') }}</button>
    <button v-if="review || !target" class="primary" type="button" :disabled="busy || blocked || externalChange || !review"  @click="perform('save')">{{uiText('project.environmentSave')}}</button></footer>
  </div>
 </component>
</template>

<style scoped>
.host-review dl{display:grid;grid-template-columns:auto minmax(0,1fr);gap:6px 14px;overflow-wrap:anywhere}
.host-review dt{color:#64748b}.host-review dd{font-weight:550}
.next-step{margin:12px 0 8px;color:#92400e}
.tool-results,.target-actions{display:flex;gap:6px;flex-wrap:wrap;margin:10px 0}
.tool-results span{padding:3px 7px;border-radius:5px;background:#edf9f3;color:#14623d}
.tool-results .missing{color:#9a3412;background:#fff7ed}
.environment-dialog button.primary, button.primary{background:#215cc2;color:white;border:1px solid #215cc2}

.environment-dialog{width:min(680px,94vw);max-height:85vh;border:1px solid #cbd5e1;border-radius:10px;padding:18px;overflow:auto;color:#334155;font:13px/1.5 system-ui;background:#fff}.environment-dialog::backdrop{background:#0f172a66}header,nav,footer{display:flex;gap:10px;align-items:center;flex-wrap:wrap}header{justify-content:space-between;font-size:18px}nav{margin:16px 0;border-bottom:1px solid #cbd5e1;padding-bottom:10px}button{border:1px solid #cbd5e1;border-radius:5px;padding:6px 10px;background:#fff;cursor:pointer}button:disabled{opacity:.45;cursor:default}[aria-selected=true]{background:#e0f2fe;color:#075985}label{display:block;font-weight:600}select{display:block;width:100%;margin:6px 0;padding:8px;border:1px solid #cbd5e1;border-radius:5px}article{padding:12px 0;border-bottom:1px solid #e2e8f0}article p{margin:6px 0}small{color:#64748b}.environment-summary,code{overflow-wrap:anywhere;font-size:11px;color:#64748b}.environment-error{padding:10px;background:#fff7ed;color:#9a3412}.environment-preview{padding:12px;background:#f0f9ff;border:1px solid #bae6fd;margin-top:14px}footer{justify-content:flex-end;margin-top:18px}a{color:#0369a1;text-decoration:underline}
</style>
