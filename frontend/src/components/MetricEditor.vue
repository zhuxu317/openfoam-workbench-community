<script setup>
import { computed, ref, watch } from 'vue'
import { Sparkles } from '@lucide/vue'
import { locale, uiText } from '../i18n/index.js'
import { describeMetric, metricRequest, reviewMatches } from '../utils/metricDraft'
import SectionHelp from './SectionHelp.vue'

const props=defineProps({
  plan:Object, observations:Object, review:Object, sources:Array, source:Object,
  rule:Boolean, quantity:Object, dirty:Boolean, disabled:Boolean, casePath:String,
  input:String, base:String
})
const emit=defineEmits(['reference','select','output'])
const tr=(en,zh)=>locale.value==='zh-CN'?zh:en
const newId=prefix=>prefix+'_'+crypto.randomUUID().replaceAll('-','').slice(0,12)
const kind=computed(()=>props.rule?'criterion':'quantity')
const rows=computed(()=>props.rule?props.plan.criteria || []:props.plan.quantities)
const active=ref('')
const row=computed(()=>props.rule?rows.value.find(c=>c.id===active.value) || rows.value[0]:props.quantity)
const quantities=computed(()=>props.plan.quantities.filter(q=>q.id!==row.value?.id))
const description=ref(''), warning=ref(''), ticket=ref(null)
const residuals=computed(()=>props.sources.flatMap(s=>(s.convergence?.samples||[]).flatMap(sample=>
  Object.keys(sample.residuals).map(field=>({key:[s.id,sample.source,field].join('/'),source_id:s.id,
    log:sample.source, field, name:s.label+' · '+sample.source+' · '+field})))))
const observed=computed(()=>props.observations?.[props.rule?'criteria':'quantities']?.[row.value?.id])
const mode=computed(()=>row.value?.expression?'expression':row.value?.residual?'residual':row.value?.table_id?'table':'field')
const selected=computed(()=>quantities.value.find(q=>q.id===row.value?.quantity_id))
const inputUnit=computed(()=>row.value?.metric==='relative_range'?'%':selected.value?.unit)
const key=computed(()=>['ofw:metric',props.casePath,kind.value].join(':'))
watch(key,()=>{
  try{ticket.value=JSON.parse(sessionStorage.getItem(key.value))}catch{ticket.value=null}
},{immediate:true})
const pending=computed(()=>!props.disabled && reviewMatches(props.review,ticket.value,rows.value,props.base,props.input,kind.value))
function describe(row){
  const name=id=>props.plan.quantities.find(q=>q.id===id)?.name || id
  if(row.quantity_id)return [row.name,name(row.quantity_id),row.window+' '+tr('samples','个样本'),row.metric==='relative_range'?tr('relative range','相对极差'):tr('range','极差'),'< '+row.threshold+' '+row.unit].join(' · ')
  const expr=row.expression
  const value=expr?[name(expr.left),expr.op,name(expr.right)].join(' '):row.residual?[row.residual.log,row.residual.field].join(' · '):[row.field,row.operation,row.series].filter(Boolean).join(' · ')
  return [row.name,value,row.unit].filter(Boolean).join(' · ')
}
watch(()=>row.value?.id,()=>{description.value='';warning.value=''})
const reason=computed(()=>{
  const strings={
    missingSource:['Missing source','没有对应来源'],definitionOnly:['Definition only','仅保存定义'],
    sourceChanged:['Check source or mesh','请核对来源或网格'],historical:['Historical result','历史结果'],
    incomplete:['Incomplete data','数据不完整'],restart:['Restart or repeated step','重启或重复步'],
    axisMismatch:['Samples do not align','采样步不一致'],zeroDivision:['Zero divisor','除数为零'],
    missingSeries:['Column not found','找不到数据列'],notTimeSeries:['Select a time or iteration series','请选择时间或迭代序列'],
    unverified:['Run provenance unverified','结果与输入未核实'],shortWindow:['Too few samples','采样数不足'],
    invalid:['No finite value','没有有限值']
  }
  return tr(...(strings[observed.value?.reason]||['Insufficient evidence','证据不足']))
})
function addRule(){
  if(rows.value.length>=100)return
  const q=quantities.value[0]
  const item={id:newId('criterion'),name:tr('Range','极差'),window:20,threshold:null,quantity_id:q?.id||'',unit:q?.unit||'',metric:'range'}
  ;(props.plan.criteria??=[]).push(item)
  active.value=item.id
}
function selectSource(event){
  const id=event.target.value
  if(id==='@table'){event.target.value=row.value.quantity_id;emit('output');return}
  const residual=residuals.value.find(r=>r.key===id)
  if(residual){
    const {source_id,log,field}=residual
    let q=props.plan.quantities.find(q=>q.residual?.source_id===source_id && q.residual.log===log && q.residual.field===field)
    if(!q){
      if(props.plan.quantities.length>=100){warning.value=uiText('results.objectsLimit');return}
      q={id:newId('quantity'),name:residual.name.slice(-160),unit:'1',residual:{source_id,log,field}}
      props.plan.quantities.push(q)
    }
    row.value.quantity_id=q.id
  }else row.value.quantity_id=id
  row.value.unit=inputUnit.value || ''
}
function formula(expression){
  Object.assign(row.value,{expression,residual:null,field:'',operation:'',table_id:'',series:'',location_id:'',native_object:'',unit:''})
}
function changeMode(event){
  if(event.target.value==='expression')formula({left:quantities.value[0]?.id||'',op:'-',right:quantities.value[1]?.id||''})
  else Object.assign(row.value,{expression:null,unit:''})
}
function interpret(){
  const change=describeMetric(description.value,quantities.value,row.value,props.rule)
  if(!change){warning.value=tr('Use unique quantity names and units, or ask Codex.','请使用唯一的工程量名称及其单位，或询问 Codex。');return}
  if(props.rule)Object.assign(row.value,change)
  else formula(change)
  warning.value=''
}
function ask(event){
  if(!row.value)return
  const draftId=crypto.randomUUID()
  const context=metricRequest({row:row.value,rows:props.plan.quantities,rule:props.rule,dirty:props.dirty,
    description:description.value,revision:props.base,input:props.input,source:props.source,draftId,zh:locale.value==='zh-CN'})
  ticket.value={draftId,base:props.base,input:props.input,kind:kind.value,row:JSON.parse(JSON.stringify(row.value))}
  try{sessionStorage.setItem(key.value,JSON.stringify(ticket.value))}catch{warning.value=tr('Keep this tab open.','请保持此页面打开。')}
  emit('reference',{casePath:props.casePath,sourceElement:event.currentTarget,target:'recommendation',prompt:context.prompt,
    reference:{kind:'results',id:kind.value+':'+row.value.id,label:row.value.name || kind.value,source:'post_processing',details:context.details}})
}
function useReview(){
  if(!pending.value)return
  const item=JSON.parse(JSON.stringify(props.review.item))
  if(!props.rule && ticket.value.row.notes)item.notes=ticket.value.row.notes
  rows.value.splice(rows.value.findIndex(q=>q.id===item.id),1,item)
  if(props.rule)active.value=item.id
  else emit('select',item.id)
  clearTicket()
}
function clearTicket(){
  ticket.value=null
  try{sessionStorage.removeItem(key.value)}catch{}
}
</script>
<template>
  <section class="metrics" :data-testid="rule?'criterion-editor':'metric-editor'">
    <template v-if="rule">
      <div class="bar">
        <button type="button" :disabled="disabled || rows.length>=100" @click="addRule">{{tr('Add convergence','添加收敛判据')}}</button>
        <SectionHelp :label="tr('Sample window','采样窗口')" :summary="tr('Range = maximum − minimum. Relative range divides by the largest absolute value in the window.','极差为最大值减最小值。相对极差除以窗口内最大的绝对值。')" />
      </div>
      <select v-if="rows.length" :value="row.id" :aria-label="tr('Criterion','判据')" @change="active=$event.target.value">
        <option v-for="r in rows" :key="r.id" :value="r.id">{{r.name}}</option>
      </select>
    </template>
    <fieldset v-if="row" :disabled="disabled">
      <template v-if="rule">
        <label>{{tr('Rule name','判据名')}}<input v-model="row.name" maxlength="160"></label>
        <label>{{tr('Series','序列')}}<select :aria-label="tr('Series','序列')" :value="row.quantity_id" @change="selectSource">
          <option value="" disabled>{{tr('Select source','选择来源')}}</option>
          <option v-for="q in quantities" :key="q.id" :value="q.id">{{q.name}} · {{q.unit||'—'}}</option>
          <optgroup v-if="residuals.length" :label="tr('Initial residual','初始残差')">
            <option v-for="r in residuals" :key="r.key" :value="r.key">{{r.name}}</option>
          </optgroup>
          <option v-if="sources.some(s=>s.tables.length)" value="@table">{{tr('Name an output…','关联结果列…')}}</option>
        </select></label>
        <label>{{tr('Last samples','连续样本数')}}<input v-model.number="row.window" type="number" min="2" step="1" max="100000"></label>
        <select v-model="row.metric" :aria-label="tr('Metric','统计量')" @change="row.unit=inputUnit || ''">
          <option value="range">{{tr('Range','极差')}}</option><option value="relative_range">{{tr('Relative range','相对极差')}}</option>
        </select>
        <label>{{tr('Below','小于')}} {{row.unit}}<input v-model.number="row.threshold" type="number" step="any" min="0"></label>
        <button type="button" @click="plan.criteria.splice(rows.indexOf(row),1);active=''">{{tr('Remove criterion','删除判据')}}</button>
      </template>
      <template v-else>
        <label v-if="mode==='field' || mode==='expression'">{{tr('Definition','定义')}}
          <select :value="mode" @change="changeMode">
            <option value="field">{{tr('Field or operation','场或操作')}}</option>
            <option value="expression">{{tr('Two quantities','两个工程量')}}</option>
          </select>
        </label>
        <template v-if="row.expression">
          <template v-for="side in ['left','right']" :key="side">
            <select v-if="side==='right'" v-model="row.expression.op" :aria-label="tr('Operator','运算符')" @change="row.unit=''">
              <option v-for="op in ['+','-','*','/']" :key="op" :value="op">{{op}}</option>
            </select>
            <select v-model="row.expression[side]" :aria-label="side==='left'?tr('First quantity','第一个量'):tr('Second quantity','第二个量')" @change="row.unit=''">
              <option value="" disabled>{{tr('Choose a quantity','选择工程量')}}</option>
              <option v-for="q in quantities" :key="q.id" :value="q.id">{{q.name}} · {{q.unit||'—'}}</option>
            </select>
          </template>
        </template>
        <output v-else-if="row.residual">{{row.residual.log}} · {{row.residual.field}} · 1</output>
        <output v-else-if="row.table_id">{{row.series}}</output>
        <slot />
      </template>
      <details>
        <summary>{{tr('Describe in words','用一句话描述')}}</summary>
        <textarea v-model="description" maxlength="400" :placeholder="rule?tr('Last 20 samples, Δp range below 0.5 Pa','连续20个采样步，压降极差小于0.5 Pa'):tr('Inlet pressure - outlet pressure','入口平均压力减出口平均压力')" />
        <button type="button" :disabled="!description.trim()" @click="interpret">{{tr('Fill draft','填入草稿')}}</button>
      </details>
      <button type="button" class="bar" @click="ask"><Sparkles :size="14" />{{uiText('project.askCodex')}}</button>
      <p v-if="warning" role="alert">{{warning}}</p>
    </fieldset>
    <div v-if="review?.status==='pending' && ticket?.draftId===review.draft_id">
      <details v-if="pending"><summary>{{tr('Review Codex draft','查看 Codex 草稿')}}</summary>
        <output>{{describe(ticket.row)}} → {{describe(review.item)}}</output>
        <details><summary>{{tr('Definition details','完整定义')}}</summary><pre>{{JSON.stringify(review.item,null,2)}}</pre></details>
        <button type="button" @click="useReview">{{tr('Use in draft','填入当前草稿')}}</button>
      </details>
      <p v-else role="alert">{{tr('Target changed. Request a fresh draft.','目标已变更，请重新请求。')}}</p>
      <button type="button" @click="clearTicket">{{tr('Dismiss','忽略')}}</button>
    </div>
    <output v-if="observed" data-testid="metric-observation">
      <template v-if="observed.status==='insufficient'">{{tr('Insufficient evidence','证据不足')}} · {{reason}}</template>
      <template v-else-if="rule">{{observed.status==='met'?tr('Criterion met','满足此判据'):tr('Not met','未满足')}} · {{Number(observed.value.toPrecision(6))}} {{observed.unit}} · {{observed.start}}–{{observed.end}} ({{observed.axis}})</template>
      <template v-else>{{observed.last[1]}} {{observed.unit}} · {{observed.samples}} {{tr('samples','个样本')}} {{observed.current?'':tr('· unverified','· 来源未核实')}}</template>
    </output>
    <p v-if="rule && rows.length">{{tr('Observation only. No global convergence or automatic stop.','仅评估所选判据，不代表全局收敛，不自动停算。')}}</p>
  </section>
</template>
<style scoped>
.metrics,fieldset,label{display:grid;gap:6px;min-width:0}
.metrics{padding:6px 0}
.bar{display:flex;align-items:center;gap:6px;flex-wrap:wrap}
input,select,textarea{border:1px solid #cbd5e1;min-width:0;width:100%;border-radius:4px;padding:4px 6px;font:inherit;background:white}
summary{cursor:pointer;color:#2456a0}
output,pre{padding:7px;background:#f1f5f9;white-space:pre-wrap;overflow-wrap:anywhere}
p{font-size:12px;color:#475569}p[role=alert]{color:#9f1239}
</style>
