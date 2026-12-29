<script setup>
import WorkspaceIcon from './WorkspaceIcon.vue'
import { uiText, displayMessage, formatDate } from '../i18n/index.js'
import { computed, defineAsyncComponent, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { Box, Camera, Circle, Cog, Cylinder, Download, ExternalLink, GitCommitHorizontal, Pencil, RotateCcw, RotateCw, Save, ShieldCheck, Undo2, Redo2, X } from '@lucide/vue'
import { uiMessages } from '../i18n/index.js'
import PropertyRow from './PropertyRow.vue'
import { geometryMeasure } from '../utils/geometryUnits.js'
import { geometryStudioClient } from '../lib/geometryStudioClient.js'
import {useGeometryStudioSession,detailOf} from '../lib/geometryStudioSessionController.js'
import {useGeometryStudioParameters} from '../lib/geometryStudioParameters.js'
import {useGeometryStudioCommands} from '../lib/geometryStudioCommands.js'
import {studioTabId,readStudioDrafts,writeStudioDraft,dropStudioDraft} from '../lib/geometryStudioDraftStorage.js'
import { parseGeometryAnnotation } from '../lib/geometryAnnotation.js'
import { createYacvSelectionMessage, createYacvViewerUrl, parseYacvSelectionMessage, parseYacvViewerMessage, YACV_VIEWER_MESSAGE } from '../lib/yacvViewer.js'

const KonvaAnnotator = defineAsyncComponent(() => import('./KonvaAnnotator.vue'))

const props = defineProps({
  open: { type: Boolean, default: false },
  standalone: { type: Boolean, default: false },
  casePath: { type: String, default: '' },
  caseId: { type: String, default: '' },
  baseRevision: { type: String, default: '' },
  initialOperationId: { type: String, default: '' },
})
const emit = defineEmits(['close', 'imported', 'message'])

const selectedLegacySources = ref([])
const selected = ref(null)
const booleanOperands = ref([])
const patchName = ref('walls')
const groupRole = ref('boundary')
const viewerFrame = ref(null)
const viewerReady = ref(false)
const captureBusy = ref(false)
const annotationCapture = ref(null)
const annotationPacket = ref(null)
const annotationIdentity = ref('')
const savedAnnotation = ref(null)
const annotationInput = ref(null)
let pendingCapture = null
const tabId=studioTabId(window)
const localEditRecovery=ref(null),localRecoveryError=ref('')
const consumedRecoveries=new Set()
const recoveryIdentity=record=>`${record.key}:${record.version}:${record.updatedAt}`
let draftStorage=null
try{draftStorage=window.localStorage}catch{}
function localDraftSession(){
  return new Set(readStudioDrafts(draftStorage,props.casePath).map(item=>item.sessionId))
}

const {busy,error,notice,capabilities,examples,legacySources,session,recoverableSessions,adapter,committedRevision,currentRevision,
  impactReport,openSession,refreshSession,captureScope,scopeIsCurrent,perform,discardRecovery,commit,importToWorkbench,applyToWorkbench,invalidate}
  = useGeometryStudioSession({props,emit,onReset:()=>{selected.value=null;selectedLegacySources.value=[]},
    onRefresh:refreshSelection,reviewEdits:parametersNeedReview,preferredSelection:()=>selectedBodyId.value,
    localDraftSession})

const availableAdapter = computed(() => capabilities.value?.adapters?.find(item => item.adapter === adapter.value))
const importAccept = computed(() => (capabilities.value?.import_formats || []).map(format => '.' + format).join(','))
const unavailableImports = computed(() => Object.entries(capabilities.value?.import_capabilities || {}).filter(([, info]) => !info.available))
const bodies = computed(() => session.value?.preview?.bodies || [])
const selectedFace = computed(() => (session.value?.preview?.faces || []).find(face => face.id === selected.value))
const selectedBodyId = computed(() => selectedFace.value?.body_id || selected.value)
const selectedOperation = computed(() => (session.value?.spec?.operations || []).find(operation => operation.id === selectedBodyId.value) || null)
const sourceInput = ref(null)
const importMode = ref('append')
const importUnits = ref('m')
const unresolvedSelection = ref(-1)
const showWorkbenchPanel = ref(true)
const editorPage=ref('dimensions')
const previewMode=ref('draft')
const boundaryGroups = computed(() => {
  if (session.value?.groups?.length) return session.value.groups.map(group => ({ name: group.name, role: group.role, count: group.selector?.faces?.length || 0 }))
  const groups = session.value?.spec?.groups || {}
  const names = [...new Set(Object.values(session.value?.spec?.patches || {}))]
  return names.map(name => ({ name, role: groups[name] || inferGroupRole(name), count: Object.values(session.value?.spec?.patches || {}).filter(value => value === name).length }))
})
const validation = computed(() => session.value?.validation || { status: 'empty', errors: [] })
const canCommit = computed(() => Boolean(session.value?.commit_scope))
const inspectionOnly = computed(() => session.value?.commit_scope === 'inspection')
const revisionLabel = computed(() => committedRevision.value || currentRevision.value || 'draft')
const computeStage = computed(() => {
  const stage = session.value?.compute?.stage || 'idle'
  return stage === 'idle' && session.value?.preview?.triangle_count ? 'ready' : stage
})
const yacvViewerUrl = computed(() => {
  // An existing committed revision is copied into the session as a ready
  // draft, but its persisted compute marker is intentionally `idle`.  The
  // preview artifact is the authoritative readiness signal in that case.
  if (!session.value || !session.value.preview?.triangle_count) return ''
  return createYacvViewerUrl({
    sessionId: session.value.session_id,
    casePath: props.casePath,
    revision: session.value.version,
    geometryRevision: previewMode.value === 'saved' ? session.value.base_revision : null,
    units: session.value.spec.units,
    viewerBase: import.meta.env.VITE_YACV_VIEWER_URL,
  })
})
const yacvViewerOrigin = computed(() => {
  try { return yacvViewerUrl.value ? new URL(yacvViewerUrl.value).origin : '' } catch { return '' }
})

async function refreshSelection(data, preferredSelection = null, acknowledge = false) {
  previewMode.value='draft'
  const bodyIds = (data.preview?.bodies || []).map(body => body.id)
  const faceIds = (data.preview?.faces || []).map(face => face.id)
  selected.value = [preferredSelection, selected.value, bodyIds[0], faceIds[0]].find(id => id && (bodyIds.includes(id) || faceIds.includes(id))) || null
  booleanOperands.value = []
  syncParameterDraft()
  resetTransform()
  if(acknowledge)for(const item of readStudioDrafts(draftStorage,props.casePath))
    if(item.sessionId===data.session_id && item.tabId===tabId && item.version<data.version)dropStudioDraft(draftStorage,item.key)
  const records=readStudioDrafts(draftStorage,props.casePath).filter(item=>item.sessionId===data.session_id && !consumedRecoveries.has(recoveryIdentity(item)))
  localEditRecovery.value=records.find(item=>item.tabId===tabId) || records[0] || null
}

function inferGroupRole(name) {
  const token = String(name || '').toLowerCase()
  for (const role of ['inlet', 'outlet', 'symmetry', 'cyclic', 'ami', 'porous', 'rotating', 'wall']) if (token.includes(role)) return role
  if (token.includes('region') || token.includes('fluid') || token.includes('solid')) return 'region'
  return 'boundary'
}

function syncGroupRole() {
  groupRole.value = session.value?.spec?.groups?.[patchName.value] || inferGroupRole(patchName.value)
}

function requestPayload(extra = {}) {
  return { case_path: props.casePath, session_id: session.value.session_id, version: session.value.version, ...extra }
}

function copy(value) {
  return JSON.parse(JSON.stringify(value))
}

const {parameterDraft,parameterDirty,syncParameterDraft,applyParameters,resetParameters,changeParameterUnits}
  = useGeometryStudioParameters({session,selectedOperation,selectedBodyId,selected,perform,captureScope,scopeIsCurrent,pendingTransform:()=>transformDirty.value,notice})

function parametersNeedReview() {
  if(localEditRecovery.value){notice.value='Restore or discard the retained local edits before continuing.';return true}
  if (!parameterDirty.value && !transformDirty.value) return false
  notice.value = {key:'geometry.pendingEdits'}
  return true
}

function chooseSelection(id) {
  const body = (session.value?.preview?.faces || []).find(face => face.id === id)?.body_id || id
  if (body !== selectedBodyId.value && parametersNeedReview()) return
  selected.value = id
}

const {nextId,addPrimitive,applyBoolean,editBody,toggleBoolean,transformDraft,transformDirty,resetTransform,applyTransform}
  = useGeometryStudioCommands({session,busy,selectedBodyId,booleanOperands,perform,requestPayload,parameterDirty,notice})

function restoreLocalEdits(){
  const recovery=localEditRecovery.value
  if(!recovery || recovery.sessionId!==session.value?.session_id || recovery.version!==session.value.version)return
  if(recovery.selected && !(session.value.preview.bodies || []).some(body=>body.id===recovery.selected)
    && !(session.value.preview.faces || []).some(face=>face.id===recovery.selected)
    && !(session.value.spec.operations || []).some(operation=>operation.id===recovery.selected)){
    localRecoveryError.value='The retained selection no longer exists; review or export the local edits.';return
  }
  selected.value=recovery.selected
  syncParameterDraft();resetTransform()
  nextTickRestore(recovery)
}
async function nextTickRestore(recovery){
  await nextTick()
  if(localEditRecovery.value!==recovery || recovery.sessionId!==session.value?.session_id || recovery.version!==session.value.version)return
  parameterDraft.value=copy(recovery.parameters)
  if(recovery.transform)transformDraft.value=copy(recovery.transform)
  // Another tab owns its record; retain that copy but do not offer the same
  // recovered edit again after this tab has successfully applied it.
  consumedRecoveries.add(recoveryIdentity(recovery))
  localEditRecovery.value=null
}
function discardLocalEdits(){
  dropStudioDraft(draftStorage,localEditRecovery.value?.key);localEditRecovery.value=null;localRecoveryError.value=''
}
function exportLocalEdits(){
  if(!localEditRecovery.value)return
  const blob=new Blob([JSON.stringify(localEditRecovery.value,null,2)],{type:'application/json'})
  const url=URL.createObjectURL(blob),link=document.createElement('a');link.href=url;link.download='geometry-local-edits.json';link.click();URL.revokeObjectURL(url)
}

function assignPatch() {
  if (!selectedFace.value || !patchName.value) return
  const patches = { ...(session.value.spec.patches || {}), [selectedFace.value.id]: patchName.value }
  const groups = { ...(session.value.spec.groups || {}), [patchName.value]: groupRole.value }
  const unresolved_patches = (session.value.spec.unresolved_patches || []).filter((_, index) => index !== unresolvedSelection.value)
  unresolvedSelection.value = -1
  perform(() => geometryStudioClient.settings(requestPayload({ spec: { ...session.value.spec, patches, groups, unresolved_patches } })), 'patch-map and semantic group updated')
}

function reviewPatch(record, index) {
  patchName.value = record.patch
  unresolvedSelection.value = index
}

function discardPatch(index) {
  const unresolved_patches = session.value.spec.unresolved_patches.filter((_, position) => index !== position)
  perform(() => geometryStudioClient.settings(requestPayload({ spec: { ...session.value.spec, unresolved_patches } })), 'obsolete face assignment discarded')
}

async function copyLegacySources() {
  const sources = legacySources.value.filter(item => selectedLegacySources.value.includes(item.id)).map(({ id, sha256 }) => ({ id, sha256 }))
  if (!sources.length) return
  const result = await perform(() => geometryStudioClient.migrate(requestPayload({ sources, confirm: true })), 'Saved geometry copied to this draft. Review placement and face groups before adopting.')
  if (result) selectedLegacySources.value = []
}

async function loadExample(id, control = null) {
  if (control) control.value = ''
  if (!id) return
  await perform(() => geometryStudioClient.load(requestPayload({ example: id })), 'loaded ' + id)
}

async function importAsset(event) {
  const files = Array.from(event.target.files || [])
  event.target.value = ''
  if (!files.length || !session.value) return
  const scope = captureScope()
  for (const [index, file] of files.entries()) {
    if (!scopeIsCurrent(scope)) return
    const form = new FormData()
    form.append('case_path', props.casePath)
    form.append('session_id', session.value.session_id)
    form.append('version', String(session.value.version))
    form.append('mode', index === 0 ? importMode.value : 'append')
    form.append('source_units', importUnits.value)
    form.append('file', file)
    if (!await perform(() => geometryStudioClient.importAsset(form), 'imported ' + file.name)) return
  }
}


function openInTab() {
  const url = new URL(window.location.href)
  url.search = ''
  url.searchParams.set('geometry-studio', '1')
  url.searchParams.set('case_path', props.casePath)
  url.searchParams.set('case_id', props.caseId || props.casePath.split('/').filter(Boolean).at(-1))
  window.open(url.toString(), '_blank', 'noopener,noreferrer')
}

function close() {
  if ((parameterDirty.value || transformDirty.value) && !window.confirm('Close with unapplied local edits? Saved geometry and server modeling drafts are retained.')) return
  invalidate()
  session.value = null
  if (props.standalone) {
    window.close()
    return
  }
  emit('close')
}

function onKeydown(event) {
  if (annotationCapture.value) return
  if (props.open && event.key === 'Escape') {
    event.preventDefault()
    close()
  }
}

function viewerCommand(command, extra = {}) {
  if (!session.value) return
  viewerFrame.value?.contentWindow?.postMessage({ type: YACV_VIEWER_MESSAGE,
    session_id: session.value.session_id, revision: session.value.version, command, ...extra }, yacvViewerOrigin.value)
}

function clearCapture() {
  if (pendingCapture) clearTimeout(pendingCapture.timer)
  pendingCapture = null
  captureBusy.value = false
}

function captureAnnotation() {
  if (!session.value || !viewerReady.value) return
  const scope = captureScope(), request_id = crypto.randomUUID()
  clearCapture()
  captureBusy.value = true
  pendingCapture = { id: request_id, scope, timer: setTimeout(() => {
    clearCapture()
    if (scopeIsCurrent(scope)) error.value = 'The viewer did not return a screenshot. Reload Geometry Studio and try again.'
  }, 15000) }
  viewerCommand('capture', { request_id })
}

function submitAnnotation(packet) {
  annotationPacket.value = packet.request
  annotationIdentity.value = 'ga_' + crypto.randomUUID().replaceAll('-', '')
  savedAnnotation.value = null
  notice.value = 'Annotation ready. Download the packet to attach it to your AI conversation.'
}

async function saveAnnotation() {
  if (!annotationPacket.value || busy.value) return
  const packet = annotationPacket.value, scope = captureScope(), annotationId = annotationIdentity.value
  const context = packet.geometry_context
  busy.value = true; error.value = ''
  try {
    const response = await geometryStudioClient.saveAnnotation({ case_path: packet.case_path,
      session_id: context.session_id, version: context.session_version, annotation_id: annotationId, packet })
    if (!scopeIsCurrent(scope) || annotationIdentity.value !== annotationId) return
    savedAnnotation.value = response.data
    notice.value = `Annotation ${annotationId} saved. Ask your AI to read this exact annotation for the Case.`
  } catch (err) { if (scopeIsCurrent(scope)) error.value = detailOf(err) }
  finally { if (scopeIsCurrent(scope)) busy.value = false }
}

function downloadAnnotation() {
  if (!annotationPacket.value) return
  const url = URL.createObjectURL(new Blob([JSON.stringify(annotationPacket.value, null, 2)], { type: 'application/json' }))
  const link = document.createElement('a')
  link.href = url; link.download = 'geometry-annotation.json'; link.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

async function openAnnotation(event) {
  const file = event.target.files?.[0]
  event.target.value = ''
  if (!file || !session.value) return
  const scope = captureScope()
  try {
    if (file.size > 25_000_000) throw new Error('Annotation packet is too large')
    const packet = parseGeometryAnnotation(await file.text(), props.casePath)
    if (!scopeIsCurrent(scope)) return
    annotationCapture.value = { image: packet.original_image_data_url, camera: packet.camera,
      context: packet.geometry_context, document: packet.annotation_document,
      intent: packet.annotation_document.intent ?? packet.user_intent ?? '' }
    notice.value = 'Editing notes on the captured geometry version. Apply geometry changes separately.'
  } catch (err) { if (scopeIsCurrent(scope)) error.value = detailOf(err) }
}

function postYacvSelection() {
  if(previewMode.value==='saved')return
  const frame = viewerFrame.value
  if (!frame?.contentWindow || !yacvViewerOrigin.value || !session.value) return
  frame.contentWindow.postMessage(createYacvSelectionMessage({
    sessionId: session.value.session_id,
    revision: session.value.version,
    faceId: selectedFace.value?.id || null,
    kind: selectedFace.value ? 'face' : 'body', bodyId: selectedBodyId.value,
  }), yacvViewerOrigin.value)
}

function onYacvMessage(event) {
  if (!session.value || event.source !== viewerFrame.value?.contentWindow) return
  const message = parseYacvViewerMessage(event, { origin: yacvViewerOrigin.value,
    source: viewerFrame.value.contentWindow, sessionId: session.value.session_id, revision: session.value.version })
  if (message?.event === 'ready') {
    viewerReady.value = Boolean(message.capabilities?.capture)
    postYacvSelection()
  } else if (message?.event === 'error') {
    viewerReady.value = false; error.value = message.message
  } else if (message?.event === 'capture' && message.request_id === pendingCapture?.id) {
    const scope = pendingCapture.scope
    clearCapture()
    if (!scopeIsCurrent(scope, true)) return
    if (message.error) { error.value = message.error; return }
    if (!message.image?.startsWith('data:image/png;base64,')) { error.value = 'The viewer returned an invalid screenshot'; return }
    const known = new Set((session.value.preview?.faces || []).map(face => face.id))
    annotationCapture.value = { image: message.image, camera: message.camera,
      context: { source: 'geometry-studio', document_id: session.value.spec.document_id,
        session_id: session.value.session_id, session_version: session.value.version,
        base_revision: currentRevision.value || null, artifact_url: new URL(yacvViewerUrl.value).searchParams.get('preload'),
        selected_face_ids: (message.selected_face_ids || []).filter(id => known.has(id)),
        selected_body_ids: bodies.value.some(body => body.id === selectedBodyId.value) ? [selectedBodyId.value] : [],
        display_units: session.value.spec.units,
        annotation_space: 'screenshot pixels; marks are not CAD topology selections' } }
  }
  if(previewMode.value==='saved')return
  const match = parseYacvSelectionMessage(event, {
    origin: yacvViewerOrigin.value,
    sessionId: session.value?.session_id,
    revision: session.value?.version,
    faceIds: (session.value?.preview?.faces || []).map(face => face.id),
  })
  if (match) chooseSelection(match.face_id)
}

watch(yacvViewerUrl, () => {
  viewerReady.value = false; clearCapture(); annotationCapture.value = null; annotationPacket.value = null
})
watch(() => [props.open, props.casePath], openSession, { immediate: true })
watch(() => [selectedBodyId.value, session.value?.version], syncParameterDraft)
watch(selectedBodyId,resetTransform)
watch([parameterDraft,transformDraft],()=>{
  if(!session.value || busy.value || localEditRecovery.value)return
  if(parameterDirty.value || transformDirty.value){
    localRecoveryError.value=writeStudioDraft(draftStorage,{casePath:props.casePath,sessionId:session.value.session_id,
      version:session.value.version,tabId,selected:selected.value,parameters:copy(parameterDraft.value),transform:copy(transformDraft.value)})
  }else{
    for(const item of readStudioDrafts(draftStorage,props.casePath))
      if(item.sessionId===session.value.session_id && item.tabId===tabId)dropStudioDraft(draftStorage,item.key)
  }
},{deep:true,flush:'post'})
watch(selected, postYacvSelection)
watch(patchName, syncGroupRole, { immediate: true })
function onBeforeUnload(event) {
  if (parameterDirty.value || transformDirty.value) { event.preventDefault(); event.returnValue = '' }
}

onMounted(() => {
  window.addEventListener('beforeunload', onBeforeUnload)
  window.addEventListener('keydown', onKeydown)
  window.addEventListener('message', onYacvMessage)
})
onUnmounted(() => {
  window.removeEventListener('beforeunload', onBeforeUnload)
  clearCapture()
  invalidate()
  window.removeEventListener('keydown', onKeydown)
  window.removeEventListener('message', onYacvMessage)
})
</script>

<template>
  <div v-if="open" class="fixed inset-0 z-[140] flex items-center justify-center bg-slate-950/55 p-3" :class="standalone ? 'p-0' : ''" @mousedown.self="close">
    <section class="flex h-[min(900px,96vh)] w-[min(1250px,98vw)] min-w-0 flex-col overflow-hidden rounded-lg border border-slate-300 bg-slate-100 shadow-2xl" :class="standalone ? 'h-screen w-screen rounded-none' : ''" role="dialog" aria-modal="true" aria-labelledby="geometry-studio-title">
      <header class="flex h-11 shrink-0 items-center gap-2 border-b border-slate-300 bg-white px-3">
        <Box :size="17" class="text-blue-700" aria-hidden="true" />
        <div class="min-w-0 flex-1"><h2 id="geometry-studio-title" class="truncate text-xs font-semibold text-slate-900">{{ uiText('geometry.studio') }}</h2><div class="truncate text-[9px] text-slate-500">{{ caseId || casePath }} · revision {{ revisionLabel }}</div></div>
        <button type="button" class="studio-action" :aria-pressed="showWorkbenchPanel" data-testid="geometry-edit-toggle" @click="showWorkbenchPanel = !showWorkbenchPanel"><Pencil :size="13" />{{ uiMessages.geometry.edit }}</button>
        <button type="button" class="studio-action" :disabled="!viewerReady || busy || captureBusy || previewMode === 'saved'" title="Annotate geometry screenshot" @click="captureAnnotation"><Camera :size="13" />Annotate</button>
        <button v-if="annotationPacket" type="button" class="studio-action" @click="downloadAnnotation"><Download :size="13" />Annotation packet</button>
        <input ref="annotationInput" type="file" class="hidden" accept=".json" @change="openAnnotation" />
        <button type="button" class="studio-action" :disabled="busy || !session" @click="annotationInput?.click()">Open annotation</button>
        <button v-if="annotationPacket" type="button" class="studio-action" :disabled="busy || Boolean(savedAnnotation)" @click="saveAnnotation">{{ savedAnnotation ? 'Annotation saved' : 'Save annotation for AI' }}</button>
        <span class="rounded border px-1.5 py-1 text-[9px]" :class="availableAdapter?.available ? 'border-emerald-200 bg-emerald-50 text-emerald-700' : 'border-amber-200 bg-amber-50 text-amber-700'">{{ availableAdapter?.available ? `${availableAdapter.kernel} connected` : 'adapter unavailable' }}</span>
        <button type="button" class="inline-flex items-center gap-1 rounded border border-slate-300 px-2 py-1 text-[10px] text-slate-700 hover:bg-slate-50" title="Open Geometry Studio in a new Codex/browser tab" @click="openInTab"><ExternalLink :size="13" />Tab</button>
        <button type="button" aria-label="Close Geometry Studio" class="grid h-7 w-7 place-items-center rounded border border-slate-300 text-slate-500 hover:text-rose-700" @click="close"><X :size="15" /></button>
      </header>
      <div v-if="error" class="shrink-0 border-b border-rose-200 bg-rose-50 px-3 py-2 text-[10px] text-rose-800" role="alert">{{ error }}</div>
      <div v-if="notice" class="shrink-0 border-b border-emerald-200 bg-emerald-50 px-3 py-2 text-[10px] text-emerald-800" role="status">{{ displayMessage(notice) }}</div>
      <div v-if="localRecoveryError" class="border-b border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900" role="alert">{{ localRecoveryError }}</div>
      <div v-if="session && localEditRecovery" data-testid="geometry-local-edit-recovery" class="flex flex-wrap items-center gap-2 border-b border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">
        <span>{{ uiMessages.geometry.localEdits }} · version {{ localEditRecovery.version }}</span>
        <span v-if="localEditRecovery.version !== session.version">Saved draft changed; keep or export these edits for review.</span>
        <button type="button" class="studio-action" :disabled="localEditRecovery.version !== session.version" @click="restoreLocalEdits">{{ uiMessages.geometry.restoreEdits }}</button>
        <button type="button" class="studio-action" @click="exportLocalEdits">Export local edits</button>
        <button type="button" class="studio-action" @click="discardLocalEdits">{{ uiMessages.geometry.discardEdits }}</button>
      </div>
      <div v-if="busy && !session" class="flex flex-1 items-center justify-center text-xs text-slate-500">Opening Geometry Session…</div>
      <div v-else-if="!session && recoverableSessions.length" class="flex flex-1 items-center justify-center p-6" data-testid="geometry-session-recovery">
        <div class="w-full max-w-xl rounded border border-slate-300 bg-white p-4 text-xs">
          <h2 class="mb-2 font-semibold">Recover a geometry draft</h2>
          <div v-for="draft in recoverableSessions" :key="draft.session_id" class="flex items-center gap-2 border-t border-slate-200 py-2">
            <div class="min-w-0 flex-1"><div class="truncate font-medium">{{ draft.label }}</div><div class="text-slate-500">{{ draft.edits }} edits · {{ formatDate(draft.updated_at * 1000) }} · {{ draft.base_is_current ? 'current base' : 'base changed' }}</div></div>
            <button class="studio-action" :disabled="busy" @click="openSession({ resumeId: draft.session_id })">Resume</button>
            <button class="studio-action" :disabled="busy" @click="discardRecovery(draft)">Discard</button>
          </div>
          <button class="studio-action mt-3" :disabled="busy" @click="openSession({ newDraft: true })">Start from saved geometry</button>
          <p class="mt-2 text-slate-500">Existing drafts are kept. Closing this tab preserves the current draft.</p>
        </div>
      </div>
      <div v-else-if="!session" class="flex flex-1 items-center justify-center text-xs text-slate-500">No Geometry Session available.</div>
      <div v-else class="flex min-h-0 flex-1 overflow-hidden bg-slate-950">
        <aside v-if="showWorkbenchPanel" data-testid="geometry-studio-tree" class="flex w-44 shrink-0 flex-col overflow-y-auto border-r border-slate-300 bg-white p-2 text-[10px]">
          <div class="mb-2 flex items-center justify-between gap-1"><div class="font-semibold uppercase tracking-widest text-slate-500">{{ uiText('project.case') }}</div><span class="font-mono text-[9px] text-slate-400">{{ revisionLabel }}</span></div>
          <div class="rounded border border-slate-200 bg-slate-50 px-2 py-1.5 font-semibold text-slate-700">{{ uiText('geometry.studio') }} <span class="float-right font-normal text-slate-400">{{ session.spec.units }}</span></div>
          <div class="mt-2 font-semibold uppercase tracking-widest text-slate-500">{{ uiText('common.parameters') }}</div>
          <details v-if="legacySources.length" class="mt-2 border-y border-slate-200 py-1 text-[10px]" data-testid="legacy-geometry-import">
            <summary class="cursor-pointer font-semibold text-slate-600">Saved legacy geometry</summary>
            <p class="my-1 text-slate-500">Copy into this draft; original files stay. Review placement and reassign face groups.</p>
            <label v-for="item in legacySources" :key="item.id" class="my-1 flex gap-1"><input v-model="selectedLegacySources" :value="item.id" type="checkbox" :disabled="busy || Boolean(session.spec.source)" /><span class="min-w-0"><span class="block truncate">{{ item.label }}</span><span class="text-[9px] text-slate-500">{{ item.kind }} · {{ item.units }}</span></span></label>
            <button class="studio-action my-1" :disabled="busy || parameterDirty || !selectedLegacySources.length" @click="copyLegacySources">Copy selected to draft</button>
          </details>
          <button type="button" class="mt-1 flex w-full items-center justify-between rounded px-2 py-1 text-left text-slate-600 hover:bg-blue-50" @click="chooseSelection(null)"><span>Global parameters</span><span class="text-[9px] text-slate-400">{{ session.spec.operations?.length || 0 }} ops</span></button>
          <div class="mt-2 mb-1 flex items-center justify-between gap-1"><div class="font-semibold uppercase tracking-widest text-slate-500">Bodies</div><span class="text-[9px] text-slate-400">{{ bodies.length }}</span></div>
          <div v-for="body in bodies" :key="body.id" class="mb-1 rounded border" :class="selected === body.id ? 'border-blue-300 bg-blue-50' : 'border-slate-200'">
            <button type="button" class="flex w-full items-center gap-1 px-2 py-1.5 text-left font-semibold" @click="chooseSelection(body.id)"><Box :size="13" /><span class="font-mono text-[9px] text-blue-600">{{ session.spec.operations?.find(operation => operation.id === body.id)?.type || 'body' }}</span><span class="truncate">{{ body.label || body.id }}</span><span class="ml-auto text-[9px] text-slate-400">{{ body.face_ids?.length || 0 }}f</span></button>
            <button v-for="face in (session.preview.faces || []).filter(item => item.body_id === body.id)" :key="face.id" type="button" class="flex w-full items-center gap-1 border-t border-slate-100 px-2 py-1 text-left text-[9px] text-slate-600 hover:bg-blue-50" :class="selected === face.id ? 'bg-blue-100 text-blue-900' : ''" @click="chooseSelection(face.id)"><span class="ml-3">◼</span>{{ face.label || face.id }}</button>
          </div>
          <div v-if="!bodies.length" class="rounded border border-dashed border-slate-300 p-2 text-slate-400">No solids yet. Add a primitive or load an example.</div>
          <div class="mt-2 border-t border-slate-200 pt-2"><div class="mb-1 font-semibold uppercase tracking-widest text-slate-500">Boundary groups</div><button v-for="group in boundaryGroups" :key="group.name" type="button" class="flex w-full items-center justify-between rounded px-2 py-1 text-left text-slate-600 hover:bg-blue-50" @click="patchName = group.name"><span><span class="mr-1 text-emerald-600">●</span>{{ group.name }}</span><span class="text-[9px] text-slate-400">{{ group.role }} · {{ group.count }}f</span></button><div v-if="!boundaryGroups.length" class="text-[9px] text-slate-400">No named groups yet.</div></div>
          <div v-if="session.spec.operations?.length" class="mt-3 border-t border-slate-200 pt-2">
            <div class="mb-1 font-semibold uppercase tracking-widest text-slate-500">Feature tree</div>
            <button v-for="operation in session.spec.operations" :key="`operation-${operation.id}`" type="button" class="flex w-full items-center gap-1 rounded px-2 py-1 text-left text-[9px] text-slate-600 hover:bg-blue-50" :class="selectedBodyId === operation.id ? 'bg-blue-100 text-blue-900' : ''" @click="chooseSelection(operation.id)"><span class="font-mono text-blue-600">{{ operation.type }}</span><span class="truncate">{{ operation.id }}</span></button>
          </div>
          <div class="mt-3 border-t border-slate-200 pt-2"><div class="mb-1 flex items-center justify-between"><div class="font-semibold uppercase tracking-widest text-slate-500">{{ uiText('common.validation') }}</div><span :class="validation.status === 'passed' ? 'text-emerald-600' : 'text-amber-600'">{{ validation.status }}</span></div><div class="text-[9px] text-slate-400">{{ validation.watertight === undefined ? 'Pending geometry check' : `${bodies.length} bodies · ${session.preview.faces?.length || 0} faces` }}</div></div>
          <div class="mt-3 border-t border-slate-200 pt-2"><div class="mb-1 font-semibold uppercase tracking-widest text-slate-500">{{ uiText('project.cell_History') }}</div><div v-for="(item, index) in session.history" :key="`${item}-${index}`" class="truncate py-0.5 text-slate-500" :class="index === session.cursor ? 'font-semibold text-blue-700' : ''">{{ index + 1 }} · {{ item }}</div></div>
        </aside>
        <main class="flex h-full min-w-0 flex-1 flex-col bg-slate-950">
          <div class="flex min-h-0 flex-1 flex-row">
            <div class="relative min-h-[320px] min-w-0 flex-1 overflow-hidden border-b border-slate-300 bg-slate-900 lg:border-b-0 lg:border-r" data-testid="geometry-studio-viewport">
              <div v-if="session.base_revision" class="absolute left-3 top-10 z-10 flex gap-1 rounded bg-white p-1" role="group" aria-label="Geometry comparison">
                <button type="button" class="studio-action" :aria-pressed="previewMode === 'saved'" @click="previewMode = 'saved'">{{ uiMessages.geometry.saved }} {{ session.base_revision }}</button>
                <button type="button" class="studio-action" :aria-pressed="previewMode === 'draft'" @click="previewMode = 'draft'">{{ uiMessages.geometry.draft }}</button>
              </div>
              <div class="relative h-full w-full bg-slate-950" data-testid="geometry-studio-yacv-viewport">
                <iframe v-if="yacvViewerUrl" ref="viewerFrame" :key="yacvViewerUrl" :src="yacvViewerUrl" title="Yet Another CAD Viewer" class="h-full w-full border-0" loading="eager" allow="fullscreen" @load="viewerCommand('status')" />
                <div v-else class="grid h-full place-items-center text-xs text-slate-400">YACV viewer is waiting for a build123d model artifact.</div>
                <div v-if="yacvViewerUrl && !viewerReady && !error" class="pointer-events-none absolute left-1/2 top-3 -translate-x-1/2 rounded bg-white/95 px-3 py-1 text-[10px] text-slate-700" role="status">Loading geometry…</div>
                <div class="pointer-events-none absolute left-3 top-3 rounded bg-slate-950/80 px-2 py-1 text-[9px] text-slate-300">YACV viewer - build123d revision {{ session.version }}</div>
              </div>
              <div class="pointer-events-none absolute bottom-3 left-3 rounded bg-slate-950/70 px-2 py-1 text-[9px] text-slate-300">{{ session.spec.units }} · {{ computeStage }}</div><button type="button" class="absolute bottom-3 right-3 rounded border border-blue-300 bg-blue-50/95 px-2 py-1 text-[10px] text-blue-700 shadow hover:bg-blue-100" data-testid="open-parameter-links" @click="showWorkbenchPanel = true">{{ bodies.length ? 'Edit dimensions and patches' : 'Open parameters' }}</button>
              <div v-if="busy && session" class="absolute right-3 top-3 rounded bg-blue-950/85 px-2 py-1 text-[9px] text-blue-100" role="status">Updating geometry…</div>
            </div>
            <aside v-if="showWorkbenchPanel" data-testid="geometry-studio-properties" class="studio-inspector w-72 shrink-0 overflow-y-auto border-l border-slate-300 bg-white p-3 text-xs">
              <nav class="studio-editor-tabs" role="tablist" aria-label="Geometry editing">
                <button v-for="page in ['dimensions','transform','operations']" :key="page" type="button" role="tab"
                  :aria-selected="editorPage === page" @click="editorPage = page"><WorkspaceIcon :name="page"/>{{ uiMessages.geometry[page] }}</button>
              </nav>
              <fieldset :disabled="busy || Boolean(localEditRecovery)" class="contents">
              <section v-show="editorPage === 'operations'" aria-label="Geometry operations">
              <div class="mb-3 grid grid-cols-2 gap-1 border-b border-slate-200 pb-2">
                <label>Import mode<select v-model="importMode" aria-label="Geometry import mode" class="studio-input"><option value="append">Append parts</option><option value="replace">Replace model</option></select></label>
                <label>Unitless file units<select v-model="importUnits" aria-label="Unitless geometry units" class="studio-input"><option>m</option><option>mm</option><option>cm</option></select></label>
                <span class="col-span-2 text-[9px] text-slate-500">STEP / IGES use their encoded units.</span>
                <span v-if="importMode === 'replace'" class="col-span-2 text-amber-800" role="status">Replace clears the current bodies, operations and boundary assignments. Undo remains available.</span>
              </div>
              <div v-if="session.spec.unresolved_patches?.length" class="mb-3 rounded border border-amber-300 bg-amber-50 p-2" data-testid="geometry-boundary-review">
                <div class="font-semibold text-amber-900">Boundary assignments need review</div>
                <div v-for="(record, index) in session.spec.unresolved_patches" :key="`${record.face_id}-${index}`" class="mt-1 flex items-center gap-1">
                  <button class="min-w-0 flex-1 truncate text-left text-amber-900 underline" type="button" :title="record.reason" @click="reviewPatch(record, index)">{{ record.patch }} · {{ record.face_id }}</button>
                  <button class="studio-action" type="button" @click="discardPatch(index)">Discard</button>
                </div>
                <div v-if="unresolvedSelection >= 0" class="mt-1 text-amber-900">Select the intended current face, then assign {{ patchName }}.</div>
              </div>
              <div class="mb-2 flex items-center gap-1 font-semibold uppercase tracking-widest text-slate-500">{{ uiText('geometry.operations') }}</div>
              <p v-if="session.spec.source" class="my-2 text-slate-500">{{ uiMessages.geometry.sourcePrimitives }}</p>
              <div class="grid grid-cols-2 gap-1"><button type="button" class="studio-action" :title="uiText('geometry.createBox')" :disabled="busy || parameterDirty || Boolean(session.spec.source) || !availableAdapter?.available" @click="addPrimitive('box')"><Box :size="13" />Box</button><button type="button" class="studio-action" :title="uiText('geometry.createCylinder')" :disabled="busy || parameterDirty || Boolean(session.spec.source) || !availableAdapter?.available" @click="addPrimitive('cylinder')"><Cylinder :size="13" />Cylinder</button><button type="button" class="studio-action" :title="uiText('geometry.createSphere')" :disabled="busy || parameterDirty || Boolean(session.spec.source) || !availableAdapter?.available" @click="addPrimitive('sphere')"><Circle :size="13" />Sphere</button><button type="button" class="studio-action" :title="uiText('geometry.createGear')" :disabled="busy || parameterDirty || Boolean(session.spec.source) || !availableAdapter?.available" @click="addPrimitive('gear')"><Cog :size="13" />Gear</button></div>
              <div class="mt-2 flex gap-1"><button type="button" class="studio-action" :disabled="busy || parameterDirty || transformDirty || !bodies.find(body => body.id === selectedBodyId)?.capabilities?.includes('cad_boolean')" title="Remove redundant CAD splitters; does not fill holes or infer missing surfaces" @click="editBody('clean')">Clean CAD</button><button type="button" class="studio-action" :disabled="busy || parameterDirty || transformDirty || !selectedBodyId || bodies.length < 2" @click="editBody('remove')">Remove body</button></div>
              <div v-if="unavailableImports.length" class="mt-2 text-[9px] text-slate-500"><span v-for="[format, info] in unavailableImports" :key="format" class="mr-2" :title="info.reason">{{ format.toUpperCase() }} unavailable</span></div>
              <div class="mt-3 border-t border-slate-200 pt-2"><div class="mb-1 font-semibold text-slate-700">Boolean operands</div><label v-for="body in bodies" :key="body.id" class="flex items-center gap-1 py-1 text-slate-600"><input type="checkbox" :disabled="!body.capabilities?.includes('cad_boolean')" :checked="booleanOperands.includes(body.id)" @change="toggleBoolean(body.id)" />{{ body.label || body.id }}</label><div class="mt-1 grid grid-cols-3 gap-1"><button type="button" class="studio-action" :disabled="booleanOperands.length < 2" @click="applyBoolean('union')">Union</button><button type="button" class="studio-action" :disabled="booleanOperands.length < 2" @click="applyBoolean('cut')">Cut</button><button type="button" class="studio-action" :disabled="booleanOperands.length < 2" @click="applyBoolean('intersection')">Intersect</button></div></div>
              <details v-if="session.spec.source && parameterDraft" class="mt-3 border-t border-slate-200 pt-2" data-testid="geometry-source-editor">
                <summary class="font-semibold">{{ uiMessages.geometry.constructionSource }}</summary>
                <textarea v-model="parameterDraft.sourceText" maxlength="64000" spellcheck="false" aria-label="CAD construction source"
                  class="studio-source mt-2 w-full rounded border border-slate-300 p-2 font-mono"></textarea>
                <p class="my-2 text-slate-500">build123d expressions only. Rebuilding retains body operations and validates their targets.</p>
                <button type="button" class="studio-action studio-primary" :disabled="busy || !parameterDirty || transformDirty" @click="applyParameters">{{ uiMessages.geometry.rebuildSource }}</button>
                <button type="button" class="studio-action" :disabled="busy || !parameterDirty" @click="resetParameters">{{ uiMessages.geometry.reset }}</button>
              </details>
              </section>
              <section v-show="editorPage === 'transform'" aria-label="Body transform" data-testid="geometry-transform-panel">
                <p class="my-2 font-semibold">{{ bodies.find(body => body.id === selectedBodyId)?.label || selectedBodyId || 'Select a body' }}</p>
                <template v-if="transformDraft">
                  <PropertyRow :label="uiText('results.operation')" input-label="Transform type" v-model="transformDraft.type" editor="select"
                    :options="['translate','rotate','scale'].map(value => ({value,label:uiMessages.geometry[value]}))" />
                  <PropertyRow v-if="transformDraft.type === 'translate'" :label="uiText('geometry.translate')" :input-label="uiText('geometry.translate')" v-model="transformDraft.translation" editor="vector" :unit="session.spec.units" />
                  <template v-if="transformDraft.type === 'rotate'">
                    <PropertyRow :label="uiText('geometry.axis')" v-model="transformDraft.axis" editor="vector" />
                    <PropertyRow :label="uiText('geometry.angle')" v-model="transformDraft.angle" editor="number" unit="deg" />
                  </template>
                  <PropertyRow v-if="transformDraft.type === 'scale'" :label="uiText('geometry.scaleFactors')" :input-label="uiText('geometry.scale')" v-model="transformDraft.factors" editor="vector" :min="0.000001" :max="100" />
                  <PropertyRow v-if="transformDraft.type !== 'translate'" :label="uiText('geometry.pivot')" v-model="transformDraft.origin" editor="vector" :unit="session.spec.units" />
                  <p class="my-2 text-slate-500">World coordinates. Rotation and scaling use the displayed pivot.</p>
                  <div class="mt-2 flex flex-wrap gap-1">
                    <button type="button" class="studio-action studio-primary" :disabled="busy || parameterDirty || !transformDirty || !bodies.some(body => body.id === selectedBodyId)" @click="applyTransform">{{ uiMessages.geometry.applyTransform }}</button>
                    <button type="button" class="studio-action" :disabled="busy || !transformDirty" @click="resetTransform">{{ uiMessages.geometry.reset }}</button>
                  </div>
                </template>
              </section>
              <section v-show="editorPage === 'dimensions'" aria-label="Geometry dimensions">
              <div class="mt-3" data-testid="geometry-parameters-panel">
                <div class="mb-1 flex items-center justify-between gap-1"><div class="font-semibold text-slate-700">{{ uiText('common.parameters') }}</div><span class="text-[9px] text-slate-400">Workbench context</span></div>
                <div v-if="parameterDraft" class="space-y-1.5">
                  <label class="flex items-center justify-between gap-2 text-slate-600"><span>Units</span><select aria-label="Document units" :value="parameterDraft.units" :disabled="busy || Boolean(session.spec.source)" @change="changeParameterUnits($event.target.value)" class="rounded border border-slate-300 bg-white px-1 py-0.5 text-[10px]"><option value="m">m</option><option value="mm">mm</option><option value="cm">cm</option></select></label>
                  <label class="flex items-center justify-between gap-2 text-slate-600"><span>Tolerance</span><input v-model.number="parameterDraft.tolerance" type="number" min="0.000001" step="0.001" class="w-24 rounded border border-slate-300 px-1.5 py-0.5 text-right font-mono text-[10px]" /></label>
                  <template v-if="parameterDraft.operation">
                    <div class="rounded bg-slate-100 px-1.5 py-1 text-[9px] font-semibold uppercase tracking-widest text-slate-500">{{ parameterDraft.operation.type }} · {{ parameterDraft.operation.id }}</div>
                    <div class="grid grid-cols-3 gap-1">
                      <label v-for="(axis, index) in ['x', 'y', 'z']" :key="`origin-${axis}`" class="text-[9px] text-slate-500">Origin {{ axis }}<input v-model.number="parameterDraft.operation.origin[index]" type="number" step="0.01" class="studio-input" /></label>
                    </div>
                    <div v-if="['box', 'extrude'].includes(parameterDraft.operation.type)" class="grid grid-cols-3 gap-1">
                      <label v-for="(axis, index) in ['x', 'y', 'z']" :key="`size-${axis}`" class="text-[9px] text-slate-500">Size {{ axis }}<input v-model.number="parameterDraft.operation.size[index]" type="number" min="0.000001" step="0.01" class="studio-input" /></label>
                    </div>
                    <div v-if="['cylinder', 'sphere'].includes(parameterDraft.operation.type)" class="grid grid-cols-2 gap-1">
                      <label class="text-[9px] text-slate-500">Radius<input v-model.number="parameterDraft.operation.radius" type="number" min="0.000001" step="0.01" class="studio-input" /></label>
                      <label v-if="parameterDraft.operation.type === 'cylinder'" class="text-[9px] text-slate-500">Height<input v-model.number="parameterDraft.operation.height" type="number" min="0.000001" step="0.01" class="studio-input" /></label>
                    </div>
                    <div v-if="parameterDraft.operation.type === 'gear'" class="grid grid-cols-2 gap-1"><label class="text-[9px] text-slate-500">Teeth<input v-model.number="parameterDraft.operation.teeth" type="number" min="3" step="1" class="studio-input" /></label><label class="text-[9px] text-slate-500">Module<input v-model.number="parameterDraft.operation.module" type="number" min="0.000001" step="0.1" class="studio-input" /></label><label class="text-[9px] text-slate-500">Face width<input v-model.number="parameterDraft.operation.height" type="number" min="0.000001" step="0.1" class="studio-input" /></label><label class="text-[9px] text-slate-500">Bore radius<input v-model.number="parameterDraft.operation.bore_radius" type="number" min="0" step="0.1" class="studio-input" /></label><p class="text-[9px] text-amber-700">Demonstration tooth outline; not an engineering involute gear.</p></div><div v-if="parameterDraft.operation.type === 'cylinder'" class="grid grid-cols-3 gap-1">
                      <label v-for="(axis, index) in ['x', 'y', 'z']" :key="`direction-${axis}`" class="text-[9px] text-slate-500">Direction {{ axis }}<input v-model.number="parameterDraft.operation.direction[index]" type="number" step="0.01" class="studio-input" /></label>
                    </div>
                    <div v-if="['translate', 'scale'].includes(parameterDraft.operation.type)" class="grid grid-cols-3 gap-1">
                      <label v-for="(axis, index) in ['x', 'y', 'z']" :key="`vector-${axis}`" class="text-[9px] text-slate-500">Vector {{ axis }}<input v-model.number="parameterDraft.operation.vector[index]" type="number" step="0.01" class="studio-input" /></label>
                    </div>
                    <div v-if="parameterDraft.operation.type === 'rotate'" class="grid grid-cols-4 gap-1">
                      <label v-for="(axis, index) in ['x', 'y', 'z']" :key="`axis-${axis}`" class="text-[9px] text-slate-500">{{ uiText('geometry.axis') }} {{ axis }}<input v-model.number="parameterDraft.operation.axis[index]" type="number" step="0.01" class="studio-input" /></label>
                      <label class="text-[9px] text-slate-500">{{ uiText('geometry.angle') }}<input v-model.number="parameterDraft.operation.angle" type="number" step="1" class="studio-input" /></label>
                    </div>
                    <div v-if="['union', 'cut', 'intersection'].includes(parameterDraft.operation.type)" class="rounded border border-slate-200 bg-slate-50 px-1.5 py-1 text-[9px] text-slate-600">Operands: {{ parameterDraft.operation.operands?.join(' · ') }}</div>

                    <div class="text-[9px] leading-snug text-slate-400">Recompute updates the geometry draft. Design variables are declared separately in Workbench.</div>
                  </template>
                  <div v-else-if="session.spec.source" class="mt-2" data-testid="geometry-source-parameters">
                    <div class="font-semibold text-slate-700">Model dimensions</div>
                    <PropertyRow v-for="(parameter,name) in parameterDraft.sourceParameters" :key="name" :label="parameter.label || name"
                      :input-label="'Source parameter '+name" :unit="parameter.unit" v-model="parameter.value" editor="number" />
                    <p v-if="!Object.keys(parameterDraft.sourceParameters).length" class="my-2 text-slate-500">No dimensions declared. Edit the construction source under Operations.</p>
                    <p class="mt-1 text-[9px] text-slate-500">These dimensions belong to the construction source and may affect several bodies. Use Transform to move only the selected body.</p>
                  </div>
                  <div v-else class="text-[9px] text-slate-400">Select a feature to edit its dimensions, or adjust global display tolerance.</div>
                    <div class="mt-1 flex items-center gap-1"><button type="button" class="studio-action flex-1" :disabled="!parameterDirty || busy || !availableAdapter?.available" @click="applyParameters">Recompute</button><button type="button" class="studio-action" :disabled="!parameterDirty || busy" @click="resetParameters">{{ uiText('geometry.reset') }}</button><span v-if="parameterDirty" class="text-[9px] font-semibold text-amber-600">dirty</span></div>
                </div>
              </div>
              </section>
              <div v-show="editorPage === 'operations'" class="mt-3 border-t border-slate-200 pt-2"><div class="mb-1 font-semibold text-slate-700">Patch map</div><div v-if="selectedFace" class="space-y-1"><div class="flex gap-1"><input v-model="patchName" class="min-w-0 flex-1 rounded border border-slate-300 px-1.5 py-1" aria-label="Patch name" /><button type="button" class="studio-action" @click="assignPatch">Assign</button></div><label class="flex items-center justify-between gap-2 text-slate-600"><span>{{ uiText('geometry.role') }}</span><select v-model="groupRole" class="rounded border border-slate-300 bg-white px-1 py-0.5 text-[10px]"><option value="boundary">Boundary</option><option value="inlet">Inlet</option><option value="outlet">Outlet</option><option value="wall">Wall</option><option value="symmetry">Symmetry</option><option value="cyclic">Cyclic</option><option value="ami">AMI</option><option value="porous">Porous zone</option><option value="rotating">Rotating zone</option><option value="region">{{ uiText('results.region') }}</option></select></label></div><div v-else class="text-slate-400">Select a face to assign an OpenFOAM patch.</div></div>
                  <div v-if="impactReport" class="mt-3 rounded border border-indigo-200 bg-indigo-50 p-2 text-[9px] text-indigo-900"><div class="mb-1 font-semibold uppercase tracking-widest">Workbench impact</div><div>{{ impactReport.bodies_added || 0 }} bodies added · {{ impactReport.bodies_removed || 0 }} removed</div><div>{{ impactReport.changed_parameters?.length || 0 }} parameters changed · {{ impactReport.changed_groups?.length || 0 }} groups changed</div><div>Mesh: {{ impactReport.mesh }} · BC: {{ impactReport.boundary_conditions }}</div></div>
              <div v-if="session.comparison" class="mt-3 border-t border-slate-200 pt-2" data-testid="geometry-draft-comparison"><div class="font-semibold">Changes from saved geometry</div><div class="mt-1 grid grid-cols-2 gap-1 text-[9px]"><template v-for="[key, label] in [['shape_changed', 'CAD shape'], ['discretization_changed', 'Surface mesh'], ['semantic_changed', 'Boundary groups']]" :key="key"><span>{{ label }}</span><span>{{ session.comparison[key] === null ? 'new / unverified base' : session.comparison[key] ? 'changed' : 'unchanged' }}</span></template><span>Bodies</span><span>+{{ session.comparison.bodies_added }} / −{{ session.comparison.bodies_removed }}</span></div><div v-if="session.comparison.changed_parameters.length" class="mt-1 text-[9px] text-slate-500">{{ session.comparison.changed_parameters.join(', ') }}</div><div class="mt-1 text-[9px] text-slate-500">Adoption {{ session.comparison.mesh === 'unchanged' ? 'keeps identical mesh inputs' : 'invalidates the previous mesh' }}. CFD readiness requires native checks.</div></div>
              <div class="mt-3 rounded border p-2" :class="validation.status === 'passed' ? 'border-emerald-200 bg-emerald-50' : validation.status === 'failed' ? 'border-rose-200 bg-rose-50' : 'border-amber-200 bg-amber-50'"><div class="flex items-center gap-1 font-semibold"><ShieldCheck :size="13" />{{ validation.status }}</div><div class="mt-1 text-[9px] text-slate-600">{{ validation.watertight === undefined ? 'Run validation after creating geometry.' : `${bodies.length} bodies · ${session.preview.faces?.length || 0} faces` }}</div><div v-if="validation.watertight !== undefined" class="mt-1 grid grid-cols-2 gap-x-2 text-[9px] text-slate-600"><span>Area {{ geometryMeasure(validation.surface_area, session.spec.units, 2) }}</span><span v-if="validation.watertight">Volume {{ geometryMeasure(validation.volume, session.spec.units, 3) }}</span><span>Coverage {{ Math.round(Number(validation.patch_coverage || 0) * 100) }}%</span><span>CFD checks pending</span></div><div v-for="item in validation.errors" :key="item" class="mt-1 text-[9px] text-rose-700">{{ item }}</div></div>
              </fieldset>
            </aside>
          </div>
          <div v-if="inspectionOnly" class="border-t border-amber-200 bg-amber-50 px-2 py-1 text-[10px] text-amber-900">Reference surface · save for inspection. Surface checks remain failed; CFD meshing is not qualified.</div>
          <footer class="flex shrink-0 flex-wrap items-center gap-1.5 border-t border-slate-300 bg-white p-2 text-[10px]"><select class="max-w-52 rounded border border-slate-300 px-2 py-1" aria-label="Geometry examples" @change="loadExample($event.target.value, $event.target)"><option value="">Load example...</option><option v-for="item in examples" :key="item.id" :value="item.id">{{ item.label }}</option></select><input ref="sourceInput" class="hidden" type="file" multiple :accept="importAccept" @change="importAsset" /><button type="button" class="studio-action" :disabled="busy" title="Import a STEP, BREP, IGES, STL, OBJ, 3MF, PLY or VTK source through build123d" @click="sourceInput?.click()">{{ importMode === 'append' ? 'Append geometry' : 'Replace geometry' }}</button><button type="button" class="studio-action" :disabled="session.cursor <= 0 || busy" :title="uiText('common.undo')" @click="perform(() => geometryStudioClient.undo(requestPayload()))"><Undo2 :size="13" />{{ uiText('common.undo') }}</button><button type="button" class="studio-action" :disabled="!session.can_redo || busy" :title="uiText('common.redo')" @click="perform(() => geometryStudioClient.redo(requestPayload()))"><Redo2 :size="13" />{{ uiText('common.redo') }}</button><button type="button" class="studio-action" :disabled="busy" :title="uiText('geometry.validateRevision')" @click="perform(() => geometryStudioClient.validate(requestPayload()), 'validation refreshed')"><ShieldCheck :size="13" />Validate</button><button type="button" class="studio-action" :disabled="busy" :title="uiText('geometry.exportMap')" @click="perform(() => geometryStudioClient.export(requestPayload()), 'STL and patch-map ready')"><Download :size="13" />{{ uiText('common.export') }}</button><button type="button" class="studio-action studio-primary" :disabled="busy || !canCommit" :title="uiText('geometry.commitRevision')" @click="commit"><GitCommitHorizontal :size="13" />Commit</button><button v-if="committedRevision" type="button" class="studio-action studio-primary" :disabled="busy" :title="uiText('geometry.importRevision')" @click="importToWorkbench"><Save :size="13" />Import {{ committedRevision }}</button><button type="button" class="studio-action studio-primary ml-auto" data-testid="geometry-apply-workbench" :disabled="busy || parameterDirty || transformDirty || Boolean(localEditRecovery) || !canCommit" @click="applyToWorkbench">{{ uiMessages.geometry.applyToWorkbench }}</button></footer>
        </main>
      </div>
    </section>
    <KonvaAnnotator v-if="annotationCapture" :open="true" :screenshot="annotationCapture.image" :case-path="casePath" :camera-state="annotationCapture.camera" :geometry-context="annotationCapture.context" :initial-document="annotationCapture.document" :initial-intent="annotationCapture.intent || ''" @close="annotationCapture = null" @submit="submitAnnotation" />
  </div>
</template>

<style scoped>
.studio-inspector { container-type:inline-size; }
.studio-editor-tabs { display:flex; gap:3px; border-bottom:1px solid #cbd5e1; margin-bottom:12px; }
.studio-editor-tabs button { flex:1; padding:7px 2px; color:#475569; border-bottom:2px solid transparent; font-size:12px; }
.studio-editor-tabs button[aria-selected="true"] { color:#1d4ed8; border-bottom-color:#2563eb; }
.studio-source { min-height:220px; font-size:12px; line-height:1.5; }
.studio-action { display: inline-flex; align-items: center; justify-content: center; gap: 3px; border: 1px solid #cbd5e1; border-radius: 4px; background: #fff; padding: 4px 6px; color: #334155; font-size: 10px; }
.studio-action:hover:not(:disabled) { background: #eff6ff; border-color: #93c5fd; color: #1d4ed8; }
.studio-action:disabled { opacity: .4; cursor: not-allowed; }
.studio-input { width: 100%; border: 1px solid #cbd5e1; border-radius: 3px; background: #fff; padding: 2px 3px; color: #334155; font: 10px ui-monospace, SFMono-Regular, Menlo, monospace; }
.studio-primary { border-color: #2563eb; background: #2563eb; color: #fff; }
.studio-primary:hover:not(:disabled) { background: #1d4ed8; color: #fff; }
</style>
