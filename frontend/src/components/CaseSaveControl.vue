<script>
let nextDescriptionId = 0
</script>

<script setup>
import { uiText } from '../i18n/index.js'
import { Check, LoaderCircle, Save } from '@lucide/vue'
import { computed, onUnmounted, ref, watch } from 'vue'
const props = defineProps({ state: { type: Object, required: true }, compact: Boolean })
defineEmits(['save', 'review'])
const persistent = computed(() => Boolean(props.state.busy || props.state.error || props.state.review || props.state.unsaved))
const successVisible = ref(false)
const animateSuccess = ref(false)
const descriptionId = `case-save-description-${++nextDescriptionId}`
const successDurationMs = 1000
const buttonTitle = computed(() => [props.state.title, props.state.savedAt ? props.state.detail : ''].filter(Boolean).join('\n'))
let pendingSavedAt = '', timer
function hideSuccess(animate = false) {
  clearTimeout(timer)
  animateSuccess.value = animate
  successVisible.value = false
}
watch([() => props.state.caseKey, () => props.state.savedAt, () => props.state.busy, persistent, () => props.state.statusKey],
  ([scope, savedAt, busy, needsReview, statusKey], [previousScope, previousSavedAt]) => {
    if (scope !== previousScope || !savedAt) { pendingSavedAt = ''; hideSuccess(); return }
    if (savedAt !== previousSavedAt) { pendingSavedAt = savedAt; hideSuccess() }
    if (busy) { hideSuccess(); return }
    if (needsReview || statusKey !== 'common.savedStatus') { pendingSavedAt = ''; hideSuccess(); return }
    if (!pendingSavedAt) return
    // Remounts and status polling must not replay an earlier save confirmation.
    const remaining = Math.min(successDurationMs, Date.parse(pendingSavedAt) + successDurationMs - Date.now())
    pendingSavedAt = ''
    if (!(remaining > 0)) return
    animateSuccess.value = true
    successVisible.value = true
    timer = setTimeout(() => hideSuccess(true), remaining)
  })
onUnmounted(() => clearTimeout(timer))
</script>

<template>
  <div class="save-control" :class="{ compact }">
    <button type="button" class="save-button" :disabled="state.disabled" :title="buttonTitle" :aria-label="uiText('common.save')" :aria-describedby="descriptionId" @click="$emit('save')">
      <component :is="state.busy ? LoaderCircle : Save" :size="16" :class="state.busy ? 'animate-spin' : ''" /><span v-if="!compact">{{ uiText('common.save') }}</span>
    </button>
    <span :id="descriptionId" class="save-description">{{ state.detail }}</span>
    <small v-if="persistent" class="save-status" :class="state.error ? 'save-status-error' : state.review ? 'save-status-dirty' : ''"
      role="status" aria-live="polite" aria-atomic="true" :title="state.detail">
      <button v-if="state.review" type="button" class="save-status-review"
        :aria-label="uiText(state.unsaved ? 'project.reviewUnsaved' : 'project.reviewSave')" :aria-describedby="descriptionId" aria-haspopup="dialog" @click="$emit('review')">{{ state.statusKey ? uiText(state.statusKey) : state.status }}</button>
      <span v-else>{{ state.statusKey ? uiText(state.statusKey) : state.status }}</span>
    </small>
    <div v-show="successVisible || animateSuccess" class="save-success-host">
      <Transition name="save-feedback" :css="animateSuccess">
        <small v-if="successVisible" class="save-status" role="status" aria-live="polite" aria-atomic="true" :title="state.detail">
          <span class="save-success"><Check :size="12" aria-hidden="true" />{{ uiText('common.savedStatus') }}</span>
        </small>
      </Transition>
    </div>
  </div>
</template>

<style scoped>
.save-control { position: relative; display: inline-flex; flex: none; }
.save-button { display: inline-flex; align-items: center; justify-content: center; gap: 5px; height: 32px; padding: 0 9px; border: 1px solid #cbd5e1; border-radius: 4px; color: #1d4ed8; background: white; white-space: nowrap; }
.save-button:hover:not(:disabled) { background: #eff6ff; }
.save-button:disabled { opacity: .45; }
.save-status { position: absolute; left: 50%; top: calc(100% + 3px); transform: translateX(-50%); z-index: 20; display: block; width: max-content; max-width: 160px; padding: 3px 6px; border: 1px solid #e2e8f0; border-radius: 4px; background: white; box-shadow: 0 2px 6px #0f172a14; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; text-align: center; font-size: 11px; line-height: 14px; color: #475569; pointer-events: none; }
.compact .save-status { left: 0; transform: none; }
.save-success-host { position: absolute; inset: 0; pointer-events: none; }
.save-description { position: absolute; width: 1px; height: 1px; padding: 0; margin: -1px; overflow: hidden; clip: rect(0,0,0,0); white-space: nowrap; border: 0; }
.save-success { display: inline-flex; align-items: center; gap: 3px; }
.save-status-review { display: block; max-width: 100%; overflow: hidden; text-overflow: ellipsis; color: inherit; font: inherit; text-decoration: underline; text-underline-offset: 2px; pointer-events: auto; }
.save-status-review:focus-visible { outline: 2px solid #2563eb; outline-offset: 1px; }
.save-status-dirty { color: #92400e; } .save-status-error { color: #be123c; }
.save-feedback-enter-active,.save-feedback-leave-active { transition: opacity 250ms ease; }
.save-feedback-enter-from,.save-feedback-leave-to { opacity: 0; }
@media (prefers-reduced-motion: reduce) { .save-feedback-enter-active,.save-feedback-leave-active { transition: none; } }
</style>
