<script setup>
import { nextTick, onBeforeUnmount, ref, watch } from 'vue'
import axios from 'axios'
import { uiText } from '../i18n/index.js'
import { systemError } from '../lib/customSystems.js'
import { migrationRequestText } from '../lib/solverSystems.js'

const props = defineProps({ casePath: String, observedRevision: String })
const review = ref(null), audit = ref(null), error = ref(''), notice = ref(''), checked = ref(false)
const opened = ref(false), dialog = ref(null), busy = ref(false)
let generation = 0
async function load() {
  const stamp = ++generation, path = props.casePath
  if (!path) { review.value = null; return }
  error.value = ''; checked.value = false
  try {
    const { data } = await axios.get('/api/systems/solver-review', { params: { case_path: path }, timeout: 25000 })
    if (stamp !== generation || path !== props.casePath) return
    review.value = data.review || null; audit.value = data.audit || null
  } catch (cause) { if (stamp === generation) error.value = systemError(cause) }
}
async function confirm() {
  if (!checked.value || !review.value || busy.value) return
  const stamp = generation, path = props.casePath, saved = { ...review.value }
  busy.value = true; error.value = ''
  try {
    const { data } = await axios.post('/api/systems/solver-review', { case_path: path,
      input_revision: saved.input_revision, marker_revision: saved.marker_revision, confirm: true })
    if (stamp === generation && path === props.casePath) { review.value = data.review; checked.value = false; notice.value = uiText('project.solverReviewDone') }
  } catch (cause) { if (stamp === generation) error.value = systemError(cause) }
  finally { if (stamp === generation) busy.value = false }
}
async function copyRequest() {
  try { await navigator.clipboard.writeText(migrationRequestText(review.value, audit.value)); notice.value = uiText('project.solverCopied') }
  catch (cause) { error.value = systemError(cause) }
}
watch(() => [props.casePath, props.observedRevision], (current, old) => {
  if (current[0] !== old?.[0]) { review.value = null; audit.value = null; notice.value = ''; opened.value = false; busy.value = false }
  void load()
}, { immediate: true })
watch(opened, async value => { await nextTick(); if (value) dialog.value?.showModal(); else dialog.value?.close() })
onBeforeUnmount(() => { generation++ })
</script>

<template>
  <section v-if="review" class="solver-change-notice" role="status" data-testid="solver-change-review">
    <span>{{ uiText(review.requires_review?'project.solverReviewPending':'project.solverReviewDone') }}</span>
    <button type="button" @click="opened=true;load()">{{ uiText('project.solverReviewTitle') }}</button>
    <Teleport to="body">
      <dialog ref="dialog" class="solver-review-dialog" :aria-label="uiText('project.solverReviewTitle')" @cancel.prevent="!busy && (opened=false)" @close="opened=false">
        <header><strong>{{ uiText('project.solverReviewTitle') }} · {{ review.application }}</strong><button type="button" :disabled="busy" :aria-label="uiText('common.close')" @click="opened=false">×</button></header>
        <p><code>{{ review.case_path }}</code></p><p>{{ uiText('project.solverSource') }}: {{ review.source_case_path }}</p>
        <p v-if="error" role="alert" class="review-error">{{ error }}</p><p v-if="notice" role="status">{{ notice }}</p>
        <button type="button" :disabled="busy" @click="load">{{ uiText('project.solverRefresh') }}</button>
        <button type="button" @click="copyRequest">{{ uiText('project.solverCopyRequest') }}</button>
        <ul><li v-for="(issue,index) in audit?.issues || []" :key="index" :class="{'review-error':issue.severity==='error'}">{{ issue.message }}</li></ul>
        <label v-if="review.requires_review"><input v-model="checked" type="checkbox" :disabled="busy || !audit || audit.overall.errors>0" />{{ uiText('project.solverReviewConfirm') }}</label>
        <p>{{ review.review_scope || review.scope }}</p>
        <button v-if="review.requires_review" type="button" :disabled="!checked || busy || !audit || audit.overall.errors>0" @click="confirm">{{ uiText('project.solverReviewApply') }}</button>
        <button type="button" :disabled="busy" @click="opened=false">{{ uiText('common.close') }}</button>
      </dialog>
    </Teleport>
  </section>
</template>

<style scoped>
.solver-change-notice{display:flex;align-items:center;justify-content:space-between;gap:12px;padding:7px 15px;background:#fff7ed;border-bottom:1px solid #fed7aa;color:#7c4a16;font-size:12px;flex-wrap:wrap}.solver-change-notice button,.solver-review-dialog button{padding:5px 9px;border:1px solid #cbd5e1;border-radius:4px;background:white;font:inherit;cursor:pointer}.solver-review-dialog{width:min(760px,94vw);max-height:90vh;overflow:auto;padding:18px;border:1px solid #cbd5e1;border-radius:7px;color:#334155;font:13px/1.5 system-ui}.solver-review-dialog::backdrop{background:#0f172a66}.solver-review-dialog header{display:flex;justify-content:space-between;gap:12px}.solver-review-dialog p{margin:12px 0;overflow-wrap:anywhere}.solver-review-dialog button{margin:4px}.solver-review-dialog button:disabled{opacity:.5}.solver-review-dialog li{list-style:disc;margin:8px 0 8px 20px}.solver-review-dialog label{display:flex;align-items:flex-start;gap:8px;margin:14px 0}.solver-review-dialog input{margin-top:4px}.review-error{color:#9f1239}.solver-review-dialog :focus-visible{outline:2px solid #2563eb;outline-offset:2px}
</style>
