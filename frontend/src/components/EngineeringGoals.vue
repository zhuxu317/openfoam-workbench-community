<script setup>
import { computed, ref, watch } from 'vue'
import axios from 'axios'
import { Trash2 } from '@lucide/vue'
import { setupText as tr } from '../utils/guidedSetup'
import { goalModes, comparisons, linkedGoal, goalText, readGoal, readingText } from '../lib/engineeringGoals'
import SectionHelp from './SectionHelp.vue'

const props = defineProps({design:Object, studies:Array, path:String, revision:String, readonly:Boolean})
const goals = computed(()=>props.design?.goals || [])
const available = computed(()=>(props.studies || []).flatMap(s=>s.metrics.map(m=>({
  label:s.name+' · '+m.name, goal:linkedGoal(s,m)
}))))
const suggestions = computed(()=>{
  const pressure = [tr('Pressure drop','压降'),'Pa','minimize']
  const flow = [tr('Outlet flow','出口流量'),'L/min','observe']
  const temperature = [tr('Peak temperature','最高温度'),'°C','lt']
  return ({
    channel:[pressure,flow], backward_step:[[tr('Reattachment length','再附着长度'),'m','observe'],pressure],
    mixer:[[tr('Mixing time','混合时间'),'s','minimize'],[tr('Torque','扭矩'),'N·m','observe']],
    cooling:[temperature,pressure], cht_two_layer:[temperature,[tr('Heat transfer rate','传热率'),'W','observe']],
    urban:[[tr('Pedestrian air temperature','行人高度气温'),'°C','lt'],[tr('Wind speed','风速'),'m/s','observe']],
    car_aero:[[tr('Drag coefficient','阻力系数'),'1','minimize'],[tr('Lift coefficient','升力系数'),'1','observe']],
    fire:[[tr('Heat release rate','热释放速率'),'kW','observe'],temperature]
  })[props.design?.model] || [pressure,flow,temperature]
})
function add(event){
  const [kind,index] = event.target.value.split('/')
  event.target.value=''
  const [name,unit,mode] = suggestions.value[index] || ['','','observe']
  const goal = kind==='study' ? {...available.value[index].goal} : {name,unit,mode,limit:null,source:null}
  props.design.goals = [...goals.value,goal]
}
function changeMode(goal, mode){
  goal.mode=mode
  if (!comparisons[mode]) goal.limit=null
}
const linked = computed(()=>[...new Set(goals.value.flatMap(g=>g.source?[g.source.study]:[]))])
const results = ref(null), busy = ref(false), failed = ref(false)
let sequence=0
watch(()=>[props.path,props.revision,linked.value.join('/'),props.design],()=>{
  sequence++
  results.value=null
  busy.value=failed.value=false
},{flush:'sync'})
async function compare(){
  const stamp=++sequence
  busy.value=true
  failed.value=false
  results.value=null
  const entries=await Promise.allSettled(linked.value.map(async id=>{
    const {data}=await axios.get('/api/systems/study',{params:{case_path:props.path,instance_id:id},timeout:30000})
    return [id,data]
  }))
  if(stamp!==sequence)return
  failed.value=entries.some(e=>e.status==='rejected')
  results.value=Object.fromEntries(entries.filter(e=>e.status==='fulfilled').map(e=>e.value))
  busy.value=false
}
const readings=computed(()=>goals.value.map(g=>readGoal(g,results.value?.[g.source?.study],props.path,props.revision)))
</script>
<template>
  <section class="goals">
    <div class="tools">
      <h3 v-if="!readonly">{{ tr('Engineering goals','工程目标') }}
        <SectionHelp :label="tr('Engineering goals','工程目标')"
          :summary="tr('Link a study metric to compare recorded values. Custom goals are for planning only.','关联参数研究指标可对照已有数值。自定义目标仅用于规划。')"
          :details="[tr('Thresholds apply to this Plan. Comparisons use the saved study and its original units. Saving a goal does not change the study or stop the solver.','阈值仅用于此方案。对照采用已保存研究及其原始单位。保存目标不会修改参数研究或停止求解器。')]"/>
      </h3>
      <select v-if="!readonly" :aria-label="tr('Add goal','添加目标')" :disabled="goals.length>=12" @change="add">
        <option value="" disabled selected>＋ {{ tr('Add goal','添加目标') }}</option>
        <optgroup v-if="available.length" :label="tr('Parameter study','参数研究')">
          <option v-for="(opt,i) in available" :key="i" :value="'study/'+i">{{ opt.label }} {{ opt.goal.unit }}</option>
        </optgroup>
        <optgroup :label="tr('Plan only','仅规划')">
          <option v-for="(opt,i) in suggestions" :key="i" :value="'preset/'+i">{{ opt[0] }} ({{ opt[1] }})</option>
          <option value="custom">{{ tr('Custom goal','自定义目标') }}</option>
        </optgroup>
      </select>
      <button type="button" v-if="linked.length" :disabled="busy" @click="compare">{{ busy?tr('Reading…','读取中…'):tr('Compare points','对照工况') }}</button>
    </div>
    <p v-if="failed" role="alert">{{ tr('Some studies could not be read. Retry the comparison.','部分研究读取失败，请重试。') }}</p>
    <p v-if="results && readings.some(rows=>rows.some(r=>r.screening))" class="caution">{{ tr('Screening results · scientific review pending','初筛结果 · 待工程复核') }}</p>
    <article v-for="(g,i) in goals" :key="i">
      <div v-if="readonly" class="tools"><strong>{{ g.name }}</strong>{{ goalText(g,tr) }}</div>
      <div v-else class="entry">
        <input v-model="g.name" maxlength="100" :aria-label="tr('Goal name','目标名称')" :placeholder="tr('Quantity','物理量')"/>
        <select :value="g.mode" :aria-label="tr('Criterion','判据')" @change="changeMode(g,$event.target.value)">
          <option v-for="(label,mode) in goalModes(tr)" :key="mode" :value="mode">{{ label }}</option>
        </select>
        <input v-if="comparisons[g.mode]" type="number" step="any" :value="g.limit" :aria-label="tr('Limit','阈值')" :placeholder="tr('Limit','阈值')" @input="g.limit=$event.target.value===''?null:$event.target.valueAsNumber"/>
        <input v-model="g.unit" :readonly="!!g.source" maxlength="40" :aria-label="tr('Unit','单位')" :placeholder="tr('Unit','单位')"/>
        <button type="button" class="remove" :aria-label="tr('Remove goal','移除目标')+' '+g.name" @click="design.goals.splice(i,1)"><Trash2 :size="15"/></button>
      </div>
      <div v-if="g.source" class="tools">
        <span>{{ g.source.study }} / {{ g.source.metric }}</span>
        <span v-if="results&&!readings[i].length" class="caution">{{ tr('Unavailable or changed · review source','无法对照或已变更 · 请核对来源') }}</span>
        <span v-for="r in readings[i]" :key="r.id" class="reading" :class="{met:r.met===true,miss:r.met===false,caution:r.stale}">
          {{ r.name }} · {{ readingText(r,g,tr) }}
          {{ r.met==null?'':r.met?tr('Met','达标'):tr('Missed','未达标') }}
        </span>
      </div>
    </article>
  </section>
</template>
<style scoped>
.goals{container-type:inline-size;min-width:0;margin:12px 0;padding:10px 0;border-block:1px solid #dde5ef;color:#233955;font-size:14px;overflow-wrap:anywhere}
.saved-goals .goals{margin:4px 0;padding:0;border:none}
.tools,.entry,h3{display:flex;align-items:center;gap:6px;flex-wrap:wrap}
h3{font-weight:600;margin:0 auto 0 0;font-size:15px;gap:2px}
input,select,button{min-width:0;max-width:100%;border:1px solid #c7d4e6;border-radius:5px;padding:5px 7px;background:white;color:inherit;font:inherit}
button,select{cursor:pointer}
button:disabled,select:disabled{opacity:.6;cursor:default}
button:hover,select:hover{background:#f1f6ff}
.tools select{width:9.5em;color:#2055ad}
.entry>*{flex:1 1 80px}
.entry input:first-child{flex:2 1 135px}
.entry .remove{flex:none;border:0;color:#526989;padding:8px}
article{margin-top:8px}
.entry+.tools{margin-top:5px}
.reading{padding:2px 6px;background:#f1f5f9;border-radius:4px;font-variant-numeric:tabular-nums}
.met{color:#086945;background:#e7f8f0}
.miss,.caution{color:#954506;background:#fff7e9}
@container (max-width:480px){.entry input:first-child{flex-basis:100%}.entry>*{flex-basis:64px}}
</style>
