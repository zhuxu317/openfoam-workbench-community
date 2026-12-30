<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import axios from 'axios'
import { Link, Unplug, X, Check } from '@lucide/vue'
import { setupText as tr } from '../utils/guidedSetup'
import { observedDisplayRevision, reservePageIdentity, WorkbenchInteraction } from '../lib/workbenchInteraction'
const props = defineProps({ workflow: { type: Object, required: true }, capture: { type: Function, required: true }, settingsContext: Function, dirty: Boolean, backendStatus: String,
  references: { type: Array, default: () => [] }, applySnapshot: Function })
const emit = defineEmits(['saved-state', 'reload', 'status', 'connection', 'publication', 'interaction', 'revision-review'])
const dialog = ref(null), connections = ref(null), error = ref(''), pendingState = ref(null)
const shareView = ref(false), current = ref(null)
const interactionState = ref(null)
let interactionClient, interactionTimer, releasePage, unmounted = false
const syncLabels = { pending: 'Syncing page', conflict: 'Saved Case changed; review', offline: 'Page disconnected', failed: 'Display failed' }
const headerSyncStatus = computed(() => {
  const state = interactionState.value
  if (state?.status === 'conflict' && props.dirty
      && state.saved?.revision === (props.workflow.pluginRevision || current.value?.revision)) return ''
  return syncLabels[state?.status] || ''
})
const revisionReview = computed(() => pendingState.value || headerSyncStatus.value === syncLabels.conflict
  ? { message: 'Saved Case changed; review', detail: interactionState.value?.detail || 'Saved Case changed; your draft is retained.' }
  : null)
watch(revisionReview, value => emit('revision-review', value), { immediate: true })
function receiveInteraction(value) {
  interactionState.value = value
  emit('interaction', value)
  if (value.saved && value.status !== 'paused') emit('status', value.saved)
}
async function selectCase(casePath) {
  if (!interactionClient?.binding) return
  interactionClient.invalidate()
  let id = null
  if (casePath) {
    const { data } = await axios.get('/api/codex-bridge/binding', { headers, params: { case_path: casePath } })
    id = data.case_id
  }
  await interactionClient.select(id)
}
const path = computed(() => props.workflow.geometry?.case_path || '')
// A background /load may clear workflow.pluginRevision after a local save.
// Only the apply receipt matched to its readback can identify that poll.
let configurationReceipt = null
function matchesReceipt(saved) {
  return configurationReceipt && saved?.case_path === path.value && saved.case_id === configurationReceipt.case_id &&
    saved.workspace_id === configurationReceipt.workspace_id && saved.revision === configurationReceipt.revision
}
function acknowledgeConfiguration({ case_path, case_id, workspace_id, revision }) {
  if (case_path !== path.value || !case_id || !workspace_id || !revision) return
  configurationReceipt = { case_id, workspace_id, revision }
  if (matchesReceipt(pendingState.value)) pendingState.value = null
}
const active = computed(() => connections.value?.identities.filter(c => !c.revoked && c.expires * 1000 > Date.now()) || [])
const headers = { 'X-Workbench-UI': '1' }
const viewId = crypto.randomUUID()
let timer, busy = false, generation = 0
const message = e => e.response?.data?.detail?.message || e.message
async function poll() {
  if (busy) return
  busy = true
  const scope = generation, casePath = path.value
  const slow = setTimeout(() => {
    if (scope === generation) emit('connection', { ...connections.value, pendingCheck: true, error: '' })
  }, 2500)
  try {
    const { data } = await axios.get('/api/codex-bridge/connections', { headers, timeout: 12000 })
    if (scope !== generation) return
    clearTimeout(slow)
    if (!Array.isArray(data.identities) || !Array.isArray(data.pending) || !Array.isArray(data.operations)) throw new Error('Connection service is incompatible; update the Workbench backend.')
    connections.value = data
    emit('connection', { ...data, error: '' })
    error.value = ''
    if (!casePath) return
    const linkedAtStart = !!interactionClient?.binding
    const saved = linkedAtStart ? interactionState.value?.saved
      : (await axios.get('/api/codex-bridge/binding', { headers, params: { case_path: casePath } })).data
    if (!saved || (!linkedAtStart && interactionClient?.binding)) return
    if (!saved.case_id || !saved.revision || !saved.controls) throw new Error('Saved Case response is incomplete; no local fields were changed.')
    if (scope !== generation || casePath !== path.value) return
    if (!linkedAtStart) emit('status', saved)
    if (!interactionClient?.binding && saved.revision !== current.value?.revision) {
      if (props.dirty && current.value && saved.revision !== props.workflow.pluginRevision && !matchesReceipt(saved)) pendingState.value = saved
      else { emit('saved-state', saved); pendingState.value = null }
      current.value = saved
      configurationReceipt = null
    }
    const references = props.references.filter(item => item.case_path === casePath)
    if ((shareView.value || references.length) && active.value.length && document.visibilityState === 'visible') {
      try {
        const displayedRevision = observedDisplayRevision(interactionState.value, saved.case_id, props.dirty)
        const captured = await props.capture(shareView.value)
        if (scope !== generation || casePath !== path.value) return
        await axios.put('/api/codex-bridge/views', { view_id: viewId, case_id: saved.case_id, ...captured,
          view: { ...captured.view, references, saved_revision: saved.revision,
            displayed_revision: displayedRevision === observedDisplayRevision(interactionState.value, saved.case_id, props.dirty) ? displayedRevision : null,
            browser_dirty: props.dirty } }, { headers })
        if (scope !== generation || casePath !== path.value) { await withdraw(); return }
        if (scope === generation && casePath === path.value) emit('publication', { case_id: saved.case_id, view_id: viewId, revision: saved.revision,
          message: 'References available to authorized Codex clients in this view session; not sent as a chat message.' })
      } catch (e) { if (scope === generation) { error.value = `Viewport unavailable: ${message(e)}`; emit('publication', { message: error.value }) } }
    } else {
      emit('publication', { message: !active.value.length ? 'Connect and authorize Codex to share references, or copy the reference text.' : 'View sharing inactive; keep this tab visible to share selected references.' })
    }
  } catch (e) {
    if (scope === generation) { error.value = message(e); emit('connection', { error: error.value, timedOut: ['ETIMEDOUT','ECONNABORTED'].includes(e.code), targets: [], view_sessions: [] }); emit('publication', { message: `References unavailable: ${error.value}` }) }
  }
  finally { clearTimeout(slow); busy = false }
}
const approving = ref('')
async function approve(code) {
  if (approving.value) return
  approving.value = code
  try {
    await axios.post('/api/codex-bridge/approve', { code }, { headers })
    const request = connections.value?.pending.find(item => item.code === code)
    if (request) request.approved = true
    await poll()
  }
  catch (e) { error.value = message(e) }
  finally { approving.value = '' }
}
async function revoke(id) {
  try { await axios.post(`/api/codex-bridge/revoke/${id}`, {}, { headers }); await poll() }
  catch (e) { error.value = message(e) }
}
function suspendHiddenReview() {
  if (document.hidden && ['auto', 'once'].includes(interactionClient?.binding?.follow?.mode)) {
    void interactionClient.decide('pause')
  }
}
onMounted(() => document.addEventListener('visibilitychange', suspendHiddenReview))
onBeforeUnmount(() => document.removeEventListener('visibilitychange', suspendHiddenReview))
function retryLoading() { void interactionClient?.retry() }
function reload() { emit('reload'); pendingState.value = null; current.value = null }
function open() { dialog.value?.showModal(); void poll() }
async function withdraw() {
  try { await axios.delete(`/api/codex-bridge/views/${viewId}`, { headers }) }
  catch (e) { error.value = `Could not withdraw view: ${message(e)}. Published views expire after 20 seconds.` }
}
watch(() => props.references, () => {
  generation++
  if (!props.references.length && !shareView.value) void withdraw()
  void poll()
})
watch(shareView, () => { generation++; if (!shareView.value && !props.references.length) void withdraw(); void poll() })
watch(() => props.dirty, () => { interactionClient?.invalidate(); void interactionClient?.tick() }, { flush: 'sync' })
watch(path, () => { generation++; configurationReceipt = null; current.value = null; pendingState.value = null; void poll() })
onMounted(async () => {
  void poll(); timer = setInterval(poll, 3000)
  if (props.applySnapshot) {
    const identity = await reservePageIdentity(sessionStorage, location.hash)
    releasePage = identity.release
    if (unmounted) { releasePage(); return }
    if (identity.duplicated) {
      const hash = new URLSearchParams(location.hash.slice(1)); hash.delete('workbench-session')
      history.replaceState(null, '', location.pathname + location.search + (hash.size ? '#' + hash : ''))
    }
    interactionClient = new WorkbenchInteraction({ api: axios, page: identity.page,
      apply: props.applySnapshot, dirty: () => props.dirty, notify: receiveInteraction, settingsContext: props.settingsContext })
    void interactionClient.tick(); interactionTimer = setInterval(() => interactionClient.tick(), 500)
  }
})
onBeforeUnmount(() => { unmounted = true; generation++; clearInterval(timer); clearInterval(interactionTimer); interactionClient?.stop(); releasePage?.() })
defineExpose({ open, selectCase, acknowledgeConfiguration, decide: action => interactionClient?.decide(action) })
</script>
<template>
  <button class="connection-trigger" :title="backendStatus || 'Workspace connections'" aria-label="Connections" @click="open"><Link :size="16" :class="backendStatus === 'offline' ? 'text-rose-600' : ''" /><span v-if="active.length" class="connection-count">{{ active.length }}</span></button>
  <span v-if="headerSyncStatus && headerSyncStatus !== syncLabels.conflict" class="sync-status" role="status" data-testid="interaction-status" :title="interactionState?.detail || headerSyncStatus">{{ headerSyncStatus }}</span>
  <button v-if="interactionState?.status === 'failed' && interactionState.retryable && !interactionState.binding?.follow" class="retry-loading" @click="retryLoading">Retry loading</button>
  <dialog ref="dialog" class="connection-dialog" aria-labelledby="connection-title">
    <header><h3 id="connection-title">Workspace connections</h3><button title="Close" aria-label="Close connections" @click="dialog.close()"><X :size="16" /></button></header>
    <p v-if="pendingState" class="conflict" role="status">Saved Case changed; your draft is retained. <button @click="reload">Reload saved Case</button></p>
    <p v-if="connections" class="workspace">Workspace {{ connections.workspace_id }}<br>{{ current?.name || 'No Case selected in this tab' }}</p>
    <details v-if="interactionState?.binding"><summary>Task display binding</summary><p>Status: {{ interactionState.status }}</p><p>{{ interactionState.binding.label }}</p><code>{{ interactionState.binding.client_session_id }}</code><p>Page {{ interactionClient?.page.ui_session_id }} · binding {{ interactionState.binding.binding_version }}</p><p>{{ interactionState.detail }}</p></details>
    <section v-if="interactionState?.status === 'conflict' && interactionState.saved">
      <p role="status">Local edits are retained. Review the server version before replacing them.</p>
      <details><summary>Compare workflow draft and saved state</summary><h4>Local workflow</h4><pre>{{ JSON.stringify(workflow, null, 2) }}</pre><h4>Saved workflow</h4><pre>{{ JSON.stringify(interactionState.saved.workflow, null, 2) }}</pre></details>
      <button @click="dialog.close()">Keep local draft</button>
      <button @click="reload(); dialog.close()">Load saved workflow</button>
      <small>Engineering JSON drafts remain separate; resolve those in Engineering draft.</small>
    </section>
    <p v-if="!active.length && !connections?.pending.length">No authorized Codex clients.</p>
    <section v-for="request in connections?.pending || []" :key="request.code">
      <strong>{{ request.name }}</strong>
      <p v-if="request.approved" role="status" data-testid="workspace-approved">{{ tr('Approved. Waiting for Codex to finish connecting.', '已授权，等待 Codex 完成连接。') }}</p>
      <template v-else>
        <code>{{ request.code }}</code>
        <p>{{ tr('Authorize saved Cases and supported edits in this workspace. Verify this code in your Codex session.', '请先在 Codex 中核对配对码。授权范围包括此工作区已保存的算例和支持的编辑操作。') }}</p>
        <button :disabled="!!approving" @click="approve(request.code)"><Check :size="14" /> {{ tr('Authorize workspace', '授权工作区') }}</button>
      </template>
    </section>
    <section v-for="identity in active" :key="identity.identity_id">
      <strong>{{ identity.name }}</strong><button @click="revoke(identity.identity_id)"><Unplug :size="14" /> Revoke</button>
    </section>
    <label><input v-model="shareView" type="checkbox" /> Share this tab's live viewport with authorized clients</label>
    <small>View session {{ viewId }}. Saved Case access does not require a browser. Images are shared only while this tab is visible.</small>
    <h4>Operations</h4>
    <p v-if="!connections?.operations.length">No operations recorded.</p>
    <div v-for="op in connections?.operations || []" :key="op.operation_id" class="operation"><code>{{ op.request?.action?.kind }}</code><span>{{ op.status }}</span><small>{{ op.case_id }}<br>{{ op.job_id }}</small></div>
    <p v-if="error" role="alert" class="error">{{ error }}</p>
  </dialog>
</template>
<style scoped>
button { display: inline-flex; align-items: center; gap: 5px; padding: 5px 8px; border: 1px solid #cbd5e1; border-radius: 4px; background: white; color: #334155; font-size: 12px; }
.connection-trigger { width: 32px; height: 32px; padding: 7px; position: relative; flex-shrink: 0; }
.connection-count { position: absolute; right: -3px; top: -6px; min-width: 12px; height: 14px; border-radius: 3px; background: #dbeafe; color: #1d4ed8; font-size: 9px; text-align: center; }
.connection-dialog { margin: auto; width: min(540px, calc(100vw - 32px)); max-height: calc(100vh - 48px); overflow: auto; padding: 18px; border: 1px solid #cbd5e1; border-radius: 8px; background: white; color: #334155; font-size: 13px; }
.connection-dialog::backdrop { background: #0006; }
header, section { display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 10px; margin-bottom: 14px; }
h3 { font-size: 16px; font-weight: 600; } h4 { margin-top: 14px; font-weight: 600; }
p, small { margin: 8px 0; overflow-wrap: anywhere; } small { display: block; color: #64748b; font-size: 11px; }
.workspace { color: #0f766e; } .operation { border-top: 1px solid #e2e8f0; padding: 7px 0; display: flex; justify-content: space-between; flex-wrap: wrap; } .operation small { width: 100%; }
.error { color: #be123c; } .conflict { color: #9a3412; font-size: 12px; } label { display: flex; gap: 7px; align-items: center; }
.sync-status { font-size: 11px; white-space: nowrap; color: #475569; }
pre { max-height: 220px; overflow: auto; white-space: pre-wrap; overflow-wrap: anywhere; font-size: 11px; }
</style>
