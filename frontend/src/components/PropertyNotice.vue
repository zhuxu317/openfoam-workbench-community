<script setup>
import { AlertTriangle, Info, Check } from '@lucide/vue'
defineProps({ tone: { type: String, default: 'info' }, detail: { type: String, default: '' } })
</script>

<template>
  <div class="property-notice" :data-tone="tone" :role="tone === 'error' ? 'alert' : 'status'">
    <component :is="tone === 'success' ? Check : ['warning', 'error'].includes(tone) ? AlertTriangle : Info" :size="13" aria-hidden="true" />
    <div class="min-w-0 flex-1"><slot /><details v-if="detail"><summary>Details</summary><pre>{{ detail }}</pre></details></div>
    <slot name="action" />
  </div>
</template>

<style scoped>
.property-notice { display:flex; align-items:flex-start; gap:6px; padding:6px 8px; border:1px solid #e2e8f0; border-radius:4px; color:#475569; background:#f8fafc; font-size:11px; overflow-wrap:anywhere; }
.property-notice > svg { flex-shrink:0; margin-top:1px; }
.property-notice[data-tone=error] { border-color:#fecdd3; color:#9f1239; background:#fff7f8; }
.property-notice[data-tone=warning] { border-color:#fde68a; color:#92400e; background:#fffbeb; }
.property-notice[data-tone=success] { color:#047857; }
summary { cursor:pointer; margin-top:3px; font-size:10px; }
pre { max-height:160px; overflow:auto; white-space:pre-wrap; overflow-wrap:anywhere; font:10px ui-monospace,monospace; margin-top:4px; }
</style>
