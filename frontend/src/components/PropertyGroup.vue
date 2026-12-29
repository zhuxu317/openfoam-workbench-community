<script setup>
import SectionHelp from './SectionHelp.vue'
defineProps({ title: { type: String, required: true }, open: { type: Boolean, default: true }, help: { type: String, default: '' }, helpDetails: { type: Array, default: () => [] } })
</script>

<template>
  <details class="property-group" :open="open">
    <summary><span class="property-group-title">{{ title }}</span><SectionHelp v-if="help" :label="title" :summary="help" :details="helpDetails" /><span class="property-group-summary"><slot name="summary" /></span></summary>
    <div class="property-group-body"><slot /></div>
  </details>
</template>

<style scoped>
.property-group { border:1px solid #e2e8f0; border-radius:4px; overflow:clip; background:white; }
summary { display:list-item; padding:6px 8px; background:#f1f5f9; color:#334155; cursor:pointer; font-size:var(--wb-text-body); line-height:var(--wb-line-body); font-weight:var(--wb-weight-heading); }
.property-group-title { margin-right:5px; }
.property-group-summary { float:right; font-weight:400; font-size:var(--wb-text-small,11px); color:#64748b; }
.property-group-body { min-width:0; container-type:inline-size; }
</style>
