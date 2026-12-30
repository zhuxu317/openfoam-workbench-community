<script setup>
import { computed, inject, onBeforeUnmount, watch } from 'vue'
import { uiText } from '../i18n/index.js'

const props = defineProps({ source: { type:String, required:true }, disabled:Boolean, inspectOnly:Boolean })
const emit = defineEmits(['open-source'])
const scope = inject('nativeFileScope', null)
const canEdit = computed(() => !props.inspectOnly && /^(system|constant|0|0[.]orig)\//.test(props.source))
const label = computed(() => uiText('common.openSource', { source:props.source }))

// Replacing the settings pane on the first click would intercept the second one.
// Keep the external launch synchronous with the gesture for popup policies.
let pending
function cancel() { clearTimeout(pending) }
watch(() => [scope?.value, props.source, props.disabled, props.inspectOnly], cancel, { flush:'sync' })
onBeforeUnmount(cancel)
function open(preferEditor) {
  cancel()
  if (!props.disabled) emit('open-source', props.source, preferEditor && canEdit.value)
}
function click(event) {
  cancel()
  if (!event.detail || (!canEdit.value && event.detail === 1)) open(false)
  else if (event.detail === 1) pending = setTimeout(() => open(false), 320)
}
</script>

<template>
  <button type="button" :disabled="disabled" :title="canEdit ? source + ' · ' + uiText('common.fileGesture') : source"
    @click.stop="click" @dblclick.stop.prevent="canEdit && open(true)" @blur="cancel"
    @keydown.ctrl.enter.prevent="open(true)" @keydown.meta.enter.prevent="open(true)" @keydown.esc="cancel">
    <slot>{{ label }}</slot>
  </button>
</template>
