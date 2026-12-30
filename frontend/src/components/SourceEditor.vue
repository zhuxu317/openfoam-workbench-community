<script setup>
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { setupText as tr } from '../utils/guidedSetup'
import { solverClient } from '../lib/solverClient.js'
import { uiText } from '../i18n/index.js'
import { fieldTone, groupBoundaryFields } from '../utils/boundaryFieldPresentation.js'

const props = defineProps({
  open: { type: Boolean, default: false },
  casePath: { type: String, default: '' },
  context: { type: String, default: '' },
  initialPath: { type: String, default: '' },
  focusText: { type: String, default: '' },
  title: { type: String, default: 'Related files' },
  application: { type: String, default: 'fireFoam' },
  fileRefs: { type: Array, default: () => [] },
  inputChanges: Object,
  canLaunch: Boolean,
})
const emit = defineEmits(['close', 'sync', 'saved', 'dirty-change', 'editor'])

const textarea = ref(null)
const content = ref('')
const original = ref('')
const revision = ref('')
const path = ref('')
const relativePath = ref('')
const files = ref([])
const editable = ref(false)
const language = ref('text')
const description = ref('')
const warnings = ref([])
const busy = ref(false)
const reading = ref(false)
let generation = 0, controller = null
function invalidateRequests() {
  generation++; controller?.abort(); controller = null
  busy.value = false; reading.value = false; boundaryFieldsBusy.value = false
}
function beginRequest() {
  invalidateRequests(); controller = new AbortController()
  busy.value = true; reading.value = true
  return { generation, casePath: props.casePath, context: props.context, controller }
}
function current(scope) {
  return scope.generation === generation && props.open && scope.casePath === props.casePath
    && scope.context === props.context && !scope.controller.signal.aborted
}
const requestOptions = scope => ({ signal: scope.controller.signal, timeout: 30000 })
function finish(scope) { if (current(scope)) { busy.value = false; reading.value = false } }
function clearFile() {
  content.value = ''; original.value = ''; revision.value = ''; path.value = ''
  relativePath.value = ''; editable.value = false; description.value = ''; warnings.value = []
}

const error = ref('')
const cursor = ref({ line: 1, column: 1 })
const boundaryFields = ref([])
const boundaryFieldsBusy = ref(false)
const boundaryFieldsError = ref('')
const fieldTreeOpen = ref(true)
const fieldRegion = ref('')
const fieldRegions = computed(() => [...new Set(files.value.flatMap(file => {
  const parts = (file.relative_path || '').split('/')
  return ['0', '0.orig'].includes(parts[0]) && parts.length <= 3 ? [parts.length === 3 ? parts[1] : ''] : []
}))])
const dirty = computed(() => content.value !== original.value)
const saving = computed(() => busy.value && !reading.value)
const canOpenFile = computed(() => props.canLaunch && editable.value && !!revision.value && !busy.value
  && /^(system|constant|0|0[.]orig)\//.test(relativePath.value))
function openInEditor() {
  if (canOpenFile.value) emit('editor', { context: props.context, initialPath: relativePath.value, title: props.title })
}
defineExpose({ dirty, saving, relativePath })
const fileAtCaseRevision = ref('')
const savedFileChanged = computed(() => {
  if (!props.open || !fileAtCaseRevision.value || !revision.value || !relativePath.value) return false
  for (const event of props.inputChanges?.events || []) {
    if (event.revision === fileAtCaseRevision.value) return false
    const file = event.files.find(item => item.path === relativePath.value)
    if (file) return file.after_hash !== revision.value
  }
  return false
})
watch(() => props.open && dirty.value, value => emit('dirty-change', value), { flush: 'post' })
const isBoundaryContext = computed(() => props.context === 'bcs'
  || props.context === 'bc_overview'
  || props.context?.startsWith('bc_')
  || props.context?.startsWith('bc:'))
const boundaryPatch = computed(() => {
  if (props.context?.startsWith('bc:')) return props.context.slice(3)
  if (props.context?.startsWith('bc_') && props.context !== 'bc_overview') return props.context.slice(3)
  return ''
})
const fileGroups = computed(() => {
  const groups = new Map()
  for (const file of files.value) {
    if (!groups.has(file.group)) groups.set(file.group, [])
    groups.get(file.group).push(file)
  }
  return [...groups.entries()].map(([name, items]) => ({ name, items }))
})
const boundaryFieldGroups = computed(() => groupBoundaryFields(boundaryFields.value))
const selectedBoundaryField = computed(() => boundaryFields.value.find(field => field.relative_path === relativePath.value))

function pickError(err) {
  const detail = err?.response?.data?.detail
  if (typeof detail === 'string') return detail
  if (detail?.msg) return detail.msg
  return detail ? JSON.stringify(detail) : (err?.message || String(err))
}

function fallbackBoundaryFields() {
  return files.value.filter(file => {
    const parts = (file.relative_path || '').split('/')
    return ['0', '0.orig'].includes(parts[0]) && (fieldRegion.value ? parts.length === 3 && parts[1] === fieldRegion.value : parts.length === 2)
  }).map(file => {
    const field = file.relative_path.split('/').at(-1)
    return {
      field,
      relative_path: file.relative_path,
      field_class: null,
      patch_type: null,
      summary: 'Discovered field',
      status: 'unsupported',
      reason: 'Field metadata is unavailable from the connected backend.',
      editable: file?.editable === true,
    }
  })
}

async function loadBoundaryFields(scope) {
  boundaryFields.value = []; boundaryFieldsError.value = ''
  if (!isBoundaryContext.value) return
  boundaryFieldsBusy.value = true
  const region = fieldRegion.value
  try {
    const { data } = await solverClient.sourceFields({ case_path: scope.casePath, context: scope.context, region }, requestOptions(scope))
    if (current(scope)) boundaryFields.value = Array.isArray(data.fields) ? data.fields : []
  } catch (err) {
    if (current(scope)) { boundaryFieldsError.value = pickError(err); boundaryFields.value = fallbackBoundaryFields() }
  } finally { if (current(scope)) boundaryFieldsBusy.value = false }
}

async function loadCatalog() {
  if (!props.open || !props.casePath || !props.context) { invalidateRequests(); return }
  const scope = beginRequest()
  error.value = ''
  try {
    const { data } = await solverClient.sourceCatalog({ case_path: scope.casePath, context: scope.context }, requestOptions(scope))
    if (!current(scope)) return
    files.value = (props.fileRefs.length ? props.fileRefs : (data.files || [])).map(file => ({
      ...file, relative_path: file.relative_path || file.path,
      group: file.group || file.role || 'References', label: file.label || file.path,
    }))
    const initialParts = (props.initialPath || '').split('/')
    fieldRegion.value = ['0', '0.orig'].includes(initialParts[0]) && initialParts.length === 3 ? initialParts[1]
      : fieldRegions.value.includes('') ? '' : fieldRegions.value[0] || ''
    await loadBoundaryFields(scope)
    if (!current(scope)) return
    const requested = files.value.find(file => file.relative_path === props.initialPath && ['present', 'generated', undefined].includes(file.status))
    relativePath.value = (requested || files.value.find(file => ['present', 'generated', undefined].includes(file.status)))?.relative_path || ''
    if (relativePath.value) await loadFile(scope)
    else clearFile()
  } catch (err) { if (current(scope)) error.value = pickError(err) }
  finally { finish(scope) }
}
async function selectFieldRegion(event) {
  const region = event.target.value
  event.target.value = fieldRegion.value
  if (dirty.value && !window.confirm('Discard unsaved source changes and inspect another region?')) return
  const scope = beginRequest()
  fieldRegion.value = region
  try {
    await loadBoundaryFields(scope)
    if (!current(scope)) return
    const selected = boundaryFields.value.find(field => field.status === 'present')
    if (selected) { relativePath.value = selected.relative_path; await loadFile(scope) }
    else clearFile()
  } finally { finish(scope) }
}

function reload() {
  if (dirty.value && !window.confirm('Discard unsaved source changes and reload from disk?')) return
  void loadFile()
}

async function loadFile(existingScope = null) {
  if (!relativePath.value || !props.open) return
  const scope = existingScope || beginRequest(), file = relativePath.value
  clearFile(); relativePath.value = file
  error.value = ''
  try {
    const { data } = await solverClient.sourceFileRead({ case_path: scope.casePath, context: scope.context, relative_path: file }, requestOptions(scope))
    if (!current(scope) || file !== relativePath.value) return
    applyResponse(data)
    await nextTick()
    if (!current(scope)) return
    focusRequestedText(); textarea.value?.focus()
  } catch (err) { if (current(scope)) error.value = pickError(err) }
  finally { if (!existingScope) finish(scope) }
}

async function selectFile(event) {
  const next = event.target.value
  event.target.value = relativePath.value
  if (next === relativePath.value) return
  if (dirty.value && !window.confirm('Discard unsaved source changes and open another file?')) return
  relativePath.value = next
  await loadFile()
}

async function selectBoundaryField(field) {
  if (field.status !== 'present' || field.relative_path === relativePath.value) return
  if (dirty.value && !window.confirm('Discard unsaved source changes and open another field?')) return
  relativePath.value = field.relative_path
  await loadFile()
}

function applyResponse(data, keepDraft = false) {
  fileAtCaseRevision.value = props.inputChanges?.revision || ''
  if (!keepDraft) content.value = data.content || ''
  original.value = data.content || ''
  revision.value = data.revision || ''
  path.value = data.path || ''
  relativePath.value = data.relative_path || relativePath.value
  editable.value = data.editable === true
  language.value = data.language || 'text'
  description.value = data.description || ''
  warnings.value = data.warnings || []
  emit('sync', {
    name: relativePath.value.split('/').at(-1),
    properties: data.properties || {}, warnings: warnings.value,
  })
}

async function save() {
  if (!editable.value || !dirty.value || busy.value || savedFileChanged.value) return
  const scope = beginRequest(), submitted = content.value, file = relativePath.value
  reading.value = false; error.value = ''
  try {
    const { data } = await solverClient.sourceFileWrite({ case_path: scope.casePath, context: scope.context,
      relative_path: file, content: submitted, revision: revision.value }, { timeout: 30000 })
    if (!current(scope) || file !== relativePath.value) return
    applyResponse(data, content.value !== submitted)
    emit('saved', { relativePath: file, casePath: scope.casePath })
  } catch (err) { if (current(scope)) error.value = pickError(err) }
  finally { finish(scope) }
}

function focusRequestedText() {
  if (!props.focusText || !textarea.value) return
  const index = content.value.indexOf(props.focusText)
  if (index < 0) return
  textarea.value.setSelectionRange(index, index + props.focusText.length)
  const line = content.value.slice(0, index).split('\n').length
  textarea.value.scrollTop = Math.max(0, (line - 5) * 20)
  updateCursor()
}

function close() {
  if (saving.value) return
  if (dirty.value && !window.confirm(tr('Discard unsaved source changes?', '放弃未保存的文件修改？'))) return
  invalidateRequests()
  emit('close')
}

function updateCursor() {
  const index = textarea.value?.selectionStart || 0
  const before = content.value.slice(0, index)
  const lines = before.split('\n')
  cursor.value = { line: lines.length, column: lines.at(-1).length + 1 }
}

watch(() => [props.open, props.casePath, props.context, props.initialPath, props.focusText], (value, old) => {
  invalidateRequests()
  if (value[1] !== old?.[1] || value[2] !== old?.[2] || value[3] !== old?.[3]) {
    clearFile(); files.value = []; boundaryFields.value = []; boundaryFieldsError.value = ''
  }
  if (props.open) void loadCatalog()
  else clearFile()
}, { immediate: true })
onBeforeUnmount(invalidateRequests)
</script>

<template>
  <section v-if="open" class="source-pane" data-testid="settings-source" :aria-label="title"
    @keydown.esc.stop="close">
    <header>
      <strong>{{ title }}</strong>
      <span v-if="dirty" class="text-amber-700">{{ tr('modified', '未保存') }}</span>
      <button type="button" :disabled="saving" :aria-label="tr('Close source editor','关闭文件编辑器')" @click="close">×</button>
    </header>
    <div class="source-tools">
      <select v-if="files.length > 1 && !isBoundaryContext" :value="relativePath" :disabled="busy" @change="selectFile"
        :aria-label="tr('Case file', '算例文件')">
        <optgroup v-for="group in fileGroups" :key="group.name" :label="group.name">
          <option v-for="file in group.items" :key="file.relative_path" :value="file.relative_path">
            {{ file.label || file.relative_path }}{{ file.editable === false ? ' · '+tr('read-only','只读') : '' }}
          </option>
        </optgroup>
      </select>
      <code v-if="relativePath && (files.length < 2 || isBoundaryContext || files.find(file => file.relative_path === relativePath)?.label !== relativePath)" :title="path || casePath">{{ relativePath }}</code>
      <span v-if="relativePath && !editable && !busy">{{ tr('read-only','只读') }}</span>
      <button v-if="canOpenFile" type="button" data-testid="source-vscode" :title="relativePath" @click="openInEditor">
        {{ uiText('mesh.openInEditor') }}
      </button>
      <button type="button" :disabled="busy || !relativePath" @click="reload">{{ tr('Reload','重新读取') }}</button>
      <button v-if="editable" class="save-file" type="button" :disabled="busy || !dirty || savedFileChanged" @click="save">
        {{ saving ? tr('checking…','校验中…') : tr('Validate & save','校验并保存') }}
      </button>
    </div>
      <div v-if="savedFileChanged" role="status" class="px-3 py-2 bg-amber-50 text-xs text-amber-800">
        {{ uiText('project.inputChanges_sourceStale') }}
      </div>
      <div v-if="error" class="px-3 py-2 bg-rose-50 border-b border-rose-200 text-[11px] text-rose-800 whitespace-pre-wrap max-h-28 overflow-auto">{{ error }}</div>
      <div v-if="description" class="px-3 py-1.5 bg-blue-50 border-b border-blue-100 text-[10px] text-blue-800">{{ description }}</div>
      <div v-if="warnings.length && dirty" class="px-3 py-2 bg-amber-50 border-b border-amber-200 text-[11px] text-amber-800 space-y-0.5">
        <div v-for="warning in warnings" :key="warning">⚠ {{ warning }}</div>
      </div>

      <div class="source-body">
        <aside v-if="isBoundaryContext && fieldTreeOpen" class="source-fields" data-testid="boundary-field-navigator">
          <div class="flex items-center justify-between gap-2 border-b border-slate-200 pb-1.5">
            <button type="button" class="min-w-0 truncate text-left text-[10px] font-semibold uppercase tracking-wider text-slate-700 hover:text-blue-700" :aria-expanded="fieldTreeOpen" @click="fieldTreeOpen = false">
              Fields
            </button>
            <span class="shrink-0 text-[9px] text-slate-400">{{ boundaryPatch || 'patch' }}</span>
          </div>
          <select v-if="fieldRegions.length > 1 || fieldRegion" :value="fieldRegion" aria-label="Field region" class="my-2 w-full border border-slate-300 bg-white p-1 text-xs" :disabled="busy || boundaryFieldsBusy" @change="selectFieldRegion"><option v-for="region in fieldRegions" :key="region" :value="region">{{ region || 'Default region' }}</option></select>
          <div v-if="boundaryFieldsBusy" class="py-4 text-center text-[10px] text-slate-400">Reading field metadata…</div>
          <div v-else-if="boundaryFieldsError" class="mt-2 rounded border border-amber-200 bg-amber-50 px-2 py-1.5 text-[9px] text-amber-800" role="status">
            Field metadata fallback: {{ boundaryFieldsError }}
          </div>
          <div v-for="group in boundaryFieldGroups" :key="group.key" class="mt-2">
            <div class="px-1 text-[9px] font-semibold uppercase tracking-wider text-slate-400">{{ group.label }}</div>
            <button v-for="field in group.items" :key="field.relative_path" type="button"
                    :disabled="busy || boundaryFieldsBusy || field.status !== 'present'"
                    :aria-current="selectedBoundaryField?.relative_path === field.relative_path ? 'true' : undefined"
                    :aria-label="`${field.field}: ${field.status}${field.patch_type ? `, ${field.patch_type}` : ''}`"
                    :title="field.status === 'present' ? `${field.relative_path} · ${field.field_class || 'field'} · ${field.patch_type || 'boundary condition'}` : field.reason"
                    class="mt-0.5 flex w-full min-w-0 items-start gap-1.5 rounded px-1.5 py-1 text-left text-[10px] hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-60"
                    :class="selectedBoundaryField?.relative_path === field.relative_path ? fieldTone(field).selected : fieldTone(field).row"
                    @click="selectBoundaryField(field)">
              <span class="mt-0.5 h-2.5 w-2.5 shrink-0 rounded-full" :class="fieldTone(field).marker" aria-hidden="true"></span>
              <span class="min-w-0 flex-1">
                <span class="block truncate font-mono font-semibold" :class="fieldTone(field).name">{{ field.field }}</span>
                <span class="block truncate text-[9px]" :class="fieldTone(field).meta">{{ field.status === 'present' ? (field.patch_type || field.summary) : field.status }}</span>
              </span>
              <span v-if="field.field_class" class="max-w-[58px] truncate rounded border px-1 pt-0.5 text-[8px] font-semibold" :class="fieldTone(field).type" :title="field.field_class">{{ field.field_class.replace('Field', '') }}</span>
            </button>
          </div>
        </aside>
        <button v-if="isBoundaryContext && !fieldTreeOpen" type="button" aria-label="Show Boundary field navigator" title="Show Boundary field navigator"
                class="text-xs text-blue-700 text-left px-2" @click="fieldTreeOpen = true">
          Fields
        </button>
        <div class="flex min-w-0 flex-1 min-h-0">
          <div v-if="!busy && !files.length" class="p-3 text-xs text-slate-600">
            {{ tr('No related files are available for this step.', '当前步骤还没有可查看的文件。') }}
          </div>
          <textarea v-else ref="textarea" v-model="content" :readonly="!editable || reading" spellcheck="false"
                    :aria-label="relativePath || title" wrap="soft"
                    class="min-w-0 flex-1 resize-none p-2 font-mono text-xs leading-5"
                    @keydown.ctrl.s.prevent="save" @keydown.meta.s.prevent="save"
                    @click="updateCursor" @keyup="updateCursor" />
        </div>
      </div>
    <footer>
      <span>{{ language }}</span>
      <span>Ln {{ cursor.line }}, Col {{ cursor.column }}</span>
    </footer>
  </section>
</template>

<style scoped>
.source-pane { flex:1; min-height:0; display:flex; flex-direction:column; overflow:auto; font-size:12px; color:#263953; }
header,.source-tools,footer { display:flex; align-items:center; gap:6px; padding:7px 10px; flex-wrap:wrap; flex:none; }
header,footer { background:#f5f8fc; border-block:1px solid #e2e8f0; justify-content:space-between; }
header strong { flex:1; min-width:0; overflow-wrap:anywhere; }
button,select { padding:4px 7px; min-height:28px; border:1px solid #cbd5e1; background:white; border-radius:4px; }
button:hover:not(:disabled) { color:#2457b6; border-color:#729ad9; }
button:disabled { opacity:.53; }
select,code { min-width:0; flex:1 0 100%; max-width:100%; }
code { overflow-wrap:anywhere; color:#475569; }
button.save-file:enabled { background:#285cbd; color:white; }
.source-body { display:flex; flex-direction:column; flex:1; min-height:145px; border-top:1px solid #d9e1ec; }
.source-fields { max-height:38%; overflow:auto; padding:6px 10px; background:#f3f6fa; }
textarea { background:white; color:#172843; tab-size:4; overflow-wrap:anywhere; }
textarea:read-only { background:#eef2f7; color:#40536d; }
textarea:focus { outline:2px solid #7aa0e4; outline-offset:-2px; }
</style>
