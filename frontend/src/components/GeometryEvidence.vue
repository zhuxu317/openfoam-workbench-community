<script setup>
import { computed, ref } from 'vue'

const props = defineProps({ records: { type: Array, default: () => [] } })
const expanded = ref(false)
const query = ref('')
const visibleRecords = computed(() => props.records.filter(record =>
  [record.id, record.entity_name, record.status].some(value =>
    String(value || '').toLowerCase().includes(query.value.trim().toLowerCase()))))
</script>

<template>
  <details v-if="records.length" class="border-y border-slate-200 text-xs" data-testid="geometry-evidence"
           @toggle="expanded = $event.target.open">
    <summary class="cursor-pointer py-2 font-medium">Dimension evidence ({{ records.length }})</summary>
    <div v-if="expanded" class="pb-2">
      <input v-model="query" aria-label="Filter dimension evidence" placeholder="Name, ID or status"
             class="w-full min-w-0 border border-slate-300 px-2 py-1 mb-2" />
      <div class="max-h-64 overflow-y-auto">
        <details v-for="record in visibleRecords" :key="record.id" class="border-b border-slate-100 py-1">
          <summary class="cursor-pointer break-words">
            {{ record.entity_name }} · {{ record.parameter }}:
            {{ record.value == null ? 'Not modelled' : `${record.value} ${record.unit}` }}
            <span class="block text-[10px] text-amber-800">{{ String(record.status).replaceAll('_', ' ') }}</span>
          </summary>
          <dl class="space-y-1 py-1 text-[10px] break-words">
            <dt class="font-medium">Identity</dt><dd>{{ record.id }}</dd>
            <dt class="font-medium">Source</dt><dd>{{ record.source }}</dd>
            <dt class="font-medium">Assumptions</dt><dd class="whitespace-pre-wrap">{{ JSON.stringify(record.details, null, 2) }}</dd>
          </dl>
        </details>
        <p v-if="!visibleRecords.length" class="text-slate-500">No matching records.</p>
      </div>
    </div>
  </details>
</template>
