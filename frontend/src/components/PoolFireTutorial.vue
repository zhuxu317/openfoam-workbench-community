<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import axios from 'axios'
import { ArrowRight, BookOpen, Check, ChevronDown, ChevronUp, FolderOpen, MessageSquare, MoreHorizontal, Plus, ScanLine, X } from '@lucide/vue'
import poolFireCover from '../assets/template-covers/pool-fire.svg'
import { poolFireTutorial as lesson, tutorialCaseIssue, tutorialPrompt } from '../utils/poolFireTutorial'

const props = defineProps({
  workflow: { type: Object, required: true },
  busy: { type: Boolean, default: false },
})
const emit = defineEmits(['open-case', 'focus-step', 'annotate', 'draft-request'])
const casePath = computed(() => props.workflow.geometry?.case_path || '')
const isPractice = computed(() => props.workflow.geometry?.params?.learning_lesson?.id === lesson.id)
const progress = ref(null)
const cases = ref([])
const available = ref(false)
const catalogLoaded = ref(false)
const cardRoot = ref(null)
const menuOpen = ref(false)
const createDialog = ref(null)
const caseNameInput = ref(null)
const caseName = ref('')
const suggestedName = ref('')
let nameEdited = false
const pending = ref('')
const error = ref('')
const notice = ref('')
const collapsed = ref(false)
const reviewed = ref(false)
const step = computed(() => lesson.walkthrough[progress.value?.index ?? 0])
const issue = computed(() => casePath.value ? tutorialCaseIssue(props.workflow) : '')
const locked = computed(() => props.busy || Boolean(pending.value) || Boolean(issue.value))
let generation = 0
let polling = false
const message = error => {
  const detail = error.response?.data?.detail
  return typeof detail === 'string' ? detail : detail?.message || detail?.msg || error.message || 'Request failed.'
}

async function refresh() {
  if (polling) return
  const scope = generation, path = casePath.value
  polling = true
  try {
    const { data } = path
      ? await axios.get('/api/case/practice/status', { params: { case_path: path }, timeout: 10000 })
      : await axios.get('/api/case/practice', { timeout: 10000 })
    if (scope !== generation) return
    if (path) progress.value = data
    else {
      cases.value = data.cases
      available.value = data.source_available
      catalogLoaded.value = true
      notice.value = data.issue || ''
      suggestedName.value = data.suggested_case_name || ''
      if (!nameEdited) caseName.value = suggestedName.value
    }
  } catch (e) {
    if (scope === generation) error.value = message(e)
  } finally { polling = false }
}
watch(casePath, () => {
  generation++
  progress.value = null
  error.value = notice.value = ''
  reviewed.value = false
  collapsed.value = false
  void refresh()
}, { immediate: true })
watch(() => progress.value?.index, () => { reviewed.value = false })
const timer = setInterval(() => {
  if (!pending.value && (isPractice.value || !casePath.value)) void refresh()
}, 5000)
function closeMenuOutside(event) {
  if (!cardRoot.value?.contains(event.target)) menuOpen.value = false
}
function closeMenuOnEscape(event) {
  if (event.key === 'Escape') menuOpen.value = false
}
onMounted(() => {
  window.addEventListener('pointerdown', closeMenuOutside)
  window.addEventListener('keydown', closeMenuOnEscape)
})
onBeforeUnmount(() => {
  generation++; clearInterval(timer)
  window.removeEventListener('pointerdown', closeMenuOutside)
  window.removeEventListener('keydown', closeMenuOnEscape)
})

function enterPractice() {
  if (locked.value || !catalogLoaded.value) return
  if (cases.value.length) void resume(cases.value[0].case_path)
  else void createCase()
}
async function showCreateDialog() {
  menuOpen.value = false
  error.value = ''
  nameEdited = false
  caseName.value = suggestedName.value
  createDialog.value?.showModal()
  await nextTick()
  caseNameInput.value?.focus()
  void refresh()
}

async function openCase(path) {
  return new Promise((resolve, reject) => emit('open-case', { casePath: path, resolve, reject }))
}
async function createCase() {
  if (locked.value || !available.value || !caseName.value.trim()) return
  pending.value = 'Creating an independent practice Case…'
  error.value = ''
  let path = ''
  try {
    const { data } = await axios.post('/api/case/practice/create', { case_name: caseName.value.trim() })
    path = data.case_path
    cases.value.push({ case_path: path, case_name: data.case_name })
    pending.value = 'Preparing the starting mesh for annotation. No solver is running…'
    await axios.post('/api/blockmesh/generate', { case_path: path, confirm: true }, { timeout: 600000 })
    createDialog.value?.close()
    nameEdited = false
    await openCase(path)
  } catch (e) {
    error.value = (path ? 'The new Case is preserved; open it from Tutorial options to inspect/retry its starting mesh. ' : '') + message(e)
    const detail = e.response?.data?.detail
    if (!path && e.response?.status === 409 && detail?.stage === 'practice-name-conflict') {
      nameEdited = true
      caseName.value = detail.suggested_case_name
      createDialog.value?.showModal()
    }
  } finally { pending.value = '' }
  if (createDialog.value?.open) {
    await nextTick()
    caseNameInput.value?.focus()
  }
}
async function resume(path) {
  if (locked.value) return
  menuOpen.value = false
  pending.value = 'Opening practice Case…'
  try { await openCase(path) } catch (e) { error.value = message(e) }
  finally { pending.value = '' }
}
function focus() {
  reviewed.value = true
  emit('focus-step', { node: step.value.node, section: step.value.section, casePath: casePath.value })
}
function perform() {
  if (locked.value) return
  focus()
  const path = casePath.value
  if (step.value.interaction === 'annotation') {
    emit('annotate', { casePath: path, tool: step.value.tool, text: tutorialPrompt(step.value.prompt_step) })
  } else if (step.value.interaction === 'draft') {
    emit('draft-request', { casePath: path, text: tutorialPrompt(step.value.prompt_step), done: accepted => {
      if (casePath.value !== path) return
      notice.value = accepted ? 'Request ready. Review it in your current Codex chat.' : ''
      error.value = accepted ? '' : 'The request could not be prepared for this Case. Select the current step and retry.'
    } })
  }
}
async function advance() {
  if (locked.value) return
  const path = casePath.value, scope = generation
  pending.value = 'Checking saved Case…'
  error.value = notice.value = ''
  try {
    const { data } = await axios.post('/api/case/practice/advance', { case_path: path, expected_step: step.value.id })
    if (scope !== generation) return
    progress.value = data
    reviewed.value = false
    if (!data.finished) emit('focus-step', { node: lesson.walkthrough[data.index].node, section: lesson.walkthrough[data.index].section, casePath: path })
  } catch (e) { if (scope === generation) error.value = message(e) }
  finally { pending.value = '' }
}
</script>

<template>
  <section v-if="!casePath || isPractice" class="practice" :class="{ home: !casePath }" data-testid="pool-fire-tutorial">
    <template v-if="!casePath">
      <header class="tutorial-heading">
        <h3 class="tutorial-title">Tutorial</h3>
        <button type="button" class="icon" aria-label="New practice" title="New practice"
                :disabled="locked || !catalogLoaded || !available" @click="showCreateDialog"><Plus :size="16" /></button>
      </header>
      <div class="tutorial-grid">
        <article ref="cardRoot" class="tutorial-card" data-testid="pool-fire-tutorial-card">
          <button type="button" class="tutorial-open" aria-label="Open Pool fire 2D tutorial"
                  title="Pool fire 2D: roof and temperature probes. Stock OpenFOAM v2206 · fireFoam."
                  :disabled="locked || !catalogLoaded || (!cases.length && !available)" @click="enterPractice">
            <img :src="poolFireCover" width="180" height="180" class="tutorial-cover"
                 alt="Pool fire schematic with a roof and three probes" />
            <span class="tutorial-description">
              <strong>Pool fire 2D</strong>
              <span v-if="pending" class="card-pending">{{ pending }}</span>
            </span>
          </button>
          <button type="button" class="tutorial-more" aria-label="Tutorial options" title="Tutorial options"
                  :disabled="!!pending" :aria-expanded="menuOpen" aria-controls="pool-tutorial-options" @click="menuOpen = !menuOpen">
            <MoreHorizontal :size="16" />
          </button>
          <div v-if="menuOpen" id="pool-tutorial-options" class="tutorial-menu">
            <button type="button" :disabled="locked || !available" @click="showCreateDialog"><Plus :size="14" /> New practice…</button>
            <button v-for="item in cases" :key="item.case_path" type="button" :disabled="locked" @click="resume(item.case_path)"><FolderOpen :size="14" /> {{ item.case_name }}</button>
          </div>
        </article>
      </div>
      <dialog ref="createDialog" class="create-dialog" aria-labelledby="practice-dialog-title" @cancel="pending && $event.preventDefault()">
        <form @submit.prevent="createCase">
          <header><h3 id="practice-dialog-title">New practice</h3><button type="button" class="icon" aria-label="Close new practice" :disabled="!!pending" @click="createDialog.close()"><X :size="16" /></button></header>
          <label>Case name<input ref="caseNameInput" v-model="caseName" aria-label="Practice Case name" :disabled="!!pending" maxlength="80" required @input="nameEdited = true" /></label>
          <p v-if="error" class="warning" role="alert">{{ error }}</p>
          <p v-if="pending" class="notice" role="status">{{ pending }}</p>
          <footer><button type="button" :disabled="!!pending" @click="createDialog.close()">Cancel</button><button type="submit" class="primary" :disabled="locked || !available || !caseName.trim()"><Plus :size="14" /> Create practice</button></footer>
        </form>
      </dialog>
    </template>
    <template v-else>
      <header>
        <BookOpen :size="17" />
        <div class="heading"><strong>{{ progress?.finished ? 'Practice tasks completed' : step.title }}</strong>
          <small>{{ progress?.finished ? lesson.qualification : (progress?.index ?? 0) + 1 + ' / ' + lesson.walkthrough.length + ' · ' + step.panel }}</small></div>
        <button type="button" class="icon" :aria-expanded="!collapsed" :title="collapsed ? 'Expand practice step' : 'Collapse practice step'" @click="collapsed = !collapsed"><ChevronDown v-if="collapsed" :size="16" /><ChevronUp v-else :size="16" /></button>
      </header>
      <div v-if="!collapsed && progress && !progress.finished">
        <p class="tip">{{ step.tip }}</p>
        <div class="step-actions">
          <button type="button" class="primary" :disabled="locked" @click="perform">
            <ScanLine v-if="step.interaction === 'annotation'" :size="15" />
            <MessageSquare v-else-if="step.interaction === 'draft'" :size="15" />
            <FolderOpen v-else :size="15" />
            {{ step.interaction === 'annotation' ? 'Screenshot + AI' : step.interaction === 'draft' ? 'Prepare AI request' : 'Open ' + step.panel }}
          </button>
          <button v-if="step.interaction !== 'review'" type="button" :disabled="locked" @click="focus"><FolderOpen :size="14" /> {{ step.panel }}</button>
          <button type="button" :disabled="locked || (step.gate === 'review' && !reviewed)" @click="advance">{{ step.gate === 'review' ? 'Reviewed, continue' : 'Check & continue' }}<ArrowRight :size="15" /></button>
          <span v-if="step.gate !== 'review' && progress.checks[step.gate]?.passed" class="observed"><Check :size="14" /> Saved evidence found</span>
        </div>
      </div>
      <p v-else-if="!progress" class="tip">Loading saved practice progress…</p>
    </template>
    <p v-if="issue" class="warning" role="alert">{{ issue }}</p>
    <p v-if="pending || notice" class="notice" role="status">{{ pending || notice }}</p>
    <p v-if="error" class="warning" role="alert">{{ error }} <button type="button" :disabled="!!pending" @click="error = ''; refresh()">Refresh</button></p>
  </section>
</template>

<style scoped>
.practice { flex: none; min-width: 0; max-height: 42%; overflow-y: auto; padding: 10px 14px; background: #fff; border-block: 1px solid #dbe2e8; color: #334155; letter-spacing: 0; }
.practice.home { max-height: none; padding: 0; overflow: visible; border: 0; background: transparent; }
.tutorial-heading { margin-bottom: 8px; }
.tutorial-title { margin: 0; font-size: 14px; color: #475569; }
.tutorial-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(0, min(100%, 180px))); gap: 12px; }
.tutorial-card { position: relative; min-width: 0; border: 1px solid #e2e8f0; border-radius: 8px; background: white; transition: border-color .15s, box-shadow .15s; }
.tutorial-card:hover { border-color: #3b82f6; box-shadow: 0 4px 6px -1px #0000001a; }
.tutorial-open { display: flex; flex-direction: column; align-items: stretch; width: 100%; padding: 0; border: 0; border-radius: 7px; gap: 0; overflow: hidden; }
.tutorial-cover { flex: none; width: 100%; height: auto; aspect-ratio: 1; object-fit: cover; background: #f3f4f6; transition: transform .15s; }
.tutorial-description { width: 100%; height: 80px; min-width: 0; padding: 10px; border-top: 1px solid #e2e8f0; text-align: left; }
.tutorial-description strong { font-size: 14px; font-weight: 500; line-height: 20px; color: #0f172a; }
.card-pending { display: block; margin-top: 8px; font-size: 11px; color: #1d4ed8; }
.tutorial-more { position: absolute; top: 6px; right: 6px; min-height: 22px; width: 22px; padding: 2px; border: 0; background: #fffffff0; }
.tutorial-menu { position: absolute; z-index: 20; right: 3px; top: 32px; width: min(280px, 100%); padding: 4px; border: 1px solid #cbd5e1; border-radius: 4px; background: white; box-shadow: 0 8px 16px #0000001a; }
.tutorial-menu button { width: 100%; justify-content: flex-start; border: 0; }
.create-dialog { width: min(360px, calc(100vw - 32px)); margin: auto; padding: 16px; border: 1px solid #cbd5e1; border-radius: 8px; color: #334155; }
.create-dialog::backdrop { background: #0f172a66; }
.create-dialog header { justify-content: space-between; margin-bottom: 16px; }
.create-dialog input { width: 100%; margin-top: 4px; }
.create-dialog footer { display: flex; justify-content: flex-end; gap: 8px; margin-top: 16px; }
header { display: flex; align-items: center; gap: 9px; }
header > svg { color: #0f766e; flex: none; }
.heading { flex: 1; min-width: 0; }
h3, strong { margin: 0; font-size: 13px; line-height: 20px; font-weight: 600; }
small { display: block; font-size: 10px; color: #64748b; overflow-wrap: anywhere; }
.step-actions { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; margin-top: 10px; }
label { font-size: 11px; }
input { display: block; width: 230px; max-width: 100%; padding: 6px; border: 1px solid #cbd5e1; border-radius: 4px; font-size: 12px; }
button { display: inline-flex; align-items: center; justify-content: center; gap: 5px; min-height: 30px; border: 1px solid #cbd5e1; border-radius: 4px; padding: 5px 8px; font-size: 11px; text-align: left; overflow-wrap: anywhere; }
button svg { flex: none; }
.primary { border-color: #0f766e; color: #115e59; background: #f0fdfa; }
.icon { width: 28px; height: 28px; padding: 4px; border: 0; }
button:disabled { opacity: .45; cursor: not-allowed; }
button:not(:disabled):hover { background: #f1f5f9; }
button:focus-visible { outline: 2px solid #0f766e; outline-offset: 2px; }
.tip, .notice, .warning { font-size: 11px; line-height: 1.6; margin: 8px 0 0; overflow-wrap: anywhere; }
.notice, .observed { color: #0f766e; }
.observed { display: inline-flex; align-items: center; gap: 3px; font-size: 10px; }
.warning { color: #b45309; }
</style>
