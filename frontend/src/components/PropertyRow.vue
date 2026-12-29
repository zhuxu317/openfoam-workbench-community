<script setup>
import NativeFileButton from './NativeFileButton.vue'
import { uiText } from '../i18n/index.js'
import { computed } from 'vue'
import { FileCode2 } from '@lucide/vue'

const props = defineProps({
  label: { type: String, required: true },
  modelValue: { default: null },
  unit: { type: String, default: '' },
  editor: { type: String, default: '' },
  options: { type: Array, default: () => [] },
  inputLabel: { type: String, default: '' },
  hint: { type: String, default: '' },
  source: { type: String, default: '' },
  state: { type: String, default: '' },
  disabled: Boolean,
  placeholder: { type: String, default: '' },
  min: { default: undefined },
  max: { default: undefined },
  step: { default: 'any' },
})
const emit = defineEmits(['update:modelValue', 'open-source'])
const choices = computed(() => props.options.map(option => typeof option === 'object' ? option : { value: option, label: option }))
const customValue = computed(() => props.modelValue != null && !choices.value.some(option => option.value === props.modelValue))
const displayed = computed(() => props.modelValue == null || props.modelValue === '' ? '—'
  : Array.isArray(props.modelValue) ? props.modelValue.join(' × ')
    : typeof props.modelValue === 'boolean' ? uiText(props.modelValue ? 'common.on' : 'common.off') : String(props.modelValue))
function input(event) {
  const value = event.target.value
  emit('update:modelValue', props.editor === 'number' && value !== '' ? Number(value) : value)
}
// Format the overlay only; the native input keeps its full value and selection.
function vectorValue(value) {
  return typeof value !== 'number' || Number.isInteger(value) ? value : Number(value.toPrecision(6))
}
function updateAxis(event, axis) {
  const value = [...props.modelValue]
  value[axis] = event.target.value === '' ? '' : Number(event.target.value)
  emit('update:modelValue', value)
}
</script>

<template>
  <div class="property-row" :data-property-editor="editor || undefined" :data-property-state="state || undefined" :title="hint || undefined">
    <span class="property-label">{{ label }}<span v-if="unit && editor === 'vector'" class="property-label-unit">{{ unit }}</span></span>
    <div class="property-value">
      <slot>
        <div v-if="editor === 'vector'" class="property-vector">
          <label v-for="(value, axis) in modelValue" :key="axis" class="property-axis">
            <span aria-hidden="true">{{ 'XYZ'[axis] }}</span>
            <span class="property-number">
              <input type="number" :aria-label="`${inputLabel || label} ${'XYZ'[axis]}`" :value="value"
                :title="String(value)" :disabled="disabled" :min="min" :max="max" :step="step" @input="updateAxis($event, axis)" />
              <span class="property-number-display" aria-hidden="true">{{ vectorValue(value) }}</span>
            </span>
          </label>
        </div>
        <input v-else-if="editor === 'boolean'" type="checkbox" :aria-label="inputLabel || label" :checked="modelValue"
          :disabled="disabled" @change="emit('update:modelValue', $event.target.checked)" />
        <select v-else-if="editor === 'select'" :aria-label="inputLabel || label" :value="modelValue" :disabled="disabled"
          @change="input">
          <option v-if="customValue" :value="modelValue">{{ modelValue }} · custom</option>
          <option v-for="option in choices" :key="option.value" :value="option.value">{{ option.label }}</option>
        </select>
        <input v-else-if="editor" :title="modelValue == null ? undefined : String(modelValue)" :type="editor === 'number' ? 'number' : 'text'" :aria-label="inputLabel || label"
          :value="modelValue" :disabled="disabled" :placeholder="placeholder" :min="min" :max="max" :step="step" @input="input" />
        <span v-else class="property-readonly" :title="displayed">{{ displayed }}</span>
      </slot>
      <span v-if="unit && editor !== 'vector'" class="property-unit">{{ unit }}</span>
      <NativeFileButton v-if="source" :source="source" class="property-source" :aria-label="uiText('common.openSource', {source})"
        @open-source="(path, preferEditor) => emit('open-source', path, preferEditor)"><FileCode2 :size="13" aria-hidden="true" /></NativeFileButton>
    </div>
  </div>
</template>

<style scoped>
.property-row { display:grid; grid-template-columns:minmax(0,.9fr) minmax(0,1.1fr); align-items:center; gap:5px 10px; min-height:38px; padding:6px 8px; border-bottom:1px solid #edf0f4; }
.property-row:last-child { border-bottom:0; }
.property-label { min-width:0; color:#172033; font-size:var(--wb-text-body); line-height:var(--wb-line-body); font-weight:var(--wb-weight-label); overflow-wrap:anywhere; }
.property-label-unit { margin-left:5px; color:#64748b; font-size:11px; font-weight:600; }
.property-value { display:flex; align-items:center; gap:5px; min-width:0; color:#0f172a; font-size:var(--wb-text-body); line-height:var(--wb-line-body); font-weight:var(--wb-weight-body); }
.property-readonly { min-width:0; overflow-wrap:anywhere; font-variant-numeric:tabular-nums; }
.property-unit { color:#64748b; font-size:11px; font-weight:400; flex-shrink:0; }
.property-source { display:inline-flex; align-items:center; color:#64748b; padding:2px; margin-left:auto; background:transparent; border:0; border-radius:3px; }
.property-source:hover { color:#1d4ed8; background:#eff6ff; }
.property-value :deep(input:not([type=checkbox])), .property-value :deep(select) { min-width:0; width:100%; padding:5px 6px; border:0; border-bottom:1px solid #cbd5e1; border-radius:0; background:#fff; color:#0f172a; font-size:var(--wb-text-body); line-height:var(--wb-line-body); font-weight:var(--wb-weight-body); font-variant-numeric:tabular-nums; }
.property-value :deep(input[type=number]) { text-align:right; appearance:textfield; }
.property-value :deep(input::-webkit-inner-spin-button) { appearance:none; }
.property-value :deep(input[type=checkbox]) { accent-color:#2563eb; width:16px; height:16px; margin:0; margin-left:auto; }
.property-value :deep(input:focus), .property-value :deep(select:focus) { outline:2px solid #93c5fd; outline-offset:1px; }
.property-row[data-property-editor=vector] { grid-template-columns:minmax(100px,.85fr) minmax(0,2.15fr); }
.property-vector { display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); gap:6px; width:100%; }
.property-axis { display:flex; align-items:center; min-width:0; background:#fff; border-bottom:1px solid #cbd5e1; }
.property-axis > span:first-child { padding-left:5px; color:#64748b; font-size:11px; font-weight:400; }
.property-axis input { padding-left:2px !important; padding-right:4px !important; border:0 !important; text-align:right; }
.property-number { position:relative; flex:1; min-width:0; }
.property-number-display { position:absolute; inset:0; display:flex; align-items:center; justify-content:flex-end; padding:5px 4px 5px 2px; background:#fff; pointer-events:none; font-variant-numeric:tabular-nums; }
.property-number:focus-within .property-number-display { display:none; }
.property-axis:has(input:disabled) .property-number-display { color:#64748b; background:var(--wb-readonly,#eceff2); }
@container (min-width:351px) and (max-width:390px) {
  .property-axis { flex-direction:column; align-items:stretch; }
  .property-axis > span:first-child { padding:2px 4px 0; }
  .property-number { width:100%; }
}
@container (max-width:350px) { .property-row[data-property-editor=vector] { grid-template-columns:minmax(0,1fr); } }
@container (max-width:260px) { .property-row, .property-vector { grid-template-columns:minmax(0,1fr); } }
.property-row[data-property-state=warning] { box-shadow:inset 2px 0 #f59e0b; }
.property-row[data-property-state=error], .property-row[data-property-state=conflict] { box-shadow:inset 2px 0 #e11d48; background:#fff7f8; }
.property-row[data-property-state=modified] { box-shadow:inset 2px 0 #2563eb; }
.property-value :deep(:disabled) { color:#64748b; background:var(--wb-readonly,#eceff2); }
</style>
