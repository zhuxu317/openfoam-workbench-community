<script setup>
import { computed, ref } from 'vue'
import axios from 'axios'
import { ArrowLeft, ArrowRight, CheckCircle2, FileCheck2 } from '@lucide/vue'
import { setupText as tr } from '../utils/guidedSetup'
import { briefRequest } from '../lib/briefReview'
import { numberText, samePlan } from '../lib/planDesign'
import { creationInput, handoff, writeConfirmedSeed } from '../lib/confirmedPlan'
import { useCaseCreation, formatCaseRequestError } from '../lib/caseCreation'
import { tutorialFor } from '../lib/projectTutorials'

const props=defineProps({record:{type:Object,required:true}})
const emit=defineEmits(['back','busy'])
const mapping=computed(()=>handoff(props.record))
const seed=computed(()=>mapping.value.seed)
const destination=ref(''), failure=ref(''), checking=ref(false)
const explanations=computed(()=>({
  model:tr('Planning only. This plan has no matching reviewed Case template. Keep the confirmed version and compare designs in the Plan.','目前没有可直接套用的算例模板。可继续在方案中调整和比较设计。'),
  scope:tr('Choose exactly one temperature limit for the whole solid or the heated patch.','请选择一个限温范围，整个铝件或局部加热面。'),
  fields:tr('Check these values and units before creating a Case.','建例前请核对以下数值和单位。'),
  questions:tr('Resolve these open questions in the Plan first.','请先在方案里解决以下待核对项。'),
  speed:tr('Check cross-section and volume flow. The uniform inlet requires 0 < U ≤ 10 m/s.','请核对截面积和流量。均匀入口要求 0 < U ≤ 10 m/s。'),
  extra:tr('These parameters have no mapping. A standard template would lose them.','以下参数还没有对应设置，套用标准模板会遗漏它们。'),
  version:tr('Reopen the confirmed Plan version.','请重新打开已确认的方案版本。')
}))
const transfer=useCaseCreation({
  api:axios,key:'ofw:create-from-plan:'+props.record.planId+':'+props.record.version,
  onCreated(data){
    const url=new URL(location.origin)
    url.searchParams.set('project_case',data.path)
    url.searchParams.set('plan','guided')
    destination.value=url.href
    try{writeConfirmedSeed(data.path,seed.value)}
    catch{failure.value=tr('Created. Local transfer was unavailable. Review parameters manually in the copy.','已创建，但浏览器无法暂存参数，请在副本中手动核对。')}
    return true
  }
})
const name=ref(transfer.pending.value?.name||[seed.value?.model,'v'+props.record.version,crypto.randomUUID().slice(0,6)].join('_'))
async function create(){
  if(!seed.value||checking.value||destination.value)return
  checking.value=true
  emit('busy',true)
  failure.value=''
  try{
    const {data}=await axios.get('/api/codex-bridge/info',{timeout:6000})
    const result=await briefRequest('history',{workspace_id:data.workspace_id,plan_id:props.record.planId})
    const latest=result.versions[0]
    if(result.plan_id!==props.record.planId||latest?.version!==props.record.version||
       latest?.brief!==props.record.brief||!samePlan(latest?.plan,props.record.plan)){
      failure.value=tr('A newer or different version was found. Compare versions before creating a copy.','检测到更新或不同的方案，请返回比较版本后再创建。')
      return
    }
    await transfer.create(creationInput(name.value.trim(),seed.value.template))
  }catch(e){failure.value=formatCaseRequestError(e)}
  finally{checking.value=false;emit('busy',false)}
}
</script>
<template>
  <article data-testid="plan-transfer">
    <button type="button" @click="emit('back')" :disabled="checking||transfer.busy.value"><ArrowLeft :size="15"/>{{tr('Plan','方案')}} v{{record.version}}</button>
    <h2><FileCheck2 :size="20"/>{{record.plan.title}}</h2>
    <template v-if="seed">
      <h3>{{tutorialFor(seed.template)?.title}}</h3>
      <dl>
        <div v-for="row in record.plan.parameters" :key="row.id">
          <dt>{{row.label}}</dt><dd>{{numberText(row.value)}} {{row.unit}}</dd>
        </div>
        <div v-if="mapping.speed!=null"><dt>{{tr('Derived inlet speed','换算入口速度')}}</dt><dd>{{numberText(mapping.speed)}} m/s</dd></div>
      </dl>
      <p>{{tr('Only the listed parameters transfer to an independent template. Review them in Project before applying inputs.','独立副本只带入上列参数。进入项目后请核对，再决定是否应用设置。')}}</p>
      <div v-if="destination" class="row">
        <CheckCircle2 :size="18"/>{{name}}
        <a class="primary" data-testid="open-prepared-case" :href="destination" target="_blank" rel="noopener">{{tr('Review in Project','进入项目核对')}} <ArrowRight :size="15"/></a>
      </div>
      <form v-else @submit.prevent="create" class="row">
        <label>{{tr('Case name','算例名')}} <input required maxlength="64" data-testid="confirmed-case-name" v-model="name" :disabled="checking||!!transfer.pending.value"></label>
        <button class="primary" data-testid="create-confirmed-case" :disabled="checking||transfer.busy.value">{{transfer.pending.value?tr('Retry same request','重试原请求'):tr('Create independent copy','创建独立副本')}}</button>
        <button v-if="transfer.pending.value" type="button" :disabled="checking||transfer.busy.value" @click="transfer.check()">{{tr('Check request','查询创建状态')}}</button>
      </form>
    </template>
    <template v-else>
      <p data-testid="plan-limit">{{explanations[mapping.issue]}}</p>
      <ul><li v-for="item in mapping.missing||record.plan.questions" :key="item">{{item}}</li></ul>
    </template>
    <p v-if="failure||transfer.error.value" role="alert">{{failure||transfer.error.value}}</p>
  </article>
</template>
<style scoped>
article{max-width:760px;margin:auto;color:#203450}button,a,input{padding:8px 12px;border:1px solid #cad6e6;border-radius:6px;background:white;color:#264a78;max-width:100%}
h2,button,.row,a{display:flex;align-items:center;gap:8px;flex-wrap:wrap}h2{margin:20px 0;font-size:17px;font-weight:650}h3{font-weight:600}
.row{margin:18px 0 8px}.row label{max-width:100%}.primary{background:#225bd2;color:#fff;border-color:#225bd2}
dl{padding:6px 14px;background:#f4f7fb;border-radius:6px;margin:10px 0 12px}dl div{display:flex;justify-content:space-between;gap:12px;padding:7px 0}dd{font-variant-numeric:tabular-nums}p{color:#445979}ul{padding:12px 22px;list-style:disc}button:disabled{opacity:.55}p[role=alert]{color:#a03321}
</style>
