<script setup>
import { computed, inject, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { settingsPagesKey } from '../lib/settingsPages.js'

defineOptions({ inheritAttrs: false })
const props = defineProps({ autoShow: Boolean, resumeLabel: String, panelRole: { type: String, default: 'region' } })
const emit = defineEmits(['close'])
const pages = inject(settingsPagesKey, null)
const element = ref(null)
const open = ref(false)
const target = computed(() => pages?.target.value)
const page = { close, show, get resumeLabel() { return props.resumeLabel } }
const current = computed(() => open.value && (!target.value || (!pages.covered() && pages.stack.at(-1) === page)))
let previous = null

function show() {
  if (!open.value) previous = document.activeElement
  open.value = true
  if (target.value) pages.show(page)
  else if (!element.value.open) element.value.showModal()
  nextTick(() => {
    if (!current.value || !target.value) return
    element.value.scrollTop = 0
    if (!element.value.contains(document.activeElement)) element.value.focus({ preventScroll: true })
  })
}
function close(restore = true) {
  if (!open.value) return
  open.value = false
  pages?.remove(page)
  if (element.value?.open) element.value.close()
  emit('close')
  const from = previous
  previous = null
  if (restore && from?.isConnected) nextTick(() => from.focus({ preventScroll: true }))
}
onMounted(() => { if (props.autoShow) show() })
watch(target, (_, old) => { if (old && open.value) close(false) })
onBeforeUnmount(() => pages?.remove(page))
defineExpose({ open, current, show, close, querySelector: selector => element.value?.querySelector(selector) })
</script>

<template>
  <Teleport :to="target || 'body'">
    <component :is="target ? 'section' : 'dialog'" ref="element" v-bind="$attrs"
      :class="{ 'settings-page': target }" :hidden="target && !current ? true : undefined"
      :role="target ? panelRole : undefined" :aria-modal="target && panelRole==='dialog' ? 'false' : undefined" tabindex="-1"
      @close="close()" @keydown.esc="target && !$event.defaultPrevented && close()">
      <slot />
    </component>
  </Teleport>
</template>
<style>
.settings-workspace { position:relative; display:flex; min-width:0; min-height:0; flex:1 1 0%; flex-direction:column; background:white; overflow:hidden; isolation:isolate; }
.settings-pages { display:contents; }
.settings-pages > section.settings-page[hidden] { display:none; }
.settings-pages > section.settings-page:not([hidden]) {
  position:absolute; inset:0; z-index:2; box-sizing:border-box; width:100%; height:100%;
  min-width:0; max-width:none; max-height:none; margin:0; border:0; border-radius:0;
  overflow:auto; overscroll-behavior:contain; background:#fff; color:#24364c; box-shadow:none;
  padding:10px; overflow-wrap:anywhere; outline-offset:-2px;
}
.settings-pages .settings-page :is(header,footer,nav,.result-toolbar) { flex-wrap:wrap; }
.settings-pages .settings-page :is(input,select,textarea,pre,table,img) { min-width:0; max-width:100%; }
.settings-pages .settings-page pre { white-space:pre-wrap; overflow-wrap:anywhere; }
.settings-pages .settings-page :is(.grid,.guided-grid,.result-grid,.configuration-grid,.form-grid,.post-properties-grid) { grid-template-columns:minmax(0,1fr); }
.settings-pages .settings-page > header:first-child { position:sticky; top:-10px; z-index:1; background:#f4f7fb; }
.settings-pages > section.inspection:not([hidden]) { padding:0; }
.settings-pages .inspection .inspection-shell { height:100%; max-height:none; }
.settings-pages .inspection .inspection-content { padding:10px; max-height:none; }
.settings-pages .inspection .checklist { grid-template-columns:minmax(0,1fr); }
.settings-pages > section.configuration-dialog:not([hidden]) {
  display:flex; flex-direction:column; overflow:hidden; padding:0;
}
.settings-pages > section.configuration-dialog > header:first-child { position:static; padding:8px 10px; }
.settings-pages > section.configuration-dialog .configuration-body { min-height:85px; padding:0 10px 10px; }
.settings-pages > section.configuration-dialog > footer {
  display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:5px; padding:7px 10px;
}
.settings-pages .configuration-dialog > footer button { white-space:normal; justify-content:center; padding:5px; }
.settings-pages .configuration-dialog .sprinkler-row { grid-template-columns:repeat(2,minmax(0,1fr)); }
.settings-pages .configuration-dialog .native-findings { display:block; }
.settings-pages .configuration-dialog .native-findings thead { position:absolute; width:1px; height:1px; overflow:hidden; clip-path:inset(50%); }
.settings-pages .configuration-dialog .native-findings tbody { display:block; }
.settings-pages .configuration-dialog .native-findings tr { display:flex; flex-wrap:wrap; gap:2px 8px; border-bottom:1px solid #dbe4ef; padding:6px 0; }
.settings-pages .configuration-dialog .native-findings td { border:0; padding:0; min-width:0; }
.settings-pages .configuration-dialog .native-findings td:first-child { font-weight:600; }
.settings-pages .configuration-dialog .native-findings td:nth-child(2) { color:#925111; }
.settings-pages .configuration-dialog .native-findings td:last-child { flex:1 0 100%; }
@media (max-height:600px), (max-width:859px) {
  .settings-pages > section.configuration-dialog:not([hidden]) { display:block; overflow:auto; }
  .settings-pages .configuration-dialog > footer { position:sticky; bottom:0; background:#fff; }
}
</style>
