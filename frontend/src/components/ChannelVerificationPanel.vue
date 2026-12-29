<script setup>
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { labelById, uiText } from '../i18n/index.js'
import { workbenchClient } from '../lib/workbenchClient.js'
import PropertyActions from './PropertyActions.vue'
import PropertyNotice from './PropertyNotice.vue'

const props = defineProps({ casePath: String, revision: String, blocked: Boolean })
const emit = defineEmits(['case-evidence', 'environment', 'prepare'])
const config = { headers: { 'X-Workbench-UI': '1' } }
const plan = ref(null), task = ref(null), busy = ref(false), error = ref('')
const reason = computed(() => plan.value?.admission?.reason)
const running = computed(() => task.value?.blocking === true)
const taskLabel = computed(() => {
  const keys = { queued: 'queueQueued', running: 'queueRunning', failed: 'queueFailed',
    cancelled: 'nativeCancelled', done: 'queueDone' }
  return uiText('run.' + (keys[task.value?.status] || 'queueUnknown'))
})
let epoch = 0, timer, saved
function request(mode) {
  const command = { mode }
  if (mode === 'start') command.preview_hash = plan.value.preview_hash
  return { case_id: saved.case_id, expected_revision: saved.revision, request_id: crypto.randomUUID(),
    preview: mode !== 'start', confirm: mode === 'start', action: { kind: 'channel_verification', command } }
}
async function refresh() {
  const stamp = ++epoch, path = props.casePath
  clearTimeout(timer)
  plan.value = null
  busy.value = true
  error.value = ''
  try {
    const { data } = await workbenchClient.binding(path, config)
    if (stamp !== epoch || data.case_path !== path) return
    saved = data
    emit('case-evidence', data)
    const result = await workbenchClient.execute(request('status'), config)
    if (stamp !== epoch) return
    task.value = result.data.task
    if (running.value) {
      timer = setTimeout(refresh, 450)
    } else if (!props.blocked) {
      const preview = await workbenchClient.execute(request('preview'), config)
      if (stamp === epoch) plan.value = preview.data.plan
    }
  } catch (e) {
    if (stamp === epoch) error.value = e.response?.data?.detail?.message || uiText('run.channelRetry')
  } finally { if (stamp === epoch) busy.value = false }
}
async function submit(stop = false) {
  if (busy.value || (stop ? !running.value : running.value || props.blocked || !plan.value?.admission?.can_queue)) return
  const stamp = epoch
  clearTimeout(timer)
  busy.value = true
  error.value = ''
  try {
    if (stop) {
      await workbenchClient.cancelJob(task.value.job_id, config)
    } else {
      const payload = request('start')
      plan.value = null
      await workbenchClient.execute(payload, config)
    }
    if (stamp === epoch) await refresh()
  } catch (e) {
    if (stamp === epoch) {
      const detail = e.response?.data?.detail
      error.value = labelById('run', detail?.code, detail?.message || uiText('run.channelRetry'))
    }
  } finally { if (stamp === epoch) busy.value = false }
}
watch(() => [props.casePath, props.revision, props.blocked], ([path], previous) => {
  if (previous?.[0] !== path) task.value = null
  if (path) refresh()
  else {
    ++epoch
    clearTimeout(timer)
    plan.value = null
    error.value = ''
    busy.value = false
  }
}, { immediate: true })
onBeforeUnmount(() => { ++epoch; clearTimeout(timer) })
</script>

<template>
  <div class="space-y-2" data-testid="channel-verification" data-local-plan>
    <div v-if="task?.job_id" class="text-xs" role="status">
      <strong>{{ taskLabel }}</strong> · {{ task.job_id }}
      <span v-if="running"> · {{ task.stage }}</span>
      <span v-else-if="task.status === 'done'"> · {{ uiText('run.channelDone', { cells: task.result?.mesh?.cells, time: task.result?.last_native_coordinate }) }}</span>
      <span v-if="!task.current"> · {{ uiText('run.historicalInputs') }}</span>
      <details v-if="task.log_tail" class="mt-1">
        <summary>{{ uiText('run.nativeLog') }}</summary>
        <pre class="max-h-48 overflow-auto whitespace-pre-wrap">{{ task.log_tail }}</pre>
      </details>
    </div>
    <PropertyNotice v-if="error" tone="error">{{ error }}</PropertyNotice>
    <PropertyNotice v-else-if="task?.status === 'failed'" tone="error">{{ task.error }}</PropertyNotice>
    <PropertyNotice v-if="blocked && !running" tone="warning">{{ uiText('run.saveBeforePreview') }}</PropertyNotice>
    <PropertyNotice v-else-if="reason" tone="warning">{{ labelById('run', plan.admission.diagnostic || reason, uiText('run.nativeAdmissionMissing')) }}</PropertyNotice>
    <template v-else-if="plan?.admission.can_queue">
      <p class="text-xs">{{ plan.commands.map(command => command[0]).join(' → ') }} · {{ plan.runtime }}</p>
      <p class="text-xs">{{ uiText('run.channelLimits', { cells: plan.limits.cells, steps: plan.limits.steps, time: plan.limits.end_s, seconds: plan.limits.wall_seconds }) }}</p>
    </template>
    <PropertyActions>
      <button v-if="running" type="button" :disabled="busy" @click="submit(true)">{{ uiText('run.stop') }}</button>
      <button v-else-if="reason === 'channel_environment_required'" type="button" @click="emit('environment')">{{ uiText('project.deploymentTitle') }}</button>
      <button v-else-if="['channel_preparation_required', 'channel_inputs_changed'].includes(reason)" type="button" @click="emit('prepare')">{{ uiText('run.inputReview') }}</button>
      <button v-else-if="plan?.admission.can_queue" type="button" data-primary data-testid="channel-start" :disabled="busy || blocked" @click="submit()">{{ uiText('run.channelConfirm') }}</button>
      <button type="button" :disabled="busy" @click="refresh">{{ uiText(busy ? 'run.inspecting' : 'run.refreshTask') }}</button>
    </PropertyActions>
  </div>
</template>
