<script setup>
import { uiText } from '../i18n/index.js'
import SectionHelp from './SectionHelp.vue'
import { computed, nextTick, onUnmounted, ref, watch } from 'vue'
import { emptyPlan, planFields, simulationPlanClient } from '../lib/simulationPlan.js'
import { caseGuideUrl } from '../utils/caseGuide.js'
import ProjectDiagrams from './ProjectDiagrams.vue'
import PlanChangePanel from './PlanChangePanel.vue'

const props = defineProps({ casePath: { type: String, default: '' }, open: Boolean, saved: {type:Object,default:null}, createReviewRequest:{type:Function,default:null} })
const emit = defineEmits(['close', 'state'])
const dialog = ref(null), form = ref(emptyPlan()), saved = ref(null)
const showChanges = ref(false)
const loading = ref(false), saving = ref(false), error = ref(''), recoveryWarning = ref(''), conflict = ref(false), confirmReload = ref(false)
const referenceCases = ref([]), referenceError = ref(''), draftBaseRevision = ref('')
let generation = 0, loadedCasePath = ''
const dirty = computed(() => Boolean(saved.value) && JSON.stringify(form.value) !== JSON.stringify(saved.value.document))
const draftKey = path => `ofw:simulation-plan:v1:${encodeURIComponent(path)}`
const copy = value => JSON.parse(JSON.stringify(value))
const errorText = failure => typeof failure.response?.data?.detail === 'string' ? failure.response.data.detail
  : failure.response?.status === 422 ? 'Review the reference titles, URLs, Case UUIDs and document length.'
    : failure.message || 'Simulation Plan could not be loaded or saved.'

function publishState() {
  emit('state', { ...saved.value, casePath: loadedCasePath, dirty: dirty.value, conflict: conflict.value, error: error.value })
}
function retainDraft() {
  if (loading.value || !saved.value || loadedCasePath !== props.casePath) return
  try {
    if (dirty.value) sessionStorage.setItem(draftKey(loadedCasePath), JSON.stringify({ revision: saved.value.revision, document: form.value }))
    else sessionStorage.removeItem(draftKey(loadedCasePath))
    recoveryWarning.value = ''
  } catch { recoveryWarning.value = 'Local recovery is unavailable. Export this draft before leaving the page.' }
  publishState()
}
watch(form, retainDraft, { deep: true, flush: 'sync' })

async function load(discard = false) {
  const token = ++generation, path = props.casePath
  loading.value = true; saving.value = false; error.value = ''; conflict.value = false; confirmReload.value = false
  loadedCasePath = ''; saved.value = null; form.value = emptyPlan()
  if (!path) { loading.value = false; publishState(); return }
  try {
    const { data } = await simulationPlanClient.read(path)
    if (token !== generation || path !== props.casePath) return
    saved.value = data; loadedCasePath = path; draftBaseRevision.value = data.revision; form.value = copy(data.document)
    try {
      const retained = discard ? null : JSON.parse(sessionStorage.getItem(draftKey(path)) || 'null')
      if (retained?.document) {
        draftBaseRevision.value = retained.revision
        form.value = retained.document
        if (retained.revision !== data.revision) {
          conflict.value = true
          error.value = 'The saved plan changed while this local draft was retained. Export the draft or load the saved version before editing again.'
        }
      }
      if (discard) sessionStorage.removeItem(draftKey(path))
    } catch { recoveryWarning.value = 'Local recovery could not be read. The saved plan is available.' }
  } catch (failure) {
    if (token === generation) { loadedCasePath = path; error.value = errorText(failure) }
  } finally {
    if (token === generation) { loading.value = false; publishState() }
  }
}
watch(() => props.casePath, () => { void load() }, { immediate: true })
watch(() => props.open, async open => {
  if (!open) showChanges.value = false
  await nextTick()
  if (open && !dialog.value?.open) dialog.value?.showModal()
  else if (!open && dialog.value?.open) dialog.value.close()
  if (open) {
    try { referenceCases.value = (await simulationPlanClient.cases()).data.cases; referenceError.value = '' }
    catch { referenceError.value = 'Workspace references could not be listed. Existing references are retained; you can still add a source URL.' }
  }
})
onUnmounted(() => { generation++ })

async function save() {
  if (!dirty.value || loading.value || saving.value || conflict.value) return
  const token = generation, path = loadedCasePath, document = copy(form.value)
  saving.value = true; error.value = ''
  try {
    const { data } = await simulationPlanClient.save(path, saved.value.revision, document)
    if (token !== generation || path !== props.casePath) return
    saved.value = data; draftBaseRevision.value = data.revision; retainDraft()
  } catch (failure) {
    if (token === generation) {
      conflict.value = failure.response?.status === 409
      error.value = errorText(failure); publishState()
    }
  } finally { if (token === generation) saving.value = false }
}
function addReference() {
  form.value.references.push({ title: '', kind: 'case', url: '', case_id: '', version: '', relevance: '', differences: '' })
}
function addMarker() {
  form.value.schematic ||= { caption: '', markers: [] }
  form.value.schematic.markers.push({ id: 'marker_'+crypto.randomUUID().slice(0, 8), label: '', role: 'inlet',
    target_body: '', region: '', patch: '', position_m: null, direction: null, condition: '', note: '' })
}
function exportDraft() {
  const url = URL.createObjectURL(new Blob([JSON.stringify({ case_path: loadedCasePath, base_revision: draftBaseRevision.value, document: form.value }, null, 2)], { type: 'application/json' }))
  const link = document.createElement('a'); link.href = url; link.download = 'simulation-plan-draft.json'; link.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}
</script>

<template>
  <Teleport to="body">
    <dialog ref="dialog" class="plan-dialog" aria-labelledby="simulation-plan-heading" @cancel.prevent="emit('close')">
      <form class="plan-form" @submit.prevent="save">
        <header class="plan-header"><div><div class="flex items-center gap-1"><h2 id="simulation-plan-heading">Edit Simulation Plan</h2><SectionHelp :label="uiText('project.plan')" :summary="uiText('project.helpPlan')" :details="[uiText('project.helpPlanDetail')]" /></div><p>{{ casePath.split('/').filter(Boolean).at(-1) }}</p></div>
          <div class="flex flex-wrap justify-end gap-2"><button v-if="casePath" type="button" class="plan-button" :aria-pressed="showChanges" @click="showChanges = !showChanges">{{ uiText('project.planChanges') }}</button><button autofocus type="button" class="plan-button" @click="emit('close')">Close</button></div>
        </header>
        <div class="plan-body">
          <p v-if="loading" role="status">Loading saved plan…</p>
          <p v-if="error" role="alert" class="plan-error">{{ error }}</p>
          <p v-if="recoveryWarning" role="status" class="plan-error">{{ recoveryWarning }}</p>
          <p v-if="saved?.status === 'invalid'" role="status">{{ saved.detail }}</p>
          <PlanChangePanel v-if="showChanges && casePath" :case-path="casePath" :blocked="dirty || conflict || saving || loading" @published="load()" />
          <ProjectDiagrams v-show="!showChanges" :case-path="casePath" :active="open && !showChanges" :context-revision="saved?.revision || ''" :saved="props.saved" :create-request="createReviewRequest" />
          <fieldset v-show="!showChanges" :disabled="loading || saving || !saved || conflict">
            <label>Study title<input v-model="form.title" maxlength="160" placeholder="A concise project title" /></label>
            <label>Summary<textarea v-model="form.summary" rows="2" maxlength="1200" placeholder="The study in one or two sentences" /></label>
            <section aria-label="Configuration sketch markers" class="plan-references">
              <h3>Configuration sketch</h3>
              <SectionHelp :label="uiText('project.helpPlanMarkersTitle')" :summary="uiText('project.helpPlanMarkers')" :details="[uiText('project.helpPlanMarkersDetail'),uiText('project.helpPlanDetail')]" />
              <a :href="caseGuideUrl(casePath)+'#schematic'" target="_blank" rel="noopener">Open saved configuration sketch</a>
              <label v-if="form.schematic">Sketch caption<textarea v-model="form.schematic.caption" rows="2" maxlength="1200" /></label>
              <article v-for="(marker, index) in form.schematic?.markers || []" :key="marker.id" class="plan-reference">
                <div class="plan-reference-heading"><strong>Marker {{ index+1 }}</strong><button type="button" class="plan-button" @click="form.schematic.markers.splice(index, 1)">Remove marker {{ index+1 }}</button></div>
                <label>Marker {{ index+1 }} label<input v-model="marker.label" maxlength="160" required /></label>
                <label>Marker {{ index+1 }} role<select v-model="marker.role"><option v-for="role in ['inlet','outlet','wall','symmetry','interface','heat_source','other']" :key="role">{{ role }}</option></select></label>
                <label>Marker {{ index+1 }} target body ID<input v-model="marker.target_body" maxlength="160" placeholder="Exact saved body ID, or leave unlocated" /></label>
                <label>Marker {{ index+1 }} native patch<input v-model="marker.patch" maxlength="160" placeholder="Leave empty until mapped" /></label>
                <label>Marker {{ index+1 }} region<input v-model="marker.region" maxlength="80" placeholder="Empty means default region" /></label>
                <label>Marker {{ index+1 }} condition<input v-model="marker.condition" maxlength="1000" placeholder="e.g. intended supply: 291.15 K, 2 m/s" /></label>
                <label><span><input type="checkbox" :checked="Boolean(marker.position_m)" @change="marker.position_m = $event.target.checked ? [0,0,0] : null" /> Place by coordinates (m)</span></label>
                <div v-if="marker.position_m" class="plan-vector"><label v-for="(axis, i) in ['X','Y','Z']" :key="axis">{{ axis }}<input v-model.number="marker.position_m[i]" type="number" step="any" :aria-label="`Marker ${index+1} position ${axis}`" required /></label></div>
                <label><span><input type="checkbox" :checked="Boolean(marker.direction)" @change="marker.direction = $event.target.checked ? [1,0,0] : null" /> Declare flow direction</span></label>
                <div v-if="marker.direction" class="plan-vector"><label v-for="(axis, i) in ['X','Y','Z']" :key="axis">{{ axis }}<input v-model.number="marker.direction[i]" type="number" step="any" :aria-label="`Marker ${index+1} direction ${axis}`" required /></label></div>
                <label>Marker {{ index+1 }} basis / notes<textarea v-model="marker.note" rows="2" maxlength="2000" /></label>
              </article>
              <button type="button" class="plan-button" :disabled="(form.schematic?.markers.length || 0) >= 40" @click="addMarker">Add boundary marker</button>
            </section>
            <label v-for="[key, label] in planFields" :key="key">{{ label }}<textarea v-model="form[key]" :aria-label="label" rows="5" maxlength="16000" /></label>
            <section class="plan-references"><h3>Reference Cases & sources</h3>
              <SectionHelp :label="uiText('project.helpPlanReferencesTitle')" :summary="uiText('project.helpPlanReferences')" />
              <p v-if="referenceError" role="status">{{ referenceError }}</p>
              <article v-for="(reference, index) in form.references" :key="index" class="plan-reference">
                <div class="plan-reference-heading"><strong>Reference {{ index + 1 }}</strong><button type="button" class="plan-button" @click="form.references.splice(index, 1)">Remove reference {{ index + 1 }}</button></div>
                <label>Reference {{ index + 1 }} title<input v-model="reference.title" required maxlength="200" /></label>
                <label>Reference {{ index + 1 }} kind<select v-model="reference.kind"><option value="case">Case</option><option value="tutorial">Tutorial</option><option value="paper">Paper</option><option value="other">Other</option></select></label>
                <label>Reference {{ index + 1 }} URL<input v-model="reference.url" type="url" maxlength="2000" placeholder="https://…" /></label>
                <label>Reference {{ index + 1 }} workspace Case<select v-model="reference.case_id"><option value="">No workspace Case selected</option><option v-for="choice in referenceCases" :key="choice.case_id" :value="choice.case_id">{{ choice.name }}</option><option v-if="reference.case_id && !referenceCases.some(choice => choice.case_id === reference.case_id)" :value="reference.case_id">Referenced Case unavailable</option></select></label>
                <label>Reference {{ index + 1 }} version<input v-model="reference.version" maxlength="300" placeholder="Release, revision or source commit" /></label>
                <label>Reference {{ index + 1 }} relevance<textarea v-model="reference.relevance" rows="2" maxlength="3000" /></label>
                <label>Reference {{ index + 1 }} differences<textarea v-model="reference.differences" rows="2" maxlength="3000" /></label>
              </article>
              <button type="button" class="plan-button" :disabled="form.references.length >= 30" @click="addReference">Add reference</button>
            </section>
          </fieldset>
        </div>
        <footer class="plan-footer">
          <span role="status">{{ saving ? 'Saving…' : dirty ? 'Unsaved plan draft retained in this tab' : saved ? saved.status === 'empty' ? 'No plan written' : 'Saved plan' : 'Plan unavailable' }}</span>
          <a v-if="casePath" :href="caseGuideUrl(casePath)" target="_blank" rel="noopener">Open saved HTML</a>
          <button type="button" class="plan-button" :disabled="!saved" @click="exportDraft">Export draft</button>
          <button v-if="!confirmReload" type="button" class="plan-button" :disabled="loading || saving" @click="dirty ? confirmReload = true : load()">Load saved version</button>
          <template v-else><button type="button" class="plan-button" @click="confirmReload = false">Keep draft</button><button type="button" class="plan-button" @click="load(true)">Discard local draft and reload</button></template>
          <button type="submit" class="plan-button plan-primary" :disabled="!dirty || loading || saving || conflict">Save plan</button>
        </footer>
      </form>
    </dialog>
  </Teleport>
</template>

<style scoped>
.plan-vector{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:10px}.plan-body input[type=checkbox]{width:auto;margin-right:6px}.plan-body a{color:#275dc4}
.plan-dialog{width:min(900px,calc(100vw - 32px));max-height:90dvh;padding:0;border:1px solid #d2dce8;border-radius:8px;color:#243247;box-shadow:0 18px 70px #15243b40;font-size:13px}.plan-dialog::backdrop{background:#18283d66}.plan-form{display:flex;flex-direction:column;max-height:90dvh}.plan-header,.plan-footer{display:flex;align-items:center;gap:10px;padding:14px 20px;background:#f7f9fc;flex-shrink:0}.plan-header{justify-content:space-between;border-bottom:1px solid #dce3eb}.plan-header h2{font-size:18px;font-weight:600}.plan-header p{font-size:11px;color:#64748b;overflow-wrap:anywhere}.plan-body{overflow:auto;padding:18px 22px}.plan-body label{display:flex;flex-direction:column;gap:5px;margin:16px 0;font-weight:600}.plan-body input,.plan-body textarea,.plan-body select{border:1px solid #cbd5e1;border-radius:4px;padding:8px 10px;font-size:14px;font-weight:400;background:white;width:100%}.plan-body textarea{resize:vertical;line-height:1.65}.plan-note,.plan-hint{font-size:12px;color:#64748b;font-weight:400}.plan-note{padding:10px;background:#f2f6fc}.plan-error{color:#9f3434;background:#fff0ed;padding:10px;white-space:pre-wrap}.plan-references{border-top:1px solid #dce3eb;padding-top:18px}.plan-references h3{font-weight:600;font-size:15px}.plan-reference{border:1px solid #dce3eb;border-radius:5px;padding:12px;margin:14px 0}.plan-reference-heading{display:flex;justify-content:space-between;align-items:center;gap:8px}.plan-button{border:1px solid #c7d3e3;border-radius:4px;padding:6px 10px;background:white;font-size:12px;white-space:nowrap}.plan-button:disabled{opacity:.45}.plan-primary{background:#275dc4;color:white;border-color:#275dc4}.plan-footer{flex-wrap:wrap;border-top:1px solid #dce3eb}.plan-footer span{margin-right:auto;font-size:11px;color:#64748b}.plan-footer a{font-size:12px;color:#275dc4}fieldset{min-width:0}@media(max-width:600px){.plan-body{padding:12px}.plan-header,.plan-footer{padding:12px}.plan-footer span{width:100%}}
</style>
