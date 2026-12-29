<script setup>
import { computed, inject, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { ChevronDown, FileCode2, RefreshCw } from '@lucide/vue'
import { nextVisibleFrame, rowIsExposed } from '../utils/renderReadiness'
import { setupText as tr } from '../utils/guidedSetup'
import { uiText } from '../i18n/index.js'
import { describeBoundaryFields } from '../lib/boundaryPresentation.js'
import { solverClient } from '../lib/solverClient.js'

const props = defineProps({
  casePath: String, patch: String, initialRegion: String, role: String, revision: String, blocked: Boolean,
  fallbackFields: { type: Object, default: () => ({}) },
})
const emit = defineEmits(['open-source', 'saved', 'draft-change'])
const t = (key, vars) => uiText('boundary.' + key, vars)
const region = ref(props.initialRegion || '')
const patch = ref(props.patch || '')
const result = ref(null)
const regionChoices = ref([])
const patchChoices = ref([])
const loading = ref(false)
const saving = ref(false)
const error = ref('')
const changeError = ref('')
const saved = ref('')
const refresh = ref(0)
const selectedPath = ref('')
const editing = ref(false)
const chosenType = ref('')
const values = ref({})
const preview = ref(null)
watch(editing, value => emit('draft-change', value), { flush: 'sync' })
onBeforeUnmount(() => { if (editing.value) emit('draft-change', false) })
watch(() => props.revision, revision => {
  if (!revision || !preview.value || revision === preview.value.input_revision) return
  preview.value = null
  changeError.value = t('previewStale')
})
const canChange = computed(() => !props.blocked && !loading.value && !error.value && !!result.value?.input_revision)
let editGeneration = 0
const scope = computed(() => JSON.stringify([props.casePath, region.value, patch.value]))
const list = ref(null)
async function focusField({ patch: name, field: key, revision }) {
  if (loading.value) return { status: 'pending' }
  if (saving.value || editing.value) return { status: 'conflict' }
  if (error.value || region.value || patch.value !== name || result.value?.patch !== name || result.value.input_revision !== revision)
    return { status: 'failed', detail: error.value || tr('The displayed boundary or input revision changed.', '当前边界或输入版本已变更。') }
  const match = fields.value.find(({ row }) => row.field === key)?.row
  if (!match?.patch_type || !match.relative_path) return { status: 'failed', detail: tr('Field unavailable on this boundary.', '此边界没有可显示的目标字段。') }
  expanded.value = true
  chooseField(match.relative_path)
  await nextTick()
  const button = list.value?.querySelector('[aria-pressed="true"]')
  button?.scrollIntoView({ block: 'nearest' })
  if (!await nextVisibleFrame()) return { status: 'pending' }
  if (field.value !== match || !rowIsExposed(button) || button.dataset.field !== key ||
      button.getAttribute('aria-pressed') !== 'true' || result.value?.input_revision !== revision)
    return { status: 'failed', detail: tr('The boundary field is not visible.', '目标边界字段当前不可见。') }
  return { status: 'ready', field: field.value.field, path: field.value.relative_path, patch_type: field.value.patch_type }
}
defineExpose({ focusField })
const expanded = ref(true)
const fold = inject('foldBoundary', () => {})
watch(expanded, open => fold(!open))
onBeforeUnmount(() => fold(false))
const direct = ref(false)
const form = ref(null)
const components = ref([])
const editUnit = ref('')
const choices = computed(() => field.value?.type_choices?.filter(item => item.type !== field.value.patch_type) || [])
function directValue(row, parameter) {
  return parameter.key === 'value' && row.type_choices?.some(item => item.type === row.patch_type)
}
function editValue(row, parameter) {
  if (!canChange.value || saving.value || editing.value) return
  chooseField(row.relative_path)
  chooseType(row.patch_type)
  editUnit.value = parameter.unit
  components.value = values.value.value.replace(/[(),]/g, ' ').trim().split(/\s+/)
  direct.value = true
  editing.value = true
}
function revealEdit() {
  nextTick(() => form.value?.scrollIntoView({ block: 'nearest' }))
}
watch(editing, value => { if (value) revealEdit() })
watch(preview, value => { if (value) nextTick(() => form.value?.querySelector('.boundary-actions')?.scrollIntoView({ block: 'nearest' })) })

watch(scope, () => { expanded.value = true })
const fields = computed(() => {
  if (!patch.value) return []
  const rows = result.value?.fields ?? Object.entries(region.value ? {} : props.fallbackFields)
    .map(([name, row]) => ({ field: name, patch_type: row.type, relative_path: row.source, entries: [], type_choices: [] }))
  return describeBoundaryFields(rows)
})
const field = computed(() => (fields.value.find(({ row }) => row.relative_path === selectedPath.value) || fields.value[0])?.row)
const hasSource = computed(() => !!field.value?.relative_path && field.value.status !== 'missing')
const patchInfo = computed(() => result.value?.patches?.find(item => item.name === patch.value))
const option = computed(() => field.value?.type_choices?.find(item => item.type === chosenType.value))
const context = computed(() => patch.value ? 'bc:' + patch.value : 'bc_overview')
const sharedSource = computed(() => ['group', 'pattern'].includes(field.value?.selector_kind))
const readOnlyReason = computed(() => {
  if (!field.value || field.value.type_choices?.length || !field.value.raw_block) return ''
  if (patchInfo.value && !['patch', 'wall'].includes(patchInfo.value.mesh_patch_type)) return t('meshConstraint')
  return field.value.reason || t('nativeOnly')
})
function failure(err) {
  const detail = err.response?.data?.detail
  const detailText = typeof detail === 'string' ? detail : detail?.message
  return [err.response?.status, detailText || err.message].filter(Boolean).join(' · ')
}
function resetEdit() {
  editUnit.value = ''
  direct.value = false
  editing.value = false
  chosenType.value = ''
  values.value = {}
  preview.value = null
  changeError.value = ''
}
watch(() => props.casePath, () => {
  regionChoices.value = []
  patchChoices.value = []
})
watch(() => [props.casePath, props.patch, props.initialRegion], () => {
  region.value = props.initialRegion || ''
  patch.value = props.patch || ''
  selectedPath.value = ''
})
watch(scope, () => {
  editGeneration++
  result.value = null
  saved.value = ''
  resetEdit()
}, { flush: 'sync' })
watch(region, () => { patchChoices.value = [] }, { flush: 'sync' })
watch([scope, () => props.revision, refresh], async (_, __, onCleanup) => {
  if (!props.casePath) return
  const controller = new AbortController()
  onCleanup(() => controller.abort())
  loading.value = true
  error.value = ''
  try {
    const { data } = await solverClient.sourceFields({
      case_path: props.casePath, context: context.value, region: region.value, inspect_patch: true,
    }, { signal: controller.signal, timeout: 30_000 })
    if (controller.signal.aborted || !data.input_revision) return
    if (preview.value && preview.value.input_revision !== data.input_revision) {
      preview.value = null
      changeError.value = t('previewStale')
    }
    result.value = data
    regionChoices.value = data.regions || []
    patchChoices.value = data.patches || []
  } catch (err) {
    if (!controller.signal.aborted) error.value = failure(err)
  } finally {
    if (!controller.signal.aborted) loading.value = false
  }
}, { immediate: true })

function chooseRegion(value) {
  region.value = value
  patch.value = ''
  selectedPath.value = ''
}
function chooseField(path) {
  selectedPath.value = path
  resetEdit()
}
function chooseType(value) {
  chosenType.value = value
  values.value = Object.fromEntries((option.value?.parameters || []).map(({ name }) => {
    const entry = field.value.entries?.find(item => item.key === name && item.value.startsWith('uniform '))
    const current = name === 'inletValue' && field.value.patch_type === 'fixedValue'
      ? field.value.entries?.find(item => item.key === 'value' && item.value.startsWith('uniform ')) : null
    return [name, (entry || current)?.value.slice(8) || '']
  }))
  preview.value = null
  changeError.value = ''
}
function openSource(path, selector = '') {
  if (!path) return
  emit('open-source', { context: context.value, initialPath: path, focusText: selector,
    title: t('sourceTitle'), preferEditor: true })
}
async function change(apply) {
  if (!canChange.value || !option.value || saving.value || (apply && !preview.value)) return
  const beforeGeneration = editGeneration
  const request = {
    case_path: props.casePath, patch: patch.value, region: region.value, time_name: field.value.time_name,
    relative_path: field.value.relative_path, expected_revision: result.value.input_revision,
    source_revision: field.value.source_revision, new_type: chosenType.value, values: { ...values.value },
  }
  if (apply) request.preview_id = preview.value.preview_id
  saving.value = true
  changeError.value = ''
  try {
    const { data } = await solverClient.changeBoundaryType(request)
    if (apply) emit('saved', data)
    if (editGeneration !== beforeGeneration) return
    if (apply) {
      resetEdit()
      saved.value = t('saved', { file: data.relative_path })
      refresh.value++
    } else if (result.value?.input_revision === request.expected_revision) {
      preview.value = data
    } else {
      changeError.value = t('previewStale')
    }
  } catch (err) {
    if (editGeneration !== beforeGeneration) return
    preview.value = null
    changeError.value = failure(err)
    if (err.response?.status === 409) refresh.value++
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <section class="boundary-panel" data-native-boundary-editor data-testid="native-patch-fields">
    <header class="boundary-header">
      <button type="button" class="boundary-toggle" :aria-expanded="expanded" @click="expanded = !expanded">
        <ChevronDown :size="13" aria-hidden="true" />{{ t('title') }} <small aria-hidden="true" v-if="editing">• {{ t('draft') }}</small>
      </button>
      <button type="button" class="boundary-button" :title="t('refresh')" :aria-label="t('refresh')" :disabled="loading || saving"
        @click="expanded = true; preview = null; refresh++"><RefreshCw :size="14" /></button>
    </header>
    <p v-if="error" class="boundary-error" role="alert">{{ error }}</p>
    <div v-show="expanded">
    <div v-if="!initialRegion && (regionChoices.length || !props.patch)" class="boundary-pickers">
      <label v-if="regionChoices.length">{{ t('region') }}
        <select :value="region" :disabled="saving" @change="chooseRegion($event.target.value)">
          <option value="">{{ t('defaultRegion') }}</option>
          <option v-for="name in regionChoices" :key="name">{{ name }}</option>
        </select>
      </label>
      <label v-if="patchChoices.length">{{ t('patch') }}
        <select v-model="patch" :disabled="saving">
          <option value="">{{ t('choosePatch') }}</option>
          <option v-for="item in patchChoices" :key="item.name">{{ item.name }}</option>
        </select>
      </label>
    </div>
    <div v-if="patch && (role || patchInfo?.neighbour_patch || patchInfo?.sample_patch)" class="boundary-mesh">
      <div v-if="patchInfo?.neighbour_patch || patchInfo?.sample_patch" class="boundary-line">
        <span>{{ t('neighbour') }}</span>
        <code>{{ [patchInfo.sample_region, patchInfo.neighbour_patch || patchInfo.sample_patch].filter(Boolean).join('/') }}</code>
      </div>
      <div v-if="role" class="boundary-line"><span>{{ uiText('physics.role') }}</span>{{ role }}</div>
    </div>
    <p v-if="loading && !fields.length" class="boundary-note" role="status">{{ t('loading') }}</p>
    <p v-else-if="patch && !fields.length" class="boundary-note">{{ t('noFields') }}</p>
    <div v-if="fields.length" ref="list" class="boundary-fields" role="group" :aria-label="t('fields')">
      <button v-show="!editing || field === row" v-for="{ row, quantity, phase, parameters } in fields" :key="row.relative_path" type="button" :disabled="saving"
        class="boundary-field" :data-field="row.field" :title="`${row.relative_path}: ${patch} = ${row.patch_type || t('unknown')}`" :aria-pressed="field === row" @click="!editing && chooseField(row.relative_path)">
        <span class="boundary-quantity">
          <b>{{ row.field }}</b>
          <small v-if="quantity">{{ t('quantity_' + quantity, { phase }) }}</small>
        </span>
        <span class="boundary-condition">
          <code v-if="row.patch_type">{{ row.patch_type }}</code>
          <small v-else>{{ t(row.status === 'missing' ? 'missingField' : 'unknown') }}</small>
          <span v-for="parameter in parameters" :key="parameter.key" class="boundary-parameter">
            <small>{{ t('parameter_' + parameter.label) }}</small>
            <span v-if="parameter.message">{{ t(parameter.message) }}</span>
            <span v-else-if="directValue(row, parameter) && canChange && !editing" role="button" tabindex="0"
              class="edit-value" :title="t('editValue')" @click.stop="editValue(row, parameter)"
              @keydown.enter.stop.prevent="editValue(row, parameter)" @keydown.space.stop.prevent="editValue(row, parameter)">{{ parameter.text }} {{ parameter.unit }}</span>
            <code v-else>{{ parameter.unit ? parameter.text + ' ' + parameter.unit : parameter.text }}</code>
          </span>
        </span>
      </button>
    </div>
    <div v-if="field && (hasSource || field.type_choices?.length || saved || sharedSource)" class="boundary-detail">
      <p v-if="sharedSource" class="boundary-note">{{ t('sharedSource') }}</p>
      <p v-if="field.type_choices?.length && blocked" class="boundary-note">{{ t('pendingDraft') }}</p>
      <p v-if="readOnlyReason && !sharedSource" class="boundary-note">{{ readOnlyReason }}</p>
      <div v-if="!editing" class="boundary-line">
        <button v-if="hasSource" type="button" class="boundary-button"
          :title="field.reason || readOnlyReason || field.relative_path"
          @click="openSource(field.relative_path, field.selector || patch)">
          <FileCode2 :size="14" /> {{ t('openSource') }}
        </button>
        <button v-if="choices.length" type="button" class="boundary-button"
          :disabled="!canChange" @click="editing = true">{{ t('changeType') }}</button>
      </div>
      <form ref="form" v-if="editing" class="boundary-change" @submit.prevent="change(false)">
        <strong>{{ patch }} · {{ field.field }} · {{ field.patch_type }} {{ editUnit }}</strong>
        <label v-if="!direct">{{ t('newType') }}
          <select :value="chosenType" :disabled="saving" required @change="chooseType($event.target.value)">
            <option value="">{{ t('chooseType') }}</option>
            <option v-for="item in choices" :key="item.type">{{ item.type }}</option>
          </select>
        </label>
        <div v-if="direct && option?.parameters[0]?.shape === 'vector'" class="xyz">
          <label v-for="(axis, i) in ['X','Y','Z']" :key="axis">{{ axis }}
            <input :value="components[i]" :disabled="saving" required maxlength="60"
              @input="components[i] = $event.target.value; values.value = '(' + components.join(' ') + ')'; preview = null">
          </label>
        </div>
        <template v-else><label v-for="parameter in option?.parameters || []" :key="parameter.name">
          <code>{{ parameter.name }}</code>
          <input v-model="values[parameter.name]" :placeholder="parameter.shape === 'scalar' ? '0' : '(0 0 0)'"
            :disabled="saving" maxlength="200" required @input="preview = null">
        </label></template>
        <p v-if="changeError" role="alert" class="boundary-error">{{ changeError }}</p>
        <div v-if="preview" class="boundary-review" data-testid="boundary-change-preview">
          <b>{{ t('before') }}</b><pre>{{ preview.before }}</pre>
          <b>{{ t('after') }}</b><pre>{{ preview.after }}</pre>
        </div>
        <div class="boundary-line boundary-actions">
          <button type="button" class="boundary-button" :disabled="saving" @click="resetEdit">{{ t('cancel') }}</button>
          <button v-if="!preview" type="submit" class="boundary-button" :disabled="!option || saving || !canChange">{{ t('preview') }}</button>
          <button v-else type="button" class="boundary-button boundary-primary" :disabled="saving || !canChange"
            @click="change(true)">{{ t('save') }}</button>
        </div>
      </form>
      <p v-if="saved" role="status" class="boundary-note">{{ saved }}</p>
    </div>
    </div>
  </section>
</template>

<style scoped>
.boundary-panel { container-type: inline-size; min-width: 0; color: #334155; background: #fff; font-size: 12px; overflow-wrap: anywhere; }
.boundary-header, .boundary-line, .boundary-pickers { display: flex; align-items: center; gap: 7px; flex-wrap: wrap; }
.boundary-header { flex-wrap:nowrap; min-height:26px; }
.boundary-toggle { display:flex; flex:1; align-items:center; gap:5px; min-height:26px; color:#364763; font-weight:var(--wb-weight-heading); text-align:start; }
.boundary-toggle::after { content:''; flex:1; border-top:1px solid #dce4ef; }
.boundary-toggle[aria-expanded=false] svg { transform:rotate(-90deg); }
.boundary-toggle:hover { color:#1d4ed8; }
.boundary-mesh, .boundary-pickers { padding: 4px; border-bottom: 1px solid #e2e8f0; }
.boundary-mesh > .boundary-line { min-height: 22px; }
.boundary-line > span, .boundary-note, small { color: #475569; }
.boundary-line > code, .boundary-condition > code { color: #163468; overflow-wrap: anywhere; }
.boundary-fields { display: grid; border-bottom: 1px solid #e2e8f0; }
.boundary-field { display: grid; grid-template-columns: minmax(0, 2fr) minmax(0, 3fr); gap: 7px; text-align: left; align-items: start; padding: 4px 6px; border-bottom: 1px solid #eff3f8; min-width: 0; overflow-wrap: anywhere; }
.boundary-field:hover, .boundary-field[aria-pressed="true"] { background: #edf4ff; }
.boundary-field[aria-pressed="true"] { box-shadow: inset 2px 0 #2563eb; }
.boundary-quantity, .boundary-condition { display: grid; min-width: 0; white-space: normal; }
.boundary-field small { font-size: 11px; line-height: 1.25; }
.boundary-parameter { display: flex; align-items: baseline; flex-wrap: wrap; gap: 0 5px; margin-top: 2px; }
.boundary-parameter code, .boundary-parameter > span { color: #334155; }
.boundary-detail { display: grid; gap: 7px; padding: 5px 0; }
.boundary-detail > .boundary-line:empty { display: none; }
.boundary-button { display: inline-flex; align-items: center; justify-content: center; gap: 4px; padding: 3px 6px; justify-self: start; color: #214a8a; background: #fff; border: 1px solid #cbd5e1; border-radius: 4px; }
.boundary-button:hover { background: #f1f6ff; }
.boundary-button:disabled { opacity: .55; cursor: default; }
.boundary-primary { color: #fff; background: #215acf; border-color: #215acf; }
.boundary-primary:hover { background: #1d4fb9; }
.boundary-panel pre { padding: 6px; margin: 3px 0; background: #f4f7fb; border-radius: 4px; max-height: 12rem; overflow: auto; white-space: pre-wrap; overflow-wrap: anywhere; }
.boundary-note, .boundary-error { margin: 0; }
.boundary-panel p { padding: 4px 0; }
.boundary-error { color: #b42318; }
.boundary-change, .boundary-review { display: grid; gap: 6px; border-top: 1px solid #e2e8f0; padding-top: 6px; }
.boundary-pickers label, .boundary-change label { display: grid; gap: 3px; min-width: 0; }
.boundary-panel select, .boundary-panel input { min-width: 0; padding: 4px 6px; border: 1px solid #c6d2e2; border-radius: 4px; background: #fff; }
@container (max-width: 235px) {
  .boundary-field { grid-template-columns: minmax(0, 1fr); gap: 2px; }
  .boundary-quantity { display: flex; align-items: baseline; flex-wrap: wrap; gap: 0 5px; }
}
.edit-value { color:#1e54b3; text-decoration:underline dotted; cursor:text; font-family:monospace }
.xyz { display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); gap:6px }
.xyz input { width:100%; min-width:0 }
.boundary-actions { position:sticky; bottom:0; justify-content:flex-end; background:white; padding:5px 0; border-top:1px solid #dce4ef }
</style>
