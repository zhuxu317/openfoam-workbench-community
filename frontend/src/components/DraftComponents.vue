<script setup>
import { computed } from 'vue'
import { setupText as tr } from '../utils/guidedSetup'
import { componentIdentity } from '../utils/engineeringMarkers'

const props = defineProps({
  kind: { type: String, required: true },
  items: { type: Array, default: () => [] },
  selectedId: { type: String, default: '' },
  markers: { type: Array, default: () => [] },
  solverProfile: { type: String, default: '' },
  nativeStatus: { type: Object, default: null },
})
const emit = defineEmits(['locate', 'edit-position'])
const shown = computed(() => props.selectedId
  ? props.items.filter(item => componentIdentity(item, props.kind) === props.selectedId) : props.items)
const generated = computed(() => props.nativeStatus?.generated === true)
function marker(item) { return props.markers.find(row => row.id === componentIdentity(item, props.kind)) }
function rows(item) { return Object.entries(item.parameters || {}).sort(([a], [b]) => a.localeCompare(b)) }
function unknown(item) { return rows(item).filter(([, parameter]) => parameter?.status === 'unknown' || parameter?.value == null) }
function materialTargets(item) {
  const linked = item.parameters?.geometry_targets
  const ids = linked?.status !== 'unknown' && Array.isArray(linked?.value) ? linked.value : []
  return [...new Set([item.target, ...ids].filter(value => typeof value === 'string' && value))]
}
function value(parameter) {
  if (parameter?.value == null) return 'Unknown'
  return `${typeof parameter.value === 'string' ? parameter.value : JSON.stringify(parameter.value)}${parameter.unit ? ` ${parameter.unit}` : ''}`
}
</script>

<template>
  <div class="space-y-2 text-[11px]" data-testid="managed-device-drafts">
    <p v-if="!shown.length" class="text-slate-500">No saved {{ kind }} intentions.</p>
    <details v-for="item in shown" :key="componentIdentity(item, kind)" :open="!!selectedId" class="border-b border-slate-200 pb-2" :data-component-id="componentIdentity(item, kind)">
      <summary class="cursor-pointer font-semibold text-slate-800">{{ item.name }}</summary>
      <div v-if="kind === 'sprinklers'" class="mt-1 flex gap-3 text-blue-700">
        <button type="button" @click="emit('edit-position', componentIdentity(item, kind))">{{ tr('Edit position', '编辑位置') }}</button>
        <button v-if="marker(item)?.position" type="button" @click="emit('locate', marker(item).id)">{{ tr('Locate', '定位') }}</button>
      </div>
      <p v-if="kind !== 'materials' && !marker(item)?.position" class="mt-1 text-amber-700">Pending location · enter a position to show this object.</p>
      <p v-else-if="kind === 'ignitors'" class="mt-1 text-slate-600">Position: {{ marker(item).position.join(', ') }} m</p>
      <p v-if="kind === 'materials' && materialTargets(item).length" class="mt-1 text-slate-600">Targets: {{ materialTargets(item).join(', ') }}</p>
      <p v-else-if="item.target" class="mt-1 text-slate-600">Target: {{ item.target }}</p>
      <p v-if="unknown(item).length" class="mt-1 text-amber-800" :title="unknown(item).map(([name]) => name).join(', ')">{{ unknown(item).length }} parameters have no saved value; review before preparation.</p>
      <table class="mt-2 w-full border-collapse text-left text-[10px]">
        <thead><tr class="text-slate-500"><th class="border-b p-1">Parameter</th><th class="border-b p-1">Saved value</th><th class="border-b p-1">Source</th></tr></thead>
        <tbody><tr v-for="[name, parameter] in rows(item)" :key="name">
          <td class="border-b p-1 font-mono">{{ name }}</td>
          <td class="border-b p-1" :class="parameter?.value == null ? 'text-amber-700' : ''">{{ value(parameter) }}</td>
          <td class="border-b p-1 text-slate-600" :title="parameter?.note || ''">{{ parameter?.status || 'unknown' }}<span v-if="parameter?.source"> · {{ parameter.source }}</span><span v-if="parameter?.page"> · {{ parameter.page }}</span></td>
        </tr></tbody>
      </table>
      <details v-if="kind !== 'sprinklers' || marker(item)?.missing?.length" class="mt-2 text-slate-500">
        <summary class="cursor-pointer">Preparation and display evidence</summary>
        <p v-if="generated" class="mt-1">{{ kind === 'ignitors' ? 'Generated diagnostic gas-cell fuel sources are not physical inlet patches.' : kind === 'materials' ? 'Reacting solid regions are recorded; long-duration pyrolysis has not been validated.' : 'Native inputs are recorded; full runtime validation is separate.' }}</p>
        <p v-else class="mt-1">Saved intent only; native preparation is not recorded for this item.</p>
        <p v-if="solverProfile">Target profile: {{ solverProfile }}.</p>
        <p v-if="marker(item)?.missing?.length">Display details not available: {{ marker(item).missing.join(', ') }}.</p>
      </details>
    </details>
  </div>
</template>
