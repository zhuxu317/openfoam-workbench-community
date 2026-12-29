<script setup>
import WorkspaceIcon from './WorkspaceIcon.vue'
import { catalogLabel } from '../i18n/index.js'
const props = defineProps({ modelValue: String, items: { type: Array, required: true }, id: { type: String, required: true }, panelId: String, label: { type: String, default: 'Property pages' } })
const emit = defineEmits(['update:modelValue'])
function navigate(event, index) {
  const count = props.items.length
  const next = event.key === 'Home' ? 0 : event.key === 'End' ? count - 1
    : event.key === 'ArrowRight' ? (index + 1) % count : event.key === 'ArrowLeft' ? (index + count - 1) % count : null
  if (next === null) return
  event.preventDefault()
  emit('update:modelValue', props.items[next].id)
  event.currentTarget.parentElement.querySelectorAll('[role="tab"]')[next].focus()
}
</script>
<template>
  <div class="property-tabs" role="tablist" :aria-label="label">
    <button v-for="(item, index) in items" :id="`${id}-tab-${item.id}`" :key="item.id" type="button" role="tab"
      :aria-label="catalogLabel('project', 'tab_' + id + '_' + item.id, item.label)" :aria-description="item.attention || undefined" :title="item.attention || undefined"
      :aria-selected="modelValue === item.id" :aria-controls="panelId || `${id}-panel-${item.id}`" :tabindex="modelValue === item.id ? 0 : -1"
      @click="emit('update:modelValue', item.id)" @keydown="navigate($event, index)">
      <component :is="item.icon" v-if="item.icon" :size="14" aria-hidden="true" />
      <WorkspaceIcon v-else :name="item.id" />
      {{ catalogLabel('project', 'tab_' + id + '_' + item.id, item.label) }}<span v-if="item.attention" class="tab-attention" aria-hidden="true">!</span>
    </button>
  </div>
</template>
<style scoped>
.property-tabs{display:flex;flex-shrink:0;border-bottom:1px solid #cbd5e1;background:#f8fafc;gap:2px;padding:0 6px;overflow-x:auto}
.property-tabs button{display:inline-flex;align-items:center;justify-content:center;gap:5px;min-height:35px;padding:7px 10px;border:0;border-bottom:2px solid transparent;border-radius:0;background:transparent;color:#475569;font-size:var(--wb-text-body);font-weight:var(--wb-weight-body);line-height:var(--wb-line-body);white-space:nowrap}
.property-tabs button[aria-selected=true]{border-bottom-color:#2563eb;color:#1e40af;background:#fff}
.property-tabs button:hover{background:#eff6ff}.tab-attention{color:#9a3412;font-weight:600}
@media(max-width:600px){.property-tabs{gap:0;padding:0}.property-tabs button{flex:1;padding:7px 5px;}}
</style>
