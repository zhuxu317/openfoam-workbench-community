<script setup>
import { computed, onScopeDispose, ref, watch } from 'vue'
import axios from 'axios'
import PropertyGroup from './PropertyGroup.vue'
import PropertyRow from './PropertyRow.vue'
import PropertyActions from './PropertyActions.vue'
import PropertyNotice from './PropertyNotice.vue'

const props = defineProps({ casePath: String, draftDirty: Boolean })
const plan = ref(null), job = ref(null), error = ref(''), busy = ref(false), uncertain = ref(false)
let generation = 0, timer
const current = computed(() => job.value?.current !== false)
const key = () => `ofw:cht-request:${encodeURIComponent(props.casePath || '')}:${plan.value?.revision || ''}`
const text = e => {
  const detail = e.response?.data?.detail
  if (typeof detail === 'string') return detail
  return detail?.findings?.[0]?.next_question || detail?.message || e.message
}
async function refresh() {
  const stamp = generation, path = props.casePath
  clearTimeout(timer)
  try {
    const { data } = await axios.get('/api/case/study/cht/status', { params: { case_path: path } })
    if (stamp !== generation || path !== props.casePath) return
    job.value = data; uncertain.value = false
    if (data.status === 'running') timer = setTimeout(refresh, 2000)
  } catch (e) { if (stamp === generation) { error.value = text(e); uncertain.value = true } }
}
watch(() => props.casePath, () => { generation++; clearTimeout(timer); job.value = null; plan.value = null; error.value = ''; busy.value = false; uncertain.value = false; if (props.casePath) void refresh() }, { immediate: true })
onScopeDispose(() => { generation++; clearTimeout(timer) })
async function preview() {
  if (props.draftDirty) return
  const stamp = generation
  busy.value = true; error.value = ''
  try { const { data } = await axios.get('/api/case/study/cht/preview', { params: { case_path: props.casePath } }); if (stamp === generation) plan.value = data }
  catch (e) { if (stamp === generation) error.value = text(e) }
  finally { if (stamp === generation) busy.value = false }
}
async function start() {
  if (!plan.value || props.draftDirty || uncertain.value || busy.value || job.value?.status === 'running') return
  const stamp = generation, path = props.casePath
  busy.value = true; error.value = ''
  try {
    let requestId = sessionStorage.getItem(key())
    if (requestId && job.value?.request_id === requestId && ['done', 'failed'].includes(job.value.status)) requestId = null
    if (!requestId) { requestId = crypto.randomUUID(); sessionStorage.setItem(key(), requestId) }
    const { data } = await axios.post('/api/case/study/cht/start', { case_path: path, expected_revision: plan.value.revision, request_id: requestId, confirm: true })
    if (stamp !== generation || path !== props.casePath) return
    job.value = data; await refresh()
  } catch (e) { if (stamp === generation) { error.value = text(e); uncertain.value = !e.response } }
  finally { if (stamp === generation) busy.value = false }
}
</script>
<template>
  <PropertyGroup title="Two-layer thermal verification">
    <PropertyRow label="Runtime" model-value="OpenCFD v2306 · 1 CPU" />
    <PropertyRow label="Limits" model-value="320 cells · 120 s" />
    <PropertyRow label="Status" :model-value="job?.status || 'Not run'" />
    <PropertyNotice v-if="draftDirty">Save or review configuration drafts before previewing this verification.</PropertyNotice>
    <PropertyNotice v-if="!current" tone="warning">Inputs changed since this run. Retained evidence applies to its captured input revision.</PropertyNotice>
    <PropertyNotice v-if="error || job?.error" tone="error">{{ error || job.error }}</PropertyNotice>
    <PropertyActions><button :disabled="busy || draftDirty" @click="preview">Preview verification inputs</button><button :disabled="busy" @click="refresh">Refresh status</button></PropertyActions>
    <details v-if="plan" open><summary>Native files & limits</summary><p class="p-2 text-xs">{{ plan.scope }}</p><pre class="max-h-72 overflow-auto p-2 text-xs">{{ JSON.stringify({ files: plan.files, commands: plan.commands, limits: plan.limits }, null, 2) }}</pre>
      <PropertyActions><button data-primary :disabled="busy || draftDirty || uncertain || job?.status === 'running'" @click="start">{{ ['done', 'failed'].includes(job?.status) ? 'Run verification again' : 'Run two-layer verification' }}</button></PropertyActions>
    </details>
    <template v-if="job?.summary">
      <PropertyRow label="Thermal checks" :model-value="job.summary.status" />
      <PropertyRow label="Analytical heat flux" :model-value="job.summary.analytic_heat_flux_W_m2" unit="W/m²" />
      <PropertyRow v-for="(bounds, region) in job.summary.interface_temperature_minmax_K" :key="region" :label="region + ' · T'" :model-value="bounds[0] === bounds[1] ? bounds[0] : bounds.join(' – ')" unit="K" />
      <PropertyRow label="Interface imbalance" :model-value="job.summary.relative_interface_imbalance" />
      <PropertyRow label="Temperature error" :model-value="job.summary.temperature_error_K" unit="K" />
    </template>
    <details v-if="job?.log_tail"><summary>Verification log</summary><pre class="max-h-72 overflow-auto p-2 text-xs">{{ job.log_tail }}</pre></details>
  </PropertyGroup>
</template>
