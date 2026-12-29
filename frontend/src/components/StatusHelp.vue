<script setup>
import { uiText, catalogLabel, formatDate } from '../i18n/index.js'
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import axios from 'axios'
import { Check, RefreshCw, TriangleAlert, OctagonX, Minus, Hourglass, X } from '@lucide/vue'
import { statusHelpTarget } from '../utils/treeNavigationModel.js'

const props=defineProps({status:{type:Object,required:true},section:String,label:String,session:Object,
  availability:{type:Object,default:null},draftToken:{type:String,default:''}})
const emit=defineEmits(['review','inspect','reference'])
const trigger=ref(null),panel=ref(null),hover=ref(false),opened=ref(false),advice=ref(null),busy=ref(false),error=ref('')
const position=ref({}),id='status-help-'+crypto.randomUUID()
const icons={complete:Check,stale:RefreshCw,conflict:OctagonX,warning:TriangleAlert,review:Minus,running:Hourglass}
const path=computed(()=>props.session?.identity.casePath || '')
const revision=computed(()=>props.session?.saved?.revision || '')
const target=computed(()=>statusHelpTarget(props.section,props.label,props.status,props.availability,
  props.session?.draft?.workflowKeys || [],props.session?.draft?.dirty?props.draftToken:''))
const summary=computed(()=>props.availability ? (props.availability.reasonKey ? uiText(props.availability.reasonKey) : props.availability.reason) || uiText('mesh.readyHelp') : props.status.summary || props.status.detail)
const heading=computed(()=>props.availability ? uiText(props.availability.busy?'mesh.progressHeading':props.availability.disabled?'mesh.unavailableHeading':'mesh.availableHeading'):`${props.label} · ${catalogLabel('common', props.status.key, props.status.label)}`)
const canAsk=computed(()=>props.session?.saved?.case_id && props.session.saved.case_path===path.value)
const observationChanged=computed(()=>advice.value?.assessment && (advice.value.status==='stale'
  || advice.value.base_revision!==revision.value || JSON.stringify(advice.value.observation)!==JSON.stringify(target.value.details)))
let timer,generation=0
function place() {
  const rect=trigger.value?.getBoundingClientRect();if(!rect)return
  const width=Math.min(340,window.innerWidth-16),height=opened.value?(panel.value?.offsetHeight || 300):70
  position.value={position:'fixed',width:width+'px',left:Math.max(8,Math.min(rect.right-width,window.innerWidth-width-8))+'px',
    top:Math.max(8,rect.bottom+height+10>window.innerHeight?rect.top-height-6:rect.bottom+6)+'px'}
}
function show() {clearTimeout(timer);if(!opened.value){place();hover.value=true}}
function hide() {clearTimeout(timer);timer=setTimeout(()=>{hover.value=false},120)}
async function refresh() {
  const stamp=++generation,casePath=path.value,key=target.value.id
  if(!casePath)return
  busy.value=true;error.value=''
  try {
    const {data}=await axios.get('/api/case/status-assessment',{params:{case_path:casePath,target_id:key}})
    if(stamp===generation)advice.value=data
  }catch(failure){if(stamp===generation)error.value='Advice is unavailable. Existing settings and action guards are unchanged.'}
  finally{if(stamp===generation){busy.value=false;await nextTick();place()}}
}
function open() {
  if(props.availability && !props.availability.disabled)return
  hover.value=false;opened.value=true;place();void refresh()
  void nextTick(()=>{place();panel.value?.focus()})
}
function close(restore=false) {generation++;busy.value=false;opened.value=false;hover.value=false;if(restore){trigger.value?.focus();hover.value=false}}
function key(event) {if(props.availability && !props.availability.disabled)return;if(['Enter',' '].includes(event.key)){event.preventDefault();event.stopPropagation();open()}}
function outside(event) {if(!trigger.value?.contains(event.target) && !panel.value?.contains(event.target))close()}
function moved(event) {
  if ((!opened.value && !hover.value) || panel.value?.contains(event.target)) return
  if (hover.value && trigger.value?.matches(':hover')) return place()
  close()
}
function escape(event) {if(event.key==='Escape' && (opened.value || hover.value)){event.stopPropagation();close(true)}}
function ask(event) {emit('reference',{casePath:path.value,sourceElement:event.currentTarget,reference:target.value})}
watch([path,()=>props.session?.identity.caseId],()=>{close();advice.value=null;error.value='';hover.value=false})
watch(()=>JSON.stringify([revision.value,target.value.details]),()=>{generation++;busy.value=false})
onMounted(()=>{document.addEventListener('pointerdown',outside,true);document.addEventListener('keydown',escape);window.addEventListener('resize',place);window.addEventListener('scroll',moved,true)})
onBeforeUnmount(()=>{generation++;clearTimeout(timer);document.removeEventListener('pointerdown',outside,true);document.removeEventListener('keydown',escape);window.removeEventListener('resize',place);window.removeEventListener('scroll',moved,true)})
</script>

<template>
  <span ref="trigger" title="" :class="availability?'status-action-help':'tree-status-help'" :role="!availability || availability.disabled?'button':undefined"
    :tabindex="!availability || availability.disabled?0:undefined" :aria-label="availability?'Why Generate mesh is unavailable':uiText('project.statusNamed', {name:label,status:catalogLabel('common', status.key, status.label)})"
    :aria-describedby="hover?id:undefined" :aria-expanded="opened" aria-haspopup="dialog"
    @mouseenter="show" @mouseleave="hide" @focusin="show" @focusout="hide" @pointerdown.stop @click.stop="open" @dblclick.stop @keydown="key">
    <slot v-if="availability" />
    <span v-else :class="['tree-status',`tree-status--${status.key}`]" :data-tree-status="status.key" aria-hidden="true"><component :is="icons[status.key] || Minus" :size="15" /></span>
  </span>
  <Teleport to="body">
    <div v-if="hover && !opened" :id="id" class="status-tooltip" role="tooltip" :style="position" @mouseenter="show" @mouseleave="hide"><strong>{{ heading }}</strong><span>{{ summary }}</span></div>
    <section v-if="opened" :id="id" ref="panel" class="status-help-panel" role="dialog" :aria-label="uiText('project.statusDetails', {name:label})" tabindex="-1" :style="position" @keydown.esc.stop.prevent="close(true)">
      <header><strong>{{ heading }}</strong><button type="button" :aria-label="uiText('project.closeStatus')" @click="close(true)"><X :size="15" /></button></header>
      <p>{{ summary }}</p>
      <ul v-if="status.issues?.length && !availability"><li v-for="issue in status.issues.filter(row=>row.summary!==summary).slice(0,3)" :key="issue.summary">{{ issue.summary }}</li></ul>
      <p class="status-scope">{{ availability?'Action prerequisites.':'Module observations.' }} Native validation remains separate.</p>
      <div class="status-help-actions"><button type="button" @click="emit('review');close()">Review settings</button><button type="button" @click="emit('inspect');close()">View evidence</button><button type="button" :disabled="!canAsk" @click="ask">Ask Codex</button></div>
      <div class="status-advice"><header><strong>Codex advice</strong><button type="button" :disabled="busy" @click="refresh">Refresh advice</button></header>
        <p v-if="busy" role="status">Loading saved advice…</p>
        <p v-else-if="error" role="status">{{ error }}</p>
        <template v-else-if="advice?.assessment">
          <p v-if="observationChanged" class="status-advice-stale" role="status">Inputs or context changed. This advice is out of date; ask again.</p>
          <p>{{ advice.assessment.summary }}</p>
          <p v-if="advice.draft_dirty" class="status-scope">Includes unverified browser observations. Unsaved source text is outside this saved-input assessment.</p>
          <details @toggle="place"><summary>Evidence and next steps</summary><ul><li v-for="(finding,index) in advice.assessment.findings" :key="index"><strong>{{ finding.summary }}</strong><p>{{ finding.next_step }}</p><code v-for="source in finding.sources" :key="source">{{ source }}</code></li></ul><p v-for="limit in advice.assessment.limitations" :key="limit">{{ limit }}</p></details>
          <small>Saved assessment · {{ formatDate(advice.at*1000) }} · {{ advice.base_revision.slice(0,8) }} · Advice does not change execution permissions.</small>
        </template>
        <p v-else>No saved analysis. Ask Codex to review this exact context, then refresh here.</p>
        <p v-if="!canAsk">Waiting for the saved Case identity.</p>
      </div>
    </section>
  </Teleport>
</template>

<style>
.tree-status-help{display:inline-flex;align-items:center;justify-content:center;margin-left:auto;min-width:24px;min-height:24px;border-radius:3px;cursor:help;flex:none}.tree-status-help .tree-status{margin:0}.tree-status-help:focus-visible,.status-action-help:focus-visible{outline:2px solid #2563eb;outline-offset:1px}.tree-status-help:hover{background:#e2e8f0}.status-action-help{display:inline-flex;align-items:center;border-radius:3px;flex:none}.status-action-help:has(button:disabled) button{pointer-events:none}
.status-tooltip,.status-help-panel{z-index:120;background:#fff;color:#203149;border:1px solid #cbd5e1;border-radius:5px;box-shadow:0 5px 22px #142b4724;font:12px/1.5 ui-sans-serif,system-ui,sans-serif;box-sizing:border-box;text-align:left;overflow-wrap:anywhere}.status-tooltip{padding:9px 11px;pointer-events:auto}.status-tooltip strong,.status-tooltip span{display:block}.status-tooltip strong{font-weight:600}.status-tooltip span{color:#526178;margin-top:2px;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}.status-help-panel{padding:12px;max-height:calc(100dvh - 16px);overflow:auto}.status-help-panel header{display:flex;align-items:center;justify-content:space-between;gap:8px}.status-help-panel strong{font-weight:600}.status-help-panel p{margin:8px 0}.status-help-panel button{font:inherit;border:1px solid #ccd6e2;border-radius:3px;background:#fff;color:#2858a4;padding:4px 7px;cursor:pointer}.status-help-panel button:disabled{color:#8290a4;cursor:default}.status-help-panel button:focus-visible{outline:2px solid #2563eb;outline-offset:1px}.status-help-panel ul{list-style:disc;padding-left:17px;margin:8px 0}.status-scope,.status-help-panel small{font-size:11px;color:#64748b}.status-help-actions{display:flex;flex-wrap:wrap;gap:6px;margin:10px 0}.status-advice{padding-top:10px;border-top:1px solid #e2e8f0}.status-advice code{display:block;font-size:11px}.status-advice-stale{padding:6px;background:#fff8e9;color:#875b13}.status-advice details{margin:8px 0}.status-advice summary{cursor:pointer}
</style>
