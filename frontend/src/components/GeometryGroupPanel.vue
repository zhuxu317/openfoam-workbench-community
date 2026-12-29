<script setup>
import RegionalSurfaces from './RegionalSurfaces.vue'
import { useSurfaces } from '../lib/surfaceSelection'
import { computed, ref, watch } from 'vue'
import { ChevronRight, Eye, EyeOff, Focus, ListFilter, Pencil, Plus, Trash2 } from '@lucide/vue'
import { cadPatchGroupReadiness } from '../utils/geometryBrowser'

const props = defineProps({
  groups: { type: Array, required: true },
  states: { type: Object, default: () => ({}) },
  visibility: { type: Object, default: () => ({}) },
  faceNames: { type: Object, default: () => ({}) },
  bodyNames: { type: Object, default: () => ({}) },
  selectedIds: { type: Array, default: () => [] },
  selectedBody: { type: String, default: '' },
  faceBodies: { type: Object, default: () => ({}) },
  diagnostics: { type: Object, default: () => ({}) },
  editablePatches: Boolean,
  hasFaces: { type: Boolean, default: true },
})
const emit = defineEmits(['create', 'edit', 'remove', 'select', 'member', 'toggle', 'isolate', 'edit-patch', 'delete-patch'])
const regional = useSurfaces()
const kind = ref(props.hasFaces ? 'face' : 'body')
const expanded = ref([])
const filtersOpen = ref(false)
const visibleOnly = ref(false)
const selectedBodyOnly = ref(false)
const issuesOnly = ref(false)
const hasBodies = computed(() => props.groups.some(group => group.entity_kind === 'body'))
watch(() => props.groups, (groups, previous = []) => {
  const added = groups.find(group => group.kind === 'selection' && !previous.some(old => old.group_id === group.group_id))
  if (added) kind.value = added.entity_kind
  else if (kind.value === 'body' && props.hasFaces && !hasBodies.value) kind.value = 'face'
})
const shown = computed(() => props.groups.filter(group => {
  if (group.entity_kind !== kind.value) return false
  if (visibleOnly.value && props.states[group.group_id] === 'hidden') return false
  if (selectedBodyOnly.value && props.selectedBody && !(group.entity_kind === 'body'
    ? group.member_ids.includes(props.selectedBody) : group.face_ids.some(id => props.faceBodies[id] === props.selectedBody))) return false
  return !issuesOnly.value || readiness(group) !== 'ready'
}))
function readiness(group) {
  if (group.missing_ids.length) return 'missing members'
  const checks = group.patches.map(patch => cadPatchGroupReadiness(patch, props.diagnostics).status)
  if (checks.includes('conflict')) return 'conflict'
  if (checks.includes('stale')) return 'needs review'
  if (group.patches.some(patch => patch.readiness === 'suggested')) return 'suggested'
  return 'ready'
}
function role(group) {
  if (group.entity_kind === 'body') return ''
  const roles = [...new Set(group.patches.map(patch => patch.semantic).filter(Boolean))]
  return roles.length > 1 ? 'mixed' : roles[0] || 'No semantic role'
}
function expand(id) {
  expanded.value = expanded.value.includes(id) ? expanded.value.filter(value => value !== id) : [...expanded.value, id]
}
function color(group) { return `rgb(${group.color.map(value => Math.round(value * 255)).join(',')})` }
function create() { emit('create', kind.value) }
</script>

<template>
  <RegionalSurfaces v-if="regional?.available" place="geometry"/>
  <div v-if="!regional?.available || groups.length || hasFaces" class="w-72 max-w-full text-[10px]" data-testid="geometry-groups-panel">
    <div class="flex items-center gap-1 border-b border-slate-100 py-1">
      <div v-if="hasBodies || !hasFaces" class="flex border border-slate-200" aria-label="Group entity kind">
        <button v-for="value in ['face', 'body']" :key="value" type="button" class="px-2 py-1" :class="kind === value ? 'bg-blue-50 text-blue-700' : 'text-slate-500'" @click="kind = value">{{ value === 'face' ? 'Face groups' : 'Body groups' }}</button>
      </div>
      <span v-else class="font-semibold text-slate-600">Face groups</span>
      <button type="button" class="ml-auto p-1 text-slate-500" title="Filter groups" :aria-expanded="filtersOpen" @click="filtersOpen = !filtersOpen"><ListFilter :size="13" /></button>
      <button type="button" class="p-1 text-blue-700" title="Create group" @click="create"><Plus :size="13" /></button>
    </div>
    <div v-if="filtersOpen" class="flex flex-wrap gap-2 border-b border-slate-100 py-2 text-[9px] text-slate-600">
      <label><input v-model="visibleOnly" type="checkbox" /> Visible only</label>
      <label><input v-model="selectedBodyOnly" type="checkbox" :disabled="!selectedBody" /> Selected body</label>
      <label><input v-model="issuesOnly" type="checkbox" /> Needs review</label>
    </div>
    <div v-if="diagnostics.unassigned_face_ids?.length || diagnostics.conflicts?.length" class="py-1 text-amber-700">
      <span v-if="diagnostics.unassigned_face_ids?.length">Faces without group {{ diagnostics.unassigned_face_ids.length }}</span>
      <span v-if="diagnostics.conflicts?.length" class="ml-2">Conflicts {{ diagnostics.conflicts.length }}</span>
    </div>
    <div v-for="group in shown" :key="group.group_id" class="border-b border-slate-100 last:border-0" data-testid="geometry-group" :data-group-id="group.group_id">
      <div class="flex items-center gap-1 py-1" :class="group.face_ids.some(id => selectedIds.includes(id)) ? 'bg-orange-50' : ''">
        <button type="button" class="shrink-0 p-0.5 text-slate-400" :aria-label="`${expanded.includes(group.group_id) ? 'Collapse' : 'Expand'} group ${group.name}`" @click="expand(group.group_id)"><ChevronRight :size="11" :class="expanded.includes(group.group_id) ? 'rotate-90' : ''" /></button>
        <button type="button" class="shrink-0 p-0.5 text-slate-500" :title="`${states[group.group_id] === 'hidden' ? 'Show' : 'Hide'} ${group.name}`" @click="emit('toggle', group)"><component :is="states[group.group_id] === 'hidden' ? EyeOff : Eye" :size="12" /></button>
        <span class="h-2.5 w-2.5 shrink-0 rounded-sm" :style="{ backgroundColor: color(group) }" data-testid="group-color"></span>
        <button type="button" class="min-w-0 flex-1 truncate text-left" :title="[group.name, ...group.patches.map(patch => patch.name)].join(' / ')" @click="emit('select', group)">{{ group.name }}</button>
        <span v-if="role(group)" class="max-w-16 truncate text-[8px] text-slate-500">{{ role(group) }}</span>
        <span class="w-5 shrink-0 text-right font-mono text-[9px] text-slate-400" :title="`${group.member_ids.length} ${group.entity_kind} members`">{{ group.member_ids.length }}</span>
        <span v-if="readiness(group) !== 'ready'" class="shrink-0 text-amber-600" :title="readiness(group)" aria-label="Group needs review">!</span>
        <button type="button" class="shrink-0 p-0.5 text-slate-400" :title="`Isolate ${group.name}`" @click="emit('isolate', group)"><Focus :size="11" /></button>
      </div>
      <div v-if="expanded.includes(group.group_id)" class="border-t border-slate-100 bg-slate-50 py-1 pl-4" data-testid="geometry-group-members">
        <div class="flex items-center justify-end gap-1 pr-1">
          <template v-if="group.kind === 'selection'">
            <button type="button" class="p-1 text-blue-700" :title="`Edit group ${group.name}`" @click="emit('edit', group)"><Pencil :size="12" /></button>
            <button type="button" class="p-1 text-rose-600" :title="`Delete group ${group.name}`" @click="emit('remove', group)"><Trash2 :size="12" /></button>
          </template>
          <template v-for="patch in group.patches" :key="patch.patch_id">
            <template v-if="editablePatches && !patch.read_only">
              <button type="button" class="p-1 text-blue-700" :title="`Edit CFD patch ${patch.name}`" @click="emit('edit-patch', patch)"><Pencil :size="12" /></button>
              <button type="button" class="p-1 text-rose-600" :title="`Delete CFD patch ${patch.name}`" @click="emit('delete-patch', patch)"><Trash2 :size="12" /></button>
            </template>
          </template>
        </div>
        <div class="max-h-36 overflow-y-auto">
          <button v-for="id in group.member_ids" :key="id" type="button" class="block w-full truncate px-1 py-0.5 text-left text-[9px] disabled:text-amber-700" :title="id" :disabled="group.missing_ids.includes(id)" @click="emit('member', { kind: group.entity_kind, id })">{{ (group.entity_kind === 'body' ? bodyNames[id] : faceNames[id]) || `Missing: ${id}` }}</button>
        </div>
      </div>
    </div>
    <div v-if="!shown.length" class="py-1 text-slate-400">No {{ kind }} groups</div>
  </div>
</template>
