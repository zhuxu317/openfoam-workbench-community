<script setup>
import { computed, ref } from 'vue'
import { ClipboardCheck, ArrowRight } from '@lucide/vue'
import { setupText as tr } from '../utils/guidedSetup'
import { readConfirmedSeed, clearConfirmedSeed } from '../lib/confirmedPlan'
import { samePlan, copy, issues, numberText } from '../lib/planDesign'
import { setMaximum, scopeMismatch, ventolaId } from '../lib/projectIntent'

const props=defineProps({context:Object,design:Object,dirty:Boolean,disabled:Boolean,fields:Array})
const emit=defineEmits(['adopt'])
const path=props.context.case_path
const seed=ref(readConfirmedSeed(path))
const label=field=>tr(field.en,field.zh)
const issue=ref('')
const candidate=computed(()=>{
  const data=seed.value, {catalog,observed}=props.context
  if(!data||data.model!==props.design.model||observed.initial.model!==data.model||
    data.template&&data.template!==observed.template||typeof data.brief!=='string'||data.brief.length>2000||
    !data.fields||Object.keys(data.fields).some(key=>!props.fields.includes(key)))return null
  const plan=copy(props.design)
  plan.brief=data.brief
  Object.assign(plan.values,data.fields)
  if(data.goal!=null){
    if(observed.template!==ventolaId||![0,1].includes(data.goal.target)||
        !Number.isFinite(data.goal.limit)||data.goal.limit<=-273.15)return null
    setMaximum(plan,data.goal.target,data.goal.limit)
  }
  return issues(plan,catalog,label,tr).length?null:plan
})
const locked=computed(()=>props.dirty||props.context.shared.design||props.context.plan.document.design)
function close(){
  if(samePlan(readConfirmedSeed(path),seed.value))clearConfirmedSeed(path)
  seed.value=null
}
function adopt(){
  if(props.disabled||locked.value||!candidate.value)return
  if(!samePlan(readConfirmedSeed(path),seed.value)){
    issue.value=tr('This request changed. Reopen the page to review it.','待填入的方案已变化，请重新打开页面核对。')
    return
  }
  emit('adopt',copy(candidate.value))
  close()
}
</script>

<template>
  <section v-if="seed" class="proposal" data-testid="confirmed-plan-review">
    <header><ClipboardCheck :size="16"/>{{tr('Confirmed plan','已确认方案')}} v{{seed.version}}</header>
    <p v-if="locked">{{tr('Existing design or draft kept. Automatic replacement is disabled.','已保留现有方案或草稿，无法直接覆盖。')}}</p>
    <p v-else-if="!candidate">{{tr('Check that this copy supports the selected parameters.','请核对当前副本是否支持所选参数。')}}</p>
    <template v-else>
      <p>{{candidate.brief}}</p>
      <dl>
        <template v-for="(value,key) in seed.fields" :key="key">
          <dt>{{label(context.catalog.fields[key])}}</dt>
          <dd><span v-if="design.values[key]!==value">{{numberText(design.values[key])}} → </span>
            {{numberText(value)}} {{context.catalog.fields[key].unit}}</dd>
        </template>
        <template v-if="seed.goal">
          <dt>{{seed.goal.target===0?tr('Aluminium peak','铝件最高温度'):tr('Heated patch peak','加热面最高温度')}}</dt>
          <dd>&lt; {{seed.goal.limit}} °C</dd>
        </template>
      </dl>
      <p role="alert" v-if="scopeMismatch(candidate)!=null">{{tr('Review the target location against your brief.','请核对限温位置是否与需求一致。')}}</p>
    </template>
    <p v-if="issue" role="alert">{{issue}}</p>
    <footer>
      <button type="button" data-testid="dismiss-confirmed-plan" @click="close" :disabled="disabled">{{tr('Skip','跳过')}}</button>
      <button v-if="candidate&&!locked&&!issue" type="button" class="apply" data-testid="apply-confirmed-plan" @click="adopt" :disabled="disabled">{{tr('Use in draft','填入草稿')}} <ArrowRight :size="14"/></button>
    </footer>
  </section>
</template>

<style scoped>
.proposal{margin:10px 0;padding:14px;border:1px solid #bdd2f2;border-radius:6px;background:#f7faff;font-size:14px;line-height:1.5;overflow-wrap:anywhere}
header,footer,button{display:flex;align-items:center;flex-wrap:wrap;gap:6px}
header{font-weight:600;color:#205196}
p{margin:6px 0}
dl{margin:10px 0;display:grid;grid-template-columns:minmax(80px,1fr) minmax(105px,1fr);gap:4px 10px;max-width:520px;font-size:13px}
dd{margin:0;font-variant-numeric:tabular-nums;font-weight:600}
dd span{color:#536986;font-weight:400}
[role=alert]{color:#903908}
footer{justify-content:flex-end}
button{border:1px solid #bfd0e5;border-radius:5px;background:white;color:#204a83;padding:6px 12px;cursor:pointer}
.apply{background:#205dd0;color:white;border-color:#205dd0}
button:disabled{opacity:.6;cursor:default}
</style>
