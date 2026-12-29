<script setup>
import { nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { Info, X } from '@lucide/vue'
import { uiText } from '../i18n/index.js'

const props = defineProps({ label: { type: String, required: true }, summary: { type: String, required: true }, details: { type: Array, default: () => [] } })
const trigger = ref(null), panel = ref(null), visible = ref(false), pinned = ref(false), position = ref({})
const id = 'section-help-' + crypto.randomUUID()
let timer, sequence = 0, restoringFocus = false, parentDialog
function place() {
  if (!visible.value || !trigger.value || !panel.value) return
  const rect = trigger.value.getBoundingClientRect(), height = panel.value.offsetHeight, width = panel.value.offsetWidth
  position.value = { left: Math.max(8, Math.min(rect.right - width, document.documentElement.clientWidth - width - 8)) + 'px',
    top: Math.max(8, Math.min(rect.bottom + height + 8 > window.innerHeight ? rect.top - height - 6 : rect.bottom + 6, window.innerHeight - height - 8)) + 'px' }
}
function listen(add) {
  const method = add ? 'addEventListener' : 'removeEventListener'
  document[method]('pointerdown', outside, true)
  document[method]('keydown', keyboard, true)
  document[method]('focusin', focusOutside)
  window[method]('resize', place)
  window[method]('scroll', scroll, true)
}
function close(restore = false) {
  sequence++; clearTimeout(timer); listen(false)
  panel.value?.hidePopover(); visible.value = false; pinned.value = false
  if (restore) {
    restoringFocus = true; trigger.value?.focus(); restoringFocus = false
  }
}
async function show(pin = false) {
  clearTimeout(timer)
  if (restoringFocus || (pinned.value && !pin)) return
  const stamp = ++sequence
  visible.value = true; pinned.value = pin
  await nextTick()
  if (stamp !== sequence || !panel.value?.isConnected) return
  panel.value.showPopover(); place(); listen(true)
  if (pin) panel.value.querySelector('button')?.focus()
}
function hover() { clearTimeout(timer); if (!pinned.value) timer = setTimeout(() => { void show() }, 350) }
function leave() { clearTimeout(timer); if (!pinned.value) timer = setTimeout(() => close(), 160) }
function stay() { clearTimeout(timer) }
function parentClosed() { close() }
function outside(event) { if (!trigger.value?.contains(event.target) && !panel.value?.contains(event.target)) close() }
function focusOutside(event) { if (visible.value && !trigger.value?.contains(event.target) && !panel.value?.contains(event.target)) close() }
function scroll(event) { if (!panel.value?.contains(event.target)) close() }
function keyboard(event) {
  if (event.key === 'Escape' && visible.value) { event.preventDefault(); event.stopImmediatePropagation(); close(true) }
}
watch(() => JSON.stringify([props.label, props.summary, props.details]), () => close())
onMounted(() => { parentDialog = trigger.value.closest('dialog'); parentDialog?.addEventListener('close', parentClosed) })
onBeforeUnmount(() => { close(); parentDialog?.removeEventListener('close', parentClosed) })
</script>

<template>
  <span class="section-help">
    <button ref="trigger" type="button" class="section-help-trigger" :aria-label="uiText('common.sectionHelp', {name:label})"
      :aria-expanded="pinned" :aria-controls="id" :aria-describedby="visible && !pinned ? id : undefined" aria-haspopup="dialog"
      @mouseenter="hover" @mouseleave="leave" @focus="show()" @blur="leave" @pointerdown.stop @dblclick.stop
      @click.stop="pinned ? close(true) : show(true)" @keydown.enter.stop @keydown.space.stop><Info :size="15" aria-hidden="true" /></button>
    <div :id="id" ref="panel" popover="manual" class="section-help-panel" :class="{'section-help-detail':pinned}"
      :role="pinned ? 'dialog' : 'tooltip'" :aria-label="pinned ? label : undefined" :style="position"
      @mouseenter="stay" @mouseleave="leave">
      <header v-if="pinned"><strong>{{ label }}</strong><button type="button" :aria-label="uiText('common.closeHelp')" @click="close(true)"><X :size="15" aria-hidden="true" /></button></header>
      <p>{{ summary }}</p>
      <template v-if="pinned"><p v-for="(detail,index) in details" :key="index">{{ detail }}</p><slot /></template>
    </div>
  </span>
</template>

<style scoped>
.section-help{display:inline-flex;vertical-align:middle;flex:none;float:none}
.section-help .section-help-trigger{display:inline-flex;align-items:center;justify-content:center;width:24px;height:24px;min-width:24px;margin:0;padding:3px;border:0;border-radius:4px;background:transparent;color:#64748b;cursor:help;line-height:1;box-shadow:none;float:none}
.section-help .section-help-trigger:hover{color:#2456a0;background:#eaf0f8}
.section-help .section-help-trigger:focus-visible,.section-help-panel button:focus-visible{outline:2px solid #2563eb;outline-offset:2px}
.section-help-panel{position:fixed;inset:auto;margin:0;width:300px;max-width:calc(100vw - 16px);max-height:calc(100dvh - 16px);overflow:auto;box-sizing:border-box;padding:10px 12px;border:1px solid #cbd5e1;border-radius:5px;background:#fff;color:#26354a;box-shadow:0 5px 22px #142b4724;font:var(--wb-text-body,13px)/var(--wb-line-body,1.5) system-ui,sans-serif;text-align:left;white-space:normal;overflow-wrap:anywhere}
.section-help-panel.section-help-detail{width:340px}
.section-help-panel p{margin:0;color:inherit;font:inherit}
.section-help-panel p+p{margin-top:8px}
.section-help-panel header{display:flex;align-items:center;justify-content:space-between;gap:12px;padding:0;margin:0 0 8px;border:0;background:transparent;color:inherit;font:inherit}
.section-help-panel strong{font-weight:var(--wb-weight-heading,600)}
.section-help-panel button{display:inline-flex;align-items:center;justify-content:center;width:24px;height:24px;flex:none;margin:0;padding:3px;border:0;border-radius:3px;background:transparent;color:#64748b;cursor:pointer;font:inherit}
@media(pointer:coarse){.section-help .section-help-trigger,.section-help-panel button{width:44px;height:44px;min-width:44px}}
</style>
