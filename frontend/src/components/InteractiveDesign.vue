<script setup>
import { computed, nextTick, ref, watch, defineAsyncComponent } from 'vue'
import { ArrowRight, Check, Plus, RefreshCw, Trash2 } from '@lucide/vue'
import { setupText as tr } from '../utils/guidedSetup'
import { copy, modelDesign, addObject, coords, studyOptions, displayValue, toSI, numberText, samePlan } from '../lib/planDesign'
import { usePlanDraft } from '../lib/usePlanDraft'
import PlanThumbnail from './PlanThumbnail.vue'
import {sketchIds, localPads,sourceLabel} from '../lib/planGallery'
import {maximumGoal,maximums,scopeMismatch,ventolaId} from '../lib/projectIntent'
import PlanSketch from './PlanSketch.vue'
import EngineeringGoals from './EngineeringGoals.vue'
import SectionHelp from './SectionHelp.vue'

const ProjectSteps=defineAsyncComponent(()=>import('./ProjectSteps.vue'))
const props=defineProps({context:{type:Object,required:true}, locked:Boolean, guided:Boolean})
const guiding=ref(props.guided)
const drawing=ref(false)
const emit=defineEmits(['saved','editing'])
const label=o=>tr(o.en,o.zh)
const {ctx,base,local,doc,design,preview,dirty,blocked,busy,error,notice,invalid,review,differences,savedDifferences,pending,shared,
  exactProposal,show,refresh,cancel,confirm,edit,dismiss,reset,download,share,nativePreview,prepare,awaitSuggestion}=usePlanDraft(props,emit,label,drawing)
const catalog=props.context.catalog
const model=computed(()=>catalog.models[design.value.model])
const selected=ref('')
const active=computed(()=>design.value.objects.find(o=>o.id===selected.value)||design.value.objects[0])
const options=computed(()=>studyOptions(design.value,catalog,label))
const sweep=computed(()=>design.value.sweep)
const target=computed(()=>options.value.find(o=>o.target===sweep.value?.target&&o.field===sweep.value?.field))
const sharedSame=computed(()=>samePlan(shared.value,design.value))
const locked=computed(()=>blocked.value||busy.value||props.locked)
const showFooter=computed(()=>!drawing.value&&(!nativePreview.value||blocked.value)&&
  (!guiding.value||!ctx.value.plan.document.design||dirty.value||blocked.value||review.value||preview.value))
const reviewBox=ref(null),steps=ref(null),pads=ref([]),skipped=ref(false),override=ref(false)
const pictures=computed(()=>sketchIds(design.value))
const isVentola=computed(()=>ctx.value.observed.template===ventolaId && design.value.model==='cooling')
const mismatch=computed(()=>isVentola.value?scopeMismatch(design.value):null)
const selectedGoal=computed(()=>maximumGoal(design.value))
const scopeName=i=>i===0?tr('Entire aluminium','整个铝件'):tr('Heated patch only','仅加热面')
const sketchDiff=rows=>rows.filter(x=>!x.key.startsWith('sketch/'))
const initialChanges=computed(()=>sketchDiff(savedDifferences.value))
const physicalChanges=computed(()=>sketchDiff(differences.value))
const needsChoice=computed(()=>pads.value.length&&!skipped.value||mismatch.value!=null&&!override.value)
watch([review,mismatch],()=>{skipped.value=false;override.value=false})
watch([drawing,review,pictures,()=>ctx.value.case_path],async(_,__,cleanup)=>{
  let alive=true
  cleanup(()=>alive=false)
  if(drawing.value)return
  try{
    const rows=await localPads(ctx.value.case_path,pictures.value)
    if(alive)pads.value=rows
  }catch{if(alive)pads.value=[]}
},{immediate:true})
async function resume(id){
  cancel();guiding.value=true
  await nextTick()
  if(id==null)steps.value?.restoreGoal()
  else steps.value?.openBoard(id)
}
function labelChange(c){
  const i=maximums.findIndex(name=>c.key==='goal/'+name)
  return i>=0?scopeName(i)+' · '+tr('Max T','最高温度'):c.name
}
const shareable=computed(()=>dirty.value&&!sharedSame.value&&!samePlan(design.value,base.value.design))
const proposalLink=computed(()=>ctx.value.review.changes.some(r=>r.status==='pending'&&!r.stale&&r.external_flow))
watch(()=>dirty.value||review.value||drawing.value||busy.value||blocked.value||Boolean(preview.value||nativePreview.value),
  v=>emit('editing',v),{immediate:true})
watch(review,async value=>{if(value){await nextTick();reviewBox.value?.scrollIntoView({block:'center'})}})
function changeModel(e){
  const next=e.target.value
  e.target.value=design.value.model
  if(!window.confirm(tr('Replace this scenario’s parameters, objects and study in the draft? The saved Plan will stay unchanged.',
    '替换草稿中的场景参数、对象和工况？已保存的方案保持不变。')))return
  const previous=design.value
  local.value.design=next===ctx.value.observed.initial.model?copy(ctx.value.observed.initial):modelDesign(next)
  for(const key of ['materials','boundaries','physics','brief','sketch_id','extra_sketch_ids'])design.value[key]=previous[key]
  if(previous.goals?.length) design.value.goals=copy(previous.goals)
  selected.value=''
}
const lengthUnit=ref('m')
const flowUnit=ref('m³/s')
const lengthSelectable=computed(()=>['channel','backward_step','cht_two_layer','car_aero'].includes(design.value.model))
function unitFor(key){
  const unit=catalog.fields[key]?.unit
  if(unit==='m'&&lengthSelectable.value)return lengthUnit.value
  return key==='flow_m3_s'&&design.value.model==='channel'?flowUnit.value:unit
}
const basisLabel=basis=>({
  native:tr('Saved native input','已保存的原生输入'),
  configuration:tr('Saved configuration intent','已保存的配置意图'),
  cad:tr('Adopted CAD parameter','已采用的 CAD 参数')
})[basis]
function setNumber(values,key,e){
  if(e.target.value==='')delete values[key]
  else values[key]=toSI(e.target.valueAsNumber,unitFor(key))
}
function add(kind){selected.value=addObject(design.value,kind,label(catalog.objects[kind]))}
function remove(){
  if(!active.value||!window.confirm(tr('Remove from draft','从草稿移除')+' · '+active.value.name+'?'))return
  if(sweep.value?.target===active.value.id)design.value.sweep=null
  design.value.objects=design.value.objects.filter(o=>o.id!==active.value.id)
  selected.value=''
}
function focus(key){
  const el=document.getElementById('plan-'+key)
  el?.focus();el?.select()
}
function startSweep(){
  const o=options.value.find(o=>o.field==='flow_m3_s')||options.value[0]
  design.value.sweep={target:o.target,field:o.field,count:2,values:[],objective:'',constraint:''}
}
function selectField(id){
  const o=options.value.find(row=>row.id===id)
  Object.assign(sweep.value,{target:o.target,field:o.field,values:[]})
}
function setPoint(i,e){
  const s=sweep.value, values=Array.from({length:s.count},(_,j)=>j===i?(e.target.value===''?null:toSI(e.target.valueAsNumber,unitFor(s.field))):s.values[j]??null)
  s.values=values.every(v=>v==null)?[]:values
}
function count(e){
  const n=e.target.valueAsNumber
  if(!Number.isInteger(n)||n<2||n>50){e.target.value=sweep.value.count;return}
  if(sweep.value.values.length>n&&!window.confirm(tr('Remove the extra draft points?','移除多余的草稿工况？'))){e.target.value=sweep.value.count;return}
  sweep.value.count=n
  if(sweep.value.values.length>n)sweep.value.values=sweep.value.values.slice(0,n)
}
function restoreShared(){
  if(dirty.value&&!window.confirm(tr('Replace the local parameters with the shared draft?','用共享草稿替换本地参数？')))return
  local.value.design=copy(shared.value)
}
function studyText(study,point){
  return study.parameters.map(p=>p.name+' '+(point.values[p.id]??'—')+' '+p.unit).join(' · ')
}
function previewChanges(){review.value=true}
</script>
<template>
  <section class="interactive" data-testid="interactive-design">
    <div class="top">
      <div>
        <h2>{{ doc.title || tr('Engineering design','工程方案') }}</h2>
        <span>{{ ctx.observed.solver || tr('Solver to confirm','求解器待确认') }} · {{ tr('Plan','方案') }} {{ ctx.plan.revision.slice(0,10) }} {{ dirty?tr('· Unsaved draft','· 未保存草稿'):'' }}</span>
      </div>
      <div class="inline" v-if="!drawing">
        <button type="button" @click="nativePreview=null;guiding=!guiding">{{ guiding?tr('All parameters','全部参数'):tr('Guided plan','分步规划') }}</button>
        <button type="button" @click="refresh" :disabled="busy||blocked"><RefreshCw :size="14"/> {{ tr('Codex suggestions','Codex 建议') }} {{ pending.length||'' }}</button>
      </div>
    </div>
    <div v-if="pending.length&&!preview&&!drawing" class="inline">
      <button v-for="r of pending" :key="r.id" @click="show(r)" :disabled="locked">{{ tr('Preview','预览') }} · {{ r.summary }}</button>
    </div>
    <p v-if="proposalLink">{{ tr('Review the external flow suggestion above.','请在上方外流区核对建议。') }}</p>
    <div v-if="shared&&!sharedSame&&!preview&&!drawing&&!nativePreview" class="inline">
      <button @click="restoreShared" :disabled="locked">{{ tr('Load shared parameters','加载共享参数') }}</button>
      <span>{{ tr('Review the shared draft before saving.','保存前请核对共享草稿。') }}</span>
    </div>
    <p v-if="error" class="warning" role="alert">{{ error }}</p>
    <p v-if="notice" role="status">{{ notice }}</p>
    <p v-if="props.locked">{{ tr('Review or discard the external flow draft first.','请先确认或取消外流域草稿。') }}</p>
    <p v-if="preview" class="flag">{{ tr('Suggestion preview','建议预览') }} · {{ preview.change.summary }}</p>
    <div v-if="!drawing&&!preview&&pads.length" class="flag" data-testid="pad-warning">
      <b>{{tr('Local drawings not attached','本机图稿尚未附到方案')}}</b>
      <button v-for="pad in pads" :key="pad.id" :disabled="locked" @click="resume(pad.id)">{{sourceLabel(pad.source)}} · {{tr('Resume','继续编辑')}}</button>
      <label v-if="review"><input type="checkbox" v-model="skipped" data-testid="skip-pads"/>{{tr('Keep these local for now','本次不附，保留本机暂存')}}</label>
    </div>
    <ProjectSteps ref="steps" v-if="guiding&&!preview" v-show="!review"  :context="ctx" :design="design" :disabled="locked"
      :shareable="shareable&&!invalid.length" :dirty="dirty" :shared-same="sharedSame" :native-preview="nativePreview"
      @drawing="drawing=$event" @share="share" @ask="awaitSuggestion" @prepare="prepare" @cancel-native="nativePreview=null" />
    <fieldset v-if="!guiding" :disabled="locked||!!preview">
      <div class="columns">
        <div class="settings">
          <div class="inline">
            <label for="plan-scenario">{{ tr('Scenario','场景') }}</label>
            <SectionHelp :label="tr('Input sources','输入来源')" :summary="tr('Compare Plan values with saved inputs beside the sketch. Changes stay in your draft until confirmed.','可在示意图旁对照已保存的输入。确认前，修改仅保留在草稿中。')"/>
          </div>
          <select id="plan-scenario" :value="design.model" @change="changeModel">
              <option v-for="(m,k) of catalog.models" :key="k" :value="k">{{ label(m) }}</option>
          </select>
          <p v-if="design.model!==ctx.observed.initial.model">{{ tr('Planned scenario · confirm geometry and solver compatibility','计划场景 · 请核对几何与求解器适用性') }}</p>
          <div v-if="lengthSelectable" class="unit-choices">
            <label>{{ tr('Length unit','长度单位') }}
              <select v-model="lengthUnit" data-testid="length-unit"><option v-for="unit in ['m','mm']" :key="unit">{{ unit }}</option></select>
            </label>
            <label v-if="design.model==='channel'">{{ tr('Flow unit','流量单位') }}
              <select v-model="flowUnit" data-testid="flow-unit"><option v-for="unit in ['m³/s','L/min']" :key="unit">{{ unit }}</option></select>
            </label>
          </div>
          <div class="gridfields">
            <label v-for="key of model.fields" :key="key">
              {{ label(catalog.fields[key]) }}
              <span class="numeric"><input type="number" step="any" :id="'plan-'+key" :value="displayValue(design.values[key],unitFor(key))"
                @input="setNumber(design.values,key,$event)" placeholder="—"/><span>{{ unitFor(key) }}</span></span>
            </label>
          </div>
          <p v-if="design.model==='channel'&&ctx.observed.initial.model==='channel'&&!ctx.observed.facts?.length">{{ tr('Initial values from blockMeshDict, 0/U and 0/p. Flow uses the uniform velocity and cross-section.','初始值来自 blockMeshDict、0/U 和 0/p。流量由均匀入口速度和截面积换算。') }}</p>
          <p v-if="design.model==='mixer'">{{ tr('Added feeds are proposed objects. Verify their patches before use.','新增进料口仅用于规划，需核对实际边界。') }}</p>
          <div class="inline">
            <button type="button" v-for="kind in model.kinds" :key="kind" :disabled="design.objects.length>=40" @click="add(kind)"><Plus :size="14"/>{{ label(catalog.objects[kind]) }}</button>
          </div>
          <template v-if="active">
            <div class="inline"><select :aria-label="tr('Object','对象')" :value="active.id" @change="selected=$event.target.value">
              <option v-for="obj of design.objects" :key="obj.id" :value="obj.id">{{ obj.name }} · {{ obj.id }}</option>
            </select><button @click="remove" :aria-label="tr('Remove object','移除对象')"><Trash2 :size="15"/></button></div>
            <div class="gridfields">
              <label>{{ tr('Name','名称') }}<input v-model="active.name" maxlength="80"/></label>
              <label v-for="key of catalog.objects[active.kind].fields.filter(k=>!coords.includes(k))" :key="key">
                {{ label(catalog.fields[key]) }}
                <span class="numeric"><input type="number" step="any" :value="active.values[key]" @input="setNumber(active.values,key,$event)" placeholder="—"/><span>{{ catalog.fields[key].unit }}</span></span>
              </label>
            </div>
            <details :open="active.kind==='probe'" :key="active.id"><summary>{{ tr('Location and notes','位置和备注') }} · {{ coords.map(k=>active.values[k]??'—').join(', ') }} m</summary>
              <div class="gridfields xyz"><label v-for="key of coords" :key="key">{{ label(catalog.fields[key]) }} ({{ unitFor(key) }})
                <input type="number" step="any" :value="displayValue(active.values[key],unitFor(key))" @input="setNumber(active.values,key,$event)" placeholder="—"/>
              </label></div>
              <label>{{ tr('Location / condition to check','待确认的位置或条件') }}<input v-model="active.note" maxlength="300"/></label>
            </details>
          </template>
        </div>
        <div class="right">
          <PlanSketch :length-unit="lengthUnit" :design="design" :observed="ctx.observed" :selected="active?.id" @select="selected=$event" @field="focus"/>
          <details v-if="ctx.observed.facts?.length" open data-testid="plan-source-evidence">
            <summary>{{ tr('Sources for this Case','此算例的参数来源') }}</summary>
            <dl class="facts">
              <div v-for="row in ctx.observed.facts" :key="row.field">
                <dt>{{ label(catalog.fields[row.field]) }}</dt>
                <dd>{{ numberText(row.value) }} {{ catalog.fields[row.field].unit }}</dd>
                <small>{{ basisLabel(row.basis) }} · <code>{{ row.source }} · {{ row.selector }}</code></small>
              </div>
            </dl>
          </details>
          <label>{{ tr('Study objectives','研究目标') }}<textarea v-model="doc.objectives" rows="2" maxlength="16000" :placeholder="tr('What should this study establish?','希望通过计算验证什么？')"/></label>
          <details>
            <summary>{{ tr('Materials, boundaries & physics','材料、边界及物理模型') }}</summary>
            <p v-if="ctx.observed.patches.length">{{ tr('Saved boundary-field types','已保存的边界字段类型') }}</p>
            <div class="patches">
              <div class="pair" v-for="row of ctx.observed.patches" :key="(row.region||'')+'/'+row.name">
                <b>{{ row.region ? row.region+' / ' : '' }}{{ row.name }}</b>
                <span>{{ ['U','p','T'].filter(field=>row[field]).map(field=>field+' '+row[field]).join(' · ') }}</span>
              </div>
            </div>
            <p v-if="ctx.observed.partial">{{ tr('Partial evidence. Check the original files.','此处只列出部分证据，请核对原文件。') }}</p>
            <label>{{ tr('Materials','材料') }}<input v-model="design.materials" maxlength="600"/></label>
            <label>{{ tr('Boundary intent','边界意图') }}<textarea v-model="design.boundaries" maxlength="600"/></label>
            <label>{{ tr('Solver & physical models','求解器与物理模型') }}<input v-model="design.physics" maxlength="600"/></label>
          </details>
          <details><summary>{{ tr('Modeling & verification','建模与验证') }}</summary>
            <label>{{ tr('Modeling plan','建模方案') }}<textarea v-model="doc.modeling_plan" maxlength="16000" rows="3"/></label>
            <label>{{ tr('Verification and validation','验证与确认') }}<textarea v-model="doc.validation_plan" maxlength="16000" rows="3"/></label>
          </details>
        </div>
      </div>
      <EngineeringGoals :design="design" :studies="ctx.studies.items" :path="ctx.case_path" :revision="ctx.case_revision" />
      <section class="studies">
        <div class="top"><h3>{{ tr('Parameter study','参数研究') }}</h3>
          <button v-if="!sweep" @click="startSweep"><Plus :size="14"/>{{ tr('Plan a sweep','规划工况') }}</button>
          <button v-else @click="design.sweep=null">{{ tr('Remove planned sweep','移除计划工况') }}</button>
        </div>
        <p v-if="!ctx.studies.available">{{ tr('Review the study card. Some definitions could not be read.','请检查研究卡片，部分定义无法读取。') }}</p>
        <section v-for="study in ctx.studies.items" :key="study.instance_id">
          <b>{{ study.name }} · {{ tr('Existing design points','已有设计点') }}</b>
          <div class="points"><div v-for="p in study.points" :key="p.id"><strong>{{ p.name }}</strong> {{ studyText(study,p) }}</div></div>
          <p v-for="m of study.metrics" :key="m.id">{{ m.name }} · {{ m.goal }} {{ m.lower!=null?'≥ '+m.lower:'' }} {{ m.upper!=null?'≤ '+m.upper:'' }} {{ m.unit }}</p>
        </section>
        <template v-if="sweep">
          <div class="gridfields">
            <label>{{ tr('Study parameter','研究参数') }}<select :value="target?.id" @change="selectField($event.target.value)"><option v-for="o of options" :key="o.id" :value="o.id">{{ o.title }} ({{ unitFor(o.field) }})</option></select></label>
            <label>{{ tr('Number of points','工况数') }}<input type="number" min="2" max="50" :value="sweep.count" @change="count"/></label>
          </div>
          <div class="points"><label v-for="i of sweep.count" :key="i">{{ tr('DP','工况 ') }}{{ i }} · {{ unitFor(sweep.field) }}<input type="number" step="any" :value="displayValue(sweep.values[i-1],unitFor(sweep.field))" @input="setPoint(i-1,$event)" placeholder="—"/></label></div>
          <div class="gridfields">
            <label>{{ tr('Objective','目标') }}<input v-model="sweep.objective" maxlength="400"/></label>
            <label>{{ tr('Constraint','约束') }}<input v-model="sweep.constraint" maxlength="400"/></label>
          </div>
          <p>{{ sweep.values.length?tr('Plan only. Review separately in Parameter study.','仅规划工况，请在参数研究中独立核对。'):tr('Point values still to confirm. No design points will be created.','工况值待确认，保存方案不会创建设计点。') }}</p>
        </template>
      </section>
    </fieldset>
    <div class="review" ref="reviewBox" v-if="review" data-testid="plan-diff">
      <h3>{{ ctx.plan.document.design?tr('Compared with saved Plan','与已保存方案对比'):tr('Changes to initial parameters','相对初始参数的修改') }} · {{ ctx.case_path.split('/').pop() }}</h3>
      <div v-if="pictures.length" class="inline">
        <PlanThumbnail v-for="(id,i) in pictures" readonly :key="id" :id="id" :index="i" :context="ctx"/>
      </div>
      <section v-if="isVentola&&selectedGoal" class="scope-review" data-testid="review-target">
        <b>{{tr('Acceptance','验收范围')}}</b>
        {{scopeName(maximums.indexOf(selectedGoal.name))}} · {{tr('Max temperature','最高温度')}} &lt; {{selectedGoal.limit}} °C
        <div v-if="mismatch!=null" role="alert" class="warning">
          {{tr('Requested','需求为')}} {{scopeName(mismatch)}}{{tr('. Confirm this change.', '，与当前监测对象不一致。')}}
          <button v-if="!preview" @click="resume(null)">{{tr('Restore requested scope','恢复需求范围')}}</button>
          <label><input type="checkbox" v-model="override"/>{{tr('Keep the changed scope','已核对，保留新范围')}}</label>
        </div>
      </section>
      <div v-for="change in physicalChanges" :key="change.key" class="line"><strong>{{ labelChange(change) }}</strong><del>{{ change.before }}</del><ArrowRight :size="14"/><span>{{ change.after }}</span></div>
      <p v-if="!differences.length">{{ tr('No parameter changes.','参数未修改。') }}</p>
      <details v-if="!ctx.plan.document.design" data-testid="plan-saved-comparison">
        <summary>{{ tr('First save includes initial parameters','首次保存将包含初始参数') }} · {{ tr('Compare with saved Plan','与已保存方案对比') }} ({{ initialChanges.length }})</summary>
        <div v-for="change in initialChanges" :key="change.key" class="line"><strong>{{ labelChange(change) }}</strong><del>{{ change.before }}</del><ArrowRight :size="14"/><span>{{ change.after }}</span></div>
      </details>
      <p v-if="preview&&!exactProposal">{{ tr('Keep unrelated edits by merging this suggestion into your draft first.','请先将建议合入草稿，保留其他未保存的编辑。') }}</p>
    </div>
    <p role="alert" v-if="invalid.length" class="warning">{{ invalid[0] }}</p>
    <footer v-if="showFooter" :class="{reviewing:review}">
      <div class="inline">
        <button v-if="dirty||blocked" @click="download">{{ tr('Export draft','导出草稿') }}</button>
        <button v-if="(dirty||blocked)&&!preview" @click="reset" :disabled="busy">{{ tr('Discard draft','放弃草稿') }}</button>
        <button v-if="!guiding&&!preview&&shareable" :disabled="locked||!!invalid.length" @click="share">{{ tr('Share design with Codex','与 Codex 共享参数') }}</button>
        <button v-if="preview" @click="dismiss" :disabled="locked">{{ tr('Dismiss','拒绝建议') }}</button>
        <button v-if="preview" @click="edit" :disabled="locked">{{ tr('Edit in draft','合入草稿编辑') }}</button>
        <button v-if="review" @click="cancel" :disabled="busy">{{ tr('Cancel','取消') }}</button>
        <button v-if="review" class="primary" :disabled="locked||!!invalid.length||!!needsChoice||(!!preview&&!exactProposal)" @click="confirm"><Check :size="15"/>{{ tr('Confirm plan','确认保存方案') }}</button>
        <button v-else class="primary" :disabled="locked||!!invalid.length||(!dirty&&!!ctx.plan.document.design)" @click="previewChanges">{{ tr('Review plan','核对方案') }}</button>
      </div>
      <p v-if="review">{{ tr('Saving updates this Plan only. Native inputs, mesh and solver each require separate review.','仅保存此方案。写入输入、划分网格和求解需分别核对。') }}</p>
    </footer>
  </section>
</template>
<style scoped>
.interactive{font-size:14px;line-height:1.5;overflow-wrap:anywhere;--blue:#245bba}
.top,.inline,.pair,.points{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.top,.pair{justify-content:space-between}
.top{margin-bottom:12px}
h2,h3,b,strong{font-weight:620;color:#172e4b}
h2{font-size:18px}h3{font-size:15px}
p,.top span,.pair span{font-size:13px;color:#526984}
p{margin:6px 0}
.columns{display:grid;grid-template-columns: minmax(0, .92fr) minmax(0, 1.15fr);gap:22px}
fieldset,.right,.settings{min-width:0}
.gridfields{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:0 12px}
.xyz{grid-template-columns:repeat(3,minmax(0,1fr))}
label,summary{display:block;color:#304765;font-size:13px;font-weight:550;margin:8px 0}
summary{display:list-item;cursor:pointer}
button,input,textarea,select{background:white;border:1px solid #c6d5e7;padding:7px 10px;border-radius:6px;color:#193450;line-height:1.4;font-weight:400;font-size:14px}
button{display:inline-flex;align-items:center;gap:5px;color:#184d98;padding:6px 11px;cursor:pointer}
button:hover{background:#eff6ff}button:disabled,fieldset:disabled button{opacity:.52;cursor:default}
.primary,.primary:hover{color:white;background:var(--blue);border-color:var(--blue)}
input,textarea,select{width:100%;margin-top:4px;display:block}
.inline select{width:auto;min-width:0;flex:1}
.unit-choices{display:flex;flex-wrap:wrap;gap:4px 16px}
.unit-choices label{display:flex;align-items:center;gap:6px;margin-bottom:0}
.unit-choices select{font-size:13px;width:auto;padding:3px 6px;margin:0}
.numeric{display:flex;align-items:center;margin-top:4px;border:1px solid #c6d5e7;border-radius:6px;background:white;overflow:hidden}
.numeric:focus-within{outline:2px solid #4176db}
.numeric input{margin:0;border:0;outline:none;min-width:0;padding-right:2px}
.numeric span{color:#516986;font-weight:400;white-space:nowrap;padding-right:9px}
.inline,.points{margin:8px 0}
.patches{max-height:134px;overflow:auto}
.facts{font-size:13px;margin:0}
.facts>div{display:grid;grid-template-columns:1fr auto;gap:2px 8px;padding:5px 0}
.facts dd{font-weight:600;white-space:nowrap;margin:0}
.facts small{grid-column:1/-1;color:#526984}
details,.studies{border-top:1px solid #e1e9f4;padding-top:4px;margin-top:10px}
.studies{padding-top:14px}
.points>div{background:#f1f6fc;padding:8px 13px;border-radius:6px;flex:1;min-width:130px}
.points strong{margin-right:8px;color:#1954aa}
.points label{width:124px;flex:auto;min-width:88px}
.scope-review{padding:9px 0;border-bottom:1px solid #dae5ef}.scope-review b{margin-right:12px}.flag label,.scope-review label{display:flex;gap:5px;align-items:center}.review,.flag{padding:10px 14px;border:1px solid #c9dffb;background:#f6faff;border-radius:8px;margin:10px 0}
.line{display:grid;grid-template-columns:1fr 1fr 16px 1fr;gap:8px;align-items:center;padding:6px 0;color:#155a53}
.line del{color:#935038;white-space:pre-wrap}
.line span{white-space:pre-wrap}
.warning{color:#a24516;background:#fff3e7;padding:8px}
footer{position:sticky;bottom:-1px;margin-top:12px;background:white;border-top:1px solid #dfe7ef;padding:4px 0}
footer.reviewing{position:static}
footer .inline{justify-content:flex-end}
footer p{text-align:right;font-size:12px}
@media(max-width:780px){.columns{grid-template-columns:1fr;gap:8px}}
@media(max-width:490px){.gridfields{grid-template-columns:1fr}.line{font-size:12px}.points{gap:4px}footer{position:static}}
</style>
