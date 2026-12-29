<script setup>
import { admissionReason } from '../lib/nativeAdmission.js'
import { uiText, labelById } from '../i18n/index.js'
import { computed, onBeforeUnmount, reactive, ref, watch } from 'vue'
import axios from 'axios'
import { workbenchClient } from '../lib/workbenchClient.js'
import PropertyGroup from './PropertyGroup.vue'
import PropertyRow from './PropertyRow.vue'
import PropertyNotice from './PropertyNotice.vue'
import PropertyActions from './PropertyActions.vue'

const props = defineProps({ casePath: String, blocked: Boolean })
const emit = defineEmits(['case-evidence'])
const headers = { 'X-Workbench-UI': '1' }
const options = reactive({ steps: 5, delta_t: .00001, wall_seconds: 120, memory_mb: 4096, allow_mesh_warnings: false })
const binding = ref(null), reviewed = ref(null), task = ref(null), error = ref(''), busy = ref(false)
const running = computed(() => task.value?.blocking ?? task.value?.status === 'running')
const hostAdmission = computed(() => reviewed.value?.admission || task.value?.admission)
const canStart = computed(() => reviewed.value?.preflight.ready && reviewed.value?.admission?.can_queue === true)
const processResources = computed(() => task.value?.execution?.resources?.worker_process || task.value?.execution?.resources)
const waitReceipt = computed(() => task.value?.execution?.native_receipt || task.value?.execution?.terminal_receipt)
function nativeStateText(state) {
  switch (state) {
    case 'confirmed':
    case 'queued': return uiText('run.queueQueued')
    case 'leased_intent': return uiText('run.nativeLeaseHeld')
    case 'unit_dispatching': return uiText('run.nativeDispatching')
    case 'worker_bootstrap': return uiText('run.queuePreparing')
    case 'handoff': return uiText('run.nativeHandoff')
    case 'cancelled': return uiText('run.nativeCancelled')
    case 'queue_timeout': return uiText('run.queueQueueTimeout')
    case 'unsupported': return uiText('run.queueUnsupported')
    case 'resource_unavailable': return uiText('run.queueResourceUnavailable')
    case 'available': return uiText('run.nativeCanQueue')
    case 'done': return uiText('run.queueDone')
    case 'failed': return uiText('run.queueFailed')
    case 'running': return uiText('run.queueRunning')
    case 'dispatching': return uiText('run.nativeDispatching')
    case 'preparing': return uiText('run.queuePreparing')
    case 'terminating': return uiText('run.nativeTerminating')
    case 'observation_unknown': return uiText('run.nativeObservationUnknown')
    default: return labelById('common', state, state)
  }
}
const axis = computed(() => reviewed.value?.preflight.axis || task.value?.result?.axis)
let generation = 0, timer, loadedPath = ''
const storageKey = path => 'ofw:native-startup:limits:' + encodeURIComponent(path)
const detail = err => err.response?.data?.detail?.message || (typeof err.response?.data?.detail === 'string' ? err.response.data.detail : err.message)
function payload(mode, extra = {}) {
  return { case_id: binding.value.case_id, expected_revision: binding.value.revision, request_id: crypto.randomUUID(),
    action: { kind: 'native_startup', command: { mode, ...options, ...extra } }, preview: mode !== 'start', confirm: mode === 'start' }
}
async function readTask(stamp = generation) {
  if (!binding.value) return
  const { data } = await workbenchClient.execute(payload('status'), { headers })
  if (stamp !== generation) return
  const previous = running.value
  task.value = data.task
  if (previous && !running.value) { await refresh(); return }
  if (running.value) timer = setTimeout(() => refresh(), 2000)
}
async function refresh() {
  clearTimeout(timer)
  const stamp = generation, path = props.casePath
  error.value = ''
  try {
    const { data } = await workbenchClient.binding(path, { headers })
    if (stamp !== generation) return
    if (reviewed.value && reviewed.value.input_revision !== data.revision) reviewed.value = null
    binding.value = data
    emit('case-evidence', data)
    await readTask(stamp)
  } catch (err) { if (stamp === generation) error.value = detail(err) + ' Check task status before submitting again.' }
}
async function preview() {
  if (busy.value || running.value || props.blocked || !binding.value) return
  const stamp = generation, captured = JSON.stringify(options)
  busy.value = true; error.value = ''; reviewed.value = null
  try {
    const { data: current } = await workbenchClient.binding(props.casePath, { headers })
    if (stamp !== generation) return
    binding.value = current
    const { data } = await workbenchClient.execute(payload('preview'), { headers })
    if (stamp === generation && captured === JSON.stringify(options) && !props.blocked) reviewed.value = data.plan
  } catch (err) { if (stamp === generation) error.value = detail(err) }
  finally { if (stamp === generation) busy.value = false }
}
async function start() {
  if (busy.value || running.value || props.blocked || !canStart.value) return
  const stamp = generation
  const request = payload('start', { preview_hash: reviewed.value.preview_hash })
  reviewed.value = null
  busy.value = true; error.value = ''
  try {
    const { data } = await workbenchClient.execute(request, { headers })
    if (stamp !== generation) return
    reviewed.value = null
    if (data.status === 'failed') throw new Error(data.error || 'Startup could not launch')
    await readTask(stamp)
  } catch (err) { if (stamp === generation) error.value = detail(err) + ' Use Refresh task to recover; no automatic restart was requested.' }
  finally { if (stamp === generation) busy.value = false }
}
async function stop() {
  if (!running.value || busy.value) return
  const stamp = generation, jobId = task.value.job_id
  busy.value = true; error.value = ''
  try {
    await axios.post('/api/codex-bridge/jobs/' + jobId + '/cancel', {}, { headers })
    if (stamp === generation) await refresh()
  } catch (err) { if (stamp === generation) error.value = detail(err) }
  finally { if (stamp === generation) busy.value = false }
}
watch(options, () => {
  reviewed.value = null
  if (loadedPath) try { sessionStorage.setItem(storageKey(loadedPath), JSON.stringify(options)) } catch { /* Limits remain editable in this view. */ }
}, { deep: true, flush: 'sync' })
watch(() => props.blocked, () => { reviewed.value = null })
watch(() => props.casePath, path => {
  generation++; clearTimeout(timer); loadedPath = ''; reviewed.value = null; task.value = null; binding.value = null; busy.value = false
  Object.assign(options, { steps: 5, delta_t: .00001, wall_seconds: 120, memory_mb: 4096, allow_mesh_warnings: false })
  try { const saved = JSON.parse(sessionStorage.getItem(storageKey(path)) || 'null'); if (saved) for (const key of Object.keys(options)) if (key in saved) options[key] = saved[key] } catch { /* A fresh preview still validates all limits. */ }
  loadedPath = path
  if (path) refresh()
}, { immediate: true })
onBeforeUnmount(() => { generation++; clearTimeout(timer) })
</script>

<template>
  <div class="space-y-2" data-testid="native-startup-panel" data-local-plan>
    <PropertyNotice v-if="blocked" tone="warning">{{ uiText('run.saveBeforePreview') }}</PropertyNotice>
    <PropertyGroup :title="uiText('run.limits')" :help="uiText('project.helpNativeRun')" :help-details="[uiText('run.nativeHelp')]">
      <PropertyRow :label="uiText('run.steps')" v-model="options.steps" editor="number" :min="1" :max="100" :step="1" :disabled="running || busy" />
      <PropertyRow v-if="!axis || axis.kind === 'time'" :label="uiText('run.timeStep')" v-model="options.delta_t" editor="number" unit="s" :min="0" :max="1" :disabled="running || busy" />
      <PropertyRow v-if="axis" :label="uiText('run.nativeAxis')" :model-value="labelById('run', 'axis_' + axis.kind, axis.label)" />
      <PropertyRow :label="uiText('run.wallTime')" v-model="options.wall_seconds" editor="number" unit="s" :min="10" :max="300" :step="1" :disabled="running || busy" />
      <PropertyRow :label="uiText('run.memory')" v-model="options.memory_mb" editor="number" unit="MB" :min="512" :max="8192" :step="1" :disabled="running || busy" />
    </PropertyGroup>
    <PropertyGroup v-if="hostAdmission" :title="uiText('run.nativeAdmissionTitle')" data-testid="native-admission">
      <PropertyRow :label="uiText('run.task')" :model-value="nativeStateText(hostAdmission.state || task?.status)" />
      <PropertyRow v-if="hostAdmission.profile" :label="uiText('run.nativeHostProfile')" :model-value="uiText('run.nativeHostProfileValues', { min: hostAdmission.profile.memory_min_mib, max: hostAdmission.profile.memory_max_mib, ranks: hostAdmission.profile.ranks })" />
      <PropertyNotice v-if="hostAdmission.can_queue">{{ uiText('run.nativeQueueHelp') }}</PropertyNotice>
      <PropertyNotice v-if="admissionReason(hostAdmission)" :tone="hostAdmission.can_queue ? undefined : 'warning'">{{ admissionReason(hostAdmission) }}</PropertyNotice>
      <PropertyRow v-if="hostAdmission.reason && hostAdmission.reason !== 'reviewed_host_policy_missing' && hostAdmission.reason !== 'reviewed_managed_native_runtime'" :label="uiText('run.nativeAdmissionDetail')" :model-value="hostAdmission.reason" />
    </PropertyGroup>
    <label class="flex items-start gap-2 text-xs text-slate-700"><input type="checkbox" v-model="options.allow_mesh_warnings" :disabled="running || busy" />{{ uiText('run.diagnostic') }}</label>
    <PropertyGroup v-if="reviewed" :title="uiText('run.inputReview')">
      <PropertyRow :label="uiText('run.application')" :model-value="reviewed.preflight.application" />
      <PropertyRow :label="uiText('run.runtime')" :model-value="reviewed.preflight.runtime?.version || 'Unavailable'" />
      <PropertyRow :label="uiText('run.caseVersion')" :model-value="reviewed.preflight.declared_versions?.map(row => row.value).join(', ') || 'Unknown · review source conventions'" />
      <PropertyRow :label="uiText('run.snapshot')" :model-value="(reviewed.preflight.snapshot_bytes / 1e6).toFixed(1)" unit="MB" />
      <PropertyRow :label="uiText('run.folderLimit')" :model-value="Math.round(reviewed.limits?.run_bytes / 1e6)" unit="MB" />
      <PropertyRow :label="uiText('run.meshChecks')" :model-value="reviewed.mesh.failed_checks == null ? uiText('common.notVerified') : uiText('common.failedCount', {count: reviewed.mesh.failed_checks})" />
      <div v-for="(finding, index) in reviewed.preflight.findings" :key="index" class="border-t px-2 py-1 text-xs" :class="finding.severity === 'error' ? 'text-amber-800' : 'text-slate-600'">{{ labelById('run', 'finding_' + finding.code, finding.message) }} <span class="font-mono">{{ finding.path }}</span></div>
      <details v-if="reviewed.preflight.dependencies.length" class="p-2 text-xs"><summary>{{ uiText('run.dependencies') }}</summary><div v-for="(item,index) in reviewed.preflight.dependencies" :key="index">{{ item.source }} → {{ item.reference }} · {{ item.status }}</div></details>
    </PropertyGroup>
    <PropertyActions>
      <button type="button" @click="preview" :disabled="blocked || busy || running || !binding">{{ uiText(busy ? 'run.inspecting' : 'run.previewStartup') }}</button>
      <button type="button" data-primary @click="start" :disabled="blocked || busy || running || !canStart">{{ uiText('run.startBounded') }}</button>
      <button type="button" @click="refresh" :disabled="busy">{{ uiText('run.refreshTask') }}</button>
      <button v-if="running" type="button" @click="stop" :disabled="busy || task.cancel_requested">{{ uiText(task.cancel_requested ? 'run.stopping' : 'run.stop') }}</button>
    </PropertyActions>
    <PropertyNotice v-if="error" tone="warning">{{ error }}</PropertyNotice>
    <PropertyGroup v-if="task && task.status !== 'not_run'" :title="uiText('run.retainedTask')">
      <PropertyRow :label="uiText('run.task')" :model-value="nativeStateText(task.status) + (task.stage && task.stage !== 'queued' ? ' · ' + task.stage : '')" />
      <PropertyRow v-if="task.limits" :label="uiText('run.nativeRequestedLimits')" :model-value="uiText('run.nativeRequestedValues', { seconds: task.limits.wall_seconds, memory: task.limits.memory_mb })" />
      <PropertyRow :label="uiText('run.currency')" :model-value="uiText(task.current ? 'run.inputsMatch' : 'run.historicalInputs')" />
      <PropertyRow :label="uiText('run.elapsed')" :model-value="Math.round(task.elapsed_seconds)" unit="s" />
      <PropertyNotice v-if="task.execution?.proof === 'legacy_unknown'">{{ uiText('run.nativeLegacyProof') }}</PropertyNotice>
      <PropertyNotice v-if="waitReceipt" data-testid="native-terminal-receipt">{{ uiText('run.nativeExitReceipt', { code: waitReceipt.os_exit_code ?? uiText('run.queueUnknown'), reaped: waitReceipt.worker_reaped ? uiText('run.nativeReapedYes') : uiText('run.nativeReapedNo') }) }}</PropertyNotice>
      <PropertyNotice v-else-if="task.status === 'terminating' || task.status === 'observation_unknown'">{{ uiText('run.nativePendingExit') }}</PropertyNotice>
      <PropertyNotice v-if="task.admission?.rank_reservation">{{ uiText('run.nativeReservationState', { state: task.admission.rank_reservation.state, slots: task.admission.rank_reservation.slots }) }}</PropertyNotice>
      <PropertyNotice v-if="task.admission?.reason" tone="warning">{{ task.admission.reason }}</PropertyNotice>
      <PropertyGroup v-if="task.execution?.resources?.scope === 'owned_service_aggregate'" :title="uiText('run.nativeAggregateLimits')">
        <PropertyRow :label="uiText('run.memory')" :model-value="uiText('run.nativeAggregateMemory', { bytes: task.execution.resources.memory_max_bytes, swap: task.execution.resources.memory_swap_max_bytes })" />
        <PropertyRow :label="uiText('run.nativeAffinity')" :model-value="task.execution.resources.affinity.join(', ')" />
        <PropertyRow :label="uiText('run.nativeCpuQuota')" :model-value="task.execution.resources.cpu_max ?? uiText('run.queueUnknown')" />
      </PropertyGroup>
      <PropertyGroup v-if="processResources" :title="uiText('run.nativeObservedResources')" :help="uiText('project.helpNativeResources')" :help-details="[uiText('run.nativeResourceScope'),uiText('run.nativeCgroupScope')]">
        <PropertyRow :label="uiText('run.nativeAddressSpace')" :model-value="processResources.rlimits?.address_space ? processResources.rlimits.address_space.soft + ' / ' + processResources.rlimits.address_space.hard : uiText('run.queueUnknown')" />
        <PropertyRow :label="uiText('run.nativeCpuTime')" :model-value="processResources.rlimits?.cpu_time ? processResources.rlimits.cpu_time.soft + ' / ' + processResources.rlimits.cpu_time.hard : uiText('run.queueUnknown')" />
        <PropertyRow :label="uiText('run.nativeFileSize')" :model-value="processResources.rlimits?.file_size ? processResources.rlimits.file_size.soft + ' / ' + processResources.rlimits.file_size.hard : uiText('run.queueUnknown')" />
        <PropertyRow :label="uiText('run.nativeAffinity')" :model-value="processResources.affinity?.cpus?.join(', ') ?? uiText('run.queueUnknown')" />
        <details v-if="processResources.cgroup?.levels?.length"><summary>{{ uiText('run.nativeCgroupEvidence') }}</summary><div v-for="level in processResources.cgroup.levels" :key="level.path"><p class="break-all">{{ level.path }}</p><div v-for="(value, name) in level.values" :key="name">{{ name }}: {{ value.state === 'observed' ? value.raw : uiText('run.queueUnknown') }}</div></div></details>
      </PropertyGroup>
      <PropertyNotice v-if="task.error" tone="warning">{{ task.error }}</PropertyNotice>
      <PropertyNotice v-if="task.status === 'done'">{{ uiText('run.completedHelp') }}</PropertyNotice>
      <details class="p-2 text-xs" :open="task.status === 'failed'"><summary>{{ uiText('run.nativeLog') }}</summary><pre class="max-h-64 overflow-auto whitespace-pre-wrap">{{ task.log_tail }}</pre></details>
    </PropertyGroup>
  </div>
</template>
