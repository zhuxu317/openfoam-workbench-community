<script setup>
import { computed } from 'vue'
import { uiText } from '../i18n/index.js'
import { setupText as tr } from '../utils/guidedSetup'
import { locationSourceState, quantityTable, fieldUnit, objectUnit } from '../utils/postProcessingObjects'

const props = defineProps({
  section:String, source:Object, sources:Array, form:Object, dirty:Boolean, inputChanged:Boolean,
})
defineEmits(['inspect'])
const time = defineModel('time')
const times = computed(() => [...new Set(props.source.fields.map(f=>f.time))])
const fields = computed(() => props.source.fields.filter(f=>f.time===(time.value || times.value.at(-1))))
const controls = computed(() => props.source.convergence?.controls || [])
const criteria = computed(() => controls.value.filter(row=>row.kind==='residualControl'))
const linear = computed(() => controls.value.filter(row=>row.kind==='linear'))
const samples = computed(() => props.source.convergence?.samples || [])
const tables = computed(() => props.source.tables.filter(t=>/residual|solverInfo/i.test(t.object_type+' '+t.path)))
const locations = computed(() => props.form.locations.filter(row =>
  row.source_id===props.source.id || !props.sources.some(s=>s.id===row.source_id)))
const location = q=>props.form.locations.find(row=>row.id===q.location_id)
function quantityStatus(q) {
  const match = quantityTable(q,props.form.locations,props.sources)
  if (!match) return q.table_id ? tr('Linked output unavailable','关联输出不可用') : uiText('results.intentOnly')
  const s = props.sources.find(s=>s.id===match.source_id)
  return [s.label,match.path,s.current===false?uiText('results.historical'):''].filter(Boolean).join(' · ')
}
const coordinates = values=>'('+(values || []).join(', ')+')'
</script>
<template>
  <section class="subject-overview" :data-result-section="section">
    <p v-if="inputChanged" role="status">{{ uiText('results.inputChanged') }}</p>
    <template v-if="section==='fields'">
      <label v-if="times.length">{{ uiText('results.fieldTime') }}
        <select v-model="time">
          <option value="">{{ uiText('results.latest') }} · {{ times.at(-1) }}</option>
          <option v-for="t in times" :key="t" :value="t">{{ t }}</option>
        </select>
      </label>
      <p v-if="!source.fields.some(f=>!f.initial)">{{ uiText('results.noFields') }}</p>
      <button v-for="f in fields" :key="f.path" @click="$emit('inspect', f.path)">
        <strong>{{ f.name }} · {{ f.region || 'region0' }}</strong>
        <span>{{ f.initial?tr('Initial field','初始场'):tr('Written field','已写出场') }} · {{ f.time }} · {{ f.class }} · {{ fieldUnit(f) || f.dimensions || tr('Unit unspecified','未指定单位') }}</span>
      </button>
    </template>
    <template v-else-if="section==='locations'">
      <strong>{{ tr('Points, sections and patches','采样点、截面和边界面') }} · {{ locations.length }}</strong>
      <p v-if="!locations.length">{{ tr('No sampling locations defined for this source.','此来源尚未定义采样位置。') }}</p>
      <article v-for="row in locations" :key="row.id">
        <b>{{ row.name }} · {{ row.region || 'region0' }}</b>
        <span v-if="row.kind==='patch'">{{ row.patches.join(', ') }}</span>
        <span v-else>{{ row.kind==='point'?tr('Point','点'):tr('Section','截面') }} {{ coordinates(row.origin) }} m
          <template v-if="row.kind==='plane'"> · {{ tr('Normal','法向') }} {{ coordinates(row.normal) }}</template>
        </span>
        <small>{{ uiText('results.'+locationSourceState(row,sources)) }}</small>
      </article>
    </template>
    <template v-else-if="section==='quantities'">
      <strong>{{ tr('Quantity definitions','工程量定义') }} · {{ form.quantities.length }}</strong>
      <p v-if="!form.quantities.length">{{ tr('No quantities defined in the Plan.','方案中尚未定义工程量。') }}</p>
      <article v-for="q in form.quantities" :key="q.id">
        <b>{{ q.name }} · {{ q.unit || tr('Unit unspecified','未指定单位') }}</b>
        <span>{{ [q.operation,q.field,q.series,location(q)?.name || q.location_id].filter(Boolean).join(' · ') }}</span>
        <small>{{ quantityStatus(q) }}</small>
      </article>
      <strong v-if="source.objects.length">{{ uiText('results.observedObjects') }} · {{ source.objects.length }}</strong>
      <button v-for="o in source.objects" :key="o.id" @click="$emit('inspect',o.source)">
        <b>{{ o.name }} · {{ objectUnit(o,source) || tr('Unit unspecified','未指定单位') }}</b><span>{{ o.type }} · {{ o.operation }} {{ o.fields }} · {{ o.source }} {{ o.enabled?'':tr('(disabled)','（已禁用）') }}</span>
      </button>
    </template>
    <template v-else-if="section==='convergence'">
      <strong>{{ tr('Residuals · first solve at last observed step','残差 · 日志中最后可见时间步的首次线性求解') }}</strong>
      <p v-if="!samples.length">{{ tr('No residuals found in the inspected log tails.','在已检查的日志末尾未找到残差。') }}</p>
      <button v-for="sample in samples" :key="sample.source" @click="$emit('inspect',sample.source)">
        <b>{{ sample.source }} · {{ source.axis }} {{ sample.time }}</b>
        <span v-for="(pair,field) in sample.residuals" :key="field">{{ field }} · {{ pair.initial }} → {{ pair.final }}</span>
      </button>
      <button v-for="t in tables" :key="t.id" @click="$emit('inspect',t.path)">{{ t.path }}</button>
      <strong>{{ tr('Convergence criteria','收敛判据') }}</strong>
      <p v-if="!criteria.length">{{ tr('No literal residualControl observed.','未读到显式 residualControl 判据。') }}</p>
      <button v-for="row in criteria" :key="row.source+row.path" @click="$emit('inspect',row.source)">
        <b>{{ row.path.join(' › ') }} = {{ row.value }}</b><span>{{ row.source }}</span>
      </button>
      <details v-if="linear.length">
        <summary>{{ tr('Linear solver tolerances','线性求解器容差') }} · {{ linear.length }}</summary>
        <button v-for="row in linear" :key="row.source+row.path" @click="$emit('inspect',row.source)">{{ row.source }} · {{ row.path.slice(1).join(' › ') }} = {{ row.value }}</button>
      </details>
      <small>{{ tr('Check the full history and monitored quantities before judging convergence.','判断整体收敛前，请核对完整历史与监测量。') }}</small>
    </template>
    <small v-if="['locations','quantities'].includes(section) && (dirty || form[section].length)">{{ uiText(dirty?'results.unsavedDefinitions':'results.savedDefinitions') }}</small>
  </section>
</template>
<style scoped>
.subject-overview { display:grid; gap:7px; padding-block:8px; overflow-wrap:anywhere; min-width:0 }
.subject-overview :is(button,article) { display:grid; gap:3px; text-align:left; width:100%; padding:7px 10px; background:#f7f9fc; border:1px solid #e1e7ef; border-radius:5px }
.subject-overview button:hover { color:#1e40af; border-color:#93b5ee }
.subject-overview :is(span,small,p) { color:#475569; font-size:var(--wb-text-body) }
.subject-overview select { padding:3px 6px; border:1px solid #cbd5e1; border-radius:4px }
</style>
