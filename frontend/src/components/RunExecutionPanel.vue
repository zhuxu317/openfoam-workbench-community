<script setup>
import { uiText, labelById } from '../i18n/index.js'
import { computed, reactive, ref, watch, onMounted, onUnmounted } from 'vue'
import axios from 'axios'
import { Cpu, ListChecks, Settings2, Timer } from '@lucide/vue'
import { normalizeRunExecution } from '../utils/solverExecution.js'
import PropertyRow from './PropertyRow.vue'
import PropertyGroup from './PropertyGroup.vue'
import PropertyNotice from './PropertyNotice.vue'
import PropertyActions from './PropertyActions.vue'
import PropertyTabs from './PropertyTabs.vue'

const props = defineProps({
  workflow: { type: Object, required: true },
  busy: { type: Boolean, default: false },
  busyKind: { type: String, default: '' },
  canRun: { type: Boolean, default: true },
  gpuAvailable: { type: Boolean, default: false },
  validation: { type: Object, default: null },
  job: { type: Object, default: null },
  errors: { type: Array, default: () => [] },
})
const emit = defineEmits(['update', 'run', 'prepare', 'logs'])
const queue = ref(null)
let queueSequence = 0, queueTimer
async function readQueue() {
  const path = props.workflow.geometry?.case_path, sequence = ++queueSequence
  if (!path) { queue.value = null; return }
  try {
    const { data } = await axios.get('/api/solver/queue', { params: { case_path: path, requested_ranks: execution.cpu_processes } })
    if (sequence === queueSequence && props.workflow.geometry?.case_path === path) queue.value = data
  } catch { if (sequence === queueSequence) queue.value = { state: 'unknown', reason: 'scheduler_snapshot_unavailable', requests: [] } }
}
onMounted(() => { void readQueue(); queueTimer = setInterval(readQueue, 5000) })
onUnmounted(() => { ++queueSequence; clearInterval(queueTimer) })
watch(() => [props.workflow.geometry?.case_path, props.workflow.runExecution?.cpu_processes], () => { queue.value = null; void readQueue() })
const page = ref('controls')
const pages = computed(() => [
  {id:'controls',label:'Controls',icon:Timer},
  {id:'resources',label:'Resources',icon:Cpu},
  {id:'checks',label:'Checks',icon:ListChecks,attention:props.errors.join('; ') || undefined},
  {id:'advanced',label:'Advanced',icon:Settings2},
])
watch(() => props.workflow.geometry?.case_path, () => { page.value = 'controls' })

const execution = reactive(normalizeRunExecution(props.workflow.runExecution))
watch(() => props.workflow.runExecution, value => {
  Object.assign(execution, normalizeRunExecution(value))
}, { deep: true })

function queueStateText(state) {
  switch (state) {
    case 'capacity_available': return uiText('run.queueCapacityAvailable')
    case 'queued_capacity': return uiText('run.queueQueuedCapacity')
    case 'resource_unavailable': return uiText('run.queueResourceUnavailable')
    case 'queued': return uiText('run.queueQueued')
    case 'unsupported': return uiText('run.queueUnsupported')
    case 'terminating': return uiText('run.queueTerminating')
    case 'monitor_ended': return uiText('run.queueMonitorEnded')
    case 'running': return uiText('run.queueRunning')
    case 'preparing': return uiText('run.queuePreparing')
    case 'failed': return uiText('run.queueFailed')
    case 'finished': return uiText('run.queueFinished')
    case 'done': return uiText('run.queueDone')
    case 'rejected': return uiText('run.queueRejected')
    case 'queue_timeout': return uiText('run.queueQueueTimeout')
    case 'owner_exited': return uiText('run.queueOwnerExited')
    case 'not_found': return uiText('run.queueNotFound')
    case 'released': return uiText('run.queueReleased')
    default: return uiText('run.queueUnknown')
  }
}
const displayedJobState = computed(() => props.job?.execution?.state ?? props.job?.status)
const displayedJobStage = computed(() => {
  const stage = props.job?.execution?.stage
  return stage === 'queued' && displayedJobState.value === 'preparing' ? '' : stage
})
const capacityOccupied = computed(() => queue.value?.state === 'queued_capacity' || (Number.isInteger(queue.value?.rank_limit) && Number.isInteger(queue.value?.active_ranks) && queue.value.active_ranks > 0 && queue.value.active_ranks + execution.cpu_processes > queue.value.rank_limit))
const gpuState = computed(() => uiText(props.gpuAvailable ? 'common.available' : 'common.unavailable'))
function update(patch) {
  Object.assign(execution, patch)
  emit('update', { runExecution: { ...execution } })
}
function setProcesses(value) {
  const n = Math.min(128, Math.max(1, Math.round(Number(value) || 1)))
  update({ cpu_processes: n })
}
</script>

<template>
  <div data-testid="run-execution-panel" data-workflow-selection class="space-y-2">
    <slot name="summary" />
    <PropertyNotice v-if="queue" data-testid="compute-queue-state" :tone="queue.state === 'resource_unavailable' ? 'warning' : 'info'">
      <strong>{{ uiText('run.queueTitle') }}: {{ queueStateText(queue.state) }}</strong>
      <p>{{ queue.reason }}</p>
      <p v-if="queue.snapshot_mtime">{{ uiText('run.queueObservedAt') }}: {{ new Date(queue.snapshot_mtime * 1000).toISOString() }}</p>
      <p v-if="queue.rank_limit != null">{{ uiText('run.queueRanks') }}: {{ queue.active_ranks }}/{{ queue.rank_limit }} · {{ uiText('run.queueRequested') }} {{ execution.cpu_processes }}</p>
      <p>{{ uiText('run.queueScope') }}</p>
      <p v-if="queue.entry_queue_management !== 'managed'">{{ uiText('run.queueUnmanagedEntry') }}</p>
      <p v-if="capacityOccupied && queue.state !== 'resource_unavailable'" data-testid="compute-queue-wait-help">{{ uiText('run.queueWaitForCapacity') }}</p>
      <p v-if="queue.queue_visibility !== 'recorded'">{{ uiText('run.queueLegacy') }}</p>
      <div v-for="request in queue.requests" :key="request.request_id" class="mt-1 border-t pt-1">
        <strong>{{ request.request_id }} · {{ queueStateText(request.state) }}</strong>
        <p>{{ request.reason }}</p><p>{{ uiText('run.queueRequestResources', { ranks: request.ranks, seconds: request.wall_seconds_limit ?? '—', exitCode: request.exit_code ?? '—' }) }}</p>
        <p>{{ uiText('run.queueReservedSlots', { slots: request.rank_reservation?.slots ?? '—' }) }}</p>
        <p>{{ (request.enforced_limits?.timeout_enabled === false || request.enforced_limits?.command_timeout_seconds === 0) ? uiText('run.queueTimeoutDisabled') : uiText('run.queueTimeoutControl', { seconds: request.enforced_limits?.command_timeout_seconds ?? '—' }) }}</p>
        <p v-if="request.terminal_receipt" data-testid="queue-terminal-receipt">{{ uiText('run.queueTerminalReceipt', { observedAt: request.terminal_receipt.observed_at ?? '—', exitCode: request.terminal_receipt.exit_code ?? '—', leaderExitCode: request.terminal_receipt.leader_exit_code ?? '—' }) }}</p>
        <p v-else-if="['terminating', 'monitor_ended'].includes(request.state)" data-testid="queue-pending-receipt">{{ uiText('run.queuePendingReceipt') }}</p>
        <p>{{ uiText('run.queueUnknownLimits') }}</p>
        <p v-if="request.resource_snapshot?.required_available_memory_bytes">{{ uiText('run.queueMemoryGuardBytes', { bytes: request.resource_snapshot.required_available_memory_bytes }) }}</p>
        <p v-if="request.resource_snapshot?.available_memory_bytes">{{ uiText('run.queueMemoryObservedBytes', { bytes: request.resource_snapshot.available_memory_bytes }) }}</p>
        <p v-if="request.log" class="break-all">{{ request.log }}</p>
        <p v-if="request.resource_report" class="break-all">{{ request.resource_report }}</p>
      </div>
    </PropertyNotice>
    <PropertyTabs v-model="page" :items="pages" id="run-properties" panel-id="run-property-panel" :label="uiText('run.properties')" class="run-property-tabs" />
    <div id="run-property-panel" role="tabpanel" :aria-labelledby="`run-properties-tab-${page}`" class="space-y-2">
    <template v-if="page === 'controls'"><slot name="controls" /></template>
    <template v-else-if="page === 'resources'">
    <PropertyGroup :title="uiText('run.resources')">
      <PropertyRow :label="uiText('run.target')">
        <select data-testid="run-target" :aria-label="uiText('run.target')" :value="execution.target" @change="update({ target: $event.target.value })">
          <option value="local">{{ uiText('run.local') }}</option><option value="remote">{{ uiText('run.remote') }}</option><option value="hpc">{{ uiText('run.hpc') }}</option>
        </select>
      </PropertyRow>
      <PropertyRow :label="uiText('run.cpu')">
        <input data-testid="run-cpu-processes" :aria-label="uiText('run.cpu')" type="number" min="1" max="128" :value="execution.cpu_processes" @input="setProcesses($event.target.value)" />
      </PropertyRow>
      <PropertyRow :label="uiText('run.double')">
        <input data-testid="run-double-precision" :aria-label="uiText('run.double')" type="checkbox" :checked="execution.double_precision" @change="update({ double_precision: $event.target.checked })" />
      </PropertyRow>
    </PropertyGroup>
    <PropertyGroup :title="uiText('run.acceleration')">
      <PropertyRow :label="uiText('run.gpu')"><span data-testid="run-gpu-state">{{ gpuState }}</span></PropertyRow>
      <PropertyRow :label="uiText('run.requestGPU')">
        <input data-testid="run-gpu-enabled" :aria-label="uiText('run.requestGPU')" type="checkbox" :checked="execution.gpu_enabled" :disabled="!gpuAvailable" @change="update({ gpu_enabled: $event.target.checked })" />
      </PropertyRow>
    </PropertyGroup>
    </template>
    <template v-else-if="page === 'checks'">
      <PropertyNotice v-if="validation" :tone="validation.export_ready ? 'info' : 'warning'">
        <strong>{{ validation.export_ready ? 'Native preparation recorded' : 'Not prepared for export' }}</strong>
        <p v-if="validation.reason">{{ validation.reason }}</p>
        <p v-if="validation.validated_at">{{ validation.application }} · {{ validation.validation_mode === 'solver_real_one_step' ? 'one real solver step' : 'one-step dry-run' }} · {{ validation.validated_at }}</p>
      </PropertyNotice>
      <PropertyNotice v-else>{{ uiText('run.checkHelp') }}</PropertyNotice>
      <slot name="checks" />
    </template>
    <template v-else>
      <PropertyGroup :title="uiText('run.paths')">
        <PropertyRow :label="uiText('run.directory')">
          <input data-testid="run-working-directory" :aria-label="uiText('run.directory')" :value="execution.working_directory" @input="update({ working_directory: $event.target.value })"
            :placeholder="workflow.geometry?.case_path || 'Case directory'" />
        </PropertyRow>
      </PropertyGroup>
      <slot name="advanced" />
    </template>
    </div>
    <PropertyNotice v-for="error in errors" :key="error" tone="warning">{{ error }}</PropertyNotice>
    <PropertyNotice v-if="execution.target !== 'local'" tone="warning">{{ uiText('run.localOnly') }}</PropertyNotice>
    <div v-if="job" class="flex items-center justify-between text-[11px] text-slate-600"><span>{{ job.job_id }} · {{ job.execution ? queueStateText(displayedJobState) : labelById('common', displayedJobState, displayedJobState) }}<span v-if="job.execution"><span v-if="displayedJobStage"> · {{ displayedJobStage }}</span><br />{{ uiText(job.execution.queue_management === 'unsupported' ? 'run.queueEntryUnsupported' : 'run.queueJobUncorrelated') }}<br />{{ uiText('run.queueJobExit', { exitCode: job.execution.return_code ?? '—', error: job.execution.error || '' }) }}<br />{{ job.execution.log_path }}<br />{{ uiText('run.queueStartupLimits', { seconds: job.execution.requested_limits?.wall_seconds ?? '—', memory: job.execution.requested_limits?.memory_mb ?? '—' }) }}<br />{{ uiText('run.queueUnknownLimits') }}</span></span><button type="button" class="text-blue-700 underline" @click="emit('logs')">{{ uiText('run.log') }}</button></div>
    <PropertyActions>
      <button type="button" :disabled="busy || !canRun" @click="emit('prepare')">{{ uiText(busy && busyKind === 'prepare' ? 'run.preparing' : 'run.prepare') }}</button>
      <button type="button" data-primary data-testid="run-execution-start" :disabled="busy || !canRun || execution.target !== 'local' || queue?.state === 'resource_unavailable' || capacityOccupied" @click="emit('run')">{{ uiText(busy && busyKind === 'run' ? 'run.runningAction' : 'run.runSolver') }}</button>
    </PropertyActions>
  </div>
</template>

<style scoped>
.run-property-tabs { gap:1px; padding-inline:0; }
.run-property-tabs :deep(button) { gap:4px; padding-inline:6px; font-size:11px; }
</style>
