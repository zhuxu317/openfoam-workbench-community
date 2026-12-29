<script setup>
import { ref, computed, nextTick } from 'vue'
import PropertyRow from './PropertyRow.vue'

const props = defineProps({
  modelValue: { type: [Number, String], required: true },
  label: { type: String, required: true },
  paramKey: { type: String, default: '' },     // routes the viewport overlay (empty → no hover overlay)
  hoverable: { type: Boolean, default: true },
  numeric: { type: Boolean, default: true },
  integer: { type: Boolean, default: false },
  step: { type: [Number, String], default: 0.01 },
  min: { type: [Number, String], default: undefined },
  max: { type: [Number, String], default: undefined },
  unitStr: { type: String, default: '' },      // 'm', 's', '' …
  hint: { type: String, default: '' },         // tooltip shown via the ⓘ icon
  decimals: { type: Number, default: 2 },      // float display precision
  dimWhenZero: { type: Boolean, default: false }, // grey out "0" to hint "disabled"
})
const emit = defineEmits(['update:modelValue', 'hover'])

const editing = ref(false)
const draft = ref('')
const inputEl = ref(null)

const displayValue = computed(() => {
  if (typeof props.modelValue === 'number') {
    if (props.integer) return String(props.modelValue)
    // toFixed → strip trailing zeros (but keep one decimal if the value isn't an integer)
    const s = Number(props.modelValue).toFixed(props.decimals)
    return s.replace(/(\.\d*?)0+$/, '$1').replace(/\.$/, '')
  }
  return String(props.modelValue)
})

const isZeroFloat = computed(() =>
  props.numeric && !props.integer && Number(props.modelValue) === 0
)

async function startEdit() {
  if (editing.value) return
  draft.value = String(props.modelValue)
  editing.value = true
  await nextTick()
  inputEl.value?.focus()
  inputEl.value?.select?.()
}

function commit() {
  if (!editing.value) return
  editing.value = false
  if (!props.numeric) {
    emit('update:modelValue', draft.value)
    return
  }
  const n = Number(draft.value)
  if (Number.isFinite(n)) {
    emit('update:modelValue', props.integer ? Math.round(n) : n)
  }
  // invalid → silently keep the previous value (display will revert)
}

function cancel() {
  editing.value = false
}

function onMouseEnter() {
  if (props.hoverable && !editing.value && props.paramKey) emit('hover', props.paramKey)
}
function onMouseLeave() {
  if (props.hoverable && !editing.value) emit('hover', '')
}
</script>

<template>
  <PropertyRow :label="label" :unit="unitStr" :hint="hint" class="group select-none"
    :class="hoverable && !editing ? 'cursor-pointer hover:bg-blue-50' : 'cursor-default'"
    :title="hint || 'Double-click to edit'" @mouseenter="onMouseEnter" @mouseleave="onMouseLeave" @dblclick="startEdit">
    <input v-if="editing" ref="inputEl" :type="numeric ? 'number' : 'text'" :aria-label="label"
      :step="step" :min="min" :max="max" v-model="draft" @keydown.enter.prevent="commit" @keydown.esc.prevent="cancel" @blur="commit" />
    <template v-else>
      <span class="font-mono tabular-nums" :class="isZeroFloat && dimWhenZero ? 'text-slate-300' : 'text-slate-700'">{{ displayValue }}</span>
      <span class="opacity-0 group-hover:opacity-100 text-[10px] text-blue-500" aria-hidden="true">✎</span>
    </template>
  </PropertyRow>
</template>
