<script setup>
import { computed, onBeforeUnmount, ref, shallowRef, watch } from 'vue'
import { Link, Sparkles, X } from '@lucide/vue'
import { compactSuggestionReference, suggestionAnnotationContext, requestSuggestionAnnotation } from '../lib/suggestionAnnotation'
import { locale, uiText } from '../i18n/index.js'
const props = defineProps({ saved: Object, casePath: String, createRequest: Function, inline: Boolean })
const details = ref(null)
const session = shallowRef(null), phase = ref(''), nativeStatus = ref(''), error = ref(''), notice = ref('')
const recommendation = computed(() => session.value?.reference.intent === 'recommendation')
const sampling = computed(() => recommendation.value && session.value?.reference.source === 'post_processing'
  && Boolean(session.value?.reference.details?.location_kind))
const nodeReference = computed(() => recommendation.value || session.value?.reference.intent === 'node_reference')
const metric = computed(() => recommendation.value && Boolean(session.value?.reference.details?.metric_kind))
const heading = computed(() => recommendation.value ? uiText('project.askCodex')
  : nodeReference.value ? uiText('project.referenceInCodex') : `${session.value?.reference.label} reference`)
const referenceText = computed(() => session.value ? compactSuggestionReference(session.value.reference, session.value.id) : '')
const shortRequest = computed(() => {
  const ref = session.value?.reference
  return ref && [ref.case_name, ref.prompt, ref.details?.item?.name, ref.details?.description].filter(Boolean).join(' · ')
})
const fallback = computed(() => nativeStatus.value !== 'accepted')
const fallbackMessage = computed(() => ({ unavailable: 'Browser annotations unavailable here',
  refused: 'The browser declined this reference. Retry Add reference or use Copy.',
  failed: 'Browser annotation request failed. Retry Add reference or use Copy.',
  invalid_target: 'Selected target is not visible. Expand or scroll it into view, then retry Add reference.' })[nativeStatus.value])
let generation = 0
onBeforeUnmount(() => generation++)
watch([() => props.saved?.case_id, () => props.saved?.revision, () => props.casePath], () => {
  generation++; session.value = null; phase.value = ''; error.value = ''; notice.value = ''
}, { flush: 'sync' })
function current(reference) {
  return reference.case_id === props.saved?.case_id && reference.case_path === props.casePath
    && reference.input_revision === props.saved?.revision
}
function addReference() {
  const row = session.value
  if (!row || phase.value !== 'ready' || !current(row.reference)) return
  nativeStatus.value = requestSuggestionAnnotation(row.element, row.context).status
  notice.value = ''
}
async function persist(row) {
  const stamp = generation
  phase.value = 'preparing'; error.value = ''; notice.value = ''
  try {
    const instruction = row.reference.intent === 'recommendation' ? referenceText.value : row.context.initialComment
    await props.createRequest(row.reference, instruction, row.id,
      { preparedPayload: row.preparedPayload, onPreparedPayload: payload => { row.preparedPayload = payload } })
    if (stamp === generation && session.value === row && current(row.reference)) phase.value = 'ready'
  } catch (e) {
    if (stamp === generation && session.value === row) {
      phase.value = 'failed'
      const reason = e.response?.data?.detail?.message || e.message
      error.value = nodeReference.value ? uiText('project.codexReferenceFailed', {reason}) : `Reference preparation not confirmed: ${reason}. Retry preparation or select the target again.`
    }
  }
}
function start(reference, element) {
  if (!current(reference)) throw new Error('Load the saved Case and select the target again.')
  if (phase.value === 'preparing') return
  // Allocate identity before async draft capture; both native and durable paths use it.
  const id = crypto.randomUUID(), context = suggestionAnnotationContext(reference, id)
  const row = { id, reference, element, context }
  session.value = row
  void persist(row)
  nativeStatus.value = requestSuggestionAnnotation(element, context).status
}
function retryPreparation() {
  if (phase.value === 'failed' && session.value && current(session.value.reference)) void persist(session.value)
}
async function copy() {
  const row = session.value, stamp = generation
  if (!row || (phase.value !== 'ready' && !metric.value)) return
  try {
    await navigator.clipboard.writeText(phase.value === 'ready' ? referenceText.value : shortRequest.value)
    if (stamp === generation && session.value === row) {
      notice.value = recommendation.value ? uiText('project.codexRecommendationCopied')
        : nodeReference.value ? uiText('project.codexReferenceCopied') : 'Reference copied. Paste it into your chosen conversation.'
      if (details.value) details.value.open = false
    }
  } catch {
    if (stamp === generation && session.value === row) {
      notice.value = nodeReference.value ? uiText('project.codexReferenceCopyFailed') : 'Copy unavailable. Select the reference line in Details to copy manually.'
      if (details.value) details.value.open = true
    }
  }
}
function dismiss() { generation++; session.value = null; phase.value = '' }
defineExpose({ start })
</script>
<template>
  <section v-if="session" :aria-label="heading" data-testid="mesh-annotation-reference"
    class="rounded border border-slate-300 bg-white p-3 text-xs"
    :class="inline ? 'mb-4' : 'fixed bottom-4 right-4 z-[110] w-[min(380px,94vw)] shadow-lg'">
    <header class="flex items-center gap-2">
      <component :is="nodeReference && !recommendation ? Link : Sparkles" :size="14" aria-hidden="true" />
      <strong class="flex-1">{{ heading }}</strong>
      <button type="button" :aria-label="nodeReference ? uiText('project.codexReferenceClose') : 'Close suggestion reference'" @click="dismiss"><X :size="14" /></button>
    </header>
    <p v-if="!nodeReference" class="mt-1 truncate text-slate-500" :title="session.reference.case_name">{{ session.reference.case_name }}</p>
    <p v-if="!nodeReference && fallback" class="mt-2">{{ fallbackMessage }}</p>
    <p v-if="sampling && fallback" class="mt-2">{{ uiText('project.codexSamplingCopyFallback') }}</p>
    <p v-if="!fallback" class="mt-2">{{ sampling ? uiText('project.codexSamplingAnnotationReady') : nodeReference ? uiText('project.codexReferenceAccepted') : 'Annotation request accepted. The browser controls editing and submission.' }}</p>
    <p v-if="phase === 'preparing'" role="status" class="mt-2">{{ nodeReference ? uiText('project.codexReferencePreparing') : 'Preparing durable reference…' }}</p>
    <p v-if="phase === 'failed'" role="alert" class="mt-2 text-red-700">{{ error }}</p>
    <p v-if="metric" class="mt-2" role="status">{{locale==='zh-CN'?'待发送 · 请在聊天中确认发送':'Pending · send from your chat'}}</p>
    <template v-if="metric && phase==='failed'">
      <p class="select-text break-words">{{shortRequest}}</p>
      <button type="button" class="mt-2 rounded border px-2 py-1" @click="copy">{{uiText('project.codexRecommendationCopy')}}</button>
    </template>
    <template v-if="phase === 'ready'">
      <p v-if="nodeReference" role="status" data-testid="durable-reference-ready" class="mt-2 select-text break-words">{{ referenceText }}</p>
      <p v-else role="status" data-testid="durable-reference-ready" class="mt-2">Reference ready · {{ session.context.metadata.reference }}</p>
      <p v-if="nodeReference && session.reference.state === 'browser_draft'" class="mt-2">{{ uiText(session.reference.details?.browser_draft ? 'project.codexReferenceDraft' : 'project.codexReferenceSavedOnly') }}</p>
      <p v-if="!nodeReference && fallback" class="mt-2">{{ session.context.initialComment }}</p>
      <details v-if="!nodeReference && fallback" ref="details" data-testid="mesh-reference-details" class="mt-2"><summary>Details</summary><p data-testid="mesh-compact-reference" class="mt-1 select-text break-all">{{ referenceText }}</p></details>
      <div v-if="fallback || sampling || metric" class="mt-2 flex flex-wrap gap-2">
        <button type="button" class="rounded border px-2 py-1" @click="copy">{{ recommendation ? uiText('project.codexRecommendationCopy') : nodeReference ? uiText('project.codexReferenceCopy') : 'Copy reference' }}</button>
        <button v-if="(metric || fallback) && (!nodeReference || nativeStatus !== 'unavailable')" type="button" class="rounded border px-2 py-1" @click="addReference">{{ nodeReference ? uiText('project.codexReferenceRetryHost') : 'Add reference' }}</button>
      </div>
    </template>
    <button v-if="phase === 'failed'" type="button" class="mt-2 rounded border px-2 py-1" @click="retryPreparation">{{ nodeReference ? uiText('project.codexReferenceRetry') : 'Retry preparation' }}</button>
    <p v-if="notice" role="status" class="mt-2">{{ notice }}</p>
  </section>
</template>
