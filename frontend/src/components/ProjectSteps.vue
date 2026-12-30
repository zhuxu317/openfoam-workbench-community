<script setup>
import {computed, ref, watch, defineAsyncComponent, onMounted} from 'vue'
import {Box, PencilRuler, Wind, ClipboardCheck, Target, Sparkles, FilePenLine, Check, RefreshCw, ArrowRight, ClipboardCopy, FileText, ChevronRight, Gauge, ChartLine} from '@lucide/vue'
import {setupText as tr} from '../utils/guidedSetup'
import {requestSuggestionAnnotation} from '../lib/suggestionAnnotation'
import {candidates, scopeMismatch, maximumGoal, maximums, setMaximum, ventolaId, rotorId, channelId} from '../lib/projectIntent'
import {addObject, chartMetrics, numberText, displayValue, toSI} from '../lib/planDesign'

import {attachDrawing,sketchIds} from '../lib/planGallery'
import PlanThumbnail from './PlanThumbnail.vue'
import PlanSketch from './PlanSketch.vue'
import VentolaSketch from './VentolaSketch.vue'
import ConfirmedPlanReview from './ConfirmedPlanReview.vue'
import ProjectTrial from './ProjectTrial.vue'
import {tutorialFor} from '../lib/projectTutorials'
import SectionHelp from './SectionHelp.vue'
import axios from 'axios'

const PlanBoard=defineAsyncComponent(()=>import('./PlanBoard.vue'))
const PlanGeometry=defineAsyncComponent(()=>import('./PlanGeometry.vue'))
const ProjectCarCad=defineAsyncComponent(()=>import('./ProjectCarCad.vue'))
const StepMeshSketch=defineAsyncComponent(()=>import('./StepMeshSketch.vue'))
const ProjectTutorialSketch=defineAsyncComponent(()=>import('./ProjectTutorialSketch.vue'))
const props=defineProps({context:Object,design:Object,disabled:Boolean,shareable:Boolean,dirty:Boolean,sharedSame:Boolean,nativePreview:Object})
const emit=defineEmits(['share','drawing','prepare','cancel-native','ask'])
const plan=computed(()=>props.design)
const observed=computed(()=>props.context.observed)
const ventola=computed(()=>observed.value.template===ventolaId&&plan.value.model==='cooling')
const rotor=computed(()=>observed.value.template===rotorId&&plan.value.model==='mixer')
const channel=computed(()=>observed.value.template===channelId&&plan.value.model==='channel')
const channelSize=['length_m','width_m','height_m']
const managed=computed(()=>['backward_step','car_aero'].includes(plan.value.model))
const canPrepare=computed(()=>ventola.value||rotor.value||channel.value||managed.value)
const values=computed(()=>plan.value.values)
const catalog=props.context.catalog
const fields=computed(()=>ventola.value?['heat_source_power_w','inlet_speed_m_s','inlet_temperature_k']:
  rotor.value?['omega_rad_s']:channel.value?[...channelSize,'flow_m3_s','outlet_m2_s2']:catalog.models[plan.value.model].fields)
const tutorial=computed(()=>{
  const t=tutorialFor(observed.value.template||(plan.value.model==='backward_step'?'backward-step-teaching':''))
  return t?.model===plan.value.model?t:null
})
const selectedRegions=computed(()=>[
  [tr('Fluid','流体'),'air'],[tr('Solid','固体'),'aluminium'],[tr('Source','热源'),'aluminium/heat_source']
])
const picked=ref(null),directionChoice=ref(null)
const view=ref('diagram')
const blocks=ref(null)
const hasBlocks=computed(()=>tutorial.value?.model==='backward_step'&&observed.value.step_cells?.length===6)
const fireProbes=computed(()=>plan.value.objects.filter(item=>item.kind==='probe'))
function addTierProbes(){
  if(fireProbes.value.length||plan.value.objects.length>38)return
  for(const height of [.6858,2.2098]){
    const id=addObject(plan.value,'probe',tr('Temperature','温度测点'))
    const item=plan.value.objects.find(row=>row.id===id)
    item.values={x_m:0,y_m:0,z_m:height}
    item.note=tr('Check depth and gas region before sampling.','采样前请复核深度与气相区域。')
  }
}
function setCoordinate(item,axis,e){
  const n=e.target.valueAsNumber
  const key=axis+'_m'
  if(Number.isFinite(n))item.values[key]=n
  else delete item.values[key]
}
const model=ref(null),modelReady=ref(false),modelVisited=ref(false)
const car=ref(null),carReady=ref(false),carVisited=ref(false)
const carFields=['body_length_m','cabin_height_m']
const hasCad=computed(()=>tutorial.value?.model==='car_aero'&&observed.value.car_preview)
const cadChanged=computed(()=>hasCad.value&&carFields.some(k=>values.value[k]!==observed.value.initial.values[k]))
const conditions=computed(()=>hasCad.value?fields.value.filter(k=>!carFields.includes(k)):channel.value?fields.value.slice(channelSize.length):fields.value)
const section=computed(()=>{
  const {width_m:w,height_m:h}=values.value
  return w>0&&h>0&&Number.isFinite(w*h)?w*h:null
})
const channelSpeed=computed(()=>section.value?chartMetrics(plan.value).velocity:NaN)
function setSpeed(n){
  if(section.value)values.value.flow_m3_s=Number((section.value*n).toPrecision(14))
}
const resultsReady=ref(false)
function onComplete(ready){
  resultsReady.value=ready
  if(ready)return
  if(step.value===5)step.value=4
  if(view.value==='field')view.value='diagram'
  fieldReady.value=false
  trial.value=null
}
function captureResult(run,ticket){
  if(!fieldReady.value||view.value!=='field'||trial.value?.ticket!==ticket||
    trial.value.run_id!==run||!fieldView.value)throw Error('Field view changed')
  return fieldView.value.capture()
}
const trial=ref(null),fieldView=ref(null),fieldReady=ref(false)
function displayField(value){
  trial.value=value
  view.value='field'
}
const hasSurface=computed(()=>ventola.value&&Boolean(observed.value.ventola_surface_url))
const captureSketch=computed(()=>ventola.value?()=>diagram.value.capture():tutorial.value?()=>diagram.value.snapshot():null)
const captureModel=computed(()=>{
  if(view.value==='blocks')return blocks.value?()=>blocks.value.capture():null
  if(view.value==='field')return fieldReady.value&&fieldView.value?()=>fieldView.value.capture():null
  if(view.value==='car')return carReady.value&&car.value?()=>car.value.capture():null
  return modelReady.value&&model.value?()=>model.value.capture():null
})
function selectTutorial(row){
  picked.value=row
  step.value=hasCad.value&&carFields.includes(row.field)?1:row.step
}
const goal=computed(()=>maximumGoal(plan.value))
const mismatch=computed(()=>ventola.value?scopeMismatch(plan.value):null)
const editingNumber=ref('')
const setpoint=ref(goal.value?.limit??null)
const target=ref(maximums.indexOf(goal.value?.name))
const step=ref(props.context.plan.document.design&&!props.dirty?4:0), drawing=ref(false), selected=ref('aluminium'), diagram=ref()
const prompt=ref(''), copied=ref(false), hint=ref(''), needsTarget=ref(false), attachment=ref('')
const binding=ref(null)
const steps=computed(()=>[
  [FilePenLine,tr('Study brief','工程需求')],[Box,tr('Geometry','几何与材料')],
  [Wind,tr('Conditions','工况与边界')],[Target,tr('Acceptance','验收目标')],[Gauge,tr('FOAM setup','FOAM 配置')],
  ...(resultsReady.value?[[ChartLine,tr('Trial results','试算结果')]]:[])
])
const pickName=i=>[tr('Aluminium maximum','铝件最高温度'),tr('Heated patch maximum','加热面最高温度')][i]
const stopReason=computed(()=>{
  if(cadChanged.value)return tr('CAD preview differs from saved geometry. Review the new body before applying flow settings.','建模预览与已保存几何不同，请先在几何中确认新车身，再同步流动配置。')
  if(!canPrepare.value)return tr('Plan only. No automatic file writer for this model.','仅规划。此模型尚不支持自动写入。')
  if(ventola.value&&!goal.value)return tr('Choose the temperature location and limit.','请选择限温位置和上限。')
  if(!props.context.plan.document.design||props.dirty)return tr('Review and confirm the Plan first.','请先核对并确认保存方案。')
  return ''
})
const selectedField=computed(()=>!ventola.value?picked.value?.field:selected.value==='air/inlet'?'inlet_speed_m_s':selected.value==='aluminium/heat_source'?'heat_source_power_w':'')
const briefStarter=computed(()=>tutorial.value?.brief||tr('Describe the geometry, conditions and the question to answer.','描述几何、进出口条件和希望回答的工程问题。'))
const editingId=ref('')
const drawings=computed(()=>sketchIds(plan.value))
const source=computed(()=>view.value==='field'?'field':view.value==='blocks'?'blocks':
  view.value==='model'&&model.value?.heaterVisible?'heat_source':'geometry')
function openBoard(id=''){
  editingId.value=id
  drawing.value=true
}
function restoreGoal(){
  if(mismatch.value!=null)choose(mismatch.value)
  step.value=3
}
defineExpose({openBoard,restoreGoal})
onMounted(async()=>{
  try{
    const {data}=await axios.get('/api/codex-bridge/binding',{params:{case_path:props.context.case_path},headers:{'X-Workbench-UI':'1'}})
    binding.value=data
  }catch{binding.value=null}
})
watch(drawing,v=>emit('drawing',v))
watch(plan,()=>{
  directionChoice.value=null
  setpoint.value=goal.value?.limit??null
  target.value=maximums.indexOf(goal.value?.name)
  needsTarget.value=false
  selected.value=target.value===1?'aluminium/heat_source':'aluminium'
  hint.value=''
})
watch(step,value=>{
  if(value<4&&view.value==='field')view.value='diagram'
  if(value===5&&trial.value)view.value='field'
})
watch([()=>props.dirty,()=>props.context.case_revision,()=>props.context.plan.revision,
  ()=>props.context.shared.revision,()=>props.nativePreview,()=>props.disabled],()=>{
  onComplete(false)
})
watch(()=>[props.dirty,props.context.shared.revision,plan.value.brief],()=>{prompt.value='';copied.value=false})
watch(()=>props.nativePreview,value=>{if(value)step.value=4})
const viewingOnly=computed(()=>step.value===3&&ventola.value&&(
  selected.value==='aluminium/heat_source'&&target.value===0||selected.value==='aluminium'&&target.value===1))
function select(key){
  selected.value=key
  if(step.value===3)return
  step.value=key==='aluminium'?1:2
}
function choose(i){
  target.value=i
  selected.value=i===0?'aluminium':'aluminium/heat_source'
  if(Number.isFinite(setpoint.value)&&setpoint.value> -273.15){
    setMaximum(plan.value,i,setpoint.value);needsTarget.value=false
  }
}
function setLimit(e){
  setpoint.value=Number.isFinite(e.target.valueAsNumber)?e.target.valueAsNumber:null
  if(goal.value){
    target.value=maximums.indexOf(goal.value.name)
    goal.value.limit=setpoint.value
  }
  if(target.value!==-1)choose(target.value)
}
function applySeed(candidate){
  const {values,brief,goals}=candidate
  Object.assign(plan.value,{brief,values})
  if(goals)plan.value.goals=goals
  setpoint.value=goal.value?.limit??null
  target.value=maximums.indexOf(goal.value?.name)
  selected.value=target.value===1?'aluminium/heat_source':'aluminium'
  needsTarget.value=false
  directionChoice.value=null
  step.value=2
  hint.value=tr('Draft only. Check these inputs before saving the Plan.','已填入本机草稿，请核对参数后再保存方案。')
}
function extract(){
  const {result,ambiguous,directionMagnitude}=candidates(plan.value.brief||'',plan.value.model,channel.value?values.value:observed.value.initial.values)
  directionChoice.value=null
  if(rotor.value&&ambiguous.includes('omega_rad_s')){
    step.value=2
    directionChoice.value=directionMagnitude||null
    hint.value=directionMagnitude===undefined
      ?tr('Choose a single speed for this copy. The previous value is unchanged.','请为这个副本指定一个转速，原值已保留。')
      :tr('Confirm the direction as seen from +Z. The previous value is unchanged.','请从 +Z 方向看向原点，确认旋向。原值已保留。')
    return
  }
  const {target:location,threshold,...list}=result
  for(const [k,n] of Object.entries(list))if(fields.value.includes(k))values.value[k]=n
  if(ventola.value&&threshold!=null){
    setpoint.value=threshold
    if(location!=null)choose(location)
    else{
      const old=goal.value
      if(old)plan.value.goals=plan.value.goals.filter(g=>g!==old)
      target.value=-1;needsTarget.value=true
    }
  }
  const power=result.heat_source_power_w
  const before=observed.value.initial.values?.heat_source_power_w
  hint.value=ambiguous.length?ambiguous.map(key=>catalog.fields[key]?label(key):tr('Temperature limit','温度上限')).join(' / ')+tr(' · Multiple values. Check before saving.',' · 存在多组数值，已保留原值，请核对。'):
    ventola.value&&power!=null&&before!=null&&power!==before?tr('Heating','加热功率')+' '+before+' W → '+power+' W'+(threshold!=null?' · < '+threshold+' °C':''):
    Object.keys(result).length?tr('Values with units copied to draft.','已将带单位的数值填入草稿。'):tr('No explicit values. Fill the steps or ask Codex.','未识别明确数值，可逐项填写或请 Codex 协助。')
  step.value=needsTarget.value?3:1
}
function setSpin(sign){
  const magnitude=directionChoice.value??Math.abs(values.value.omega_rad_s)
  if(!magnitude)return
  values.value.omega_rad_s=sign*magnitude
  hint.value=''
  directionChoice.value=null
}
function change(k,e){
  if(k==='omega_rad_s'){directionChoice.value=null;hint.value=''}
  const n=e.target.valueAsNumber
  if(!Number.isFinite(n))delete values.value[k]
  else values.value[k]=k==='omega_rad_s'?n*Math.PI/30:toSI(n,unit(k))
}
function unit(k){
  if(k==='omega_rad_s')return 'rpm'
  if(channel.value&&channelSize.includes(k))return 'mm'
  if(channel.value&&k==='flow_m3_s')return 'L/min'
  return catalog.fields[k].unit
}
const show=(k,n)=>n==null?'':k==='omega_rad_s'?+(30*n/Math.PI).toFixed(2):displayValue(n,unit(k))
function shortNumber(k,n){
  const value=show(k,n)
  return Number.isFinite(value)?Number(value.toPrecision(7)):value
}
function readout(k,n){
  const value=show(k,n)
  if(!Number.isFinite(value))return value
  const short=Number(value.toPrecision(6))
  return short===value?value:'≈ '+short
}
const label=k=>tr(catalog.fields[k].en,catalog.fields[k].zh)
function ask(event){
  const c=props.context, b=binding.value
  const shared=props.sharedSame?c.shared.revision:''
  const name=c.case_path.split('/').at(-1)
  const meta={intent:'simulation_plan',browser_origin:location.origin,case_name:name,case_id:b?.case_id,workspace_id:b?.workspace_id,
    plan_revision:c.plan.revision,case_revision:c.case_revision,draft_revision:shared,sketch_id:plan.value.sketch_id,sketch_ids:drawings.value}
  const note=tr('Read this exact Plan and sketch. Ask only for missing conditions, then stage design for review. No writes or runs.',
    '请读取本算例的仿真方案与图稿，只追问缺项，提交完整设计供预览。不要写原生文件或运行。')
  const message=[name,location.origin,note].join(' · ')
  copied.value=false
  const result=requestSuggestionAnnotation(event.currentTarget,{initialComment:message.slice(0,240),metadata:meta,mode:'default',omitScreenshot:true})
  emit('ask')
  prompt.value=result.status==='accepted'?'':[message,c.case_path,JSON.stringify(meta),plan.value.brief,
    JSON.stringify(plan.value.values),JSON.stringify(plan.value.goals)].filter(Boolean).join('\n')
}
async function copy(){
  try{await navigator.clipboard.writeText(prompt.value);copied.value=true}catch{copied.value=false}
}
function attach(id){
  if(!attachDrawing(plan.value,editingId.value,id)){
    attachment.value=tr('Drawing list changed. Review before continuing.','图稿列表已变更，请再核对。')
    return
  }
  drawing.value=false;attachment.value=''
}
const next=()=>{if(step.value===0)extract();else step.value=Math.min(4,step.value+1)}
</script>
<template>
  <section class="guide" data-testid="project-steps">
    <PlanBoard v-if="drawing" :context="context" :sketch-id="editingId" :source="source" :capture="captureSketch" :blocks="view==='blocks'"
      :surface="captureModel" :field="view==='field'" :start-on-surface="view!=='diagram'&&!!captureModel" @attach="attach" @close="drawing=false"/>
    <div v-show="!drawing">
      <ConfirmedPlanReview v-if="!nativePreview" :key="context.case_path" :context="context" :design="plan" :fields="fields"
        :dirty="dirty" :disabled="disabled" @adopt="applySeed"/>
      <div v-if="!nativePreview" class="linebar">
        <button v-for="([icon,title],i) of steps" :key="i" :aria-current="i===step?'step':null" :data-testid="'plan-step-'+i" @click="step=i">
          <component :is="icon" :size="16"/>{{ title }}
        </button>
      </div>
      <div v-if="nativePreview" class="preview" data-testid="foam-diff">
        <h3><ClipboardCheck :size="17"/> {{ channel?tr('Engineering settings review','核对工程配置'):tr('FOAM input review','核对 FOAM 输入') }}</h3>
        <p v-if="!nativePreview.changes.length">{{ tr('Matches the current files.','与现有配置一致。') }}</p>
        <details v-for="row in nativePreview.changes" :key="row.name" open><summary>{{row.name}}</summary><pre><span v-for="(line,i) of row.diff.split('\n')" :key="i" :class="{plus:line.startsWith('+'),minus:line.startsWith('-')}">{{line}}{{'\n'}}</span></pre></details>
        <div class="row"><button @click="emit('cancel-native')" :disabled="disabled">{{tr('Back','返回')}}</button>
          <button v-if="nativePreview.changes.length" data-testid="confirm-foam" class="main" :disabled="disabled" @click="emit('prepare',true)">{{tr('Confirm file changes','确认写入文件')}}</button>
          <small>{{tr('Mesh and solve remain separate.','网格与求解仍需单独确认。')}}</small>
        </div>
      </div>
      <div v-show="!nativePreview" class="layout">
        <div class="fields">
          <fieldset v-if="step!==5" :disabled="disabled">
            <template v-if="step===0">
              <h3>{{tr('What do you want to find out?','你希望通过这次仿真了解什么？')}}</h3>
              <textarea data-testid="plan-brief" :placeholder="briefStarter" v-model="plan.brief" maxlength="2000" rows="4" />
              <div class="row"><button v-if="tutorial&&!plan.brief" @click="plan.brief=briefStarter">{{tr('Use example','填入示例')}}</button>
                <button class="main" data-testid="intent-next" @click="extract">{{tr('Fill draft from values','按数值填写草稿')}} <ArrowRight :size="16"/></button>
              </div>
            </template>
            <template v-else-if="step===1">
              <h3>{{tr('Geometry & materials','几何与材料')}}</h3>
              <div v-if="ventola" class="facts">
                <template v-for="[title,id] in selectedRegions" :key="id"><span>{{title}}</span><output>{{id}}</output></template>
              </div>
              <template v-if="channel">
                <label v-for="k of channelSize" :key="k" class="parameter" :class="{focus:k===selectedField}">
                  <span>{{label(k)}} · {{unit(k)}}</span><input type="number" step="any" :data-field="k" :value="show(k,values[k])" @input="change(k,$event)"/>
                </label>
                <div class="facts"><span>{{tr('Flow area','通流面积')}}</span><output>{{section?numberText(section*1e6)+' mm²':'—'}}</output></div>
              </template>
              <template v-if="hasCad">
                <label v-for="k of carFields" :key="k" class="parameter">
                  <span>{{label(k)}} · m</span><input type="number" step="0.05" :data-field="k" :value="values[k]" @input="change(k,$event)"/>
                </label>
                <p v-if="cadChanged">{{tr('Preview only. The saved Case geometry stays unchanged.','新尺寸只用于预览，已保存的算例几何保持不变。')}}</p>
              </template>
              <label>{{tr('Geometry and material notes','几何与材料要求')}}<textarea v-model="plan.materials" rows="3" maxlength="600"/></label>
            </template>
            <template v-else-if="step===2">
              <h3>{{tr('Operating conditions','工况条件')}}</h3>
              <label v-for="k in conditions" :key="k" class="parameter" :class="{focus:k===selectedField}">
                <span>{{label(k)}} · {{unit(k)}}</span><input type="number" step="any" :data-field="k" :value="editingNumber===k?show(k,values[k]):shortNumber(k,values[k])"
                  @focus="editingNumber=k" @blur="editingNumber=''" @input="change(k,$event)"/>
              </label>
              <template v-if="channel">
                <div class="facts"><span>{{tr('Uniform inlet','均匀入口速度')}}</span>
                  <output data-testid="channel-speed">{{numberText(channelSpeed)}} m/s</output>
                </div>
                <div class="row">
                  <button type="button" v-for="speed of [.015,.020,.025]" :key="speed" :disabled="!section"
                    :aria-pressed="Math.abs(channelSpeed-speed)<1e-10" @click="setSpeed(speed)">{{speed.toFixed(3)}} m/s</button>
                </div>
                <small>{{section?tr('Select one speed for this copy. Flow changes with the area.','本副本选一档速度，按当前截面积换算流量。'):
                  tr('Set positive section dimensions first.','请先填写大于零的截面宽度和高度。')}}</small>
              </template>
              <div v-if="rotor" class="row">
                <small>{{tr('View from +Z','从 +Z 看')}}</small>
                <button v-for="sign in [1,-1]" :key="sign" type="button" :disabled="!directionChoice&&!values.omega_rad_s"
                    :data-testid="sign>0?'spin-positive':'spin-negative'"
                    :aria-pressed="!directionChoice&&Math.sign(values.omega_rad_s)===sign" @click="setSpin(sign)">
                  {{sign>0?tr('↺ CCW','↺ 逆时针'):tr('↻ CW','↻ 顺时针')}}
                  {{directionChoice?show('omega_rad_s',sign*directionChoice)+' rpm':sign>0?'(+)':'(−)'}}
                </button>
              </div>
              <div v-if="ventola" class="facts"><span>{{tr('Outlet p_rgh','出口 p_rgh')}}</span><output>{{ observed.outlet_pressure!=null&&observed.outlet_pressure!==''?observed.outlet_pressure+' Pa':'—' }}</output></div>
              <label>{{tr('Other boundary requirements','其他边界要求')}}<textarea v-model="plan.boundaries" rows="2" maxlength="600"/></label>
            </template>
            <template v-else-if="step===3">
              <template v-if="ventola">
                <h3>{{tr('Where does the limit apply?','哪个位置需要限温？')}}</h3>
                <button v-for="i of [0,1]" :key="i" class="option" :aria-pressed="target===i" :data-testid="'goal-'+i" @click="choose(i)"><component :is="target===i?Check:Target" :size="16"/>{{pickName(i)}}</button>
                <small v-if="viewingOnly">{{tr('Viewing','查看')}} {{selected}} · {{tr('Monitor unchanged','验收范围未变')}}</small>
                <p v-if="mismatch!=null"  role="alert" data-testid="goal-warning">
                  {{tr('Requested','需求')}} · {{pickName(mismatch)}}　{{tr('Selected','当前')}} · {{pickName(target)}}
                  <button @click="choose(mismatch)">{{tr('Restore requested scope','恢复需求范围')}}</button>
                </p>
                <label class="parameter">{{tr('Below','低于')}} · °C<input type="number" step="any" :value="setpoint" @input="setLimit"/></label>
                <p v-if="target<0||!goal||setpoint==null||setpoint<=-273.15">{{tr('Choose a location and an upper limit.','请选择限温位置并输入有效上限。')}}</p>
              </template>
              <template v-else>
                <h3>{{tr('What should be checked?','需要核对哪些结果？')}}</h3>
                <p v-if="channel">{{tr('Compare the two integrated volume flows and the inlet-to-outlet kinematic pressure drop at the same time.',
                  '在相同时刻比较两端的体积流量和进出口平均运动学压差。')}}</p>
                <template v-if="tutorial?.model==='fire'">
                  <button v-if="!fireProbes.length" data-testid="add-tier-probes" :disabled="plan.objects.length>38" @click="addTierProbes">
                    <Target :size="16"/>{{tr('Plan two gap probes','规划两层间隙测点')}}
                  </button>
                  <div v-else v-for="item of fireProbes" :key="item.id" class="probe-row">
                    <b>{{item.name}} · m</b>
                    <div class="xyz">
                      <label v-for="axis of ['x','y','z']" :key="axis">{{axis.toUpperCase()}}
                        <input type="number" step="any" :value="item.values[axis+'_m']" @input="setCoordinate(item,axis,$event)"/>
                      </label>
                    </div>
                  </div>
                  <p v-if="fireProbes.length">{{tr('Check depth Y and gas region. These are planned points only.','请核对深度 Y 和气相区域。测点只保存到方案。')}}</p>
                </template>
                <label>{{tr('Models, monitors and acceptance criteria','物理模型、监测与验收标准')}}<textarea v-model="plan.physics" maxlength="600" rows="5"/></label>
                <p>{{tr('For numeric goals and studies, use All parameters.','数值目标与多工况可在「全部参数」中设置。')}}</p>
              </template>
            </template>
            <template v-else>
              <h3>{{tr('Proposed setup','配置方案')}}</h3>
              <output>{{observed.solver||(channel?tr('Teaching profile · pimpleFoam v2206','教学配置 · pimpleFoam v2206'):tr('Solver not yet bound','尚未确定求解器'))}}</output>
              <div class="facts">
                <template v-for="k of fields" :key="k"><template v-if="values[k]!=null">
                  <span>{{ label(k) }}</span><output :title="show(k,values[k])+' '+unit(k)">{{readout(k,values[k])}} {{unit(k)}}</output>
                </template></template>
              </div>
              <p v-if="ventola&&goal">{{pickName(target)}} &lt; {{goal.limit}} °C · {{tr('Monitor, not a result','监测目标，尚非结果')}}</p>
              <p v-if="managed||channel">{{tr('Engineering settings only. Prepare native files separately.','仅同步工程配置，原生字典须另行准备。')}}</p>
              <p v-if="canPrepare&&(plan.materials||plan.boundaries||plan.physics||plan.sketch_id)">{{tr('Only the listed settings are applied. Check notes and sketches separately.','仅应用列出的设置，文字要求和画板标注需另行核对。')}}</p>
              <p v-if="stopReason">{{stopReason}}</p>
              <button v-else class="main" data-testid="prepare-foam" @click="emit('prepare',false)"><FileText :size="16"/>{{ channel?tr('Preview engineering settings','预览工程配置'):tr('Preview FOAM changes','预览 FOAM 变更') }}</button>
            </template>
            <p v-if="hint&&step!==0&&step!==4">{{hint}}</p>
            <button v-if="step>0&&step<4" @click="next">{{tr('Next','下一步')}}<ChevronRight :size="14"/></button>
          </fieldset>
          <ProjectTrial v-if="(step>=4||resultsReady)&&(ventola||rotor||channel)&&!!context.plan.document.design&&!nativePreview"
            v-show="step>=4" :context="context" :active-only="!!stopReason||disabled" :disabled="dirty||disabled"
            :compact="step===4" :capture="view==='field'&&fieldReady?captureResult:undefined"
            @field="displayField" @complete="onComplete" @results="step=5"/>
          <div class="row chat">
            <button v-if="shareable" :disabled="disabled" data-testid="share-plan" @click="emit('share')"><Sparkles :size="16"/>{{tr('Share draft with Codex','与 Codex 共享草稿')}}</button>
            <button v-else :disabled="disabled||(dirty&&!sharedSame)" data-testid="ask-plan" @click="ask"><Sparkles :size="16"/>{{tr('Ask Codex','询问 Codex')}}</button>
            <SectionHelp :label="tr('Chat','对话')" :summary="tr('Share the draft, then send a reference from the current Codex chat. Only reviewed fields are applied.','先共享草稿，再在当前 Codex 聊天发送批注。只应用核对过的字段。')"/>
          </div>
          <template v-if="prompt">
            <textarea readonly :value="prompt" rows="3" @focus="$event.target.select()"/>
            <button @click="copy"><ClipboardCopy :size="15"/>{{ copied?tr('Copied','已复制'):tr('Copy to Codex','复制到 Codex') }}</button>
          </template>
        </div>
        <div class="view">
          <div class="row">
            <div v-if="hasSurface||hasCad||hasBlocks||trial" class="row">
              <button :aria-pressed="view==='diagram'" @click="view='diagram'">{{tr('Diagram','示意图')}}</button>
              <button v-if="hasSurface" data-testid="plan-model" :aria-pressed="view==='model'" @click="modelVisited=true;view='model'"><Box :size="16"/>{{tr('3D model','三维模型')}}</button>
              <button v-if="hasCad" data-testid="plan-car" :disabled="disabled" :aria-pressed="view==='car'" @click="carVisited=true;view='car'"><Box :size="16"/>{{tr('Build in FreeCAD','FreeCAD 建模')}}</button>
              <button v-if="hasBlocks" data-testid="plan-blocks" :aria-pressed="view==='blocks'" @click="view='blocks'"><Box :size="16"/>{{tr('Planned mesh','预计网格')}}</button>
              <button v-if="trial" :aria-pressed="view==='field'" data-testid="plan-field" @click="view='field'"><Gauge :size="16"/>{{tr('Trial field','试算场')}}</button>
            </div>
            <strong v-else>{{tr('Design sketch','方案示意')}}</strong>
            <button :disabled="disabled||drawings.length>=8||(view!=='diagram'&&!captureModel)" data-testid="open-board" @click="openBoard()"><PencilRuler :size="16"/>{{drawings.length?tr('New drawing from view','截取当前视图新建图稿'):tr('Draw & annotate','截图与画板')}}</button>
          </div>
          <PlanGeometry ref="fieldView" v-if="trial" v-show="view==='field'" :context="context" :field="trial" @ready="fieldReady=true" @loading="fieldReady=false" @error="fieldReady=false"/>
          <ProjectCarCad ref="car" v-if="hasCad&&carVisited" v-show="view==='car'" :context="context" :values="values" @ready="carReady=true" @clear="carReady=false"/>
          <StepMeshSketch ref="blocks" v-if="hasBlocks&&view==='blocks'" :design="plan" :cells="observed.step_cells"/>
          <PlanGeometry :selected="selected" ref="model" v-if="hasSurface&&modelVisited" v-show="view==='model'" :context="context"
            @locate="selected=$event" @ready="modelReady=true" @loading="modelReady=false" @error="modelReady=false"/>
          <VentolaSketch ref="diagram" v-if="ventola" v-show="view==='diagram'" :selected="selected" :values="values" @select="select"/>
          <ProjectTutorialSketch ref="diagram" v-else-if="tutorial" v-show="view==='diagram'" :tutorial-id="tutorial.id" :design="plan" :selected="picked?.label||''" @select="selectTutorial"/>
          <PlanSketch v-else :design="plan" :observed="observed" @field="step=2"/>
          <div v-if="ventola&&view==='diagram'" class="readout">{{selected}} · {{tr('Schematic, not to scale','示意图，非等比例')}}</div>
          <div v-if="drawings.length" class="row">
            <PlanThumbnail v-for="(id,i) in drawings" :key="id" :id="id" :index="i" :context="context" :disabled="disabled" @edit="openBoard"/>
            <small v-if="drawings.length>=8">{{tr('Up to eight drawings per plan.','每份方案最多附 8 张图。')}}</small>
          </div>
          <p v-if="attachment">{{attachment}}</p>
        </div>
      </div>
    </div>
  </section>
</template>
<style scoped>
.guide{font-size:14px;color:#233853;container-type:inline-size}
.linebar,.row,.chat,.readout,.layout h3,.preview h3,button{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.linebar{gap:6px;border-bottom:1px solid #dee6f0;padding-bottom:8px}
button,textarea,input,output{font:inherit;line-height:1.45;color:inherit;min-width:0;border:1px solid #c7d3e2;border-radius:6px;background:white;padding:7px 10px}
button{justify-content:center;cursor:pointer;color:#214676;font-size:13px}
button:hover,button[aria-pressed=true],button[aria-current]{background:#edf4ff;color:#1454b3;border-color:#accbfb}
button:disabled,fieldset:disabled button{opacity:.52;cursor:default}
.linebar button{border-color:transparent;padding:8px 14px}
.linebar button[aria-current]{font-weight:600}
button.main{background:#205dd0;color:white;border-color:#205dd0}
.layout{display:grid;grid-template-columns:minmax(295px,40%) 1fr;gap:20px;padding-top:14px;min-height:310px}
.layout>*{min-width:0}
.fields,.fields fieldset,.preview{display:flex;flex-direction:column;gap:13px;min-width:0}
fieldset{border:none;padding:0;margin:0}
h3{margin:0;font-size:16px;font-weight:600}
textarea{display:block;resize:vertical;min-height:68px;width:100%;margin:0;font-weight:400}
textarea[readonly],output{background:#f3f5f8;border-color:transparent}
input{width:100%}
.xyz{display:grid;gap:5px;grid-template-columns:repeat(3,minmax(0,1fr))}
.probe-row{font-size:13px}
.parameter,.facts{display:grid;gap:8px;grid-template-columns:minmax(98px,1fr) minmax(96px,1.1fr);align-items:center;font-size:13px}
.parameter.focus{color:#1e54ae;font-weight:550}
label{display:grid;gap:6px;font-size:13px}
.facts output{overflow-wrap:anywhere}
p,small,.readout{font-size:13px;color:#536987}
.view{border:1px solid #dfe6ef;background-color:#f6f9fc;background-image:radial-gradient(#dae3ed .8px,transparent 1px);background-size:18px 18px;display:flex;flex-direction:column;gap:8px;padding:14px;border-radius:7px;align-self:start}
.view .row{justify-content:space-between;font-size:13px}
.readout{justify-content:center;font-size:12px}
.chat{margin-top:auto;padding-top:12px;border-top:1px solid #e2e8f0}
.preview{padding-top:8px}
.preview summary{cursor:pointer;font-weight:550}
.preview pre{margin:5px 0;padding:9px;background:#f5f7fa;white-space:pre-wrap;font:12px/1.55 ui-monospace,monospace;overflow-wrap:anywhere}
.plus{background:#ddf5e6;color:#0d624c}.minus{background:#ffe5e4;color:#9d2a29}
.preview .row{position:sticky;bottom:0;padding:10px 0;background:white}
@container(max-width:715px){.layout{grid-template-columns:1fr}.linebar button{padding:6px}.linebar{gap:3px}.chat{margin-top:0}.fields{gap:9px}}
</style>
