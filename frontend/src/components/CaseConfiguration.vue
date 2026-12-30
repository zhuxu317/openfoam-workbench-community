<script setup>
import SettingsPage from './SettingsPage.vue'
import { admissionReason } from '../lib/nativeAdmission.js'
import { setupText as tr } from '../utils/guidedSetup'
import { uiText } from '../i18n/index.js'
import { computed, nextTick, onUnmounted, ref, watch } from 'vue'
import axios from 'axios'
import { ChevronRight, ClipboardList, X, Eye, Save, Trash2, Download, ListChecks, FileCog } from '@lucide/vue'
import { componentIdentity } from '../utils/engineeringMarkers'
import { parameterEvidenceGroups } from '../utils/parameterEvidence'
import { readBrowserDraft, writeBrowserDraft } from '../utils/browserDraft'
import { BOX_SIDES, boxConfiguration, boxFormFromConfiguration, starterBoxForm, changeBoxSetting } from '../utils/nativeBoxSetup'
import { applyPhysics } from '../utils/physicsPresets.js'
import { draftHash } from '../utils/settingsSuggestions'
import PropertyTabs from './PropertyTabs.vue'
import InletFunctionPreview from './InletFunctionPreview.vue'
import {RUN_CONTROL_KEYS, runControlIssues, onlyRunControlsChanged} from '../utils/runControls.js'
const props = defineProps({ saved: Object, dirty: Boolean, showTrigger: { type: Boolean, default: true } })
const emit = defineEmits(['saved', 'dirty-change', 'conflict-change', 'focus-inlet', 'mesh-environment'])
const dialog = ref(null), document = ref(null), text = ref(''), error = ref(''), busy = ref(false), preview = ref(null)
const jsonDetails = ref(null), nativeDetails = ref(null), draftNotice = ref('')
const baseText = ref(''), incoming = ref(null)
const restoredDraft = ref(false)
function draftStorage() { try { return window.sessionStorage } catch { return null } }
const assessment = ref(null), nativePreview = ref(null), adoptionPreview = ref(null)
const nativeConflict = ref(null), nativeForm = ref(null)
const activePage = ref('model')
const casePages = new Map()
watch(activePage, page => { if (props.saved?.case_id) casePages.set(props.saved.case_id, page) })
const propertyPages = computed(() => [
  { id: 'model', label: 'Model & mesh' }, { id: 'boundary', label: 'Boundaries' },
  { id: 'numerics', label: 'Numerics' },
  { id: 'review', label: 'Review & files', attention: incoming.value || nativeConflict.value?.length ? 'Review required' : '' },
])
const formFieldPages = {
  model: ['length', 'width', 'height', 'nx', 'ny', 'nz'],
  boundary: ['inletSpeed', 'outletPressure', 'initialPressure'],
  numerics: ['endTime', 'deltaT', 'writeInterval'],
}
const visibleCommonFields = computed(() => (formFieldPages[activePage.value] || [])
  .filter(field => field !== 'inletSpeed' || nativeForm.value?.inletMode === 'fixed'))
const visibleThermalFields = computed(() => activePage.value === 'model'
  ? ['molecularWeight', 'specificHeat', 'dynamicViscosity', 'prandtl']
  : activePage.value === 'boundary' ? ['initialTemperature', 'inletTemperature', 'backflowTemperature', 'wallTemperature'] : [])
const componentCounts = computed(() => ['materials', 'ignitors', 'sprinklers', 'monitors']
  .map(group => ({ group, count: document.value?.configuration?.[group]?.length || 0 })).filter(row => row.count))
const genericParameters = computed(() => Object.entries(document.value?.configuration?.parameters || {})
  .filter(([name]) => /time|interval|iteration|delta/.test(name) === (activePage.value === 'numerics')))
function editJson() { activePage.value = 'review'; if (jsonDetails.value) jsonDetails.value.open = true }
watch([nativeConflict, incoming], () => emit('conflict-change', Boolean(nativeConflict.value?.length || incoming.value)), { flush: 'sync' })
const formInvalid = ref(false)
const meshJob = ref(null), meshError = ref(''), meshRefreshing = ref(false), meshUncertain = ref(false), meshAdmission = ref(null)
const meshBlocking = computed(() => meshJob.value?.blocking ?? ['confirmed','queued','leased_intent','unit_dispatching','worker_bootstrap','preparing','running','terminating','handoff','unknown','observation_unknown'].includes(meshJob.value?.status))
let meshTimer = null, meshReadGeneration = 0
onUnmounted(() => { generation++; meshReadGeneration++; clearTimeout(meshTimer) })
let lastNativeText = ''
const formFields = {
  length: ['Length X', 'm'], width: ['Width Y', 'm'], height: ['Height Z', 'm'],
  nx: ['Cells X', 'cells'], ny: ['Cells Y', 'cells'], nz: ['Cells Z', 'cells'],
  inletSpeed: ['Inlet Ux', 'm/s'], outletPressure: ['Outlet pressure', 'profile units'],
  initialPressure: ['Initial pressure', 'profile units'], viscosity: ['Kinematic viscosity', 'm²/s'],
  endTime: ['End time', 's'], deltaT: ['Time step', 's'], writeInterval: ['Write interval', 's'],
  initialTemperature: ['Initial temperature', 'K'], inletTemperature: ['Inlet temperature', 'K'],
  backflowTemperature: ['Backflow temperature', 'K'], wallTemperature: ['Fixed wall temperature', 'K'],
  molecularWeight: ['Molecular weight', 'kg/kmol'], specificHeat: ['Heat capacity', 'J/(kg K)'],
  dynamicViscosity: ['Dynamic viscosity', 'Pa s'], prandtl: ['Prandtl number', '1'],
}
const inletDefinition = computed(() => {
  const form = nativeForm.value
  if (!form) return document.value?.configuration?.inlet_function || null
  if (form.inletMode === 'fixed') return null
  return { patch: 'boundary_xmin', spatial_profile: form.inletMode === 'ramp_parabolic' ? 'parabolic_y' : 'uniform',
    temporal_profile: form.inletMode === 'constant_uniform' ? 'constant' : 'table',
    time_values_s_mps: form.inletSchedule, origin_y_m: 0, height_m: Number(form.width) }
})
function chooseInletMode() {
  const form = nativeForm.value
  form.inletSchedule = form.inletMode === 'constant_uniform' ? [[0, Number(form.inletSpeed)]]
    : [[0, 0], [0.01, 0], [0.02, Number(form.inletSpeed)], [0.04, Number(form.inletSpeed)]]
  if (form.inletMode !== 'fixed' && form.endTime < form.inletSchedule.at(-1)[0]) form.endTime = form.inletSchedule.at(-1)[0]
  updateNativeForm()
}
function validateInletForm(form) {
  if (form.inletMode === 'fixed') {
    if (form.boundaries.xmin.role === 'inlet' && (!Array.isArray(form.inletVector) || form.inletVector.length !== 3 || form.inletVector.some(value => !Number.isFinite(value))))
      throw new Error('Inlet velocity must be a finite three-component vector in m/s.')
    return
  }
  const rows = form.inletSchedule
  if (form.profile !== 'pimpleFoam-v2206' || form.boundaries.xmin.role !== 'inlet') throw new Error('The function needs a pimpleFoam +X inlet on xmin.')
  if (rows[0]?.[0] !== 0 || rows.some(([t, u], i) => !Number.isFinite(t) || !Number.isFinite(u) || u < 0 || u > 10 || (i && t <= rows[i-1][0])))
    throw new Error('Time rows must start at 0 s, increase strictly, and use speeds from 0 to 10 m/s.')
  if ((form.inletMode === 'constant_uniform' ? rows.length !== 1 : rows.length < 2)
      || rows.length > 16 || rows.at(-1)[0] > form.endTime) throw new Error('Check the inlet table length and end time.')
  if (form.ny * form.nz > 1024) throw new Error('Inlet sampling supports at most 1024 face centres.')
}
function focusInlet(patch) { dialog.value?.close(); emit('focus-inlet', patch) }
function updateNativeForm() {
  if (!nativeForm.value?.profile) return
  try {
    const baseline = document.value?.configuration || {}
    const generated = boxConfiguration(nativeForm.value, baseline)
    const configuration = { ...baseline, ...generated,
      geometry: { ...baseline.geometry, ...generated.geometry },
      boundaries: generated.boundaries.map(row => ({
        ...baseline.boundaries?.find(previous => previous.name === row.name), ...row,
      })),
    }
    if (!generated.inlet_function) delete configuration.inlet_function
    if (document.value?.configuration?.geometry && Array.isArray(document.value.configuration.notes))
      configuration.notes = document.value.configuration.notes
    // Return to the original text when every form value is restored, including its provenance and key order.
    const original=boxFormFromConfiguration(baseline)
    lastNativeText = original && JSON.stringify(original)===JSON.stringify(nativeForm.value)
      ? baseText.value : JSON.stringify(configuration, null, 2)
    text.value = lastNativeText
    validateInletForm(nativeForm.value)
    formInvalid.value = false
    error.value = ''
  }
  catch (e) { formInvalid.value = true; error.value = e.message }
}
function chooseProfile() {
  if (nativeForm.value.profile === 'buoyantPimpleFoam-v2206') {
    nativeForm.value.fluid = 'air'; nativeForm.value.initialPressure = 101325; nativeForm.value.outletPressure = 101325
  }
  updateNativeForm()
}
const savedEvidenceGroups = computed(() => parameterEvidenceGroups(document.value?.configuration))
function parameterValue(parameter) {
  if (parameter.value == null) return 'Unknown'
  return typeof parameter.value === 'object' ? JSON.stringify(parameter.value) : String(parameter.value)
}
function closeOnBackdrop(event) {
  const element = event.currentTarget
  if (element.tagName !== 'DIALOG' || event.target !== element || event.detail === 0) return
  const bounds = element.getBoundingClientRect()
  if (event.clientX < bounds.left || event.clientX > bounds.right
      || event.clientY < bounds.top || event.clientY > bounds.bottom) element.close()
}
const retainedDrafts = new Map()
let hydratingDraft = false, hydratingDocument = false
const localDirty = computed(() => text.value !== baseText.value)
watch([localDirty, formInvalid], () => emit('dirty-change', localDirty.value || formInvalid.value), { flush: 'sync' })
watch([text, baseText, () => document.value?.case_id], () => {
  if (hydratingDraft) return
  const id = document.value?.case_id
  if (!id) return
  if (!writeBrowserDraft(draftStorage(), id,
    { baseRevision: document.value?.revision || props.saved?.revision || '', baseText: baseText.value, text: text.value }) && localDirty.value)
    error.value = 'Browser draft could not be stored in this tab. Keep this page open and export the draft before reloading.'
}, { flush: 'sync' })
let generation = 0
const headers = { 'X-Workbench-UI': '1' }
watch(() => props.saved?.case_id, (id, prior) => {
  if (prior) casePages.set(prior, activePage.value)
  hydratingDraft = true
  if (prior && (localDirty.value || formInvalid.value)) retainedDrafts.set(prior, { document: document.value, text: text.value, baseText: baseText.value, incoming: incoming.value,
    form: nativeForm.value, invalid: formInvalid.value })
  generation++; preview.value = null; assessment.value = null; nativePreview.value = null; adoptionPreview.value = null; nativeConflict.value = null; meshJob.value = null; meshAdmission.value = null; draftNotice.value = ''; dialog.value?.close()
  clearTimeout(meshTimer); meshError.value = ''; meshRefreshing.value = false; meshUncertain.value = false
  formInvalid.value = false; busy.value = false; error.value = ''
  const retained = retainedDrafts.get(id)
  const recovered = retained || readBrowserDraft(draftStorage(), id)
  activePage.value = casePages.get(id) || (recovered ? 'review' : 'model')
  restoredDraft.value = Boolean(recovered && !retained)
  document.value = retained?.document || (recovered ? { ...(props.saved?.configuration || {}), case_id: id, revision: recovered.baseRevision } : null)
  incoming.value = retained?.incoming || (recovered && recovered.baseRevision !== props.saved?.revision
    ? { ...(props.saved?.configuration || {}), case_id: id, revision: props.saved?.revision } : null)
  baseText.value = recovered?.baseText || ''; text.value = recovered?.text || ''
  try { nativeForm.value = retained?.form || (text.value ? boxFormFromConfiguration(JSON.parse(text.value)) : null) }
  catch { nativeForm.value = null }
  lastNativeText = text.value
  formInvalid.value = retained?.invalid || false
  if (nativeForm.value) {
    try { validateInletForm(nativeForm.value) } catch (e) { formInvalid.value = true; error.value = e.message }
  }
  hydratingDraft = false
}, { immediate: true })
watch(() => props.saved?.revision, () => {
  if (props.saved?.configuration && document.value && props.saved.case_id === document.value.case_id) {
    acceptDocument({ ...props.saved.configuration, case_id: props.saved.case_id, revision: props.saved.revision })
  }
})
watch(text, value => {
  if (hydratingDraft || hydratingDocument) return
  if (nativeForm.value && lastNativeText && value !== lastNativeText) nativeForm.value = null
  preview.value = null; nativePreview.value = null; adoptionPreview.value = null; nativeConflict.value = null; assessment.value = null
}, { flush: 'sync' })
function acceptDocument(data, discard = false) {
  if (discard || document.value?.revision !== data.revision) {
    preview.value = null
    assessment.value = null
    nativePreview.value = null
    adoptionPreview.value = null
    nativeConflict.value = null
  }
  if (localDirty.value && !discard) {
    if (document.value?.revision !== data.revision || !document.value) incoming.value = data
    else document.value = data
    return
  }
  // Hydration can normalize JSON without editing settings. Keep native conflicts
  // across same-revision reopen; edits, revision changes or explicit review clear them.
  hydratingDocument = true
  try {
    document.value = data
    draftNotice.value = ''
    const editable = JSON.parse(JSON.stringify(data.configuration || { schema_version: 1 }))
    for (const kind of ['ignitors', 'sprinklers', 'materials', 'monitors', 'boundaries']) {
      for (const item of editable[kind] || []) item.object_id ||= componentIdentity(item, kind)
    }
    baseText.value = JSON.stringify(editable, null, 2)
    text.value = baseText.value
    nativeForm.value = boxFormFromConfiguration(editable) ||
      (!editable.solver_profile && !editable.geometry && !(editable.materials || []).length ? starterBoxForm() : null)
    formInvalid.value = false
    lastNativeText = text.value
    incoming.value = null
    restoredDraft.value = false
    retainedDrafts.delete(data.case_id)
  } finally { hydratingDocument = false }
}
async function synchronize(saved) {
  if (!document.value && !dialog.value?.open) return { status: 'ready' }
  if (saved.configuration) acceptDocument({ ...saved.configuration, case_id: saved.case_id, revision: saved.revision })
  await nextTick()
  return { status: localDirty.value ? 'conflict' : 'ready' }
}
function focusSprinkler(id) {
  const row = dialog.value?.querySelector('[data-sprinkler-id="' + CSS.escape(id) + '"]')
  row?.scrollIntoView({ block: 'center' })
  row?.querySelector('input')?.focus()
}
async function open(section = '', objectId = '') {
  const stamp = ++generation, id = props.saved?.case_id
  if (!id) return { status: 'failed', detail: 'No Case is selected for the configuration panel.' }
  if (section) activePage.value = section === 'boundaries' ? 'boundary' : 'review'
  dialog.value.show(); busy.value = true; error.value = ''
  try {
    const { data } = await axios.get(`/api/codex-bridge/cases/${id}/configuration`, { headers })
    if (stamp !== generation) return { status: 'pending' }
    acceptDocument(data)
    void refreshMeshJob(id)
    await nextTick()
    if (stamp !== generation) return { status: 'pending' }
    if (section==='preparation' && nativeDetails.value) {
      nativeDetails.value.open=true
      if (!localDirty.value && !props.dirty && !incoming.value && !formInvalid.value) await prepare('assess')
      await nextTick()
      if(stamp===generation && dialog.value?.open) nativeDetails.value?.scrollIntoView({block:'start'})
    }
    const name = data.configuration?.[section]?.[0]?.name
    if (section === 'sprinklers' && objectId) {
      busy.value = false
      await nextTick()
      if (stamp === generation && dialog.value?.open) focusSprinkler(objectId)
    } else if (name) {
      const target = dialog.value?.querySelector(`[data-component-id="${CSS.escape(name)}"]`)
      if (target) { target.open = true; target.scrollIntoView({ block: 'start' }) }
    }
    if (section === 'surface_film') dialog.value?.querySelector('[data-section="surface_film"]')?.scrollIntoView({ block: 'start' })
    return { status: localDirty.value ? 'conflict' : 'ready' }
  } catch (e) {
    if (stamp !== generation) return { status: 'pending' }
    error.value = e.response?.data?.detail?.message || e.message
    return { status: 'failed', detail: error.value }
  }
  finally { if (stamp === generation) busy.value = false }
}
async function addDraftComponent(section) {
  if (!['ignitors', 'sprinklers', 'materials'].includes(section)) return { status: 'failed', detail: 'Unsupported draft section.' }
  const opened = await open(section)
  if (opened?.status !== 'ready' || incoming.value || localDirty.value || !document.value) {
    error.value = 'Review or save the current configuration draft before adding another object.'
    return { status: 'failed', detail: opened?.detail || error.value }
  }
  const config = JSON.parse(text.value)
  const existing = new Set((config[section] || []).map(item => item.name))
  const stem = { ignitors: 'Ignitor', sprinklers: 'Sprinkler', materials: 'Material' }[section]
  let number = 1
  while (existing.has(`${stem}_${number}`)) number++
  const fields = section === 'ignitors'
    ? { position: 'm', area: 'm2', fuel_species: null, duration: 's' }
    : section === 'sprinklers'
      ? { position: 'm', mass_flow: 'kg/s', activation_mode: null, parcels_per_second: '1/s' }
      : { geometry_targets: null }
  const parameters = Object.fromEntries(Object.entries(fields).map(([key, unit]) =>
    [key, { value: null, unit, status: 'unknown', source: null, page: null, note: '' }]))
  config[section] ||= []
  config[section].push({ name: `${stem}_${number}`, object_id: `${section}_${crypto.randomUUID().replaceAll('-', '')}`, target: null, parameters })
  text.value = JSON.stringify(config, null, 2)
  draftNotice.value = `${stem}_${number} is an unsaved intent. Review, preview and save this configuration; no physical source is generated.`
  activePage.value = 'review'
  if (section === 'sprinklers') {
    await nextTick()
    if (dialog.value?.open) focusSprinkler(config.sprinklers.at(-1).object_id)
  } else if (jsonDetails.value) jsonDetails.value.open = true
  return { status: 'draft', name: `${stem}_${number}` }
}
async function submit(apply) {
  if (incompletePosition.value) return { status: 'failed', detail: uiText('results.invalidPosition') }
  if (incoming.value) { error.value = 'A newer saved revision is available. Review the difference before saving.'; return { status: 'failed', detail: error.value } }
  if (props.dirty) { error.value = 'Save or discard the browser draft first.'; return { status: 'failed', detail: error.value } }
  const stamp = generation, doc = document.value, submittedText = text.value
  busy.value = true; error.value = ''
  try {
    const action = { kind: 'save_case_configuration', configuration: JSON.parse(submittedText) }
    const controlErrors = runControlIssues(action.configuration)
    if (controlErrors.length) throw new Error(controlErrors.join(' '))
    if (apply) action.preview_id = preview.value.preview_id
    const { data } = await axios.post('/api/codex-bridge/execute', {
      case_id: doc.case_id, expected_revision: doc.revision, request_id: crypto.randomUUID(), action, preview: !apply,
    }, { headers })
    if (stamp !== generation) return { status: 'pending' }
    if (apply) {
      if (data.status !== 'applied') throw new Error(`${data.status}: ${JSON.stringify(data.error || data.recovery)}`)
      const { data: saved } = await axios.get(`/api/codex-bridge/cases/${doc.case_id}`, { headers })
      if (stamp !== generation) return { status: 'pending' }
      const newerDraft = text.value !== submittedText ? text.value : null
      acceptDocument({ ...saved.configuration, case_id: saved.case_id, revision: saved.revision }, true)
      if (newerDraft !== null) {
        text.value = newerDraft
        draftNotice.value = 'Earlier edits saved; newer browser edits remain unsaved.'
      }
      emit('saved', saved, data.revision); preview.value = null
      return newerDraft !== null ? { status: 'partial', saved, detail: draftNotice.value } : { status: 'saved', saved }
    } else {
      if (text.value !== submittedText) return { status: 'not_applied', detail: 'Inputs changed during preview; review and preview again.' }
      preview.value = data; activePage.value = 'review'; return { status: 'preview', preview: data }
    }
  } catch (e) { if (stamp === generation) error.value = e.response?.data?.detail?.message || e.message; return { status: 'failed', detail: error.value } }
  finally { if (stamp === generation) busy.value = false }
}
async function saveCurrent() {
  // A confirmed Physics preview covers configuration only, including after tab recovery.
  const physicsOnly = nativeForm.value?.profile && localDirty.value && Object.entries(boundaryContext.value.configuration?.parameters || {})
    .some(([key, item]) => item?.source === 'Workbench manual form · Physics'
      && item.value !== document.value?.configuration?.parameters?.[key]?.value)
  if (!physicsOnly && nativeForm.value?.profile && (localDirty.value || formInvalid.value)) return saveAndUpdateFiles()
  if (formInvalid.value) return { status: 'failed', detail: error.value || 'Correct the manual form before saving.' }
  if (!localDirty.value) return { status: 'saved' }
  if (incoming.value || props.dirty || !document.value) {
    await open()
    return { status: 'failed', detail: 'Review the newer revision or other browser edits before saving Engineering draft.' }
  }
  const result = await submit(false)
  if (result?.status !== 'preview') return result
  if ((result.preview?.changes || []).some(change => change.name === 'freeform.scad')) {
    await open()
    return { status: 'review_required', detail: 'Review the geometry preview in Engineering draft before applying.' }
  }
  return submit(true)
}
async function prepare(mode, approvals = null) {
  if (!document.value && props.saved?.configuration) acceptDocument({ ...props.saved.configuration, case_id: props.saved.case_id, revision: props.saved.revision })
  if (localDirty.value || formInvalid.value || props.dirty || incoming.value || !document.value)
    return { status: 'failed', detail: 'Review unsaved form or browser changes before preparing native files.' }
  const stamp = generation, doc = document.value
  busy.value = true; error.value = ''
  const current = () => stamp === generation && document.value?.revision === doc.revision && !localDirty.value && !incoming.value
  try {
    if (mode === 'assess') {
      const { data } = await axios.get(`/api/codex-bridge/cases/${doc.case_id}/preparation`, { headers })
      if (current()) assessment.value = data
      return current() ? { status: 'assessed', assessment: data } : { status: 'pending' }
    }
    const action = { kind: 'prepare_case' }
    if (approvals) action.approved_overwrites = approvals
    if (mode === 'apply' && nativePreview.value?.request?.action?.approved_overwrites)
      action.approved_overwrites = nativePreview.value.request.action.approved_overwrites
    if (mode === 'apply') action.preview_id = nativePreview.value.preview_id
    const { data } = await axios.post('/api/codex-bridge/execute', {
      case_id: doc.case_id, expected_revision: doc.revision, request_id: crypto.randomUUID(), action, preview: mode !== 'apply',
    }, { headers })
    if (!current()) return { status: 'pending' }
    if (mode === 'apply') {
      if (data.status !== 'applied') throw new Error(`${data.status}: ${JSON.stringify(data.error || data.recovery)}`)
      const { data: saved } = await axios.get(`/api/codex-bridge/cases/${doc.case_id}`, { headers })
      if (!current()) return
      acceptDocument({ ...saved.configuration, case_id: saved.case_id, revision: saved.revision })
      emit('saved', saved); nativePreview.value = null
      return { status: 'applied', saved }
    } else { nativePreview.value = data; nativeConflict.value = null; return { status: 'preview', preview: data } }
  } catch (e) {
    if (stamp === generation) {
      error.value = e.response?.data?.detail?.message || e.message
      if (e.response?.data?.detail?.code === 'native_input_conflict') nativeConflict.value = e.response.data.detail.files
      if (current() && e.response?.data?.detail?.assessment) assessment.value = e.response.data.detail.assessment
      if (nativeConflict.value?.length) {
        activePage.value = 'review'
        await nextTick()
        if (nativeDetails.value) nativeDetails.value.open = true
      }
    }
    return { status: 'failed', detail: error.value }
  } finally { if (stamp === generation) busy.value = false }
}
async function saveAndUpdateFiles() {
  if (busy.value || !nativeForm.value?.profile || !document.value) return { status: 'failed', detail: 'Select a supported manual profile first.' }
  if (formInvalid.value) return { status: 'failed', detail: error.value || 'Correct the manual form before saving.' }
  if (incoming.value || props.dirty) return { status: 'failed', detail: 'Review the newer revision or other browser edits before saving.' }
  const caseId = document.value.case_id
  let configurationSaved = false
  if (localDirty.value) {
    const checked = await submit(false)
    if (checked.status !== 'preview') return checked
    if ((checked.preview.changes || []).some(change => change.name === 'freeform.scad')) {
      error.value = 'Geometry source changes need separate review; no configuration was saved.'
      return { status: 'review_required', detail: error.value }
    }
    const saved = await submit(true)
    if (saved.status !== 'saved') return saved
    configurationSaved = true
  }
  if (document.value?.case_id !== caseId || localDirty.value || incoming.value)
    return { status: 'partial', detail: 'Earlier changes saved; newer browser edits remain unsaved.' }
  const assessed = await prepare('assess')
  if (assessed.status !== 'assessed' || !assessed.assessment.can_generate) {
    draftNotice.value = `Configuration ${configurationSaved ? 'saved' : 'unchanged'}; native files not updated. Review preparation findings.`
    activePage.value = 'review'; nativeDetails.value.open = true
    return { status: 'partial', detail: draftNotice.value }
  }
  const reviewed = await prepare('preview')
  if (reviewed.status !== 'preview') {
    draftNotice.value = `Configuration ${configurationSaved ? 'saved' : 'unchanged'}; native files not updated. ${reviewed.detail || 'Review preparation status.'}`
    activePage.value = 'review'; nativeDetails.value.open = true
    return { status: 'partial', detail: draftNotice.value }
  }
  const files = (reviewed.preview.changes || []).map(change => change.name).filter(name => name !== '.prepfoam/preparation.json')
  const applied = await prepare('apply')
  if (applied.status !== 'applied') {
    draftNotice.value = `Configuration ${configurationSaved ? 'saved' : 'unchanged'}; native files not updated. ${applied.detail || 'Check the server operation.'}`
    activePage.value = 'review'; nativeDetails.value.open = true
    return { status: 'partial', detail: draftNotice.value }
  }
  await nextTick()
  draftNotice.value = `Saved configuration and updated ${files.length} native files. Mesh and solver were not run.`
  return { status: 'saved', saved: applied.saved }
}
async function previewApprovedNative() {
  const files = nativeConflict.value || []
  if (!files.length || !window.confirm(`Replace ${files.map(file => file.name).join(', ')} with generated versions? The originals will be snapshotted.`)) return
  await prepare('preview', Object.fromEntries(files.map(file => [file.name, file.current_sha256])))
}
async function readNativeValues() {
  if (!document.value && props.saved?.configuration) acceptDocument({ ...props.saved.configuration, case_id: props.saved.case_id, revision: props.saved.revision })
  if (busy.value || localDirty.value || formInvalid.value || props.dirty || incoming.value || !document.value) return
  const stamp = generation, doc = document.value
  busy.value = true; error.value = ''; adoptionPreview.value = null
  try {
    const { data } = await axios.post(`/api/codex-bridge/cases/${doc.case_id}/native-adoption`, {
      expected_revision: doc.revision, request_id: crypto.randomUUID(), preview: true,
    }, { headers })
    if (stamp !== generation || document.value?.revision !== doc.revision || localDirty.value) return
    adoptionPreview.value = data
    if (data.adoption?.status === 'already_synchronized') draftNotice.value = 'Supported file values already match the saved manual settings.'
  } catch (e) {
    if (stamp === generation) error.value = e.response?.data?.detail?.message || e.message
  } finally { if (stamp === generation) busy.value = false }
}
async function adoptNativeValues() {
  const doc = document.value, review = adoptionPreview.value
  if (busy.value || !doc || !review || localDirty.value || formInvalid.value || props.dirty || incoming.value) return
  const stamp = generation, submittedText = text.value
  busy.value = true; error.value = ''
  try {
    const { data } = await axios.post(`/api/codex-bridge/cases/${doc.case_id}/native-adoption`, {
      expected_revision: doc.revision, request_id: crypto.randomUUID(), preview: false, preview_id: review.preview_id,
    }, { headers })
    if (data.status !== 'applied') throw new Error(`${data.status}: ${JSON.stringify(data.error || data.recovery)}`)
    const { data: saved } = await axios.get(`/api/codex-bridge/cases/${doc.case_id}`, { headers })
    if (stamp !== generation || document.value?.case_id !== doc.case_id) return
    const newerDraft = text.value !== submittedText ? text.value : null
    acceptDocument({ ...saved.configuration, case_id: saved.case_id, revision: saved.revision }, true)
    if (newerDraft !== null) {
      text.value = newerDraft
      draftNotice.value = 'Native values were adopted; newer browser edits remain unsaved.'
    } else draftNotice.value = 'Supported file values adopted into saved settings. Native files were not rewritten.'
    adoptionPreview.value = null
    emit('saved', saved)
  } catch (e) {
    if (stamp === generation) error.value = e.response?.data?.detail?.message || e.message
  } finally { if (stamp === generation) busy.value = false }
}
function hydrateSavedDocument() {
  if (!document.value && props.saved?.configuration)
    acceptDocument({ ...props.saved.configuration, case_id: props.saved.case_id, revision: props.saved.revision })
}
const runtimeCheck = ref(null)
watch([()=>props.saved?.case_id,()=>props.saved?.revision,()=>props.saved?.configuration?.configuration?.editor_origin],
  async ([id,,origin],_,cleanup)=>{
    runtimeCheck.value=null
    if (!id || !['manual_box_v1','backward_step_v1'].includes(origin)) return
    const abort=new AbortController()
    cleanup(()=>abort.abort())
    try {
      const {data}=await axios.get(`/api/codex-bridge/cases/${id}/preparation`,{headers,signal:abort.signal})
      if(!abort.signal.aborted)runtimeCheck.value=data
    } catch {
      if(!abort.signal.aborted)runtimeCheck.value={unavailable:true}
    }
  },{immediate:true})
const meshAssessment=computed(()=>assessment.value || runtimeCheck.value)
const setupRequired = computed(() => !!meshAssessment.value?.environment && meshAssessment.value.environment.status !== 'ready')
const runtimeMissing = computed(() => meshAssessment.value?.findings?.some(f=>f.code==='installation_unavailable'))
const meshBlockReason = computed(() => {
  const doc = document.value || props.saved?.configuration
  if (!props.saved?.case_id) return 'Select a saved Case first.'
  if (incoming.value || nativeConflict.value?.length) return 'Resolve the saved revision or native file conflict first.'
  if (localDirty.value || formInvalid.value || props.dirty) return 'Save or review unsaved settings first.'
  if (document.value && (document.value.case_id !== props.saved.case_id || document.value.revision !== props.saved.revision))
    return 'Reload the current saved Case revision first.'
  if (setupRequired.value) return tr('Configure the Case environment first','请先配置算例运行环境')
  if (runtimeMissing.value) return tr('OpenFOAM installation unavailable','OpenFOAM 环境不可用')
  if (meshAssessment.value?.can_generate === false) return tr('Review preparation findings','请核对准备检查项')
  if (doc?.preparation?.status !== 'native_generated') return tr('Preview and apply current native inputs first.','请先预览并应用原生输入。')
  if (doc.configuration?.backward_step && doc.configuration.solver_profile !== 'simpleFoam-v2206') return 'This step profile is unsupported.'
  if (busy.value || meshRefreshing.value) return 'Waiting for the current request.'
  if (meshUncertain.value || meshJob.value?.status === 'unknown') return 'The existing mesh request is uncertain; refresh or inspect it before retrying.'
  if (meshBlocking.value) return uiText('run.meshTaskBlocking')
  return ''
})
async function refreshMeshJob(caseId = props.saved?.case_id) {
  hydrateSavedDocument()
  if (!caseId || caseId !== document.value?.case_id || caseId !== props.saved?.case_id) return
  const stamp = generation, revision = document.value.revision, readStamp = ++meshReadGeneration
  const current = () => readStamp === meshReadGeneration && stamp === generation && document.value?.case_id === caseId
    && props.saved?.case_id === caseId
  meshRefreshing.value = true
  clearTimeout(meshTimer)
  try {
    const { data } = await axios.get('/api/codex-bridge/operations', { headers, params: { case_id: caseId } })
    if (!current()) return
    const operations = data.operations?.filter(row => row.case_id === caseId && row.request?.action?.kind === 'generate_blockmesh') || []
    meshUncertain.value = operations.some(row => ['unknown', 'started'].includes(row.status))
    const operation = operations.find(row => row.job_id)
    if (!operation) { meshJob.value = null; meshError.value = ''; return }
    const response = await axios.get(`/api/codex-bridge/jobs/${operation.job_id}`, { headers })
    if (!current()) return
    meshJob.value = { ...response.data, operation_id: operation.operation_id }
    meshError.value = ''
    if (meshBlocking.value) meshTimer = setTimeout(() => refreshMeshJob(caseId), 2000)
    else if (meshJob.value.status === 'done') {
      const saved = await axios.get(`/api/codex-bridge/cases/${caseId}`, { headers })
      if (!current() || props.saved?.revision !== revision || document.value?.revision !== revision) return
      acceptDocument({ ...saved.data.configuration, case_id: caseId, revision: saved.data.revision })
      emit('saved', saved.data)
    }
    return meshJob.value
  } catch (e) {
    if (!current()) return
    meshError.value = `Task status unavailable; the server task was not restarted: ${e.response?.data?.detail?.message || e.message}`
    meshTimer = setTimeout(() => refreshMeshJob(caseId), 4000)
  } finally { if (readStamp === meshReadGeneration && stamp === generation) meshRefreshing.value = false }
}
async function generateSmallMesh() {
  hydrateSavedDocument()
  if (meshBlockReason.value) return
  const doc = document.value, stamp = generation
  const current = () => stamp === generation && document.value?.case_id === doc.case_id
    && props.saved?.case_id === doc.case_id && props.saved?.revision === doc.revision && document.value?.revision === doc.revision
    && !localDirty.value && !formInvalid.value && !props.dirty && !incoming.value && !nativeConflict.value?.length
  const key = `ofw-native-mesh:${doc.case_id}`
  const meshKey = JSON.stringify(doc.configuration.backward_step || doc.configuration.geometry)
  let cached = draftStorage()?.getItem(key), requestId = null
  try { cached = cached ? JSON.parse(cached) : null } catch { cached = { request_id: cached } }
  requestId = cached?.request_id
  busy.value = true; meshError.value = ''; meshAdmission.value = null
  try {
    await refreshMeshJob(doc.case_id)
    if (!current() || meshError.value || meshUncertain.value || meshBlocking.value) return
    if (requestId) {
      let existing
      try { existing = (await axios.get(`/api/codex-bridge/requests/${requestId}`, { headers })).data }
      catch (lookupError) { if (lookupError.response?.status !== 404) throw lookupError }
      if (!current()) return
      if (existing?.job_id && meshJob.value?.job_id === existing.job_id)
        existing = { ...existing, status: meshJob.value.status === 'done' ? 'completed' : meshJob.value.status }
      if (existing && !['failed','completed','done','cancelled','queue_timeout','resource_unavailable','unsupported'].includes(existing.status)) {
        meshError.value = existing.status === 'unknown' ? 'Task result is uncertain; inspect this request before retrying.'
          : 'The existing request is retained; refresh its task status before retrying.'
        return
      }
      if (existing?.status === 'completed' && (cached.mesh_key === meshKey || (!cached.mesh_key && existing.request?.expected_revision === doc.revision))) {
        meshError.value = 'This mesh request completed. Change and save mesh settings, then reprepare native inputs before regenerating.'
        return
      }
      draftStorage()?.removeItem(key); requestId = null
    }
    const base = { case_id: doc.case_id, expected_revision: doc.revision, action: { kind: 'generate_blockmesh' } }
    const preview = await axios.post('/api/codex-bridge/execute', { ...base, preview: true, request_id: crypto.randomUUID().replaceAll('-', '') }, { headers })
    if (!current()) return
    if (preview.data.status !== 'not_executed') throw new Error('Mesh preflight did not approve this request.')
    meshAdmission.value = preview.data.plan?.admission
    if (meshAdmission.value?.can_queue !== true) { meshError.value = admissionReason(meshAdmission.value) || uiText('run.nativeAdmissionMissing'); return }
    if (!window.confirm(uiText('run.meshConfirm'))) return
    if (!current()) return
    requestId = crypto.randomUUID().replaceAll('-', '')
    draftStorage()?.setItem(key, JSON.stringify({ request_id: requestId, revision: doc.revision, mesh_key: meshKey }))
    const { data } = await axios.post('/api/codex-bridge/execute', { ...base, request_id: requestId, confirm: true }, { headers })
    if (!current()) return
    if (!['queued','confirmed','running','completed'].includes(data.status)) throw new Error(`Mesh task ${data.status}: ${JSON.stringify(data.error || '')}`)
    await refreshMeshJob(doc.case_id)
  } catch (e) {
    if (!current()) return
    meshError.value = e.response?.data?.detail?.message || e.message
    if (requestId) {
      try {
        await axios.get(`/api/codex-bridge/requests/${requestId}`, { headers })
        if (current()) await refreshMeshJob(doc.case_id)
      } catch { if (current()) meshError.value += ' Result uncertain; the same request ID is retained for status lookup.' }
    }
  } finally { if (stamp === generation) busy.value = false }
}
async function cancelMeshJob() {
  const id=meshJob.value?.job_id, caseId=props.saved?.case_id
  if (!id || !meshBlocking.value) return
  try {
    await axios.post(`/api/codex-bridge/jobs/${id}/cancel`, {}, { headers })
    if (meshJob.value?.job_id===id && props.saved?.case_id===caseId) await refreshMeshJob(caseId)
  } catch (e) { meshError.value=e.response?.data?.detail?.message || e.message }
}
function meshStateText(state) {
  switch(state) {
    case 'confirmed': case 'queued': return uiText('run.queueQueued')
    case 'leased_intent': return uiText('run.nativeLeaseHeld')
    case 'unit_dispatching': return uiText('run.nativeDispatching')
    case 'worker_bootstrap': case 'preparing': return uiText('run.queuePreparing')
    case 'running': return uiText('run.queueRunning')
    case 'handoff': return uiText('run.nativeHandoff')
    case 'terminating': return uiText('run.nativeTerminating')
    case 'cancelled': return uiText('run.nativeCancelled')
    case 'done': return uiText('run.queueDone')
    case 'failed': return uiText('run.queueFailed')
    case 'unsupported': return uiText('run.queueUnsupported')
    case 'resource_unavailable': return uiText('run.queueResourceUnavailable')
    case 'queue_timeout': return uiText('run.queueQueueTimeout')
    default: return uiText('run.nativeObservationUnknown')
  }
}
async function exportNative() {
  const doc = document.value
  if (!doc || localDirty.value || incoming.value || props.dirty) return
  busy.value = true
  error.value = ''
  try {
    const response = await axios.get(`/api/codex-bridge/cases/${encodeURIComponent(doc.case_id)}/native-export`, {
      headers, params: { expected_revision: doc.revision }, responseType: 'blob',
    })
    const url = URL.createObjectURL(response.data)
    const link = window.document.createElement('a')
    link.href = url
    link.download = `${props.saved?.name || 'openfoam-case'}-native.zip`
    window.document.body.appendChild(link)
    link.click()
    link.remove()
    setTimeout(() => URL.revokeObjectURL(url), 30_000)
  } catch (e) {
    error.value = e.response?.data?.detail?.message || e.message
  } finally { busy.value = false }
}
function download() {
  const url = URL.createObjectURL(new Blob([JSON.stringify(document.value.configuration, null, 2)], { type: 'application/json' }))
  const a = window.document.createElement('a'); a.href = url; a.download = `configuration-v${document.value.configuration.schema_version}.json`; a.click(); URL.revokeObjectURL(url)
}
const boundaryContext = computed(() => {
  const id = props.saved?.case_id
  let configuration = props.saved?.configuration?.configuration || null
  if (document.value?.case_id === id && text.value) {
    try { configuration = JSON.parse(text.value) } catch { configuration = null }
  }
  return { case_id: id, case_path: props.saved?.case_path, revision: props.saved?.revision, configuration,
    preparation: (document.value?.case_id===id ? document.value : props.saved?.configuration)?.preparation,
    form: document.value?.case_id === id ? nativeForm.value : boxFormFromConfiguration(configuration),
    dirty: localDirty.value || formInvalid.value, invalid: formInvalid.value,
    busy: busy.value, error: error.value, incoming: Boolean(incoming.value) }
})
// Edit only the configuration draft. Missing coordinates must never become implied zeroes.
const sprinklerDrafts = computed(() => {
  const items = boundaryContext.value.configuration?.sprinklers
  if (!Array.isArray(items)) return []
  return items.filter(item => item && typeof item.name === 'string').map(item => {
    const position = item.parameters?.position
    const coords = position?.value
    const editable = (item.parameters == null || (typeof item.parameters === 'object' && !Array.isArray(item.parameters))) &&
      (position?.unit === 'm' || (!position?.unit && coords == null)) &&
      (coords == null || (Array.isArray(coords) && coords.length === 3))
    return { id: componentIdentity(item, 'sprinklers'), name: item.name, editable, coords }
  })
})
const incompletePosition = computed(() => sprinklerDrafts.value.some(row =>
  row.editable && row.coords && !row.coords.every(Number.isFinite)))
function editSprinkler(id, axis, input) {
  if (busy.value || incoming.value) return
  const draft = JSON.parse(text.value)
  const index = draft.sprinklers.findIndex(item => item && componentIdentity(item, 'sprinklers') === id)
  if (index < 0) return
  if (axis === 'remove') {
    draft.sprinklers.splice(index, 1)
    draftNotice.value = tr('Removed from draft', '已从草稿移除')
  } else {
    const head = draft.sprinklers[index]
    head.parameters ||= {}
    const coords = head.parameters.position?.value ?? [null, null, null]
    coords[axis] = Number.isFinite(input.valueAsNumber) ? input.valueAsNumber : null
    const empty = coords.every(value => value === null)
    head.parameters.position = { value: empty ? null : coords, unit: 'm', status: empty ? 'unknown' : 'user',
      source: empty ? null : 'Workbench manual form', page: null, note: '' }
  }
  text.value = JSON.stringify(draft, null, 2)
}
function editBoundary({ case_id, patch, role, mode, speed, vector, schedule, thermalCondition, temperature, pressure, backflowTemperature }) {
  if (case_id !== props.saved?.case_id) return
  if (!document.value && props.saved?.configuration)
    acceptDocument({ ...props.saved.configuration, case_id, revision: props.saved.revision })
  if (document.value?.case_id !== case_id || !nativeForm.value || busy.value || incoming.value) return
  const form = nativeForm.value
  const side = document.value.configuration.boundaries.find(row => row.name === patch)?.target
  if (!Object.hasOwn(form.boundaries, side)) return
  if (role !== undefined) {
    form.boundaries[side].role = role
    if (side === 'xmin' && role !== 'inlet') form.inletMode = 'fixed'
  }
  if (thermalCondition !== undefined) form.boundaries[side].thermalCondition = thermalCondition
  if (temperature !== undefined) {
    if (form.boundaries[side].role === 'wall') form.wallTemperature = temperature
    else if (form.boundaries[side].role === 'inlet') form.inletTemperature = temperature
  }
  if (pressure !== undefined) form.outletPressure = pressure
  if (backflowTemperature !== undefined) form.backflowTemperature = backflowTemperature
  if (side === 'xmin' && mode !== undefined) {
    form.inletMode = mode
    if (mode === 'constant_uniform') form.inletSchedule = [[0, Number(form.inletSpeed)]]
    else if (mode !== 'fixed' && form.inletSchedule.length < 2)
      form.inletSchedule = [[0, 0], [Number(form.endTime), Number(form.inletSpeed)]]
  }
  if (speed !== undefined) form.inletSpeed = speed
  if (vector !== undefined) { form.inletVector = vector; form.inletSpeed = vector[0] }
  if (schedule !== undefined) form.inletSchedule = schedule
  updateNativeForm()
}
function editSetup({ case_id, key, value }) {
  if (case_id !== props.saved?.case_id) return
  if (!document.value && props.saved?.configuration)
    acceptDocument({ ...props.saved.configuration, case_id, revision: props.saved.revision })
  if (document.value?.case_id !== case_id || !nativeForm.value || busy.value || incoming.value) return
  nativeForm.value = changeBoxSetting(nativeForm.value, key, value)
  updateNativeForm()
}
function editRunControl({case_id,key,value,unit}) {
  if (!RUN_CONTROL_KEYS.includes(key) || case_id !== props.saved?.case_id) return
  if (!document.value && props.saved?.configuration)
    acceptDocument({...props.saved.configuration,case_id,revision:props.saved.revision})
  if (document.value?.case_id !== case_id || busy.value || incoming.value) return
  const nativeKey={end_time:'endTime',delta_t:'deltaT',write_interval:'writeInterval'}[key]
  if (nativeForm.value && nativeKey) {editSetup({case_id,key:nativeKey,value});return}
  try {
    const configuration=JSON.parse(text.value)
    configuration.parameters ||= {}
    const prior=configuration.parameters[key] || {}
    configuration.parameters[key]={...prior,value:value === '' ? null : value,unit:prior.unit || unit,
      status:value === '' ? 'unknown' : 'user',source:'Manual run controls'}
    text.value=JSON.stringify(configuration,null,2)
    error.value=''
  } catch (e) {error.value=e.message}
}
function stageGeometryBoundarySets({case_id,sets}) {
  if(case_id!==props.saved?.case_id)throw new Error('The Case changed. Review the selected surfaces again.')
  if(!document.value && props.saved?.configuration)
    acceptDocument({...props.saved.configuration,case_id,revision:props.saved.revision})
  if(document.value?.case_id!==case_id || busy.value || incoming.value || formInvalid.value)
    throw new Error('Review the current configuration revision before editing surface roles.')
  const configuration=JSON.parse(text.value)
  if(configuration.schema_version!==2 || configuration.editor_origin)throw new Error('Use the dedicated boundary editor for this managed Case.')
  configuration.geometry_boundary_sets=sets
  text.value=JSON.stringify(configuration,null,2)
  error.value=''
}
function runControlDraft() {
  const context=boundaryContext.value
  if (!context.dirty || context.busy || context.incoming || context.invalid || !context.configuration) return null
  if (!onlyRunControlsChanged(context.configuration,JSON.parse(baseText.value || 'null'))) return null
  return {case_id:context.case_id,revision:document.value?.revision,configuration:context.configuration}
}
function stagePhysics({ case_id, revision, captured, draft }) {
  const context = boundaryContext.value
  if (!case_id || case_id !== context.case_id || !revision || revision !== context.revision ||
      context.busy || context.invalid || context.incoming || props.dirty || nativeConflict.value?.length ||
      !context.configuration || captured !== JSON.stringify(context.configuration))
    throw new Error(tr('Case or draft changed. Review the physics settings again.', '算例或草稿已更改，请重新核对物理设置。'))
  if (!document.value && props.saved?.configuration)
    acceptDocument({ ...props.saved.configuration, case_id, revision })
  if (document.value?.case_id !== case_id || document.value.revision !== revision)
    throw new Error(tr('Review the current saved revision.', '请核对当前保存版本。'))
  const next = applyPhysics(JSON.parse(text.value), draft)
  if (next.editor_origin === 'manual_box_v1') {
    const form = boxFormFromConfiguration(next)
    if (!nativeForm.value || !form) throw new Error(tr('Review the managed box form.', '请核对教学箱体设置。'))
    nativeForm.value = form
    lastNativeText = JSON.stringify(next, null, 2)
  }
  text.value = JSON.stringify(next, null, 2)
  error.value = ''
}
function stageRegionModel({case_id,model}) {
  if(case_id!==props.saved?.case_id)throw new Error('The Case changed. Review region assignments again.')
  if(!document.value && props.saved?.configuration)
    acceptDocument({...props.saved.configuration,case_id,revision:props.saved.revision})
  if(document.value?.case_id!==case_id || busy.value || incoming.value || formInvalid.value)
    throw new Error('Review the current configuration revision before editing regions.')
  const configuration=JSON.parse(text.value)
  if(configuration.editor_origin)throw new Error('Use a multi-region Case; this managed box or step retains its own generator.')
  configuration.region_model=model
  text.value=JSON.stringify(configuration,null,2)
  error.value=''
}
function acknowledgeRunControls(saved,captured) {
  if (saved.case_id !== props.saved?.case_id || document.value?.case_id !== captured.case_id
      || JSON.stringify(boundaryContext.value.configuration) !== JSON.stringify(captured.configuration)) return false
  acceptDocument({...saved.configuration,case_id:saved.case_id,revision:saved.revision},true)
  return true
}
async function suggestionContext() {
  if (!document.value && props.saved?.configuration)
    acceptDocument({ ...props.saved.configuration, case_id: props.saved.case_id, revision: props.saved.revision })
  const stamp = generation, captured = text.value, doc = document.value
  if (!doc || incoming.value || busy.value) throw new Error('Load and review saved configuration first.')
  const hash = await draftHash(captured)
  if (stamp !== generation || captured !== text.value) throw new Error('Draft changed while capturing context.')
  return { case_id: doc.case_id, base_revision: doc.revision, draft_hash: hash,
    draft_dirty: localDirty.value || formInvalid.value, source_dirty: props.dirty,
    configuration: JSON.parse(captured) }
}
const stepDraft = computed(() => {
  try { const draft = JSON.parse(text.value); return draft.backward_step ? draft : null } catch { return null }
})
function stageStep(configuration) {
  if (!props.saved?.case_id || configuration.solver_profile !== 'simpleFoam-v2206' || !configuration.backward_step)
    throw new Error('The current Case does not support this step setup.')
  if (!document.value) acceptDocument({ ...props.saved.configuration, case_id: props.saved.case_id, revision: props.saved.revision })
  if (incoming.value || document.value.case_id !== props.saved.case_id) throw new Error('Review the newer saved revision before editing this setup.')
  text.value = JSON.stringify(configuration, null, 2)
}
const stepDirty = computed(() => localDirty.value || props.dirty || Boolean(incoming.value))
defineExpose({ open, synchronize, addDraftComponent, saveCurrent, boundaryContext, editBoundary, editSetup, editRunControl, runControlDraft, acknowledgeRunControls, stageGeometryBoundarySets, stageRegionModel, stagePhysics, suggestionContext,
  meshAssessment, runtimeMissing, setupRequired, generateSmallMesh, refreshMeshJob, cancelMeshJob, meshJob, meshError, meshBlockReason, meshRefreshing, meshBlocking, meshAdmission, meshStateText,
  stageStep, stepDraft, prepare, stepPreview: nativePreview, stepDirty, stepBusy: busy, stepError: error,
  readNativeValues, adoptNativeValues, stepAdoption: adoptionPreview })
</script>
<template>
  <button v-if="showTrigger" class="toolbar-icon" :disabled="!saved?.case_id" :title="uiText('project.engineeringDraft')" :aria-label="uiText('project.engineeringDraft')" @click="open()"><ClipboardList :size="18" /></button>
  <SettingsPage panel-role="dialog" ref="dialog" class="configuration-dialog" aria-label="Engineering configuration" @click="closeOnBackdrop">
    <header><h2>Engineering draft · {{ saved?.name }}</h2><button aria-label="Close engineering draft" @click="dialog.close()"><X :size="18" /></button></header>
    <p role="status" data-testid="preparation-status">{{ document?.preparation?.status === 'native_generated' ? 'Native inputs generated · Syntax checked · Runtime not validated' : document?.preparation?.status === 'stale' ? 'Native preparation outdated · Review changed inputs' : 'Configuration only · Dictionaries not prepared · Not runnable' }}</p>
    <p v-if="restoredDraft" role="status" data-testid="restored-configuration-draft">Unsaved configuration text was recovered from this browser tab. It has not been saved on the server.</p>
    <section v-if="incoming" class="draft-conflict" data-testid="configuration-conflict">
      <p role="status">Saved configuration changed. Your local JSON is retained.</p>
      <details><summary>Compare saved version and local draft</summary><p>Server revision {{ incoming.revision }}</p><pre>{{ JSON.stringify(incoming.configuration, null, 2) }}</pre><p>Local draft · base {{ document?.revision || 'initial load' }}</p><pre>{{ text }}</pre></details>
      <button @click="error = 'Local draft retained; saving remains blocked until the newer version is reviewed.'">Keep local draft</button>
      <button @click="acceptDocument(incoming, true); error = ''">Load server version</button>
    </section>
    <PropertyTabs v-model="activePage" :items="propertyPages" id="engineering" panel-id="engineering-panel" :label="uiText('project.engineeringPages')" />
    <div class="configuration-body" role="tabpanel" id="engineering-panel" :aria-labelledby="`engineering-tab-${activePage}`">
    <div v-if="componentCounts.length || document?.configuration?.surface_film" v-show="activePage === 'review'" class="draft-counts">
      <span v-for="row in componentCounts" :key="row.group">{{ row.group }}: {{ row.count }}</span>
      <span v-if="document?.configuration?.surface_film">film intent: recorded</span></div>
    <section v-if="!nativeForm && activePage !== 'review'" class="configuration-summary">
      <h3>{{ propertyPages.find(page => page.id === activePage)?.label }}</h3>
      <p v-if="activePage === 'model'">{{ document?.configuration?.solver_profile || 'No versioned solver profile selected' }}</p>
      <template v-if="activePage === 'boundary'">
        <details v-for="boundary in document?.configuration?.boundaries || []" :key="boundary.name" open><summary>{{ boundary.name }}</summary>
          <table><tbody><tr v-for="(parameter, name) in boundary.parameters" :key="name"><td>{{ name }}</td><td>{{ parameterValue(parameter) }} {{ parameter.unit }}</td></tr></tbody></table>
        </details>
        <p v-if="!document?.configuration?.boundaries?.length">Inspect native boundary and initial fields through the Simulation Tree.</p>
      </template>
      <table v-else-if="genericParameters.length"><tbody><tr v-for="[name, parameter] in genericParameters" :key="name"><td>{{ name }}</td><td>{{ parameterValue(parameter) }} {{ parameter.unit }}</td></tr></tbody></table>
      <p v-else>No settings are recorded on this page.</p>
      <button type="button" @click="editJson">Edit configuration JSON</button>
    </section>
    <section v-if="nativeForm" v-show="activePage !== 'review'" data-testid="native-box-form" class="box-form">
      <h3 v-show="activePage === 'model'">Manual box setup</h3>
      <p v-show="activePage === 'model'">Single-region rectangular laminar starter. Values are examples until reviewed; obstacles, turbulence and FM native generation are not supported here.</p>
      <label v-show="activePage === 'model'">Solver profile
        <select v-model="nativeForm.profile" @change="chooseProfile">
          <option value="">Choose a supported profile</option>
          <option value="pimpleFoam-v2206">pimpleFoam · v2206 · incompressible</option>
          <option value="buoyantPimpleFoam-v2206">buoyantPimpleFoam · v2206 · perfect gas</option>
        </select>
      </label>
      <template v-if="nativeForm.profile">
        <label v-show="activePage === 'model'">Fluid or mixture <input v-model="nativeForm.fluid" @input="updateNativeForm" /></label>
        <div class="box-fields">
          <label v-for="key in visibleCommonFields" :key="key">
            {{ formFields[key][0] }} <small>{{ ['outletPressure', 'initialPressure'].includes(key) ? (nativeForm.profile === 'pimpleFoam-v2206' ? 'm²/s²' : 'Pa') : formFields[key][1] }}</small>
            <input v-model.number="nativeForm[key]" type="number" :step="['nx', 'ny', 'nz'].includes(key) ? 1 : 'any'" @input="updateNativeForm" />
          </label>
          <label v-if="nativeForm.profile === 'pimpleFoam-v2206' && activePage === 'model'">{{ formFields.viscosity[0] }} <small>m²/s</small>
            <input v-model.number="nativeForm.viscosity" type="number" step="any" @input="updateNativeForm" />
          </label>
          <label v-for="key in nativeForm.profile === 'buoyantPimpleFoam-v2206' ? visibleThermalFields : []" :key="key">
            {{ formFields[key][0] }} <small>{{ formFields[key][1] }}</small>
            <input v-model.number="nativeForm[key]" type="number" step="any" @input="updateNativeForm" />
          </label>
          <label v-for="(axis, index) in activePage === 'boundary' ? ['X', 'Y', 'Z'] : []" :key="axis">Initial velocity {{ axis }} <small>m/s</small>
            <input v-model.number="nativeForm.initialU[index]" type="number" step="any" @input="updateNativeForm" />
          </label>
        </div>
        <section v-if="nativeForm.profile === 'pimpleFoam-v2206'" v-show="activePage === 'boundary'" class="inlet-editor" data-testid="inlet-function-editor">
          <h3>Inlet velocity</h3>
          <label>Boundary definition
            <select v-model="nativeForm.inletMode" @change="chooseInletMode">
              <option value="fixed">Uniform fixed value</option>
              <option value="constant_uniform">Uniform constant schedule</option>
              <option value="ramp_uniform">Uniform startup table</option>
              <option value="ramp_parabolic">Parabolic startup table</option>
            </select>
          </label>
          <div v-if="nativeForm.inletMode !== 'fixed'" class="inlet-time-rows">
            <div v-for="(row, index) in nativeForm.inletSchedule" :key="index" class="inlet-time-row">
              <label>Time <small>s</small><input v-model.number="row[0]" type="number" min="0" step="any" @input="updateNativeForm" /></label>
              <label>Mean Ux <small>m/s</small><input v-model.number="row[1]" type="number" min="0" step="any" @input="updateNativeForm" /></label>
              <button v-if="index && nativeForm.inletMode !== 'constant_uniform'" type="button" title="Remove time row" @click="nativeForm.inletSchedule.splice(index, 1); updateNativeForm()">{{ uiText('common.remove') }}</button>
            </div>
            <button v-if="nativeForm.inletMode !== 'constant_uniform' && nativeForm.inletSchedule.length < 16" type="button"
              @click="nativeForm.inletSchedule.push([nativeForm.inletSchedule.at(-1)[0] + 0.005, nativeForm.inletSchedule.at(-1)[1]]); updateNativeForm()">Add time row</button>
          </div>
          <InletFunctionPreview v-if="inletDefinition && !formInvalid" :definition="inletDefinition" :end-time="Number(nativeForm.endTime)"
            :cells-y="Number(nativeForm.ny)" @focus-patch="focusInlet" />
          <p v-if="document?.configuration?.inlet_function?.source === 'example'">Try with Codex: “{{ nativeForm.inletMode === 'ramp_parabolic' ? 'Make the inlet parabolic across Y and ramp the mean speed to 0.02 m/s.' : 'Set the channel inlet to a steady or linearly ramped 0.02 m/s.' }}”</p>
        </section>
        <h3 v-show="activePage === 'boundary'">Boundary sides</h3>
        <div v-show="activePage === 'boundary'" class="box-boundaries">
          <label v-for="side in BOX_SIDES" :key="side">{{ side }}
            <select v-model="nativeForm.boundaries[side].role" @change="updateNativeForm">
              <option value="inlet">Inlet</option><option value="outlet">Outlet</option><option value="wall">Wall</option>
              <option value="symmetry">Symmetry</option><option value="empty">Empty (paired Z only)</option>
            </select>
            <select v-if="nativeForm.profile === 'buoyantPimpleFoam-v2206' && nativeForm.boundaries[side].role === 'wall'"
              v-model="nativeForm.boundaries[side].thermalCondition" @change="updateNativeForm">
              <option value="adiabatic">Adiabatic</option><option value="fixed_temperature">Fixed temperature</option>
            </select>
          </label>
        </div>
        <p>Save and update files writes supported native inputs after checking for external edits. Mesh and solver are separate steps.</p>
      </template>
    </section>
    <div v-show="activePage === 'review'">
    <section v-if="sprinklerDrafts.length" class="box-form">
      <h3>{{ tr('Sprinkler positions', '喷头位置') }}</h3>
      <div v-for="head in sprinklerDrafts" :key="head.id" class="sprinkler-row" :data-sprinkler-id="head.id">
        <strong>{{ head.name }}</strong>
        <template v-if="head.editable">
          <label v-for="(axis, i) of ['X', 'Y', 'Z']" :key="axis">{{ axis }} (m)
            <input type="number" step="any" :aria-label="head.name + ' ' + axis + ' (m)'" :disabled="busy || !!incoming"
              :value="head.coords?.[i] ?? ''" @input="editSprinkler(head.id, i, $event.target)" />
          </label>
        </template>
        <small v-else class="col-span-3">{{ tr('Edit position in JSON', '在 JSON 中编辑位置') }}</small>
        <button type="button" :aria-label="tr('Remove ', '移除') + head.name" :title="tr('Remove from draft', '从草稿移除')"
          :disabled="busy || !!incoming" @click="editSprinkler(head.id, 'remove')"><Trash2 :size="15" /></button>
      </div>
      <p v-if="incompletePosition" role="alert">{{ uiText('results.invalidPosition') }}</p>
    </section>
    <details open data-testid="saved-parameter-evidence"><summary>Saved parameter evidence</summary>
      <details v-for="(group, index) in savedEvidenceGroups" :key="group.id" :open="index === 0"
               class="evidence-group" :data-component-id="group.id === 'case' ? undefined : group.name">
        <summary>
          <ChevronRight :size="14" class="group-chevron" aria-hidden="true" />
          <span class="group-name">{{ group.name }}</span>
          <small v-if="group.target" class="group-target">{{ group.target }}</small>
          <span class="group-counts">
            <small v-if="group.counts.required" class="count-required">{{ group.counts.required }} needed</small>
            <small v-if="group.counts.review" class="count-review">{{ group.counts.review }} review</small>
            <small v-if="group.counts.sourced" class="count-sourced">{{ group.counts.sourced }} sourced</small>
          </span>
        </summary>
        <table class="evidence-table"><thead><tr><th>Parameter</th><th>Value / unit</th><th>Status and source</th></tr></thead><tbody>
          <tr v-for="row in group.rows" :key="row.name" :class="`parameter-row--${row.state}`" :data-evidence-state="row.state">
            <td>{{ row.name }}</td>
            <td>{{ parameterValue(row.parameter) }} <small v-if="row.parameter.unit">{{ row.parameter.unit }}</small></td>
            <td>
              <span class="evidence-status">{{ row.state === 'required' ? 'Needs input' : row.state === 'review' ? 'Review' : row.parameter.status === 'user' ? 'User value' : 'Source recorded' }}</span>
              <small> · {{ row.parameter.status }}</small>
              <details v-if="row.parameter.source || row.parameter.page || row.parameter.note" class="source-details">
                <summary>Evidence</summary>
                <div v-if="row.parameter.source">{{ row.parameter.source }}</div>
                <div v-if="row.parameter.page">Page {{ row.parameter.page }}</div>
                <div v-if="row.parameter.note">{{ row.parameter.note }}</div>
              </details>
            </td>
          </tr>
        </tbody></table>
      </details>
      <p v-if="!savedEvidenceGroups.length">No saved parameter records.</p>
    </details>
    <section v-if="document?.configuration?.surface_film" data-section="surface_film"><h3>Surface film intent</h3><pre>{{ document.configuration.surface_film }}</pre></section>
    <details v-if="document?.preparation" ref="nativeDetails" data-testid="native-preparation"><summary>Native preparation</summary>
      <div class="preparation-actions">
        <button :disabled="busy || !document || dirty || localDirty || !!incoming" @click="prepare('assess')"><ListChecks :size="16" />Assess saved inputs</button>
        <button :disabled="busy || setupRequired || !assessment?.can_generate || dirty || localDirty || !!incoming" @click="prepare('preview')"><Eye :size="16" />Preview native files</button>
        <button :disabled="busy || setupRequired || !nativePreview || dirty || localDirty || !!incoming" @click="prepare('apply')"><FileCog :size="16" />Apply native files</button>
      </div>
      <div v-if="document.configuration?.editor_origin === 'manual_box_v1'" class="preparation-actions">
        <button :disabled="busy || dirty || localDirty || !!incoming" @click="readNativeValues">Read supported file values</button>
        <button :disabled="busy || dirty || localDirty || !!incoming || adoptionPreview?.adoption?.status !== 'review_required'" @click="adoptNativeValues">Adopt file values</button>
      </div>
      <details v-if="adoptionPreview?.adoption?.status === 'review_required'" open data-testid="native-adoption-review">
        <summary>Review native file values before adopting</summary>
        <p>Only the saved manual configuration changes. Native files remain unchanged; mesh and solver are not run.</p>
        <table><thead><tr><th>{{ uiText('results.field') }}</th><th>Saved setting</th><th>File value</th></tr></thead><tbody>
          <tr v-for="(field, i) in adoptionPreview.adoption.fields" :key="i"><td>{{ field.field }}</td><td>{{ field.before }}</td><td>{{ field.after }}</td></tr>
        </tbody></table>
        <details v-for="file in adoptionPreview.adoption.files" :key="file.name"><summary>{{ file.name }} · file hash {{ file.sha256.slice(0, 12) }}</summary><pre>{{ file.diff }}</pre></details>
      </details>
      <div v-if="document.preparation.status === 'native_generated'" class="preparation-actions">
        <button :disabled="!!meshBlockReason" @click="generateSmallMesh">Generate small mesh</button>
        <button @click="refreshMeshJob()">Refresh task status</button>
        <button :disabled="busy || dirty || localDirty || !!incoming" @click="exportNative">Export native 0/constant/system</button>
      </div>
      <section v-if="meshJob" data-testid="native-mesh-job">
        <p>Mesh task {{ meshStateText(meshJob.status) }} · {{ meshJob.stage }} · job {{ meshJob.job_id }} · operation {{ meshJob.operation_id }}</p>
        <button v-if="meshBlocking" @click="cancelMeshJob">{{ uiText('run.meshCancel') }}</button>
        <p v-if="meshJob.error" role="alert">{{ meshJob.error }}</p>
        <pre v-if="meshJob.log_tail">{{ meshJob.log_tail }}</pre>
      </section>
      <p v-if="meshError" role="alert">{{ meshError }}</p>
      <template v-if="assessment">
        <p>{{ assessment.selected_profile?.profile_id || 'Profile not selected' }} · {{ assessment.can_generate ? 'Ready for file preview' : 'Inputs or capability required' }}</p>
        <table v-if="assessment.findings?.length" class="native-findings"><thead><tr><th>Input</th><th>Finding</th><th>Next step</th></tr></thead><tbody>
          <tr v-for="(finding, i) in assessment.findings" :key="i"><td>{{ finding.field || finding.rule_id }}</td><td>{{ finding.code }}</td><td>{{ finding.question || finding.next_question || finding.rationale }}</td></tr>
        </tbody></table>
        <details data-testid="preparation-references"><summary>Reference evidence · {{ assessment.reference_status || 'not_indexed' }}</summary>
          <table v-if="assessment.references?.length"><thead><tr><th>Tutorial / release</th><th>Source evidence</th><th>Runtime evidence</th></tr></thead><tbody>
            <tr v-for="reference in assessment.references" :key="reference.tutorial_id">
              <td>{{ reference.relative_path }}<br /><small>{{ reference.distribution }} · {{ reference.version }}</small></td>
              <td>{{ reference.source_review?.status || 'not_checked' }}<br /><small>{{ reference.source_review?.reason }}</small></td>
              <td>{{ reference.runtime_verification?.status || 'not_run' }}</td>
            </tr>
          </tbody></table>
          <p v-else>No matching reference evidence loaded.</p>
        </details>
        <details><summary>Profile, rules and evidence</summary><pre>{{ assessment }}</pre></details>
      </template>
      <details v-if="nativePreview" open><summary>Native file changes</summary><pre>{{ nativePreview.changes }}</pre></details>
      <section v-if="nativeConflict?.length" class="draft-conflict" data-testid="native-input-conflict">
        <h3>External native file edits need a decision</h3>
        <p>Keeping the existing files leaves preparation stale. Confirming replacement snapshots originals and applies only to these exact hashes.</p>
        <details v-for="file in nativeConflict" :key="file.name"><summary>{{ file.name }}</summary><pre>{{ file.diff }}</pre><small>Existing SHA-256: {{ file.current_sha256 }}</small></details>
        <button @click="nativeConflict = null; error = ''">Keep external files</button>
        <button @click="previewApprovedNative">Preview confirmed replacement</button>
      </section>
    </details>
    <details ref="jsonDetails"><summary>Versioned configuration JSON</summary>
      <label>Import configuration v1/v2 <input type="file" accept="application/json,.json" @change="async event => { const file = event.target.files?.[0]; if (file && file.size <= 1000000) text = await file.text() }" /></label>
      <textarea v-model="text" aria-label="Configuration JSON" spellcheck="false" />
    </details>
    <details v-if="preview" open><summary>Preview · {{ preview.geometry?.status }}</summary><pre>{{ preview.changes }}</pre></details>
    </div>
    </div>
    <p v-if="draftNotice" role="status">{{ draftNotice }}</p>
    <p v-if="error" role="alert" class="configuration-error">{{ error }}</p>
    <footer>
      <button v-if="setupRequired" type="button" data-primary @click="emit('mesh-environment')">{{ tr('Configure environment','配置计算环境') }}</button>
      <button v-else-if="nativeForm?.profile" :disabled="busy || !document || dirty || !!incoming || formInvalid || incompletePosition" @click="saveAndUpdateFiles"><Save :size="16" />Save and update files</button>
      <button :disabled="busy || !document || dirty || !!incoming || formInvalid || incompletePosition" @click="submit(false)"><Eye :size="16" />Preview changes</button>
      <button :disabled="busy || !preview || dirty || !!incoming" @click="submit(true)"><Save :size="16" />Save configuration</button>
      <button :disabled="!document?.configuration" @click="download"><Download :size="16" />Export saved JSON</button></footer>
  </SettingsPage>
</template>
<style scoped>
.sprinkler-row{display:grid;grid-template-columns:1.2fr repeat(3,minmax(0,1fr)) auto;gap:8px;align-items:end;margin:6px 0}
.sprinkler-row strong{font-size:12px;overflow-wrap:anywhere;align-self:center}
@media(max-width:600px){.sprinkler-row{grid-template-columns:repeat(3,minmax(0,1fr)) auto}.sprinkler-row strong{grid-column:1/-1}}
.configuration-dialog{width:min(900px,94vw);max-height:88vh;padding:18px;border:1px solid #cbd5e1;border-radius:6px;color:#1f2937}.configuration-dialog::backdrop{background:#0006}header,footer,.draft-counts{display:flex;gap:12px;align-items:center;flex-wrap:wrap}header h2{flex:1;font-size:16px}h3{font-size:13px;margin:14px 0 4px}p,table,summary,label{font-size:12px}p[role=alert]{color:#b91c1c}p[role=status]{color:#92400e}.draft-counts{font-size:12px}table{width:100%;border-collapse:collapse}td,th{text-align:left;border-bottom:1px solid #e5e7eb;padding:5px;overflow-wrap:anywhere}details{margin:12px 0}textarea{width:100%;height:240px;resize:vertical;font-family:monospace;font-size:12px;border:1px solid #9ca3af;padding:8px}pre{font-size:11px;max-height:240px;overflow:auto;white-space:pre-wrap;overflow-wrap:anywhere}button{display:inline-flex;align-items:center;gap:5px;padding:5px;border:1px solid #d1d5db;border-radius:4px;font-size:12px}button:disabled{opacity:.45}footer{position:sticky;bottom:0;background:white;padding-top:10px}
.parameter-row--required{background:#fff1f2}.parameter-row--review{background:#f8fafc}.parameter-row--sourced{background:#ecfdf5}
.parameter-row--required .evidence-status{color:#9f1239}.parameter-row--review .evidence-status{color:#475569}.parameter-row--sourced .evidence-status{color:#047857}
.source-details{margin:3px 0 0}.source-details summary{cursor:pointer;color:#475569}.source-details div{max-width:40rem;overflow-wrap:anywhere}
.configuration-dialog{width:min(840px,94vw);padding:14px;overflow:auto}
.evidence-group{margin:0;border-bottom:1px solid #e2e8f0}
.evidence-group>summary{display:flex;align-items:center;gap:7px;min-height:33px;cursor:pointer;list-style:none;font-size:12px}
.evidence-group>summary::-webkit-details-marker{display:none}
.group-chevron{flex:none;transition:transform .15s}.evidence-group[open] .group-chevron{transform:rotate(90deg)}
.group-name{font-weight:600;overflow-wrap:anywhere}.group-target{color:#64748b;overflow-wrap:anywhere}
.group-counts{display:flex;gap:7px;margin-left:auto;white-space:nowrap}
.count-required{color:#9f1239}.count-review{color:#475569}.count-sourced{color:#047857}
.evidence-table{table-layout:fixed;margin:0 0 5px}.evidence-table th,.evidence-table td{padding:4px 7px;line-height:1.25;vertical-align:top}
.evidence-table th:first-child{width:34%}.evidence-table th:nth-child(2){width:25%}.evidence-table th:last-child{width:41%}
.box-form{border-top:1px solid #e2e8f0;padding:8px 0}.box-form>p{color:#475569}.box-form label{display:grid;gap:3px;min-width:0}.box-form label small{color:#64748b}.box-form input,.box-form select{min-width:0;width:100%;border:1px solid #cbd5e1;border-radius:4px;padding:4px 6px;background:#fff}.box-fields{display:grid;grid-template-columns:repeat(auto-fit,minmax(145px,1fr));gap:8px;margin:10px 0}.box-boundaries{display:grid;grid-template-columns:repeat(auto-fit,minmax(135px,1fr));gap:8px;margin:8px 0}
.inlet-editor{border-top:1px solid #dce5e8;margin-top:12px;padding-top:5px}.inlet-time-rows{display:grid;gap:5px;margin:8px 0}.inlet-time-row{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr) auto;align-items:end;gap:8px}.inlet-time-row button{height:27px}
@media(max-width:600px){.configuration-dialog{width:96vw;padding:10px}.evidence-group>summary{flex-wrap:wrap}.group-counts{margin-left:21px}.evidence-table thead{display:none}.evidence-table tr{display:grid;grid-template-columns:minmax(0,1fr);padding:5px 0}.evidence-table td{display:block;border:0;padding:2px 7px}.evidence-table td:first-child{font-weight:600}}
.configuration-dialog[open]{display:flex;flex-direction:column;overflow:hidden;padding:0;width:min(960px,96vw);height:min(800px,90vh);max-height:90vh}
.configuration-dialog>header{padding:12px 16px;flex-shrink:0}.configuration-dialog>p[role=status]{padding:0 16px 8px;margin:0;flex-shrink:0}
.configuration-dialog>.draft-conflict{margin:0 16px 8px;max-height:130px;overflow:auto;flex-shrink:0}
.configuration-body{flex:1;min-height:0;overflow:auto;padding:0 16px 14px}
.configuration-dialog>footer{position:static;flex-shrink:0;margin:0;padding:10px 16px;border-top:1px solid #dbe3ee}
.configuration-error{padding:6px 16px;margin:0;flex-shrink:0;max-height:70px;overflow:auto}
</style>
