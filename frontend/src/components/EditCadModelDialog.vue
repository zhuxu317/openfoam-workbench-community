<script setup>
import { onMounted, onUnmounted, ref } from 'vue'
import axios from 'axios'
import { uiText } from '../i18n/index.js'

const props = defineProps({
  casePath: { type: String, required: true },
  instanceId: { type: String, required: true },
})
const emit = defineEmits(['close', 'settings'])
const dialog = ref(null)
const model = ref(null)
const message = ref('')
const pending = ref(false)
const abort = new AbortController()
const endpoint = '/api/desktop-cad/model'
const options = {
  params: { case_path: props.casePath, instance_id: props.instanceId },
  signal: abort.signal,
  timeout: 5000,
}
let pollTimer

async function readModel() {
  try {
    const { data } = await axios.get(endpoint, options)
    model.value = data
    message.value = data.online ? '' : 'cadMacOffline'
  } catch {
    message.value = 'cadMacUnavailable'
  }
}

async function readDispatch(requestId) {
  try {
    const { data } = await axios.get(endpoint, {
      ...options, params: { ...options.params, request_id: requestId },
    })
    model.value = data
    if (data.status === 'queued' || data.status === 'claimed') {
      pollTimer = setTimeout(() => void readDispatch(requestId), 650)
      return
    }
    message.value = data.status === 'dispatched' ? 'cadOpenDispatched'
      : data.status === 'failed' ? 'cadOpenFailed' : 'cadOpenUnknown'
  } catch {
    message.value = 'cadOpenUnknown'
  }
  pending.value = false
}

async function openModel() {
  if (!model.value?.online || pending.value) return
  const requestId = crypto.randomUUID()
  pending.value = true
  message.value = 'cadOpening'
  try {
    await axios.post(endpoint, {
      request_id: requestId, artifact_id: model.value.artifact_id,
    }, { ...options, headers: { 'X-Workbench-UI': '1' } })
  } catch (error) {
    if (error.response?.status) {
      message.value = error.response.status === 503 ? 'cadMacOffline' : 'cadOpenFailed'
      pending.value = false
      return
    }
  }
  if (!abort.signal.aborted) await readDispatch(requestId)
}

onMounted(() => {
  dialog.value.showModal()
  void readModel()
})
onUnmounted(() => {
  abort.abort()
  clearTimeout(pollTimer)
})
</script>

<template>
  <dialog ref="dialog" class="cad-dialog" aria-labelledby="cad-open-title" @close="emit('close')">
    <h2 id="cad-open-title">
      {{ uiText(model ? 'project.cadOpenTitle' : 'project.cell_Edit model') }}
    </h2>
    <p v-if="model" class="model-name">{{ model.filename }}</p>
    <p v-if="message" class="cad-message" role="status">{{ uiText('project.' + message) }}</p>
    <div class="cad-actions">
      <button type="button" autofocus @click="emit('close')">{{ uiText('common.close') }}</button>
      <button type="button" @click="emit('settings')">{{ uiText('project.cadWorkbenchSettings') }}</button>
      <button v-if="model" type="button" class="cad-primary" :disabled="pending || !model.online" @click="openModel">
        {{ uiText('project.cadOpenModel') }}
      </button>
    </div>
  </dialog>
</template>

<style scoped>
.cad-dialog { width: min(460px, calc(100vw - 32px)); padding: 22px; border: 1px solid #cbd5e1; border-radius: 8px; color: #0f172a; }
.cad-dialog::backdrop { background: #0f172a55; }
.cad-dialog h2 { font-size: 16px; font-weight: 650; }
.model-name { margin-top: 6px; color: #475569; overflow-wrap: anywhere; }
.cad-message { margin-top: 12px; font-size: 13px; color: #334155; }
.cad-actions { display: flex; flex-wrap: wrap; justify-content: end; gap: 8px; margin-top: 20px; }
.cad-actions button { padding: 6px 10px; border: 1px solid #cbd5e1; border-radius: 4px; font-size: 13px; }
.cad-actions .cad-primary { border-color: #2456a0; background: #2456a0; color: white; }
.cad-actions .cad-primary:disabled { opacity: .5; }
</style>
