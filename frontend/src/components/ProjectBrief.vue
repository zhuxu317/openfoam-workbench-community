<script setup>
import { computed, ref, watch, onBeforeUnmount, nextTick } from 'vue'
import axios from 'axios'
import { MessageCircle, Check, FileUp, ArrowRight, History, Box, SlidersHorizontal, Download, ShieldCheck, RotateCcw, ExternalLink, Pencil } from '@lucide/vue'
import { setupText as tr } from '../utils/guidedSetup'
import { briefRequest as send, clone, reviewKey, diffPlan, savedId, libraryUrl, progressState, progressLabel, clock } from '../lib/briefReview'
import { useBriefExchange } from '../lib/briefExchange'
import PlanProgress from './PlanProgress.vue'
import RotorStudio from './RotorStudio.vue'
import {useRotorPlan} from '../lib/useRotorPlan'
import {rotorCitation} from '../lib/sectionExample'
import {bladeAxes,groupTarget} from '../lib/rotorDesign'
import BriefProfile from './BriefProfile.vue'
import BriefActivity from './BriefActivity.vue'

const props=defineProps({brief:String,matched:Boolean,dock:Object})
const emit=defineEmits(['brief','lock','focus-plan','prepare-case'])
const workspace=ref(''), current=ref(null), pending=ref(null), error=ref(''), busy=ref(false), activity=ref(null), previewNav=ref(null), delta=ref(null)
const documentId=ref(savedId()||crypto.randomUUID()), head=ref(0), history=ref([]), showHistory=ref(false)
const reviewing=ref(null), showImport=ref(false), text=ref(''), editing=ref(false), note=ref('')
const preview=ref(false), proposalBrief=ref(''), ready=ref(false), previous=ref(null), lastRequest=ref(null)
const changing=ref(false), feedback=ref(''), frozenBrief=ref(''), confirmed=ref(false), focusNote=ref(null)
let generation=0, disposed=false
const {ask:dispatch,check,advance,disconnect,sharing,state,handoff,events,now,checking,checked,offline}=useBriefExchange(workspace,receive)
const plan=computed(()=>reviewing.value?.plan||pending.value||current.value)
const mismatch=computed(()=>!!pending.value&&proposalBrief.value!==props.brief)
const activeDiscussion=computed(()=>['sent','chat','waiting'].includes(state.value))
const timing=computed(()=>progressState(activityEvents.value,now.value))
const progress=computed(()=>{
  if(offline.value)return tr('Connection interrupted · draft retained','连接中断，草稿已保留')
  const last=timing.value?.last
  if(!last)return tr('Sharing draft…','正在共享草稿…')
  if(last.kind==='shared'&&state.value==='chat')return tr('Copy your request to Codex','请复制需求到 Codex')
  if(last.kind==='shared'&&state.value==='sent')return tr('Waiting for Codex · send the annotation','等待读取，请确认已发送批注')
  if(last.kind==='needs_input')return tr('Reply in Codex · ','请在 Codex 回复 · ')+last.message
  if(last.kind==='blocked')return tr('Blocked · ','需要处理 · ')+last.message
  if(timing.value.quiet)return tr('No update for ','未收到新进度 ')+clock(timing.value.since)
  return progressLabel(last,tr)
})
function jumpToActivity(){activity.value?.scrollIntoView({block:'start'})}
async function jumpToDelta(){
  if(viewer.value){rotor.select('review');await nextTick()}
  if(!delta.value)return
  delta.value.open=true
  delta.value.querySelector('summary')?.focus({preventScroll:true})
  delta.value.scrollIntoView({block:'start'})
}
function viewAttachment(){
  if(viewer.value)rotor.select('geometry')
  preview.value=true
  nextTick(()=>previewNav.value?.scrollIntoView({block:'start'}))
}
const canWrite=computed(()=>!blocked.value&&!busy.value&&!reviewing.value&&!pending.value&&!confirmed.value)
const conflict=computed(()=>!!history.value.length&&head.value!==history.value[0].version)
const invalid=computed(()=>!props.brief.trim()||plan.value?.parameters.some(p=>p.value!==null&&!Number.isFinite(p.value)||plan.value.section?.length===p.id&&!(p.value>0)))
function displayDelta(text){
  if(attachment.value&&String(text).startsWith(attachment.value.url+' · '))return text.slice(attachment.value.url.length+3)
  return text
}
const lastSaved=computed(()=>history.value.find(h=>h.version===head.value))
const groups=computed(()=>[
  ['geometry',tr('Geometry','几何')],['flow',tr('Operating conditions','工况')],
  ['material',tr('Properties','物性')],['other',tr('Parameters','其他参数')]
].map(([id,label])=>({id,label,rows:plan.value?.parameters.filter(p=>p.group===id)})).filter(g=>g.rows?.length))
const rows=computed(()=>[['boundaries',tr('Boundaries','边界')],['targets',tr('Quantities of interest','关注的工程量')]])
const changes=computed(()=>{
  const old=reviewing.value ? history.value.find(v=>v.version===reviewing.value.version-1) : pending.value ? null : lastSaved.value
  const prior=reviewing.value ? old?.plan : pending.value ? previous.value||current.value : old?.plan
  const result=diffPlan(prior,plan.value,tr)
  if(old && old.brief!==(reviewing.value?.brief??props.brief)) result.unshift({key:'brief',label:tr('Goal','研究需求'),from:old.brief,to:reviewing.value?.brief??props.brief})
  return result
})
const unchanged=computed(()=>lastSaved.value?.brief===props.brief&&!!plan.value&&!diffPlan(lastSaved.value?.plan,plan.value,tr).length&&!!lastSaved.value)
const changed=k=>changes.value.some(c=>c.key===k)
const versionLabel=computed(()=>reviewing.value ? 'v'+reviewing.value.version : confirmed.value&&!pending.value ? 'v'+head.value :
  pending.value ? tr('For review','待你确认') : tr('Draft','草稿'))
const attachment=computed(()=>{
  const approved=document.querySelectorAll('meta[name="workbench-plan-preview"]')
  for(const item of plan.value?.targets||[]){
    const token=item.detail.split(/\s/)[0]
    for(const m of approved){
      const url=new URL(m.content,location.origin)
      if(url.origin===location.origin&&url.href===token){
        const view=m.dataset.rotorView
        const viewer=item.id==='geometry_view'&&/^\/rotor37-live-[a-f0-9]{12}\.html$/.test(view)?view:null
        return {url:token,label:item.label,id:item.id,viewer}
      }
    }
  }
  return null
})
watch(()=>attachment.value?.url,()=>{preview.value=false})
const rotor=useRotorPlan(plan,attachment,reviewing,events,changes,preview,store)
const {viewer,trial,baseline,section,supported,modified,blocked,moving,tabs,rendered,controls,profile,activityEvents}=rotor
const merged=ref(null),nav=ref(null),toolsOpen=ref(false)
const candidates=ref({})
function saveCandidates(values){
  candidates.value[viewer.value]=values
  store()
}
function editNumber(p,e){
  p.value=e.target.value===''?null:e.target.valueAsNumber
  if(plan.value.section)rotor.reset()
  local()
}
const inDesign=computed(()=>viewer.value&&section.value==='design'&&!preview.value)
const inPreview=computed(()=>profile.value?!preview.value:inDesign.value)
const synced=computed(()=>profile.value||rendered.value)
const onReview=computed(()=>!viewer.value||section.value==='review'||!!reviewing.value)
const hideBrief=computed(()=>!!viewer.value&&section.value!=='goal')
watch(hideBrief,v=>emit('focus-plan',v))
const visibleGroups=computed(()=>{
  if(!viewer.value)return groups.value
  return groups.value.map(g=>({...g,rows:g.rows.filter(p=>{
    if(rotor.axes.has(p.id)&&supported.value)return false
    return (g.id==='geometry'?'geometry':'flow')===section.value||onReview.value
  })})).filter(g=>g.rows.length)
})
const visibleRows=computed(()=>rows.value.map(([key,title])=>({
  key,title,items:plan.value[key].filter(item=>!viewer.value||onReview.value||
    (key==='boundaries'?'flow':groupTarget(item.id))===section.value)
})).filter(row=>row.items.length))
function chooseSection(id){
  rotor.select(id)
  nextTick(()=>{
    if(id==='goal'){nav.value?.closest('.planner')?.scrollTo(0,0);return}
    const scroller=nav.value?.closest('.planner')
    if(scroller&&nav.value.getBoundingClientRect().top<scroller.getBoundingClientRect().top+6){
      scroller.scrollTop=id==='goal'?0:scroller.scrollTop+nav.value.getBoundingClientRect().top-scroller.getBoundingClientRect().top
    }
  })
}
function mergePreview(){
  if(!supported.value||busy.value||moving.value||!synced.value||!modified.value||reviewing.value||mismatch.value||conflict.value)return
  const next=rotor.adjusted()
  if(next.parameters.length>48){error.value=tr('Plan parameter limit reached.','方案参数已达上限。');return}
  const before=clone({current:current.value,pending:pending.value,confirmed:confirmed.value,previous:previous.value})
  current.value=next;pending.value=null
  local();merged.value=before;rotor.reset();store()
  feedback.value=tr('Merged into this draft only','仅合入本页草稿')
}
function revertPreview(){
  if(!merged.value||modified.value||moving.value||busy.value||reviewing.value)return
  const before=merged.value
  local()
  current.value=before.current;pending.value=before.pending;confirmed.value=before.confirmed;previous.value=before.previous
  rotor.reset();store()
}
function resetPreview(){rotor.reset();store()}
function store(){
  if(!workspace.value||!ready.value)return
  try{
    sessionStorage.setItem(reviewKey(workspace.value),JSON.stringify({
      current:current.value,pending:pending.value,brief:props.brief,proposalBrief:proposalBrief.value,
      documentId:documentId.value,head:head.value,confirmed:confirmed.value,lastRequest:lastRequest.value,
      previous:previous.value,note:note.value,blade:rotor.snapshot(),candidates:candidates.value
    }))
  }catch{error.value=tr('Tab storage unavailable. Export a copy.','本页暂存不可用，请导出备份。')}
}
async function loadHistory(){
  const data=await send('history',{workspace_id:workspace.value,plan_id:documentId.value})
  if(data.plan_id!==documentId.value)throw Error('Plan mismatch')
  history.value=data.versions
}
async function init(){
  try{
    const {data}=await axios.get('/api/codex-bridge/info',{timeout:6000})
    if(disposed||!data.project_drafts)return
    workspace.value=data.workspace_id
    let old
    try{old=JSON.parse(sessionStorage.getItem(reviewKey(workspace.value))||'null')}catch{error.value=tr('Unable to restore this tab','无法恢复本页暂存')}
    if(old){
      current.value=old.current;pending.value=old.pending
      head.value=old.head||0;confirmed.value=!!old.confirmed
      proposalBrief.value=old.proposalBrief||old.brief
      documentId.value=old.documentId||documentId.value
      previous.value=old.previous||null;note.value=old.note||''
      lastRequest.value=old.lastRequest||null
      candidates.value=old.candidates||{}
    }
    if(head.value||savedId()){
      await loadHistory()
      if(disposed)return
      const h=history.value[0]
      if(!old&&h){
        head.value=h.version;current.value=clone(h.plan);confirmed.value=true
        if(!props.brief)emit('brief',h.brief)
        await nextTick()
      }
      if(!h&&!old)error.value=tr('Plan unavailable in this workspace','当前工作区未找到该方案')
      if(lastSaved.value?.brief!==props.brief)confirmed.value=false
    }
    rotor.restore(old?.blade,pending.value)
    ready.value=true
  }catch{error.value=tr('Connection unavailable. Your local draft is retained.','连接不可用，已保留本页草稿。')}
}
if(savedId())emit('lock',true)
const initialized=init().finally(()=>{if(savedId()&&!disposed)emit('lock',false)})
onBeforeUnmount(()=>{disposed=true;generation++})
watch(()=>props.brief,()=>{
  if(!ready.value||changing.value)return
  merged.value=null
  disconnect();generation++;confirmed.value=false
  feedback.value='';lastRequest.value=null
  store()
},{flush:'sync'})
function local(){
  merged.value=null
  disconnect();generation++;confirmed.value=false;feedback.value='';lastRequest.value=null
  error.value='';store()
}
function receive(value,codex=true){
  if(codex&&!rotor.canReceive(value)){
    disconnect()
    trial.pause()
    error.value=tr('The proposal changed the geometry reference. Your preview is intact. Review the geometry before retrying.','回传方案的几何基准或变量已变化。已保留本页试调，请核对后重新讨论。')
    store()
    return
  }
  const priorKey=rotor.key.value
  merged.value=null
  pending.value=value
  rotor.proposal(priorKey,codex)
  proposalBrief.value=frozenBrief.value
  showImport.value=editing.value=false
  feedback.value=error.value=''
  lastRequest.value=null
  store()
}
function ask(event){
  if(busy.value||!ready.value||invalid.value||reviewing.value||blocked.value)return
  const update=editing.value ? note.value.trim() : ''
  if(editing.value&&!update)return
  const request=props.brief+(update?'\n'+tr('Requested change: ','本轮修改 · ')+update:'')
  if(request.length>2000){error.value=tr('Limit the request to 2,000 characters.','需求和修改意见合计不能超过 2000 字符。');return}
  generation++;error.value=feedback.value=''
  frozenBrief.value=props.brief
  const base=pending.value||current.value
  previous.value=base?clone(base):null
  merged.value=null
  dispatch(event,request,base,rotor.guide())
  editing.value=false;showImport.value=false
  store()
}
function revise(){
  editing.value=true
  nextTick(()=>focusNote.value?.focus())
}
function stop(){
  trial.discard()
  disconnect()
  feedback.value=tr('Stopped listening. Existing draft retained.','已停止接收，保留本页草稿。')
}
function continueChat(){
  frozenBrief.value=props.brief
  previous.value=current.value?clone(current.value):null
  note.value=''
  advance(props.brief,current.value,rotor.guide())
}
function accept(){
  if(blocked.value)return
  current.value=pending.value;pending.value=null
  confirmed.value=false;error.value=''
  rotor.reset()
  continueChat();store()
  feedback.value=tr('Editable draft · not confirmed','已采纳为可编辑草稿，尚未确认')
}
function decline(){
  if(modified.value||moving.value)return
  disconnect();previous.value=pending.value=lastRequest.value=null
  note.value=error.value=feedback.value=''
  rotor.reset();store()
}
async function confirm(){
  if(busy.value||invalid.value||mismatch.value||conflict.value||!ready.value||unchanged.value||!plan.value||reviewing.value||blocked.value)return
  merged.value=null
  const snapshot=clone(plan.value), brief=props.brief
  const request={workspace_id:workspace.value,plan_id:documentId.value,expected_version:head.value,
    request_id:lastRequest.value||crypto.randomUUID(),brief,plan:snapshot}
  lastRequest.value=request.request_id
  store()
  busy.value=true;emit('lock',true);error.value=''
  try{
    const saved=await send('confirm',request)
    if(disposed)return
    const record={version:saved.version,brief,plan:clone(snapshot),saved_at:Date.now()}
    history.value=[record,...history.value.filter(h=>h.version!==record.version)]
    head.value=saved.version;lastRequest.value=null
    current.value=snapshot;pending.value=null
    feedback.value='';confirmed.value=true;editing.value=false
    rotor.reset()
    continueChat();store()
    if(saved.latest!==saved.version)await loadHistory()
  }catch(e){
    if(e.response?.status===409){
      lastRequest.value=null
      await loadHistory().catch(()=>{error.value=tr('Version conflict. Reopen the version list.','版本冲突，请重新打开版本记录。')})
      showHistory.value=true
    }else error.value=tr('No confirmation received. Draft retained. Retry this version.','未收到保存确认，已保留草稿。可重试确认。')
  }finally{busy.value=false;emit('lock',false)}
}
async function historyList(){
  showHistory.value=!showHistory.value
  if(showHistory.value)try{await loadHistory()}catch{error.value=tr('Unable to load versions','无法读取版本记录')}
}
async function restore(record){
  if(pending.value||activeDiscussion.value||!confirmed.value)return
  disconnect();changing.value=true
  current.value=clone(record.plan);head.value=history.value[0].version
  emit('brief',record.brief)
  await nextTick()
  changing.value=false;reviewing.value=null;showHistory.value=false
  rotor.reset();local()
  feedback.value=tr('Copied into editable draft','已复制为可编辑草稿')
}
function fork(){
  merged.value=null
  disconnect();documentId.value=crypto.randomUUID()
  history.value=[];head.value=0;lastRequest.value=null;confirmed.value=false
  reviewing.value=null;showHistory.value=false;store()
}
async function previewExample(example){
  const brief=props.brief
  await initialized
  if(disposed||!ready.value||busy.value||props.brief!==brief)return false
  if(savedId()||plan.value||sharing.value||activeDiscussion.value||text.value||editing.value){
    error.value=tr('This tab already has a draft. Start the example in a fresh project tab.','本页已保留草稿，请在新项目标签页中打开示例。')
    return false
  }
  const raw=JSON.stringify(example)
  text.value=raw
  await validate()
  if(text.value===raw)text.value=''
  return !!pending.value
}
defineExpose({previewExample})
function prepareCase(){
  if(!confirmed.value||pending.value||!unchanged.value||reviewing.value||busy.value||conflict.value||blocked.value||!ready.value)return
  emit('prepare-case',{plan:clone(current.value),brief:props.brief,planId:documentId.value,version:head.value})
}
async function validate(){
  const stamp=generation, input=text.value
  busy.value=true;error.value=''
  try{
    const value=await send('validate',JSON.parse(input))
    if(stamp!==generation||pending.value||text.value!==input||disposed)return
    disconnect()
    previous.value=current.value?clone(current.value):null
    frozenBrief.value=props.brief
    receive(value,false);text.value=''
  }catch{error.value=tr('Invalid Plan JSON. Check units, IDs and section links.','方案格式有误，请核对单位、标识和剖面参数。')}
  finally{busy.value=false}
}
async function loadFile(event){
  const file=event.target.files[0]
  if(!file)return
  if(file.size>200000){error.value=tr('File exceeds 200 kB','文件超过 200 kB');return}
  text.value=await file.text()
}
function saveCopy(){
  const a=document.createElement('a')
  a.href=URL.createObjectURL(new Blob([JSON.stringify(plan.value,null,2)],{type:'application/json'}))
  a.download='simulation-plan.json';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1500)
}
</script>
<template>
  <div class="brief" :class="{focused:viewer}">
    <div class="actions controls" :class="{expanded:toolsOpen}">
      <button v-if="viewer&&!activeDiscussion" class="more" :aria-expanded="toolsOpen" @click="toolsOpen=!toolsOpen">{{tr('More','更多')}} ⋯</button>
      <slot v-if="ready&&!plan&&!activeDiscussion"/>
      <button v-if="!pending&&!reviewing&&!activeDiscussion" data-testid="ask-brief" :class="{primary:!matched&&!plan}" @click="ask" :disabled="!ready||invalid||busy||blocked">
        <MessageCircle :size="16"/>{{current?tr('Discuss this draft','继续讨论草稿'):tr('Plan with Codex','与 Codex 讨论')}}</button>
      <button v-if="sharing&&!activeDiscussion" @click="stop" :disabled="busy">{{tr('Stop sharing','停止共享')}}</button>
      <button v-if="head&&!activeDiscussion" data-testid="plan-versions" :aria-expanded="showHistory" @click="historyList" :disabled="busy||activeDiscussion"><History :size="15"/>{{tr('Versions','版本记录')}} · {{head}}</button>
      <button v-if="plan" @click="saveCopy" :disabled="invalid"><Download :size="15"/>{{tr('Export JSON','导出 JSON')}}</button>
      <button v-if="!pending&&!reviewing&&!activeDiscussion" data-testid="import-draft" @click="showImport=!showImport" :disabled="busy||blocked"><FileUp :size="15"/>{{tr('Import plan','导入方案')}}</button>
      <span v-if="!activeDiscussion&&state!=='review'&&state!=='expired'&&!offline" data-testid="draft-status" role="status">{{feedback}}</span>
    </div>
    <div v-if="activeDiscussion||offline||state==='expired'||state==='review'" ref="activity" class="activity">
    <BriefActivity :events="activityEvents" :now="now" :state="state" :checking="checking" :checked="checked" :offline="offline" @check="check"/>
    </div>
    <details v-if="handoff&&!['waiting','review'].includes(state)" class="handoff">
      <summary>{{tr('Copy request to the same chat','复制需求到同一对话')}}</summary>
      <textarea rows="4" readonly :value="handoff" @focus="$event.target.select()"/>
    </details>
    <div v-if="showImport&&!pending">
      <input type="file" accept=".json,application/json" @change="loadFile"/>
      <textarea v-model="text" data-testid="draft-json" rows="4" maxlength="200000" :placeholder="tr('Plan JSON','方案 JSON')"/>
      <button :disabled="!ready||!text||busy||blocked" data-testid="review-json" @click="validate">{{tr('Review import','预览导入')}}<ArrowRight :size="15"/></button>
    </div>
    <div v-if="error||invalid" role="alert">{{error||tr('Review the goal and numeric entries.','请检查需求和数值，剖面长度应为正数。')}}</div>
    <div v-if="mismatch" role="alert">{{tr('Goal changed. Discuss again or dismiss the old proposal.','需求已修改，请重新讨论或取消旧提案。')}}</div>
    <div v-if="conflict" class="actions warning" role="alert">
      {{tr('Newer version saved elsewhere. Your draft is intact.','其他页面已确认新版，当前草稿已保留。')}}
      <a :href="libraryUrl(documentId)" target="_blank" rel="noopener">{{tr('Open latest','打开最新版本')}}</a>
      <button @click="fork">{{tr('Keep as a separate draft','保留为独立草稿')}}</button>
    </div>
    <div class="history" v-if="showHistory">
      <div class="actions">
        <button v-for="v in history" :key="v.version" :data-testid="'version-'+v.version" :aria-pressed="reviewing?.version===v.version" :disabled="busy||sharing||modified||moving" @click="reviewing=v">
          v{{v.version}}　{{new Date(v.saved_at).toLocaleString()}}
        </button>
        <a :href="libraryUrl(documentId)" target="_blank" rel="noopener">{{tr('Open confirmed plan','打开已确认版')}} <ExternalLink :size="14"/></a>
      </div>
    </div>
    <article v-if="plan&&ready" data-testid="draft-plan">
      <header>
        <strong>{{plan.title}}</strong>
        <span>{{plan.dimension}}</span>
        <span :class="{saved:confirmed&&!pending&&!reviewing}" class="badge">{{versionLabel}}</span>
      </header>
      <div v-if="reviewing" class="history">{{reviewing.brief}}</div>
      <div ref="nav" v-if="viewer&&!reviewing" class="steps">
        <PlanProgress :tabs="tabs" :active="section" :count="plan.questions.length" @select="chooseSection"/>
      </div>
      <div v-if="viewer&&!supported" role="alert">{{tr('Reference geometry, units or limits differ. Check geometry before tuning.','基准几何、单位或变量范围不匹配，请在几何参数中核对。')}}</div>
      <div v-if="viewer&&!inDesign&&(modified||moving)&&activeDiscussion" class="actions">
        <button @click="chooseSection('design')">{{tr('Review blade preview','返回叶型试调')}}</button>
        <button :data-testid="profile?'section-reset':'blade-reset'" @click="resetPreview">{{tr('Discard preview','取消试调')}}</button>
      </div>
      <div v-if="changes.length&&onReview" class="diff" data-testid="draft-changes">
        <details ref="delta" :open="changes.length<4">
          <summary>{{reviewing||confirmed&&!pending?tr('Version changes','版本变化'):tr('Changes','本轮变化')}} · {{changes.length}}</summary>
          <div v-for="change in changes" :key="change.key+change.label">
            {{change.label}} · <del>{{displayDelta(change.from)}}</del> → <b>{{displayDelta(change.to)}}</b>
          </div>
        </details>
      </div>
      <div v-if="attachment&&(!viewer||section==='geometry'||reviewing)" ref="previewNav" class="actions preview-switch">
        <button :aria-pressed="!preview" @click="preview=false"><SlidersHorizontal :size="15"/>{{tr('Plan settings','方案参数')}}</button>
        <button data-testid="preview-geometry" :aria-pressed="preview" @click="viewAttachment"><Box :size="15"/>{{tr('3D preview','三维预览')}}</button>
        <a :href="attachment.url" target="_blank" rel="noopener noreferrer">{{tr('Open separately','单独打开')}} <ExternalLink :size="14"/></a>
      </div>
      <template v-if="preview&&attachment">
        <iframe :src="attachment.url" :title="attachment.label" sandbox="allow-scripts" referrerpolicy="no-referrer"/>
        <div class="caption">{{viewer?tr('Separate reference. Use Optimization to adjust the blade.','独立附件仅供对照，联动试调请到「优化设计」。'):tr('Attached preview. Parameter edits do not rebuild the model.','附件快照 · 修改参数不会重新生成几何')}}</div>
      </template>
      <template v-else>
      <RotorStudio v-if="inDesign&&supported&&!reviewing" :key="viewer" :viewer="viewer" :session="trial" :baseline="baseline"
        :locked="busy||!!reviewing||conflict||editing" :shared="sharing||state==='review'" :can-revert="!!merged" :candidates="candidates[viewer]" @save-candidates="saveCandidates"
        @ready="rendered=$event" @revert="revertPreview"/>
      <div v-if="viewer&&supported&&onReview" class="axis-summary">
        <span v-for="(a,i) in bladeAxes" :key="a.id">{{tr(a.en,a.zh)}} <b>{{baseline[i]}} {{a.unit}}</b></span>
      </div>
      <div class="layout" :class="{single:viewer&&(!visibleGroups.length||!visibleRows.length)}">
        <div v-if="!viewer||visibleGroups.length">
          <BriefProfile v-if="plan.section&&plan.parameters.find(p=>p.id===plan.section.length)?.value>0"
            :key="rotor.key.value" :plan="plan" :session="trial" :axes="controls" :reviewing="!!reviewing||!profile"
            :locked="busy||conflict||editing" :can-revert="!!merged&&!modified" @revert="revertPreview"/>
          <fieldset v-for="group in visibleGroups" :key="group.id">
            <legend>{{group.label}}</legend>
            <label v-for="p in group.rows" :key="p.id" :class="{change:changed('parameters.'+p.id)}">
              {{p.label}}
              <input type="number" :value="p.value" step="any" :readonly="!canWrite" :data-testid="'param-'+p.id"
                :aria-label="p.label" :placeholder="tr('TBD','待定')" @input="editNumber(p,$event)"/>
              <span>{{p.unit}}</span>
            </label>
          </fieldset>
        </div>
        <div>
          <fieldset v-for="{key:name,title,items} in visibleRows" :key="name">
            <legend>{{title}}</legend>
            <label v-for="item in items" :key="item.id" :class="{change:changed(name+'.'+item.id)}">
              {{item.label}}
              <button v-if="name==='targets'&&attachment?.id===item.id" class="note" @click="viewAttachment"><Box :size="15"/>{{tr('Inspect 3D geometry','查看三维几何')}}</button>
              <a v-else-if="name==='targets'&&viewer==='tp1337'&&item.id==='reconstruction_tp1337'" :href="item.detail" target="_blank" rel="noopener noreferrer" class="note">{{rotorCitation}} <ExternalLink :size="14"/></a>
              <textarea v-else class="note"  rows="2" v-model="item.detail" :aria-label="item.label" :readonly="!canWrite" maxlength="240" @input="local"/>
            </label>
          </fieldset>
          <aside v-if="onReview&&plan.questions.length"><b>{{tr('To verify','待核对')}} · {{plan.questions.length}}</b>
            <div v-for="(q,i) in plan.questions" :key="i">{{q}}</div>
          </aside>
          <div v-if="onReview" class="next"><b>{{tr('Next','下一步')}}</b> · {{plan.next_step}}</div>
        </div>
      </div>
      </template>
    </article>
    <Teleport v-if="dock" :to="dock">
      <div class="review-dock" data-testid="plan-actions" v-if="plan||activeDiscussion">
        <div class="composer" v-if="editing">
          <textarea ref="focusNote" v-model="note" rows="2" data-testid="request-change" :aria-label="tr('Change request','修改意见')" @input="store" maxlength="1200" :placeholder="tr('What should change?','希望改哪一项？例如，只增加三维几何预览，保留其他参数。')"/>
        </div>
        <div class="bar">
          <div v-if="activeDiscussion&&!reviewing" class="progress-summary">
            <button class="quiet" @click="jumpToActivity" :aria-label="tr('Show progress','查看进度')" :title="tr('Show progress','查看进度')" data-testid="show-progress">
              <History :size="15"/><span role="status">{{progress}}</span>
              <time v-if="timing">{{clock(timing.duration)}}</time>
            </button>
          </div>
          <span v-else class="scope" role="status">
            <template v-if="reviewing">{{tr('Read only','只读')}} · v{{reviewing.version}}</template>
            <template v-else-if="conflict">{{tr('Version conflict · draft retained','版本冲突 · 草稿已保留')}}</template>
            <template v-else-if="modified||moving"><button class="jump" @click="chooseSection('design')">{{profile?tr('Section preview · not merged','剖面试调 · 未合入'):tr('Blade preview · not merged','叶型试调 · 未合入')}}</button></template>
            <template v-else-if="confirmed&&!pending"><Check :size="16"/>{{tr('Confirmed','已确认')}} v{{head}} · {{tr('No Case created','未创建算例')}}</template>
            <template v-else>
              <button v-if="changes.length&&!editing" class="jump" @click="jumpToDelta">{{tr('Review changes','查看变化')}} · {{changes.length}}</button>
              <ShieldCheck v-else :size="16"/>{{tr('Plan only · no Case or run','只保存方案，不建例、不求解')}}
            </template>
          </span>
          <div class="actions bar-actions">
            <template v-if="reviewing">
              <button v-if="confirmed&&!pending&&!activeDiscussion&&reviewing.version!==head" @click="restore(reviewing)" data-testid="restore-version"><RotateCcw :size="15"/>{{tr('Restore as draft','恢复为草稿')}}</button>
              <button class="primary" @click="reviewing=null;showHistory=false">{{tr('Back to current','返回当前方案')}}</button>
            </template>
            <template v-else-if="editing">
              <button @click="editing=false">{{tr('Back','返回核对')}}</button>
              <button class="primary" data-testid="send-change" @click="ask" :disabled="!note.trim()||!ready||invalid||blocked">{{tr('Discuss with Codex','发送给 Codex')}}</button>
            </template>
            <template v-else-if="activeDiscussion">
              <button @click="stop">{{tr('Stop receiving','停止接收')}}</button>
              <button @click="check" :disabled="!sharing||checking">{{tr('Check connection','检查连接')}}</button>
            </template>
            <template v-else-if="modified||moving">
              <button :data-testid="profile?'section-reset':'blade-reset'" @click="resetPreview">{{tr('Discard preview','取消试调')}}</button>
              <button class="primary" v-if="!inPreview" @click="chooseSection('design')">{{tr('Review changes','查看试调')}}</button>
              <button v-else :data-testid="profile?'section-merge':'blade-merge'" class="primary" @click="mergePreview" :disabled="!supported||!synced||busy||moving||!modified||mismatch||conflict">{{pending?tr('Merge proposal and edits','合并提案与试调'):tr('Apply to draft','合入草稿')}}</button>
            </template>
            <template v-else-if="confirmed&&!pending">
              <button @click="local" data-testid="edit-version"><Pencil :size="15"/>{{tr('Edit a copy','继续编辑')}}</button>
              <button @click="revise()">{{tr('Refine with Codex','继续完善方案')}}</button>
              <button data-testid="prepare-confirmed-plan" class="primary" :disabled="busy||!ready||conflict||blocked||!unchanged" @click="prepareCase">{{tr('Prepare Case','准备算例')}}<ArrowRight :size="15"/></button>
            </template>
            <template v-else>
              <button v-if="pending" class="quiet" data-testid="dismiss-brief" @click="decline" :disabled="busy">{{tr('Dismiss','取消本轮')}}</button>
              <button v-if="pending" data-testid="adopt-brief" @click="accept" :disabled="busy||mismatch||blocked">{{tr('Edit draft','采纳为草稿')}}</button>
              <button data-testid="revise-brief" :disabled="busy||invalid" @click="revise()">{{tr('Request changes','请修改')}}</button>
              <button v-if="!onReview" class="primary" data-testid="open-plan-review" @click="chooseSection('review')">{{tr('Review plan','核对方案')}}</button>
              <button v-else data-testid="confirm-brief" class="primary" @click="confirm" :disabled="busy||invalid||mismatch||conflict||!ready||unchanged||blocked"><Check :size="16"/>{{busy?tr('Saving…','正在保存…'):tr('Confirm plan','确认方案')+' v'+(head+1)}}</button>
            </template>
          </div>
        </div>
      </div>
    </Teleport>
  </div>
</template>
<style scoped>
.focused{gap:6px}
.more{display:none}
.focused .layout .note:read-only{cursor:text}
@container (max-width:680px){
 .focused .controls .more{order:2;display:flex}
 .focused .controls:not(.expanded)>button:not(.more,[data-testid=ask-brief],[data-testid=plan-versions]){display:none}
 .focused .controls button{font-size:12px;padding:5px}
 .focused .controls{gap:5px}
 .focused header{gap:5px;flex-wrap:nowrap}
 .focused header strong{flex:1;min-width:0;font-size:14px;white-space:nowrap;text-overflow:ellipsis;overflow:hidden}
 .focused header span{font-size:12px;flex:none}
}
.focused header{padding:7px 0}
.focused .steps{position:sticky;top:-16px;z-index:3}
.focused .layout.single{display:block}
.focused .axis-summary{display:flex;gap:8px 22px;flex-wrap:wrap;background:#f2f6fa;padding:9px;margin-block:9px;font-size:13px}
.focused .axis-summary b{white-space:nowrap}
.focused .layout textarea{max-height:240px}
.focused .layout label{font-size:13px}
.focused .layout fieldset{margin:11px 0}
.focused .layout legend{font-size:14px}
@media(max-width:700px){.focused .steps{top:-10px}}
.brief,.review-dock{min-width:0;container-type:inline-size;overflow-wrap:anywhere;color:#213652;font-size:14px;line-height:1.5}
.brief{display:grid;grid-template-columns:minmax(0,1fr);gap:12px}
.actions,.bar,button,header,a,.scope{display:flex;align-items:center;gap:7px}
.actions,.bar,header{flex-wrap:wrap}
.controls:empty{display:none}
button,input,textarea{font:inherit;padding:6px 10px;color:#244371;background:white;border:1px solid #c7d4e5;border-radius:6px;min-width:0;max-width:100%}
button{cursor:pointer;justify-content:center;min-height:34px}
button:not(:disabled):hover,button[aria-pressed=true],button[aria-expanded=true]{background:#edf4ff;border-color:#91b4f4;color:#1249ab}
button.primary{background:#235bdc;border-color:#235bdc;color:white;font-weight:600}
button.primary:not(:disabled):hover{background:#174bb9;color:white}
button.quiet{border-color:transparent;color:#50627e}
button:disabled{opacity:.5;cursor:not-allowed}
button:focus-visible,summary:focus-visible,textarea:focus-visible,input:focus-visible,a:focus-visible{outline:2px solid #1967da;outline-offset:2px}
svg{flex:none}
a,summary{color:#24559f;cursor:pointer}
a{font-size:13px;display:inline-flex}
a:hover{text-decoration:underline}
textarea,input{width:100%;color:#102845}
textarea{resize:vertical;field-sizing:content;min-height:52px;max-height:190px}
input:read-only,textarea:read-only{background:#f3f5f8;border-color:transparent;color:#304258}
.handoff textarea{margin-top:6px;font:12px/1.5 ui-monospace,monospace}
[role=alert],aside{background:#fff7e7;color:#7e4905;padding:9px 12px;border-radius:5px}
aside div{margin-top:5px}
.history,.diff{background:#f2f6fc;padding:10px 12px;border-radius:5px}
.diff details div{margin-top:4px;font-size:13px}
.diff b{color:#1556a4;font-weight:500}
del{color:#64748b}
header{padding:10px 0;border-top:1px solid #dce4ed;gap:10px}
header strong{font-size:17px;font-weight:600;letter-spacing:-.01em}
header span,.caption{font-size:13px;color:#516783}
.badge{color:#1e50a5;background:#edf4ff;border-radius:5px;padding:2px 7px}
.badge.saved{background:#e7f7f1;color:#08694d}
.layout{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);column-gap:26px}
.layout>div{min-width:0}
fieldset{min-width:0;padding:0;border:none;margin:14px 0}
legend{font-size:15px;font-weight:600;padding:0 0 6px;width:100%;border-bottom:1px solid #dce4ed}
label{display:grid;grid-template-columns:minmax(0,1.15fr) minmax(85px,1fr) minmax(48px,.48fr);align-items:center;gap:8px;line-height:1.45;padding:5px 3px}
label span{color:#506580;font-size:13px}
label input{font-variant-numeric:tabular-nums;padding:5px 8px}
.change{background:#eef5ff;box-shadow:inset 3px 0 #4f83d6;padding-left:9px}
.note{grid-column:2/-1}
.layout>div:last-child label{grid-template-columns:minmax(0,1fr) minmax(0,2.1fr)}
.next,.caption{margin-top:10px}
.preview-switch{margin:12px 0 0}
.jump{color:#1a54b0;background:#eef5ff;border:none;font-size:13px;padding:4px 8px;min-height:27px;flex-shrink:0}
.activity,.preview-switch,.diff details{scroll-margin-block-start:8px}
.progress-summary{flex:1 1 230px;min-width:0}
.progress-summary button{justify-content:flex-start;color:#1f519d;text-align:left;font-size:13px;padding:2px 5px}
.progress-summary time{font-variant-numeric:tabular-nums;color:#536988;font-size:12px}
.progress-summary span{overflow-wrap:anywhere;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
iframe{border:1px solid #cbd8e9;border-radius:6px;margin-top:10px;width:100%;height:clamp(320px,calc(100dvh - 182px),850px);background:#f5f7fa}
.review-dock{padding:10px clamp(10px,2vw,30px) max(10px,env(safe-area-inset-bottom));border-top:1px solid #bccce0;background:white;max-height:48dvh;overflow:auto}
.bar,.composer{max-width:1320px;margin:auto}
.bar{justify-content:space-between;gap:8px 20px}
.composer textarea{margin-bottom:6px;max-height:14vh;display:block}
.scope{font-size:13px;color:#455d7c;flex:1 1 210px;min-width:0}
.scope svg{color:#098364}
.bar-actions{margin-left:auto;justify-content:flex-end}
@container (max-width:800px){
  .layout{grid-template-columns:minmax(0,1fr)}
  .bar{gap:5px}
  .scope{flex-basis:100%;font-size:12px}
  .bar-actions{gap:5px}
  .bar-actions button{font-size:13px;padding:5px 9px}
}
@container (max-width:460px){
  .layout>div:last-child label{display:block}
  .note{margin-top:4px;width:100%}
  .bar-actions{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));width:100%}
  .bar-actions button:only-child{grid-column:1/-1}
  header strong{width:100%}
}
</style>
