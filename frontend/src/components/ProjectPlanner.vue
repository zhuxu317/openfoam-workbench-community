<script setup>
import { computed, ref, shallowRef, watch, nextTick } from 'vue'
import axios from 'axios'
import { ArrowLeft, BookOpen, Plus, FolderOpen, ArrowRight, ExternalLink, History } from '@lucide/vue'
import { setupText as tr } from '../utils/guidedSetup'
import {useCaseCreation,formatCaseRequestError} from '../lib/caseCreation'
import {tutorialFor} from '../lib/projectTutorials'
import {planUrl} from '../utils/caseGuide'
import InteractiveDesign from './InteractiveDesign.vue'
import ProjectTutorials from './ProjectTutorials.vue'
import VentolaMesh from './VentolaMesh.vue'
import {ventolaId,suggestLesson} from '../lib/projectIntent'
import { draftKey as tabKey, savedId, libraryUrl, briefRequest } from '../lib/briefReview'
import ProjectBrief from './ProjectBrief.vue'
import ChannelBenchmarks from './ChannelBenchmarks.vue'
import PlanToCase from './PlanToCase.vue'
import { creationInput, startingPlan } from '../lib/confirmedPlan'
import { airfoilPlan, rotorExamplePlan } from '../lib/sectionExample'

const names = { cooling: 'Ventola', section: 'NACA 0012', blade: 'Rotor 37' }
const props=defineProps({path:String,workflow:Object,blocked:Boolean,initialGallery:Boolean})
const emit=defineEmits(['close','environment','changed','load'])
const gallery=ref(!props.path||props.initialGallery)
const ctx=shallowRef(null), err=ref(''), name=ref(''), selection=ref(null), editing=ref(false), loading=ref(false)
const activeId=computed(()=>ctx.value?.observed.template||(ctx.value?.observed.initial.model==='backward_step'?'backward-step-teaching':''))
const savedPlan=Boolean(savedId())
const focused=ref(false)
const draftKey=tabKey()
const locked=ref(false), dock=ref(null), library=ref(null), listing=ref(false)
async function showLibrary(){
  if(library.value){library.value=null;return}
  listing.value=true
  try{
    const {data}=await axios.get('/api/codex-bridge/info',{timeout:6000})
    library.value=(await briefRequest('library',{workspace_id:data.workspace_id})).plans
  }catch{err.value=tr('Could not read confirmed plans.','无法读取已确认的方案。')}
  finally{listing.value=false}
}
const take=key=>{try{return sessionStorage.getItem(key)||''}catch{return ''}}
const remember=(key,value)=>{try{sessionStorage.setItem(key,value)}catch{err.value=tr('Session storage unavailable','浏览器暂存不可用')}}
const brief=ref(take(draftKey))
const suggested=computed(()=>savedPlan?null:tutorialFor(suggestLesson(brief.value)))
watch(brief,v=>remember(draftKey,v))
let generation=0
async function read(path){
  if(!path)return
  const stamp=++generation
  err.value='';loading.value=true
  try{
    const {data}=await axios.get('/api/case/plan/interactive',{params:{case_path:path}})
    if(stamp!==generation)return
    if(data.plan.status==='invalid')throw Error(data.plan.detail)
    ctx.value=data
  }catch(e){if(stamp===generation)err.value=formatCaseRequestError(e)}
  finally{if(stamp===generation)loading.value=false}
}
watch(()=>props.path,read,{immediate:true})
function choose(t){
  if(locked.value)return
  selection.value=t
  name.value=t.id.replace(/-tutorial$/,'').replaceAll('-','_')+'_plan_'+crypto.randomUUID().slice(0,6)
  if(!brief.value||tutorialFor(take('ofw:starter'))?.brief===brief.value)brief.value=t.brief
  remember('ofw:starter',t.id)
}
const made=ref(null), planner=ref(null), discussion=ref(null), transfer=ref(null)
function prepare(record){
  transfer.value=record
  nextTick(()=>planner.value?.scrollTo(0,0))
}
const starting=ref(false)
async function preview(model,point){
  if(locked.value||starting.value||savedPlan||creation.pending.value)return
  const lesson=selection.value
  const proposed=model==='section'?airfoilPlan(tr):model==='blade'?rotorExamplePlan(tr):startingPlan(model,tr,point ? Number((point.inlet_flow_m3_s*60000).toFixed(2)) : undefined)
  const prompt=point ? proposed.title+' · '+point.id+' · '+point.speed_m_s.toFixed(3)+' m/s' : lesson?.brief||proposed.title
  if(brief.value.trim()&&brief.value!==prompt){
    err.value=tr('Keep the original brief. Open the example in a fresh Plan.','已保留原需求，请在新方案中打开示例。')
    return
  }
  err.value=''
  starting.value=true
  selection.value=null
  brief.value=prompt
  await nextTick()
  try{
    if(await discussion.value?.previewExample(proposed))planner.value?.scrollTo(0,0)
  }finally{starting.value=false}
}
const creation=useCaseCreation({api:axios,key:'ofw:project-creation:v1',
  storage:savedPlan?null:undefined,
  onCreated:async data=>{
  if(brief.value)try{
    localStorage.setItem('ofw:seed:'+data.path,JSON.stringify({brief:brief.value,expires:Date.now()+30*60*1000}))
  }catch{err.value=tr('Copy the brief into the new Plan. Draft storage is unavailable.','浏览器暂存不可用，请将需求复制到新方案。')}
  const url=new URL(location.origin)
  url.searchParams.set('project_case',data.path)
  url.searchParams.set('plan','guided')
  made.value={name:data.name||name.value,url:url.href}
  if(!props.path&&!err.value)location.assign(url.href)
  return true
}})
if(creation.pending.value){
  selection.value=tutorialFor(creation.pending.value.preset)
  name.value=creation.pending.value.name
}
const created=()=>creation.create(creationInput(name.value.trim(),selection.value.id))
function saved(data){ctx.value=data;emit('changed')}
const meshWorkflow=computed(()=>({geometry:{case_path:props.path},caseStatus:props.workflow.caseStatus}))
</script>
<template>
  <div class="plan-shell">
  <div ref="planner" class="planner" data-testid="project-planner">
    <header>
      <button :disabled="locked" data-testid="back-to-schematic" @click="emit('close')"><ArrowLeft :size="16"/>{{tr('Project','项目')}}</button>
      <strong>{{ gallery?(savedPlan?tr('Simulation plan','仿真方案'):tr('New simulation plan','新建仿真方案')):path.split('/').at(-1) }}</strong>
      <button v-if="gallery&&!transfer" class="push" :disabled="listing" data-testid="plan-library" @click="showLibrary"><History :size="15"/>{{tr('Confirmed plans','已确认方案')}}</button>
      <button :disabled="locked" :class="{push:!gallery}" v-if="path" @click="gallery=!gallery"><BookOpen :size="16"/>{{gallery?tr('Current plan','当前方案'):tr('Tutorials','教程')}}</button>
      <button v-if="!path" :disabled="locked" @click="emit('load')"><FolderOpen :size="16"/>{{tr('Load Case','加载算例')}}</button>
      <a v-if="!gallery" :href="planUrl(path)" target="_blank" rel="noopener"><ExternalLink :size="15"/>{{tr('Document','方案文档')}}</a>
    </header>
    <section class="library" v-if="gallery&&library">
      <span v-if="!library.length">{{tr('No confirmed plans yet','还没有已确认的方案')}}</span>
      <a v-for="row in library" :key="row.plan_id" :href="libraryUrl(row.plan_id)" target="_blank" rel="noopener">{{row.title}} · v{{row.version}} <ExternalLink :size="13"/></a>
    </section>
    <div v-if="err" role="alert">{{err}}</div>
    <section v-if="gallery&&transfer">
      <PlanToCase :record="transfer" @back="transfer=null" @busy="locked=$event"/>
    </section>
    <section v-if="gallery" v-show="!transfer" class="new">
      <h2 v-show="!focused">{{tr('What do you want to study?','你想研究什么？')}}</h2>
      <textarea v-show="!focused" v-model="brief" rows="2" maxlength="2000" :disabled="locked||creation.busy.value||!!creation.pending.value" :placeholder="tr('Describe the geometry and operating conditions.','描述几何和工况。')"/>
      <ProjectBrief ref="discussion" @prepare-case="prepare" v-if="(savedPlan||brief.trim())&&!selection&&!made" @focus-plan="focused=$event" @lock="locked=$event" :dock="dock" @brief="brief=$event" :brief="brief" :matched="!!suggested">
        <button class="primary" v-if="suggested" :disabled="locked" data-testid="suggest-lesson" @click="choose(suggested)">
          {{tr('Plan with','使用示例')}} · {{suggested.title}} <ArrowRight :size="15"/>
        </button>
      </ProjectBrief>
      <div v-else-if="made" class="row">
        <a class="primary" :href="made.url" target="_blank" rel="noopener">{{ tr('Open independent copy','打开独立副本') }} · {{made.name}}<ExternalLink :size="16"/></a>
        <button @click="made=null;selection=null">{{tr('More tutorials','其他教程')}}</button>
      </div>
      <div v-else-if="selection">
        <div class="row">
          <button v-if="!creation.pending.value" @click="selection=null" :disabled="creation.busy.value"><ArrowLeft :size="16"/>{{tr('Tutorials','教程')}}</button>
          <b>{{selection.title}}</b>
          <button @click="brief=selection.brief" :disabled="locked||creation.busy.value||!!creation.pending.value">{{tr('Use example','填入示例')}}</button>
        </div>
        <ProjectTutorials :active-id="selection.id"/>
        <button v-if="['channel','cooling','mixer'].includes(selection.model)&&!creation.pending.value&&(!brief.trim()||brief===selection.brief)" :disabled="locked||starting" data-testid="plan-before-case" @click="preview(selection.model)">
          <BookOpen :size="15"/>{{tr('Review parameters before creating','先核对方案参数')}} <ArrowRight :size="14"/>
        </button>
        <div class="row">
          <label>{{tr('New Case','新算例')}} <input data-testid="plan-copy-name" v-model="name" :disabled="locked||creation.busy.value||!!creation.pending.value" maxlength="64"/></label>
          <button class="primary" data-testid="create-plan-copy" @click="created" :disabled="creation.busy.value"><Plus :size="16"/>{{creation.pending.value?tr('Retry same request','重试原请求'):tr('Create a working copy','创建独立副本')}}</button>
          <button v-if="creation.pending.value" @click="creation.check()" :disabled="creation.busy.value">{{tr('Check request','查询创建状态')}}</button>
        </div>
        <p v-if="creation.error.value" role="alert">{{creation.error.value}}</p>
      </div>
      <template v-else>
        <div class="sample-links" data-testid="plan-examples">
          <span>{{tr('Interactive plans','交互方案')}}</span>
          <button data-testid="example-duct" :disabled="starting||locked" @click="preview('channel')">{{tr('Channel flow','通道流动')}}</button>
          <button data-testid="example-thermal" :disabled="starting||locked" @click="preview('cooling')">{{names.cooling}}</button>
          <button data-testid="example-section" :disabled="starting||locked" @click="preview('section')">{{names.section}}</button>
          <button data-testid="example-blade" :disabled="starting||locked" @click="preview('blade')">{{names.blade}}</button>
        </div>
        <ChannelBenchmarks :disabled="starting||locked" @preview="preview('channel',$event)"/>
        <ProjectTutorials @choose="choose"/>
      </template>
    </section>
    <div v-show="!gallery">
      <section v-if="loading">{{tr('Reading inputs…','正在读取输入…')}}</section>
      <template v-if="ctx">
        <ProjectTutorials v-if="activeId" :active-id="activeId"/>
        <section>
          <InteractiveDesign :key="path" guided :context="ctx" :locked="blocked" @editing="editing=$event" @saved="saved"/>
        </section>
        <details v-if="activeId===ventolaId" class="mesh">
          <summary><ArrowRight :size="15"/> {{tr('Regional mesh & checks','区域网格与检查')}}</summary>
          <VentolaMesh :workflow="meshWorkflow" :revision="ctx.case_revision" :blocked="editing||blocked" @mesh-published="read(path);emit('changed')" @environment="emit('environment')"/>
        </details>
      </template>
    </div>
  </div>
  <div ref="dock" class="plan-dock" v-show="gallery&&!transfer"></div>
  </div>
</template>
<style scoped>
.sample-links{display:flex;align-items:center;gap:8px;flex-wrap:wrap}.sample-links span{color:#40526e;font-weight:600;margin-right:4px}.sample-links button:hover{background:#eef5ff}
.plan-shell{flex:1;min-width:0;min-height:0;display:flex;flex-direction:column}
.plan-dock{flex:none;z-index:4;background:white;position:relative}
.library{display:flex;flex-direction:column;gap:6px}
.planner{flex:1;min-height:0;padding:15px clamp(10px,2vw,30px);overflow:auto;background:#f5f7fa;color:#1c304b;overflow-wrap:anywhere;font-size:14px}
.planner>*{max-width:1320px;margin:0 auto 12px}
header,.row,button,a,summary{display:flex;flex-wrap:wrap;align-items:center;gap:9px}
header{padding:0 0 3px}.push{margin-left:auto}
header strong{font-size:16px}
section:not(.project-lessons),.mesh{padding:18px;background:#fff;border:1px solid #dbe4ee;border-radius:8px;margin-top:10px}
.new{display:grid;grid-template-columns:minmax(0,1fr);gap:12px}
.new h2{font-size:18px;font-weight:600}
button,a,input,textarea{background:white;padding:7px 11px;border:1px solid #c8d5e7;color:#214c81;border-radius:6px;max-width:100%;font-size:14px}
input,textarea{color:#182d49}
.row{margin:8px 0 14px}
.primary{background:#225bd2;border-color:#225bd2;color:white}
summary,button{cursor:pointer}
button:disabled{opacity:.55}
summary{font-weight:600;color:#274771}
[role=alert]{color:#ab3924}
@media(max-width:700px){section:not(.project-lessons){padding:12px}.planner{padding:10px}}
@media(max-width:500px){
  header strong{order:4;width:100%;font-size:14px}
  header button,header a{padding:6px}
  .planner>*{margin-bottom:7px}
  section:not(.project-lessons),.mesh{padding:8px;margin-top:6px}
}
</style>
