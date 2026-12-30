<script setup>
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import axios from 'axios'
import { Grid3x3, Play, Square, Download, ChartLine } from '@lucide/vue'
import { formatCount } from '../i18n/index.js'
import { setupText as tr } from '../utils/guidedSetup.js'
import { channelId, rotorId, ventolaId } from '../lib/projectIntent.js'
import { trialSummary } from '../lib/projectTrialReport.js'
import { samePlan } from '../lib/planDesign.js'
import SectionHelp from './SectionHelp.vue'

const props = defineProps({ context: { type: Object, required: true }, disabled: Boolean, activeOnly: Boolean, compact:Boolean, capture:Function })
const emit = defineEmits(['field','complete','results'])
const template = computed(() => props.context.observed.template)
const channel = computed(() => template.value === channelId)
const rotor = computed(() => template.value === rotorId)
const identity = computed(() => {
  const c = props.context
  return { case_path: c.case_path, case_revision: c.case_revision, plan_revision: c.plan.revision,
    shared_revision: c.shared.revision }
})
const status = ref(null), pending = ref(''), busy = ref(false), error = ref('')
const state = computed(() => status.value?.state)
const mesh = computed(() => status.value?.mesh?.mesh_ok ? status.value.mesh : null)
const result = computed(() => trialSummary(props.context,status.value,tr))
const verified = computed(()=>!!result.value&&!props.activeOnly&&!props.disabled&&!error.value)
watch(verified, ready=>emit('complete',ready))
const exporting=ref(false), exportIssue=ref(''), includeImage=ref(true)
const expanded=computed(()=>verified.value&&!props.compact)

const action = computed(() => {
  if (!status.value?.available || !status.value.ticket || error.value) return ''
  if (state.value === 'running') return status.value.stopping ? '' : 'cancel'
  if (state.value === 'mesh_ready' && mesh.value) return 'solve'
  return ['ready', 'failed', 'cancelled'].includes(state.value) ? 'mesh' : ''
})
const actionLabel = computed(() => {
  if (action.value === 'cancel') return tr('Stop trial', '停止试算')
  if (action.value === 'solve') return channel.value ? tr('Run 8 steps', '试算 8 步') : rotor.value ? tr('Run 0.05 s', '试算 0.05 s') : tr('Run 10 iterations', '试算 10 次迭代')
  return state.value === 'ready' ? tr('Generate trial mesh', '生成试算网格') : tr('Retry in a new copy', '在新副本中重试')
})
const question = computed(() => {
  if (pending.value === 'mesh') return tr('Generate and check the mesh in a fresh local copy?', '在新的本机副本中生成并检查网格？')
  if (pending.value === 'cancel') return tr('Stop this trial? A retry will use a new copy.', '停止这次试算？重试时会使用新的副本。')
  if (channel.value) return tr('Run eight pimpleFoam steps in the v2306 copy? The v2206 profile stays unchanged.', '在 v2306 副本中用 pimpleFoam 试算 8 步？原 v2206 配置保持不变。')
  return rotor.value ? tr('Run pimpleFoam for 0.05 s in the checked copy?', '在已检查的副本中用 pimpleFoam 运行 0.05 s？')
    : tr('Run 10 iterations of chtMultiRegionSimpleFoam in the checked copy?', '在已检查的副本中用 chtMultiRegionSimpleFoam 迭代 10 次？')
})
const stateLabel = computed(() => ({
  ready: tr('Ready', '待划网'),
  running: status.value?.stopping ? tr('Stopping…', '正在停止…') : status.value?.current || tr('Running', '运行中'),
  mesh_ready: tr('Mesh checked', '网格已检查'),
  complete: tr('Short run complete', '短试算完成'),
  cancelled: tr('Stopped', '已停止'),
  failed: tr('Trial failed', '试算失败'),
}[state.value]))
const cursor = ref(0)
const trace = computed(() => result.value?.trace)
watch(trace, value => { cursor.value = value?.last ?? 0 }, { flush: 'sync' })
const sample = computed(() => trace.value?.rows[cursor.value])
const readout = computed(() => {
  const {labels,position,reading}=trace.value
  return [position(sample.value[0]), ...labels.map((name,i) => name+' '+reading(sample.value[i+1]))].join(', ')
})

let download
async function exportReport(){
  if(!verified.value||exporting.value)return
  const snapshot=result.value, page=identity.value, old=status.value
  const controller=new AbortController()
  download=controller
  exporting.value=true
  exportIssue.value=''
  try{
    const [{data},{trialReportHtml}]=await Promise.all([
      axios.post('/api/case/plan/trial',{...page,action:'status'},{
        signal:controller.signal,headers:{'X-Workbench-UI':'1'},timeout:15000
      }),import('../lib/trialReportHtml.js')
    ])
    // Reconfirm the exact run before taking a snapshot, even when polling has stopped.
    if(controller.signal.aborted)return
    if(!verified.value||!trialSummary(props.context,data,tr)||data.ticket!==old.ticket||data.run_id!==snapshot.run||
      !samePlan(data.solve,old.solve)||!samePlan(data.mesh,old.mesh)||data.has_surface!==old.has_surface){
      error.value=tr('Trial evidence changed. Check the current run.','试算记录已变化，请核对最新数据。')
      return
    }
    const png=includeImage.value&&props.capture?await props.capture(data.run_id,data.ticket):''
    if(controller.signal.aborted||!verified.value||result.value!==snapshot)return
    const a=document.createElement('a')
    const content=trialReportHtml(snapshot,tr,png)
    a.href=URL.createObjectURL(new Blob([content],{type:'text/html;charset=utf-8'}))
    a.download='Workbench-'+snapshot.kind+'-'+String(snapshot.run).replace(/[^A-Za-z0-9_-]/g,'').slice(0,12)+'.html'
    a.click()
    setTimeout(()=>URL.revokeObjectURL(a.href),30000)
  }catch(e){
    if(controller.signal.aborted)return
    if(e.response?.status===409)
      error.value=tr('Inputs changed. Reopen the Plan to check this trial.','输入已变化，请重开方案核对试算。')
    else exportIssue.value=tr('Export stopped. Verify the trial and the selected field view.','未导出报告，请核对试算状态和所选场视图。')
  }finally{
    if(!controller.signal.aborted)exporting.value=false
  }
}

function pickSample(event) {
  const { left, width } = event.currentTarget.getBoundingClientRect()
  const t = Math.min(1, Math.max(0, (event.clientX - left) / width))
  cursor.value = Math.round(t * trace.value.last)
}
function dragSample(event) {
  event.currentTarget.setPointerCapture(event.pointerId)
  pickSample(event)
}

let timer, active
function clearRequests() {
  download?.abort()
  exporting.value=false
  exportIssue.value=''
  clearTimeout(timer)
  active?.abort()
}
async function request(name = 'status') {
  if (name !== 'status' && ((name!=='cancel' && (props.disabled || props.activeOnly)) || busy.value || name !== action.value || name !== pending.value)) return
  clearRequests()
  const controller = new AbortController()
  active = controller
  const body = { ...identity.value, action: name }
  if (name !== 'status') {
    Object.assign(body, { ticket: status.value.ticket, confirm: true })
    pending.value = ''
  }
  busy.value = true
  try {
    const { data } = await axios.post('/api/case/plan/trial', body, {
      headers: { 'X-Workbench-UI': '1' }, signal: controller.signal, timeout: 30000,
    })
    if (controller.signal.aborted) return
    if (status.value?.ticket !== data.ticket || status.value?.run_id !== data.run_id) pending.value = ''
    error.value = ''
    status.value = data
    if (verified.value && !channel.value && data.has_surface) {
      emit('field',{...identity.value,ticket:data.ticket,run_id:data.run_id})
    }
    if (pending.value !== action.value) pending.value = ''
    if (data.available && data.state === 'running') timer = setTimeout(request, 2000)
  } catch (e) {
    if (controller.signal.aborted) return
    const detail = e.response?.data?.detail
    error.value = (typeof detail === 'string' ? detail : detail?.message) ||
      tr('Could not verify the local trial. Check its status before retrying.', '暂时无法核实试算，请刷新状态后再试。')
    pending.value = ''
  } finally {
    if (!controller.signal.aborted) busy.value = false
  }
}
watch([identity, template, () => props.activeOnly], () => {
  clearRequests()
  pending.value = error.value = ''
  status.value = null
  if ([ventolaId, rotorId, channelId].includes(template.value)) request()
}, { immediate: true })
watch(() => props.disabled, () => { pending.value = '' })
onBeforeUnmount(clearRequests)
</script>

<template>
  <section v-if="activeOnly ? state==='running' : status?.available || status?.reason || error" class="trial" data-testid="project-trial" @keydown.esc="pending = ''">
    <header>
      <strong>{{ tr('Local trial', '本机试算') }}</strong>
      <SectionHelp :label="tr('Local trial', '本机试算')"
        :summary="tr('This local acceptance runner uses an isolated copy. It never replaces the Case mesh or results.', '本机验收环境只在独立副本中试算，不会替换算例网格或结果。')"
        :details="status?.run_id ? [status.run_id] : []"/>
      <span v-if="status?.available && !error" role="status">{{ stateLabel }}</span>
    </header>
    <p v-if="status?.prior_inputs || activeOnly">{{tr('Running on previously confirmed inputs.','正在使用先前已确认的输入试算。')}}</p>
    <template v-if="error">
      <p role="alert">{{ error }}</p>
      <button type="button" :disabled="busy" data-testid="trial-refresh" @click="request()">{{ tr('Refresh status', '刷新状态') }}</button>
    </template>
    <p v-else-if="!status.available">{{ status.reason }}</p>
    <template v-else>
      <p v-if="channel&&!result">{{tr('Independent v2306 test copy · v2206 settings preserved','独立 v2306 试算副本 · 保留 v2206 配置')}}</p>
      <div v-if="verified && compact" class="recap">
        <span>{{result.metrics[0].label}}</span><b>{{result.metrics[0].value}}</b>
        <button class="primary" type="button" @click="emit('results')" data-testid="open-trial-results">
          <ChartLine :size="16"/>{{ tr('Review trial results','查看试算结果') }}
        </button>
      </div>
      <p v-if="state==='complete'&&!result" role="alert">{{tr('No matching measurements for this trial. Reopen the Plan.','试算记录不完整或来源不匹配，请重新打开方案。')}}</p>
      <div v-if="mesh && !result" class="metrics" data-testid="trial-mesh-summary">
        <div><span>{{ tr('Mesh cells', '网格单元') }}</span><b>{{ formatCount(mesh.cells) }}</b></div>
        <template v-if="rotor">
          <div><span>{{ tr('Rotating zone', '旋转区') }}</span><span>{{ formatCount(mesh.rotor_cells) }}</span></div>
          <div><span>{{ tr('AMI faces', 'AMI 面数') }}</span><span>{{ mesh.ami_faces?.join(' / ') }}</span></div>
        </template>
        <div v-for="region in mesh.regions" :key="region.region">
          <span>{{ region.region }}</span><span>{{ formatCount(region.cells) }}</span>
        </div>
      </div>
      <template v-if="expanded">
      <div class="metrics" data-testid="trial-solve-summary">
        <div v-for="entry of result.metrics" :key="entry.label" :class="{highlight:entry.primary}">
          <span>{{entry.label}}</span>
          <span v-if="entry.scale!=null" aria-hidden="true" class="scale">
            <i :class="{negative:entry.scale<0}" :style="{width:(50*Math.abs(entry.scale))+'%'}"></i>
          </span>
          <b>{{entry.value}}</b>
        </div>
      </div>
      <figure v-if="trace" class="trace" data-testid="trial-series">
        <figcaption>
          <b>{{ trace.title }}</b>
          <SectionHelp :label="trace.title" :summary="trace.help" :details="[trace.source]"/>
          <span data-testid="trial-cursor">{{ trace.position(sample[0]) }}</span>
        </figcaption>
        <div class="legend">
          <span v-for="(label,i) in trace.labels" :key="label">{{ label }} <b :title="trace.precise(sample[i+1])">{{ trace.reading(sample[i+1]) }}</b></span>
        </div>
        <div class="plot">
          <div class="axis" aria-hidden="true">
            <span>{{ trace.reading(trace.high) }}</span>
            <span v-if="trace.low!==trace.high">{{ trace.reading(trace.low) }}</span>
          </div>
          <div class="scrubber" role="slider" tabindex="0" data-testid="trial-scrubber"
            :aria-label="trace.title" :aria-valuemin="1" :aria-valuemax="trace.last+1"
            :aria-valuenow="cursor+1" :aria-valuetext="readout"
            @pointerdown="dragSample" @pointermove="pickSample"
            @keydown.left.prevent="cursor=Math.max(0,cursor-1)" @keydown.right.prevent="cursor=Math.min(trace.last,cursor+1)"
            @keydown.up.prevent="cursor=Math.min(trace.last,cursor+1)" @keydown.down.prevent="cursor=Math.max(0,cursor-1)"
            @keydown.home.prevent="cursor=0" @keydown.end.prevent="cursor=trace.last">
            <svg viewBox="0 0 300 90" preserveAspectRatio="none" aria-hidden="true">
              <path d="M0 6H300 M0 84H300" stroke="#e1e7ef"/>
              <path v-if="trace.low<0 && trace.high>0" :d="'M0 '+trace.y(0)+'H300'" stroke="#91a7bd" stroke-dasharray="4 3"/>
              <line :x1="trace.x(cursor)" :x2="trace.x(cursor)" y1="0" y2="90" stroke="#7a8fa7"/>
              <g v-for="(line,i) in trace.lines" :key="i">
                <polyline :points="line" fill="none" stroke="currentColor" stroke-width="2"
                  :stroke-dasharray="i ? '5 3' : null" vector-effect="non-scaling-stroke"/>
                <circle :cx="trace.x(cursor)" :cy="trace.y(sample[i+1])" r="3.5" fill="currentColor"/>
              </g>
            </svg>
          </div>
          <div class="axis horizontal" aria-hidden="true">
            <span>{{ trace.position(trace.rows[0][0]) }}</span><span>{{ trace.position(trace.rows[trace.last][0]) }}</span>
          </div>
        </div>
      </figure>
      <p v-else class="scope">{{ tr('No verified trace available.','暂无完整可核对的曲线。') }}</p>
      <div v-if="result.grid.length" class="metrics" data-testid="trial-mesh-summary">
        <div v-for="row of result.grid" :key="row.label"><span>{{row.label}}</span>
          <b>{{Number.isInteger(row.value)?formatCount(row.value):row.value}}</b>
        </div>
      </div>
      <details class="sources">
        <summary>{{tr('Measurement sources','测量依据')}}</summary>
        <p>{{result.support}}</p>
        <p v-for="source in result.sources" :key="source">{{source}}</p>
        <p>{{tr('Run','试算')}} · {{result.run}}</p>
      </details>
      </template>
      <p v-if="verified" class="warning">{{ result.warning }}</p>
      <div class="report" v-if="expanded">
        <label v-if="capture"><input type="checkbox" v-model="includeImage" :disabled="exporting"/>
          {{tr('Include current field view','附上当前场视图')}}</label>
        <button type="button" data-testid="trial-export" @click="exportReport" :disabled="exporting||busy"><Download :size="15"/>
          {{exporting?tr('Checking run…','核对试算中…'):tr('Export HTML report','导出 HTML 报告')}}
        </button>
        <p v-if="exportIssue" role="alert">{{exportIssue}}</p>
      </div>
      <p v-if="status.error" role="alert">{{ status.error }}</p>
      <div v-if="pending" class="confirm" data-testid="trial-review">
        <p>{{ question }}</p>
        <button type="button" data-testid="trial-back" @click="pending = ''">{{ tr('Back', '返回') }}</button>
        <button type="button" class="primary" data-testid="trial-confirm" :disabled="busy || (disabled && pending!=='cancel')" @click="request(pending)">
          {{ pending === 'cancel' ? tr('Confirm stop', '确认停止') : pending === 'mesh' ? tr('Confirm mesh', '确认划网') : tr('Confirm run', '确认试算') }}
        </button>
      </div>
      <button v-else-if="action" type="button" :data-testid="'trial-'+action" :disabled="busy || (disabled && action!=='cancel')" @click="pending = action">
        <component :is="action === 'mesh' ? Grid3x3 : action === 'solve' ? Play : Square" :size="15"/>{{ actionLabel }}
      </button>
      <p v-if="!result&&!channel" class="scope">{{ tr('Test copy only · Case mesh and results unchanged', '仅在验收副本中运行 · 原算例网格与结果不变') }}</p>
    </template>
  </section>
</template>

<style scoped>
.trial{display:grid;gap:9px;min-width:0;border-top:1px solid #dce4ef;padding-top:14px;color:#233853;font:inherit;font-size:13px;overflow-wrap:anywhere;font-variant-numeric:tabular-nums}
header,button,.metrics>div,.confirm{display:flex;align-items:center;gap:7px;flex-wrap:wrap}
header strong{font-size:14px}
header [role=status]{margin-inline-start:auto;color:#215bb3}
.metrics{padding:5px 10px;border-radius:5px;background:#f3f6fa}
.metrics>div{justify-content:space-between;line-height:1.5;padding:3px 0}
.metrics>div>span:first-child,.scope{color:#526682}
.metrics b{font-weight:600}
p{margin:0;line-height:1.45}
[role=alert]{color:#9b3d12}
.scope{font-size:12px}
button{cursor:pointer;justify-content:center;background:white;color:#204a83;border:1px solid #bfd0e5;padding:7px 10px;line-height:1.45;border-radius:6px;font-size:13px}
button:hover{background:#edf4ff}
button:disabled{opacity:.55;cursor:default}
button.primary{color:white;background:#205dd0;border-color:#205dd0}
.confirm p{width:100%}
.confirm button{flex:1}
.scale{position:relative;height:12px;flex:1;min-width:42px;border-radius:2px;background:linear-gradient(to right,#dce6f2 49.5%,#687f9e 49.5% 50.5%,#dce6f2 50.5%)}
.scale i{position:absolute;inset:2px auto 2px 50%;background:#238478}
.scale i.negative{left:auto;right:50%;background:#3c6ac9}
.recap,.report,.report label{display:flex;gap:8px;align-items:center;flex-wrap:wrap}
.recap b{margin-inline-start:auto}
.recap button{width:100%}
.metrics .highlight{color:#174b93;font-size:14px;border-bottom:1px solid #d9e3ed;margin-bottom:6px;padding-bottom:7px}
.warning{border-inline-start:3px solid #d68a2d;padding:5px 9px;color:#764509;line-height:1.5;background:#fff9ef}
.sources summary{color:#254d7f;cursor:pointer}
.sources p{font-size:12px;margin-top:4px}
.report{justify-content:space-between;line-height:1.5}
.report label{font-size:13px}
.report button{flex:auto}
.report input{width:15px;height:15px;margin:0}
.trace{margin:0;padding:6px 8px;min-width:0;border-block:1px solid #e2e9f2}
.trace figcaption,.legend,.axis{display:flex;align-items:center;flex-wrap:wrap;gap:6px}
.trace b{font-weight:600}
.trace figcaption>span:last-child{margin-inline-start:auto}
.legend,.axis{font-size:12px;justify-content:space-between}
.legend{margin:3px 0}
.legend span:first-child,.scrubber g:first-of-type{color:#1c5cb8}
.legend span:last-child,.scrubber g:last-of-type{color:#a24713}
.legend span:before{display:inline-block;width:14px;border-top:2px solid;vertical-align:middle;content:'';margin-right:4px}
.legend span:last-child:before{border-top-style:dashed}
.plot{display:grid;grid-template-columns:auto minmax(0,1fr);gap:0 8px;color:#536987}
.axis:not(.horizontal){flex-direction:column;align-items:end}
.axis.horizontal{grid-column:2}
.scrubber{cursor:crosshair;touch-action:pan-y}
.scrubber:focus-visible{outline:2px solid #205dd0;outline-offset:3px}
.scrubber svg{display:block;overflow:visible;width:100%;height:90px}
</style>
