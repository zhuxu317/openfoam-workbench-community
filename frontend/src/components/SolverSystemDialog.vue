<script setup>
import SectionHelp from './SectionHelp.vue'
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import axios from 'axios'
import { uiText, labelById } from '../i18n/index.js'
import { systemError } from '../lib/customSystems.js'
import { solverStages, solverWorkspace } from '../lib/solverSystems.js'
import { planUrl } from '../utils/caseGuide.js'

const props = defineProps({ open: Boolean, casePath: String, instanceId: String, application: String, stage: String, position: Array, library: Object, observed: Object })
const emit = defineEmits(['close', 'changed', 'open-workspace'])
const runtimes = ref([]), contextCase = ref(''), contextInstance = ref('')
const dialog = ref(null), context = ref(null), busy = ref(false), applying = ref(false), error = ref('')
const tab = ref('create'), query = ref(''), target = ref(''), runtime = ref(''), name = ref(''), nameEdited = ref(false)
const timeMode = ref('time'), endTime = ref(1), deltaT = ref(.001), writeInterval = ref(.1), acceptRc = ref(false)
const preview = ref(null), outcome = ref(null), confirmed = ref(false), existing = ref([]), existingPath = ref(''), pending = ref(null)
let generation = 0
const storageKey = () => 'ofw:solver-change:' + encodeURIComponent(props.casePath || '') + ':' + props.instanceId
const validContext = computed(() => context.value && contextCase.value === props.casePath && contextInstance.value === props.instanceId && context.value.runtime_id === runtime.value && props.library?.state.ready && !props.library.dirty.value && !props.library.state.conflict && props.library.state.revision === context.value.project_revision)
const programs = computed(() => (context.value?.solvers || []).filter(row => row.application === target.value || row.application.toLowerCase().includes(query.value.trim().toLowerCase())))
const installedTarget = computed(() => validContext.value && context.value.solvers.some(row => row.application === target.value))
const selectedCase = computed(() => existing.value.find(row => row.case_path === existingPath.value))
const finalCase = computed(() => outcome.value?.status === 'applied' || outcome.value?.status === 'linked' ? {
  status: 'bound', case_path: outcome.value.case_path, application: pending.value?.application || target.value,
} : props.observed?.status === 'bound' ? props.observed : null)
const retainedKey = ref('')
function retain(value) { try { sessionStorage.setItem(retainedKey.value, JSON.stringify(value)) } catch { error.value = uiText('project.solverRecoveryUnavailable') } }
function forget() { try { sessionStorage.removeItem(retainedKey.value) } catch {} }
function invalidate() { if (applying.value) return; preview.value = null; outcome.value = null; confirmed.value = false }
function choose(application) {
  target.value = application
  const steady = application === 'simpleFoam' || application.endsWith('SimpleFoam')
  timeMode.value = steady ? 'iteration' : 'time'; endTime.value = steady ? 1000 : 1; deltaT.value = steady ? 1 : .001; writeInterval.value = steady ? 100 : .1
  if (!nameEdited.value) name.value = (props.casePath?.split('/').at(-1) || 'case').slice(0, 65) + '_' + application
  invalidate()
  void loadCases()
}
async function loadCases() {
  const stamp = generation, path = props.casePath, application = target.value, selectedRuntime = runtime.value
  existing.value = []; existingPath.value = ''
  if (!application || !validContext.value) return
  try {
    const { data } = await axios.get('/api/systems/solver-cases', { params: { case_path: path, application } })
    if (stamp === generation && path === props.casePath && application === target.value && selectedRuntime === runtime.value && validContext.value) existing.value = data.cases || []
  } catch (cause) { if (stamp === generation && path === props.casePath && application === target.value && selectedRuntime === runtime.value) error.value = systemError(cause) }
}
async function loadOptions(initial = false) {
  if (applying.value) return
  const stamp = ++generation, path = props.casePath, instance = props.instanceId, requestedRuntime = runtime.value
  busy.value = true; error.value = ''; invalidate()
  context.value = null; contextCase.value = ''; contextInstance.value = ''; existing.value = []; existingPath.value = ''; acceptRc.value = false
  try {
    const { data } = await axios.get('/api/systems/solver-options', { params: { case_path: path, instance_id: instance, ...(requestedRuntime ? { runtime_id: requestedRuntime } : {}) }, timeout: 30000 })
    if (stamp !== generation || path !== props.casePath || instance !== props.instanceId || requestedRuntime !== runtime.value) return
    if (requestedRuntime && data.runtime_id !== requestedRuntime) throw new Error(uiText('project.solverTargetChanged'))
    contextCase.value = path; contextInstance.value = instance
    context.value = data; runtime.value = data.runtime_id; runtimes.value = data.runtimes || []
    if (initial) choose(props.application || data.source_application)
    else void loadCases()
  } catch (cause) { if (stamp === generation) error.value = systemError(cause) }
  finally { if (stamp === generation) busy.value = false }
}
async function makePreview() {
  if (!validContext.value || !installedTarget.value || busy.value || pending.value) return
  const stamp = generation, path = props.casePath
  busy.value = true; error.value = ''; outcome.value = null; confirmed.value = false
  try {
    const { data } = await axios.post('/api/systems/solver-preview', {
      case_path: path, instance_id: props.instanceId, expected_revision: context.value.project_revision, input_revision: context.value.input_revision,
      request_id: crypto.randomUUID(), application: target.value, runtime_id: runtime.value, name: name.value,
      time_mode: timeMode.value, end_time: Number(endTime.value), delta_t: Number(deltaT.value), write_interval: Number(writeInterval.value),
      accept_prerelease: acceptRc.value, position: props.position || [50, 10],
    }, { timeout: 60000 })
    if (stamp === generation && path === props.casePath) preview.value = data
  } catch (cause) { if (stamp === generation) error.value = systemError(cause) }
  finally { if (stamp === generation) busy.value = false }
}
function acceptOutcome(data) {
  outcome.value = data
  if (['applied', 'linked'].includes(data.status)) { forget(); emit('changed', data) }
}
async function applyPreview() {
  if (!preview.value || !validContext.value || !installedTarget.value || preview.value.request.runtime_id !== runtime.value || !confirmed.value || applying.value || pending.value) return
  const frozen = { case_path: props.casePath, request_id: preview.value.request.request_id, preview_hash: preview.value.preview_hash, confirm: true, application: target.value }
  pending.value = frozen; retain(frozen)
  const stamp = generation
  applying.value = true; error.value = ''
  try {
    const { application, ...body } = frozen
    const { data } = await axios.post('/api/systems/solver-apply', body, { timeout: 90000 })
    if (stamp === generation) acceptOutcome(data)
  } catch (cause) { if (stamp === generation) error.value = systemError(cause) + ' ' + uiText('project.solverCheckOriginal') }
  finally { if (stamp === generation) applying.value = false }
}
async function checkRequest() {
  if (!pending.value || applying.value) return
  const stamp = generation, frozen = { ...pending.value }
  busy.value = true; error.value = ''
  try {
    const { data } = await axios.get('/api/systems/solver-operation', { params: { case_path: frozen.case_path, request_id: frozen.request_id }, timeout: 30000 })
    if (stamp === generation && frozen.case_path === props.casePath) acceptOutcome(data)
  } catch (cause) { if (stamp === generation) error.value = systemError(cause) }
  finally { if (stamp === generation) busy.value = false }
}
async function linkExisting() {
  if (!selectedCase.value || !validContext.value || !installedTarget.value || busy.value || applying.value) return
  const stamp = generation; applying.value = true; error.value = ''
  try {
    const { data } = await axios.post('/api/systems/solver-link', { case_path: props.casePath, instance_id: props.instanceId,
      expected_revision: context.value.project_revision, input_revision: context.value.input_revision,
      target_case_path: selectedCase.value.case_path, target_revision: selectedCase.value.revision,
      application: target.value, runtime_id: runtime.value, position: props.position || [50, 10] })
    if (stamp === generation) acceptOutcome(data)
  } catch (cause) { if (stamp === generation) error.value = systemError(cause) }
  finally { if (stamp === generation) applying.value = false }
}
async function attachCreated() {
  const record = outcome.value
  if (record?.status !== 'created_unlinked' || applying.value || props.library.dirty.value || props.library.state.conflict) return
  const stamp = generation; applying.value = true; error.value = ''
  try {
    const { data: saved } = await axios.get('/api/systems/solver-options', { params: { case_path: props.casePath, instance_id: props.instanceId, runtime_id: record.request.runtime_id } })
    const { data: candidates } = await axios.get('/api/systems/solver-cases', { params: { case_path: props.casePath, application: record.request.application } })
    const created = candidates.cases.find(row => row.case_path === record.case_path)
    if (!created) throw new Error(uiText('project.solverTargetChanged'))
    if (stamp !== generation) return
    const { data } = await axios.post('/api/systems/solver-link', { case_path: props.casePath, instance_id: props.instanceId,
      expected_revision: saved.project_revision, input_revision: saved.input_revision, target_case_path: created.case_path,
      target_revision: created.revision, application: record.request.application, runtime_id: record.request.runtime_id, position: props.position || [50, 10] })
    if (stamp === generation) acceptOutcome(data)
  } catch (cause) { if (stamp === generation) error.value = systemError(cause) }
  finally { if (stamp === generation) applying.value = false }
}
function startAgain() { forget(); pending.value = null; outcome.value = null; preview.value = null; confirmed.value = false; void loadOptions() }
function openStage(stage) {
  const workspace = solverWorkspace(finalCase.value, stage)
  if (!workspace) return
  if (stage === 'Plan') window.open(planUrl(workspace.targetCasePath), '_blank', 'noopener')
  else emit('open-workspace', workspace)
}
function close() { if (!applying.value) emit('close') }
watch(() => [props.open, props.casePath, props.instanceId], async (current, old) => {
  generation++
  if (old?.[0] && (old[1] !== current[1] || old[2] !== current[2])) { dialog.value?.close(); emit('close'); return }
  if (!current[0]) { dialog.value?.close(); return }
  context.value = null; contextCase.value = ''; contextInstance.value = ''; runtimes.value = []; existing.value = []; existingPath.value = ''; acceptRc.value = false; runtime.value = ''; nameEdited.value = false; query.value = ''; target.value = ''; preview.value = null; outcome.value = null; confirmed.value = false; pending.value = null; applying.value = false; tab.value = 'create'
  retainedKey.value = storageKey()
  try { pending.value = JSON.parse(sessionStorage.getItem(retainedKey.value) || 'null') } catch {}
  await nextTick(); dialog.value?.showModal()
  await loadOptions(true)
  if (pending.value?.case_path === props.casePath) void checkRequest()
}, { immediate: true })
onBeforeUnmount(() => { generation++; dialog.value?.close() })
</script>

<template>
  <dialog ref="dialog" class="solver-system-dialog" :aria-label="uiText('project.solverManage')" @cancel.prevent="close" @close="close">
    <header><div class="flex items-center gap-1"><h2>{{ uiText('project.solverManage') }} · {{ application }}</h2><SectionHelp :label="uiText('project.solverManage')" :summary="uiText('project.solverRetainSource')" /></div><button autofocus type="button" :disabled="applying" :aria-label="uiText('common.close')" @click="close">×</button></header>
    <p v-if="error" role="alert" class="solver-error">{{ error }} <button v-if="!context && !pending" type="button" :disabled="busy || applying" @click="loadOptions()">{{ uiText('project.solverRetryEnvironment') }}</button></p>
    <p v-if="library?.dirty.value" role="status">{{ uiText('project.solverSaveProjectFirst') }} <button type="button" :disabled="busy || applying" @click="library.save().then(() => loadOptions())">{{ uiText('project.saveSystems') }}</button></p>
    <p v-if="context && library?.state.revision !== context.project_revision" role="status">{{ uiText('project.solverRefreshProject') }}</p>
    <section v-if="finalCase" class="solver-bound" :aria-label="uiText('project.solverBoundCase')">
      <strong>{{ finalCase.case_path }}</strong>
      <nav><button v-for="stageName in solverStages" :key="stageName" type="button" @click="openStage(stageName)">{{ labelById('project','cell_'+stageName,stageName) }}</button></nav>
    </section>
    <section v-if="pending" class="solver-operation" role="status">
      <p>{{ uiText('project.solverOriginalRequest') }}: <code>{{ pending.request_id }}</code></p>
      <p v-if="outcome">{{ outcome.status }} <span v-if="outcome.error">— {{ outcome.error }}</span></p>
      <button type="button" :disabled="busy || applying" @click="checkRequest">{{ uiText('project.solverCheckRequest') }}</button>
      <p v-if="outcome?.status==='created_unlinked'">{{ uiText('project.solverCreatedUnlinked') }} {{ outcome.case_path }}</p>
      <button v-if="outcome?.status==='created_unlinked'" type="button" :disabled="busy || applying || library?.dirty.value || library?.state.conflict" @click="attachCreated">{{ uiText('project.solverAttachCreated') }}</button>
      <button v-if="['failed','previewed'].includes(outcome?.status)" type="button" :disabled="busy || applying" @click="startAgain">{{ uiText('project.solverNewPreview') }}</button>
    </section>
    <template v-if="!pending && !outcome">
      <div class="solver-target-controls">
        <label>{{ uiText('project.solverRuntime') }}<select v-model="runtime" :disabled="busy || applying" @change="loadOptions()"><option v-for="row in runtimes" :key="row.id" :value="row.id">{{ row.version }} · {{ row.id }}{{ row.release_channel==='prerelease'?' · RC':'' }}</option></select></label>
        <label>{{ uiText('project.solverSearch') }}<input v-model="query" type="search" :disabled="busy" /></label>
        <label>{{ uiText('project.solverTarget') }}<select :value="target" :disabled="busy || applying" @change="choose($event.target.value)"><option v-for="row in programs" :key="row.application" :value="row.application">{{ row.application }}</option></select></label>
      </div>
      <label v-if="context?.runtime?.release_channel==='prerelease'" class="solver-check"><input v-model="acceptRc" type="checkbox" :disabled="busy || applying" @change="invalidate" />{{ uiText('project.solverAcceptRc') }}</label>
      <p v-if="context">{{ uiText('project.solverSource') }}: {{ context.source_application }} · {{ context.source_version }}<br><code>{{ context.source_case_path }}</code></p>
      <nav class="solver-mode-tabs"><button type="button" :disabled="busy || applying" :aria-pressed="tab==='create'" @click="tab='create'">{{ uiText('project.solverNewCase') }}</button><button type="button" :disabled="busy || applying" :aria-pressed="tab==='link'" @click="tab='link';loadCases()">{{ uiText('project.solverExistingCase') }}</button></nav>
      <template v-if="tab==='create'">
        <label>{{ uiText('project.solverCaseName') }}<input v-model="name" :disabled="busy || applying" @input="nameEdited=true;invalidate()" /></label>
        <fieldset :disabled="busy || applying" @input="invalidate" @change="invalidate">
          <legend>{{ uiText('project.solverTimeControls') }}</legend>
          <label>{{ uiText('project.solverTimeMode') }}<select v-model="timeMode"><option value="time">{{ uiText('project.solverTransient') }}</option><option value="iteration">{{ uiText('project.solverSteady') }}</option></select></label>
          <label>{{ uiText(timeMode==='iteration'?'project.solverIterations':'project.solverEndTime') }}<input v-model.number="endTime" type="number" min="0" step="any" /></label>
          <label>{{ uiText('project.solverDeltaT') }}<input v-model.number="deltaT" type="number" min="0" step="any" /></label>
          <label>{{ uiText('project.solverWriteInterval') }}<input v-model.number="writeInterval" type="number" min="0" step="any" /></label>
        </fieldset>
        <button type="button" :disabled="!validContext || busy || applying || !installedTarget" @click="makePreview">{{ busy ? uiText('common.loading') : uiText('project.solverPreview') }}</button>
      </template>
      <template v-else>
        <label>{{ uiText('project.solverExistingCase') }}<select v-model="existingPath" :disabled="busy || applying"><option value="">{{ uiText('project.solverSelectCase') }}</option><option v-for="row in existing" :key="row.case_path" :value="row.case_path">{{ row.name }} · {{ row.version }}</option></select></label>
        <button type="button" :disabled="!validContext || !installedTarget || !selectedCase || busy || applying || selectedCase.version!==context?.runtime?.version" @click="linkExisting">{{ uiText('project.solverLinkCase') }}</button>
      </template>
      <section v-if="preview" class="solver-preview" :aria-label="uiText('project.solverPreview')">
        <h3>{{ preview.source_application }} → {{ preview.request.application }} · {{ preview.target_version }}</h3>
        <p><code>{{ preview.destination }}</code></p><p>{{ preview.plan.recipe }} · {{ uiText('project.solverCopySize', { files: preview.plan.copy_files, size: (preview.plan.copy_bytes/1024/1024).toFixed(1) }) }}</p>
        <p v-for="reason in preview.plan.reasons" :key="reason">{{ reason }}</p>
        <div class="solver-preview-columns"><section v-for="[key,label] in [['retained','solverRetained'],['rebuilt','solverRebuilt'],['excluded','solverExcluded'],['required_review','solverReviewItems']]" :key="key"><h4>{{ uiText('project.'+label) }}</h4><ul><li v-for="item in preview.plan[key]" :key="item">{{ item }}</li></ul></section></div>
        <details><summary>{{ uiText('project.solverDictionaryChanges') }}</summary><section v-for="file in preview.plan.changes" :key="file.path"><strong>{{ file.path }}</strong><pre>{{ file.after }}</pre></section></details>
        <label class="solver-check"><input v-model="confirmed" type="checkbox" />{{ uiText('project.solverConfirmIndependent') }}</label>
        <button type="button" :disabled="!validContext || !installedTarget || busy || !confirmed || applying" @click="applyPreview">{{ uiText('project.solverApply') }}</button>
      </section>
    </template>
    <footer><span v-if="applying" role="status">{{ uiText('project.solverApplying') }}</span><button type="button" :disabled="applying" @click="close">{{ uiText('common.close') }}</button></footer>
  </dialog>
</template>

<style scoped>
.solver-system-dialog{width:min(900px,95vw);max-height:92vh;overflow:auto;border:1px solid #cbd5e1;border-radius:8px;padding:20px;color:#334155;font:13px/1.5 system-ui;background:white}.solver-system-dialog::backdrop{background:#0f172a66}header,footer{display:flex;align-items:center;justify-content:space-between;gap:12px}h2{font-size:18px;font-weight:600}h3{font-size:15px;font-weight:600}h4{font-weight:600}p{margin:10px 0;overflow-wrap:anywhere}button,select,input{font:inherit}button{border:1px solid #cbd5e1;border-radius:4px;padding:6px 10px;background:white;cursor:pointer}button:disabled{opacity:.5;cursor:default}button:focus-visible,input:focus-visible,select:focus-visible{outline:2px solid #2563eb;outline-offset:2px}label{display:flex;flex-direction:column;gap:5px;margin:9px 0;min-width:0}input,select{border:1px solid #cbd5e1;border-radius:4px;padding:6px;min-width:0;width:100%}.solver-target-controls{display:grid;grid-template-columns:1fr 1fr 1fr;gap:10px}.solver-check{flex-direction:row;align-items:flex-start;gap:8px}.solver-check input{width:auto;margin-top:4px}fieldset{display:flex;flex-wrap:wrap;gap:12px;border:1px solid #e2e8f0;padding:10px;margin:12px 0}fieldset label{flex:1;min-width:130px}.solver-preview,.solver-bound,.solver-operation{padding:12px;border:1px solid #dbe3ed;border-radius:5px;margin:14px 0}.solver-preview-columns{display:grid;grid-template-columns:1fr 1fr;gap:14px}.solver-preview li{margin:6px 0 6px 18px;list-style:disc}.solver-bound nav,.solver-mode-tabs{display:flex;gap:7px;flex-wrap:wrap;margin-top:10px}.solver-mode-tabs [aria-pressed=true]{background:#eff6ff;border-color:#2563eb}pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#f8fafc;padding:10px;font:12px/1.5 monospace}.solver-error{background:#fff1f2;color:#9f1239;padding:10px}footer{justify-content:flex-end;margin-top:18px}code,strong{overflow-wrap:anywhere}@media(max-width:620px){.solver-target-controls,.solver-preview-columns{grid-template-columns:1fr}.solver-system-dialog{padding:12px}}
</style>
