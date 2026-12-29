<script setup>
import axios from 'axios'
import { onBeforeUnmount, ref, watch } from 'vue'
import { uiText } from '../i18n/index.js'

const props = defineProps({ casePath: String, caseName: String })
const emit = defineEmits(['logs'])
const dialog = ref(null)
const jobs = ref([])
const busy = ref(false)
const failed = ref(false)
let request = null
let timer

async function refresh() {
  if (!props.casePath || request) return
  const current = new AbortController()
  request = current
  busy.value = true
  failed.value = false
  try {
    const { data } = await axios.get('/api/solver/jobs', {
      params: { case_path: props.casePath }, signal: current.signal, timeout: 10000,
    })
    if (!current.signal.aborted) jobs.value = [...data.jobs].sort((a, b) => b.started_at - a.started_at)
  } catch {
    if (!current.signal.aborted) failed.value = true
  } finally {
    if (request === current) {
      request = null
      busy.value = false
    }
  }
}
function stop() {
  clearInterval(timer)
  request?.abort()
  request = null
  busy.value = false
}
function open() {
  if (!dialog.value || dialog.value.open) return
  dialog.value.showModal()
  void refresh()
  timer = setInterval(refresh, 5000)
}
watch(() => props.casePath, () => {
  stop()
  jobs.value = []
  failed.value = false
  if (dialog.value?.open) {
    void refresh()
    timer = setInterval(refresh, 5000)
  }
})
onBeforeUnmount(stop)
defineExpose({ open })
</script>

<template>
  <dialog ref="dialog" class="task-manager" :aria-label="uiText('project.taskManager')" @close="stop">
    <header><h2>{{ uiText('project.taskManager') }}</h2><button type="button" @click="dialog.close()">{{ uiText('common.close') }}</button></header>
    <p>{{ caseName || uiText('project.noCaseLoaded') }}</p>
    <div v-if="casePath" class="task-actions">
      <button type="button" :disabled="busy" @click="refresh">{{ uiText('project.refreshTasks') }}</button>
      <button type="button" @click="dialog.close(); emit('logs')">{{ uiText('project.navigation_results_logs') }}</button>
    </div>
    <p v-if="failed" role="alert">{{ uiText('project.taskManagerError') }}</p>
    <p v-else-if="!jobs.length && !busy && casePath">{{ uiText('project.taskManagerEmpty') }}</p>
    <ul>
      <li v-for="job in jobs" :key="job.id">
        <strong>{{ job.extra?.application || job.extra?.kind || job.id }}</strong>
        <code>{{ job.id }}</code>
        <span>{{ uiText('project.taskStatus_' + job.status) }}</span>
        <time>{{ new Date(job.started_at * 1000).toLocaleString() }}</time>
        <small v-if="job.error">{{ job.error }}</small>
      </li>
    </ul>
  </dialog>
</template>

<style scoped>
.task-manager{margin:auto;width:min(580px,calc(100vw - 24px));max-height:80vh;padding:16px;border:1px solid #cbd5e1;border-radius:6px;color:#172033;background:white;overflow:auto;font-size:13px}
.task-manager::backdrop{background:#0f172a66}
header,.task-actions{display:flex;align-items:center;gap:8px}header{justify-content:space-between}h2{font-size:16px;font-weight:600}
p{margin:8px 0;color:#52627a}button{border:1px solid #cbd5e1;border-radius:4px;padding:5px 8px}button:disabled{opacity:.5}
li{display:flex;flex-wrap:wrap;gap:6px 12px;border-top:1px solid #e2e8f0;padding:8px 0}ul{margin-top:12px}small{flex-basis:100%;overflow-wrap:anywhere}
</style>
