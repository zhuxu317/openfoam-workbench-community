<script setup>
import SectionHelp from './SectionHelp.vue'
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import axios from 'axios'
import { uiText, labelById } from '../i18n/index.js'
import { copySystem, downloadSystemJson, systemError } from '../lib/customSystems.js'
import { studyCsv, studyEqual, studyPlot } from '../lib/parameterStudies.js'

const props = defineProps({ casePath: String, instanceId: String, initialTab: { type: String, default: 'points' } })
const emit = defineEmits(['close', 'changed', 'open-workspace'])
const dialog = ref(null), observed = ref(null), draft = ref(null), saved = ref(''), revision = ref(''), inputRevision = ref('')
const busy = ref(false), error = ref(''), conflict = ref(false), tab = ref('points'), selected = ref(''), query = ref(''), filter = ref('all')
const cases = ref([]), target = ref(''), reviewed = ref(false), pending = ref(null), xAxis = ref(''), yAxis = ref('')
let generation = 0, timer = null
const key = () => 'ofw:parameter-study:' + encodeURIComponent(props.casePath) + ':' + props.instanceId
const dirty = computed(() => draft.value && studyEqual(draft.value) !== saved.value)
const rows = computed(() => (draft.value?.points || []).map(point => {
  const row = observed.value?.rows.find(row => row.id === point.id)
  return !dirty.value && !conflict.value && row ? row : { ...point, state: dirty.value ? 'draft' : conflict.value ? 'stale' : 'unbound', case_path: '', metrics: {}, comparable: false }
}))
const visible = computed(() => rows.value.filter(row => (filter.value === 'all' || row.state === filter.value) && (row.name + ' ' + row.case_path).toLowerCase().includes(query.value.trim().toLowerCase())))
const active = computed(() => rows.value.find(row => row.id === selected.value))
const selectedCase = computed(() => cases.value.find(row => row.case_path === target.value))
const points = computed(() => studyPlot(draft.value || { parameters: [], metrics: [] }, rows.value, xAxis.value, yAxis.value))
const summary = computed(() => !dirty.value && !conflict.value ? observed.value?.summary : null)
const constraints = computed(() => (draft.value?.metrics || []).filter(m => m.lower != null || m.upper != null))
const displayValue = value => Number.isFinite(value) ? Number(value.toPrecision(6)).toString() : '—'
const stateLabel = state => labelById('project','studyState_'+state,state)
const title = (suffix, params) => uiText('project.study' + suffix, params)
function evidenceLabel(row) {
  if (row.output_evidence === 'changed') return title('OutputChanged')
  if (row.state === 'done' && row.output_evidence === 'unverified') return title('Unverified')
  if (!row.comparable) return title('NeedsReview')
  return title(row.screening_only ? 'Screening' : 'Comparable')
}
const tick = value => value !== 0 && (Math.abs(value) >= 10000 || Math.abs(value) < .001) ? value.toExponential(2).replace('.00e','e').replace('e+','e') : Number(value.toPrecision(4)).toString()
const plotBounds = computed(() => points.value.length ? { xmin:Math.min(...points.value.map(p=>p.x)), xmax:Math.max(...points.value.map(p=>p.x)), ymin:Math.min(...points.value.map(p=>p.y)), ymax:Math.max(...points.value.map(p=>p.y)) } : null)
function retain() {
  if (!draft.value) return
  try { sessionStorage.setItem(key(), JSON.stringify({ definition: draft.value, revision: revision.value, pending: pending.value })) }
  catch { error.value = title('StorageUnavailable') }
}
watch(draft, retain, { deep: true, flush: 'sync' })
function current(stamp, path, id) { return stamp === generation && path === props.casePath && id === props.instanceId }
async function load(replace = false) {
  if (busy.value) return
  const stamp = ++generation, path = props.casePath, id = props.instanceId
  busy.value = true; clearTimeout(timer)
  try {
    const { data } = await axios.get('/api/systems/study', { params: { case_path: path, instance_id: id }, timeout: 30000 })
    if (!current(stamp, path, id)) return
    if (data.requested_case_path !== path || data.instance_id !== id) throw new Error(title('WrongSource'))
    observed.value = data; inputRevision.value = data.input_revision
    if (!draft.value || replace) {
      let retained = null
      try { retained = replace ? null : JSON.parse(sessionStorage.getItem(key()) || 'null') } catch {}
      saved.value = studyEqual(data.definition); revision.value = data.document_revision
      draft.value = copySystem(retained?.definition || data.definition)
      pending.value = retained?.pending || null
      conflict.value = Boolean(retained?.definition && retained.revision !== data.document_revision)
      if (retained?.definition) revision.value = retained.revision
    } else conflict.value = revision.value !== data.document_revision
    if (!selected.value || !draft.value.points.some(row => row.id === selected.value)) selected.value = draft.value.points[0]?.id || ''
    if (!xAxis.value) xAxis.value = draft.value.parameters[0]?.id || ''
    if (!yAxis.value) yAxis.value = draft.value.metrics[0]?.id || ''
    error.value = ''
    if (data.summary.active && !pending.value) timer = setTimeout(() => load(), 5000)
  } catch (cause) { if (current(stamp, path, id)) error.value = systemError(cause) }
  finally { if (current(stamp, path, id)) busy.value = false }
}
async function loadCases() {
  const stamp = generation, path = props.casePath, id = props.instanceId
  try {
    const { data } = await axios.get('/api/systems/study-cases', { params: { case_path: path, instance_id: id }, timeout: 30000 })
    if (current(stamp, path, id)) cases.value = data.cases || []
  } catch (cause) { if (current(stamp, path, id)) error.value = systemError(cause) }
}
async function accept(data, submitted) {
  const value = data.result
  if (submitted.command.mode === 'grid') { draft.value.points = value.points; selected.value = value.points[0]?.id || ''; return }
  const definition = value.definition
  if (definition) {
    saved.value = studyEqual(definition); revision.value = value.document_revision; inputRevision.value = value.input_revision
    if (submitted.command.mode !== 'save' || studyEqual(draft.value) === studyEqual(submitted.command.definition)) draft.value = copySystem(definition)
  }
  pending.value = null; conflict.value = false; retain(); emit('changed')
}
async function submit(command) {
  if (busy.value || pending.value || conflict.value) return
  const path = props.casePath, id = props.instanceId, stamp = ++generation
  clearTimeout(timer); busy.value = true; error.value = ''
  const payload = { case_path: path, input_revision: inputRevision.value, request_id: crypto.randomUUID(), command: { ...command, instance_id: id } }
  if (command.mode !== 'grid') { pending.value = payload; retain() }
  try {
    const { data } = await axios.post('/api/systems/study', payload, { timeout: 60000 })
    if (current(stamp, path, id)) await accept(data, payload)
  } catch (cause) {
    if (current(stamp, path, id)) {
      error.value = systemError(cause)
      if ([409, 422].includes(cause.response?.status)) { pending.value = null; conflict.value = cause.response.status === 409; retain() }
    }
  } finally { if (current(stamp, path, id)) { busy.value = false; if (!pending.value && !error.value) void load() } }
}
async function checkOriginal() {
  if (!pending.value || busy.value) return
  const stamp = ++generation, path = props.casePath, id = props.instanceId, payload = copySystem(pending.value)
  busy.value = true; error.value = ''
  try {
    const { data } = await axios.get('/api/systems/study-operation', { params: { case_path: path, request_id: payload.request_id }, timeout: 30000 })
    if (current(stamp, path, id)) await accept(data, payload)
  } catch (cause) { if (current(stamp, path, id)) error.value = systemError(cause) }
  finally { if (current(stamp, path, id)) { busy.value = false; if (!pending.value) void load() } }
}
function addParameter() {
  let id = 'p' + (draft.value.parameters.length + 1)
  while (draft.value.parameters.some(row => row.id === id)) id += '_'
  draft.value.parameters.push({ id, name: title('Parameter') + ' ' + (draft.value.parameters.length + 1), unit: '', values: [], configuration_path: '' })
}
function setValues(parameter, value) {
  const tokens = value.trim().split(/[,，;；\s]+/).filter(Boolean)
  const numbers = tokens.map(Number)
  if (numbers.some(value => !Number.isFinite(value)) || new Set(numbers).size !== numbers.length) { error.value = title('InvalidValues'); return }
  parameter.values = numbers; error.value = ''
}
function removeParameter(id) { draft.value.parameters = draft.value.parameters.filter(p => p.id !== id); draft.value.points = [] }
function addMetric() {
  let id = 'm' + (draft.value.metrics.length + 1)
  while (draft.value.metrics.some(row => row.id === id)) id += '_'
  draft.value.metrics.push({ id, name: title('Metric') + ' ' + (draft.value.metrics.length + 1), unit: '', source: 'latest-native', path: '', series: '', coordinate: null, goal: 'observe', lower: null, upper: null })
}
function setBaseline(event) {
  const value = cases.value.find(row => row.case_path === event.target.value)
  if (value) { draft.value.baseline_case_path = value.case_path; draft.value.baseline_revision = value.revision }
}
function openStage(stage) {
  if (!active.value?.case_path || dirty.value || conflict.value) return
  const application = active.value.application
  emit('open-workspace', { id: application === 'simpleFoam' ? 'simplefoam' : application === 'fireFoam' ? 'firefoam' : 'foam-generic', bound: true, cell: stage, targetCasePath: active.value.case_path })
}
function downloadCsv() {
  const blob = new Blob(['\ufeff' + studyCsv(draft.value, rows.value)], { type: 'text/csv;charset=utf-8' }), url = URL.createObjectURL(blob)
  const a = document.createElement('a'); a.href = url; a.download = 'parameter-study.csv'; a.click(); setTimeout(() => URL.revokeObjectURL(url), 1000)
}
async function copyRequest() {
  try {
    await navigator.clipboard.writeText(JSON.stringify({ request: 'Create/configure independent design-point Cases for this study using advertised Case tools; preserve the baseline. Bind exact Case revisions through parameter_study. Do not start computation without the separately requested compute scope.', case_path: props.casePath, instance_id: props.instanceId, document_revision: revision.value, definition: draft.value }, null, 2))
  } catch { error.value = title('CopyFailed') }
}
function close() {
  retain()
  if (busy.value && pending.value) { dialog.value?.close(); emit('close'); return }
  if (dirty.value && !window.confirm(title('RetainDraft'))) return
  dialog.value?.close(); emit('close')
}
async function replaceSaved() { if (!dirty.value || window.confirm(title('DiscardDraft'))) { pending.value = null; await load(true) } }
watch(selected, () => { target.value = ''; reviewed.value = false })
watch(target, () => { reviewed.value = false })
watch(() => [props.casePath, props.instanceId], async () => {
  generation++; clearTimeout(timer); busy.value = false; draft.value = null; observed.value = null; pending.value = null; conflict.value = false; cases.value = []; selected.value = ''; xAxis.value = ''; yAxis.value = ''
  tab.value=props.initialTab
  await nextTick(); dialog.value?.showModal(); await load(); void loadCases()
}, { immediate: true })
onBeforeUnmount(() => { generation++; clearTimeout(timer); dialog.value?.close() })
</script>

<template>
  <dialog ref="dialog" class="parameter-study-dialog" :aria-label="title('Title')" @cancel.prevent="close">
    <header><div class="study-heading"><h2>{{ draft?.name || title('Title') }}</h2><SectionHelp :label="title('Title')" :summary="uiText('project.helpStudy')" :details="[title('ComputeScope'),title('ResultScope')]" /></div><button autofocus type="button" :aria-label="uiText('common.close')" @click="close">×</button></header>
    <p v-if="error" class="study-error" role="alert">{{ error }}</p>
    <p v-if="conflict" role="status" class="study-warning">{{ title('Conflict') }}</p>
    <p v-if="dirty" role="status" class="study-warning">{{ title('Draft') }}</p>
    <p v-if="pending" role="status">{{ title('Pending') }} <code>{{ pending.request_id }}</code> <button type="button" :disabled="busy" @click="checkOriginal">{{ title('CheckOriginal') }}</button></p>
    <template v-if="draft">
      <div class="study-toolbar">
        <nav><button type="button" :aria-pressed="tab==='points'" @click="tab='points'">{{ title('Points') }}</button><button type="button" :aria-pressed="tab==='definition'" @click="tab='definition'">{{ title('Definition') }}</button><button type="button" :aria-pressed="tab==='compare'" @click="tab='compare'">{{ title('Compare') }}</button></nav>
        <span class="study-count">{{ title('Progress') }} {{ summary?.done ?? '—' }} / {{ draft.points.length }} · {{ title('Active') }} {{ summary?.active ?? '—' }} · {{ title('Failed') }} {{ summary?.failed ?? '—' }}</span>
        <button type="button" :disabled="busy || !dirty || conflict || Boolean(pending)" @click="submit({mode:'save',definition:copySystem(draft),document_revision:revision})">{{ uiText('common.save') }}</button>
        <button type="button" :disabled="busy || Boolean(pending)" @click="load()">{{ title('Refresh') }}</button>
        <button type="button" @click="downloadSystemJson(draft,'parameter-study.json')">{{ title('ExportDefinition') }}</button>
      </div>
      <p v-if="observed?.baseline_current===false" role="status" class="study-warning">{{ title('BaselineChanged') }} <button type="button" :disabled="busy || Boolean(pending)" @click="loadCases().then(()=>{const current=cases.find(c=>c.case_path===draft.baseline_case_path);if(current)draft.baseline_revision=current.revision})">{{ title('RefreshBaseline') }}</button></p>
      <button v-if="conflict" type="button" :disabled="busy || Boolean(pending)" @click="replaceSaved">{{ title('LoadSaved') }}</button>
      <section v-if="tab==='definition'" class="study-definition">
        <div class="study-heading"><h3>{{ title('Definition') }}</h3><SectionHelp :label="title('Definition')" :summary="uiText('project.helpStudyDefinition')" :details="[title('ComputeScope')]" /></div>
        <fieldset :disabled="busy || Boolean(pending) || conflict">
          <div class="study-form-row"><label>{{ title('Name') }}<input v-model="draft.name" /></label><label>{{ title('Baseline') }}<select :value="draft.baseline_case_path" @change="setBaseline"><option v-if="!cases.some(c=>c.case_path===draft.baseline_case_path)" :value="draft.baseline_case_path">{{ draft.baseline_case_path }}</option><option v-for="row in cases" :key="row.case_path" :value="row.case_path">{{ row.name }}</option></select></label><label>{{ title('ParallelIntent') }}<input v-model.number="draft.max_parallel" type="number" min="1" max="32" /></label></div>
          <div class="study-section-title"><div class="study-heading"><h3>{{ title('Parameters') }}</h3><SectionHelp :label="title('Parameters')" :summary="uiText('project.helpStudyParameters')" :details="[uiText('project.helpStudyParametersDetail')]" /></div><button type="button" @click="addParameter">+ {{ title('Parameter') }}</button></div>
          <div v-for="parameter in draft.parameters" :key="parameter.id" class="study-parameter">
            <label>{{ title('Name') }}<input v-model="parameter.name" :aria-label="title('ParameterName')+' '+parameter.id" /></label>
            <label>{{ title('Unit') }}<input v-model="parameter.unit" :aria-label="title('Unit')+' '+parameter.id" /></label>
            <label class="study-values">{{ title('Values') }}<input :value="parameter.values.join(', ')" :aria-label="title('Values')+' '+parameter.id" placeholder="1, 2, 3" @change="setValues(parameter,$event.target.value)" /></label>
            <button type="button" :aria-label="title('Remove')+' '+parameter.name" @click="removeParameter(parameter.id)">×</button>
            <details><summary>{{ title('ConfigurationPath') }}</summary><input v-model="parameter.configuration_path" :aria-label="title('ConfigurationPath')+' '+parameter.id" :placeholder="title('ConfigurationExample')" /></details>
          </div>
          <div class="study-heading"><button type="button" :disabled="!draft.parameters.length" @click="submit({mode:'grid',parameters:copySystem(draft.parameters)})">{{ title('GeneratePoints') }}</button><SectionHelp :label="title('GeneratePoints')" :summary="uiText('project.helpStudyGrid')" :details="[title('GridScope')]" /></div>
          <div class="study-section-title"><div class="study-heading"><h3>{{ title('Metrics') }}</h3><SectionHelp :label="title('Metrics')" :summary="uiText('project.helpStudyMetrics')" :details="[uiText('project.helpStudyMetricsDetail')]" /></div><button type="button" @click="addMetric">+ {{ title('Metric') }}</button></div>
          <div v-for="metric in draft.metrics" :key="metric.id" class="study-metric">
            <div class="study-form-row"><label>{{ title('Name') }}<input v-model="metric.name" :aria-label="title('MetricName')+' '+metric.id" /></label><label>{{ title('Unit') }}<input v-model="metric.unit" /></label><label>{{ title('Goal') }}<select v-model="metric.goal"><option value="observe">{{ title('Observe') }}</option><option value="minimize">{{ title('Minimize') }}</option><option value="maximize">{{ title('Maximize') }}</option></select></label><button type="button" :aria-label="title('Remove')+' '+metric.name" @click="draft.metrics=draft.metrics.filter(m=>m.id!==metric.id)">×</button></div>
            <div class="study-form-row"><label class="study-values">{{ title('TablePath') }}<input v-model="metric.path" :aria-label="title('TablePath')+' '+metric.id" :placeholder="title('TableExample')" /></label><label>{{ title('Series') }}<input v-model="metric.series" :aria-label="title('Series')+' '+metric.id" /></label><label>{{ title('Source') }}<select v-model="metric.source"><option value="latest-native">{{ title('NativeSource') }}</option><option value="case">{{ title('CaseSource') }}</option></select></label></div>
            <div class="study-form-row"><label>{{ title('Coordinate') }}<input v-model.number="metric.coordinate" type="number" step="any" :placeholder="title('Last')" @change="metric.coordinate=metric.coordinate===''?null:metric.coordinate" /></label><label>{{ title('Lower') }}<input v-model.number="metric.lower" type="number" step="any" @change="metric.lower=metric.lower===''?null:metric.lower" /></label><label>{{ title('Upper') }}<input v-model.number="metric.upper" type="number" step="any" @change="metric.upper=metric.upper===''?null:metric.upper" /></label></div>
          </div>
          <label>{{ title('Notes') }}<textarea v-model="draft.notes" rows="3" /></label>
        </fieldset>
      </section>
      <section v-else-if="tab==='points'" class="study-workspace">
        <div class="study-designs">
          <div class="study-form-row"><label>{{ title('Search') }}<input v-model="query" type="search" /></label><label>{{ title('State') }}<select v-model="filter"><option value="all">{{ title('All') }}</option><option v-for="state in ['unbound','not_run','queued','running','done','failed','stale','unavailable']" :key="state" :value="state">{{ stateLabel(state) }}</option></select></label><button type="button" :disabled="dirty || conflict" @click="downloadCsv">{{ title('ExportCsv') }}</button></div>
          <div class="study-table-wrap"><table><thead><tr><th>{{ title('Point') }}</th><th v-for="p in draft.parameters" :key="p.id">{{ p.name }} <small>{{ p.unit }}</small></th><th>{{ title('State') }}</th><th v-for="m in draft.metrics" :key="m.id">{{ m.name }} <small>{{ m.unit }}</small></th><th v-if="constraints.length">{{ title('Constraints') }}</th><th>{{ title('Evidence') }}</th></tr></thead><tbody><tr v-for="row in visible" :key="row.id" :class="{selected:selected===row.id}" @click="selected=row.id"><th><button type="button" :aria-pressed="selected===row.id" @click.stop="selected=row.id">{{ row.name }}</button></th><td v-for="p in draft.parameters" :key="p.id">{{ row.values[p.id] }}</td><td><span :class="['study-status',row.state]">{{ stateLabel(row.state) }}</span></td><td v-for="m in draft.metrics" :key="m.id" :title="row.metrics?.[m.id]?.reason || String(row.metrics?.[m.id]?.coordinate ?? '')">{{ displayValue(row.metrics?.[m.id]?.value) }}</td><td v-if="constraints.length"><span v-if="row.comparable" :class="row.feasible ? 'study-pass' : 'study-miss'">{{ title(row.feasible ? 'MeetsLimits' : 'OutsideLimits') }}</span><span v-else>—</span></td><td>{{ evidenceLabel(row) }}</td></tr></tbody></table></div>
          <p v-if="!draft.points.length" class="study-empty">{{ title('Empty') }} <button type="button" @click="tab='definition'">{{ title('Define') }}</button></p>
        </div>
        <aside class="study-point-detail">
          <template v-if="active">
            <h3>{{ active.name }}</h3><dl><template v-for="p in draft.parameters" :key="p.id"><dt>{{ p.name }}</dt><dd>{{ active.values[p.id] }} {{ p.unit }}</dd></template></dl>
            <p class="study-path">{{ active.case_path || title('NoCase') }}</p>
            <nav class="study-case-actions"><button v-for="stage in ['Geometry','Mesh','Setup','Solution','Results']" :key="stage" type="button" :disabled="!active.case_path || dirty || conflict" @click="openStage(stage)">{{ title('Stage_'+stage) }}</button></nav>
            <p v-if="active.compatible_solver===false" role="status" class="study-warning">{{ title('SolverMismatch') }}</p>
            <p v-if="active.error" role="status">{{ active.error }}</p>
            <p v-if="active.task" class="study-muted">{{ title('Task') }} {{ active.task.job_id }} · {{ active.task.stage || active.task.status }}</p>
            <fieldset :disabled="busy || dirty || conflict || Boolean(pending)"><legend>{{ title('BindCase') }}</legend><label>{{ title('TargetCase') }}<select v-model="target" @focus="loadCases"><option value="">{{ title('ChooseCase') }}</option><option v-for="c in cases.filter(c=>c.case_path!==draft.baseline_case_path)" :key="c.case_path" :value="c.case_path">{{ c.name }}</option></select></label><label class="study-checkbox"><input v-model="reviewed" type="checkbox" />{{ title('ParametersReviewed') }}</label><button type="button" :disabled="!selectedCase" @click="submit({mode:'bind',point_id:active.id,target_case_path:selectedCase.case_path,target_revision:selectedCase.revision,document_revision:revision,confirm_parameters:reviewed})">{{ title('Bind') }}</button></fieldset>
            <button type="button" :disabled="dirty || conflict" @click="copyRequest">{{ title('CopyToCodex') }}</button>
            <details v-if="active.case_path"><summary>{{ title('Sources') }}</summary><pre>{{ JSON.stringify(active.metrics,null,2) }}</pre></details>
          </template><p v-else>{{ title('SelectPoint') }}</p>
        </aside>
      </section>
      <section v-else class="study-comparison">
        <div class="study-heading"><h3>{{ title('Compare') }}</h3><SectionHelp :label="title('Compare')" :summary="uiText('project.helpStudyCompare')" :details="[uiText('project.helpStudyCompareDetail'),title('ResultScope')]" /></div>
        <div class="study-form-row"><label>{{ title('XAxis') }}<select v-model="xAxis"><option v-for="p in draft.parameters" :key="p.id" :value="p.id">{{ p.name }} {{ p.unit }}</option></select></label><label>{{ title('YAxis') }}<select v-model="yAxis"><option v-for="m in draft.metrics" :key="m.id" :value="m.id">{{ m.name }} {{ m.unit }}</option></select></label></div>
        <div v-if="constraints.length" class="study-limits">
          <span v-for="metric in constraints" :key="metric.id">
            {{ metric.lower != null ? metric.lower + ' ≤ ' : '' }}{{ metric.name }}{{ metric.upper != null ? ' ≤ ' + metric.upper : '' }} {{ metric.unit }}
          </span>
        </div>
        <p v-if="summary?.no_feasible_points" role="status" class="study-warning">{{ title('NoFeasible') }}</p>
        <p v-if="summary?.unverified_outputs" role="status" class="study-warning">{{ title('RankingPaused') }}</p>
        <p v-if="summary?.coordinate_mismatch" role="status" class="study-warning">{{ title('DifferentCoordinates') }}</p>
        <p v-if="summary?.screening_point_id">{{ title('ScreeningLeader', {metric:draft.metrics.find(m=>m.goal!=='observe')?.name || ''}) }}: <button type="button" @click="selected=summary.screening_point_id;tab='points'">{{ rows.find(r=>r.id===summary.screening_point_id)?.name }}</button></p>
        <p v-if="!dirty && summary?.best_point_id">{{ title('BestCandidate', {metric:draft.metrics.find(m=>m.goal!=='observe')?.name || ''}) }}: <button type="button" @click="selected=summary.best_point_id;tab='points'">{{ rows.find(r=>r.id===summary.best_point_id)?.name }}</button></p>
        <svg v-if="points.length" viewBox="0 0 400 220" role="group" :aria-label="title('Compare')"><path d="M55 20V185H375" fill="none" stroke="#94a3b8"/><g v-if="plotBounds"><text x="60" y="204">{{ tick(plotBounds.xmin) }}</text><text v-if="plotBounds.xmax!==plotBounds.xmin" x="360" y="204" text-anchor="end">{{ tick(plotBounds.xmax) }}</text><text x="48" y="183" text-anchor="end">{{ tick(plotBounds.ymin) }}</text><text v-if="plotBounds.ymax!==plotBounds.ymin" x="48" y="33" text-anchor="end">{{ tick(plotBounds.ymax) }}</text></g><g v-for="point in points" :key="point.id"><circle :cx="point.px" :cy="point.py" r="6" :fill="point.id===selected?'#b45309':'#2563eb'" tabindex="0" role="button" :aria-label="point.name+': '+point.x+', '+point.y" @click="selected=point.id;tab='points'" @keydown.enter="selected=point.id;tab='points'"><title>{{ point.name }} · {{ point.x }}, {{ point.y }}</title></circle><text :x="point.px>330?point.px-8:point.px+8" :y="point.py-8" :text-anchor="point.px>330?'end':'start'">{{ point.name.length>24?point.name.slice(0,24)+'…':point.name }}</text></g></svg>
        <p v-else class="study-empty">{{ title('NoComparable') }}</p>
      </section>
      <footer><button type="button" @click="close">{{ uiText('common.close') }}</button></footer>
    </template><p v-else role="status">{{ title('Loading') }}</p>
  </dialog>
</template>

<style scoped>
.study-pass{color:#047857}.study-miss{color:#92400e}.study-limits{display:flex;flex-wrap:wrap;gap:12px;color:#475569}
.study-heading{display:flex;align-items:center;gap:6px;flex-wrap:wrap}.study-section-title>.study-heading{margin-right:auto}
.parameter-study-dialog{width:min(1440px,96vw);height:min(900px,94vh);max-width:96vw;max-height:94vh;padding:18px;border:1px solid #cbd5e1;border-radius:9px;color:#26354a;background:#fff;font:13px/1.5 system-ui;overflow:auto}.parameter-study-dialog::backdrop{background:#0f172a66}header,.study-toolbar,.study-form-row,.study-section-title,footer{display:flex;gap:12px;align-items:center;flex-wrap:wrap}header,footer,.study-section-title{justify-content:space-between}header{border-bottom:1px solid #e2e8f0;padding-bottom:12px}h2{font-size:18px;font-weight:650}h3{font-size:14px;font-weight:600}header p,.study-muted,footer{color:#64748b;font-size:12px}button,input,select,textarea{font:inherit}button{padding:6px 10px;border:1px solid #cbd5e1;border-radius:4px;background:#fff;cursor:pointer}button:hover{background:#eff6ff}button:disabled{opacity:.45;cursor:default}button:focus-visible,input:focus-visible,select:focus-visible,circle:focus-visible{outline:2px solid #2563eb;outline-offset:2px}input,select,textarea{min-width:0;max-width:100%;padding:6px;border:1px solid #cbd5e1;border-radius:4px;background:#fff;width:100%}label{display:flex;flex-direction:column;gap:4px;margin:6px 0;min-width:100px;flex:1}nav{display:flex;gap:5px;flex-wrap:wrap}nav [aria-pressed=true]{background:#eff6ff;border-color:#2563eb;color:#1d4ed8}.study-toolbar{padding:12px 0}.study-count{margin-right:auto;color:#475569}.study-error,.study-warning{padding:8px 12px;margin:8px 0;background:#fff7ed;color:#9a3412;border-radius:4px}.study-error{background:#fff1f2;color:#9f1239}.study-section-title{margin:18px 0 8px}.study-parameter{display:grid;grid-template-columns:1fr 90px 2fr auto;gap:10px;padding:10px;border-top:1px solid #e2e8f0;align-items:end}.study-parameter details{grid-column:1/-1}.study-parameter summary{cursor:pointer;color:#64748b}.study-metric{padding:12px;border:1px solid #dce3ed;border-radius:5px;margin:8px 0}.study-values{flex:2}.study-workspace{display:grid;grid-template-columns:minmax(0,1fr) 310px;gap:18px;min-height:380px}.study-designs{min-width:0}.study-table-wrap{max-height:570px;overflow:auto;border:1px solid #dce3ed;border-radius:5px}table{border-collapse:collapse;width:100%;white-space:nowrap}th,td{text-align:left;padding:9px 12px;border-bottom:1px solid #e2e8f0}thead{position:sticky;top:0;background:#f1f5f9}th{font-weight:600}small{color:#64748b}tbody tr{cursor:pointer}tbody tr:hover{background:#f8fafc}tr.selected{background:#eff6ff}tbody th button{border:none;padding:0;color:#1d4ed8;background:none}.study-status{font-size:12px;color:#475569}.study-status.failed,.study-status.unavailable{color:#b91c1c}.study-status.stale{color:#9a3412}.study-status.done{color:#047857}.study-point-detail{border-left:1px solid #e2e8f0;padding-left:18px;min-width:0}.study-point-detail fieldset{border-top:1px solid #e2e8f0;padding:10px 0;margin:16px 0}dl{display:grid;grid-template-columns:1fr 1fr;gap:6px;margin:12px 0}dd{font-variant-numeric:tabular-nums}.study-path{font-size:12px;overflow-wrap:anywhere;margin:10px 0;color:#64748b}.study-case-actions{margin:12px 0}.study-checkbox{flex-direction:row;align-items:flex-start;font-size:12px}.study-checkbox input{width:auto;margin-top:3px}pre{white-space:pre-wrap;overflow-wrap:anywhere;font:11px/1.5 monospace}.study-empty{padding:35px 15px;text-align:center;color:#64748b}.study-comparison svg{width:100%;max-height:460px;margin:15px 0}.study-comparison text{font:10px system-ui;fill:#475569}.study-comparison circle{cursor:pointer}footer{border-top:1px solid #e2e8f0;margin-top:18px;padding-top:12px}@media(max-width:850px){.study-workspace{grid-template-columns:1fr}.study-point-detail{border-left:0;border-top:1px solid #e2e8f0;padding:15px 0}.study-parameter{grid-template-columns:1fr 80px}.study-count{width:100%}}
</style>
