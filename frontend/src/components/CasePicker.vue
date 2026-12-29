<script setup>
import { uiText, formatDate, formatCount } from '../i18n/index.js'
import { computed, ref, onMounted, watch, nextTick } from 'vue'
import axios from 'axios'
import NativeCaseBrowser from './NativeCaseBrowser.vue'
import { useCaseCreation } from '../lib/caseCreation.js'
import { Check, ChevronDown, ChevronRight, MoreHorizontal, RefreshCw, Settings, X } from '@lucide/vue'

// Shared icon-button treatment for this dialog: 16px glyph in a 28px target, neutral
// slate that turns blue on hover, and a visible keyboard focus ring.
const iconButton = 'grid h-7 w-7 shrink-0 place-items-center rounded border border-slate-300 bg-white text-slate-500 transition-colors hover:border-blue-500 hover:text-blue-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 focus-visible:ring-offset-1 disabled:cursor-not-allowed disabled:opacity-50'

const props = defineProps({
  open: { type: Boolean, required: true },
})
const emit = defineEmits(['close', 'load'])

const cases = ref([])
const dialog = ref(null)
const refreshing = ref(false)
const error = ref('')
const searchInput = ref(null)
const fileInput = ref(null)
const importBusy = ref(false)
const deletingBusy = ref({})
const selectedPaths = ref(new Set())
const batchDeleting = ref(false)
const manageMode = ref(false)
const expanded = ref(new Set())
const menuFor = ref('')
const inspecting = ref(null)
const checking = ref(false)
function browse(c) {
  menuFor.value = ''
  inspecting.value = c
  nextTick(() => dialog.value?.querySelector('[data-testid=native-case-browser]')?.focus())
}
function backToList(copied) {
  inspecting.value = null
  nextTick(() => searchInput.value?.focus({ preventScroll: true }))
  if (copied) {
    clearFilters()
    query.value = copied
    refresh()
  }
}
const query = ref('')
const versionFilter = ref('')
const unrecordedVersion = 'unrecorded'
const newName = ref('')
const creation = useCaseCreation({ api: axios, key: 'ofw:pending-blank-case-creation',
  onCreated: data => emit('load', { mode: 'server', path: data.path, name: data.name, openSetup: true }) })
const { pending: pendingCreation, busy: creating } = creation
const showCreate = ref(Boolean(pendingCreation.value))
if (pendingCreation.value) newName.value = pendingCreation.value.name

const recordedVersions = computed(() => {
  const versions = new Set(cases.value.map(c => c.openfoam_version).filter(Boolean))
  if (versionFilter.value && versionFilter.value !== unrecordedVersion) versions.add(versionFilter.value)
  return [...versions].sort((a, b) => b.localeCompare(a, undefined, { numeric: true }))
})
const hasUnrecordedVersion = computed(() =>
  versionFilter.value === unrecordedVersion || cases.value.some(c => !c.openfoam_version),
)

function versionLabel(version) {
  if (!version) return uiText('project.caseVersionUnrecorded')
  return version.startsWith('v') ? version : uiText('project.caseVersionFoundation', { version })
}

const visibleCases = computed(() => {
  const needle = query.value.trim().toLowerCase()
  return cases.value.filter(c =>
    (!versionFilter.value || versionFilter.value === (c.openfoam_version || unrecordedVersion)) &&
    (!needle || c.name?.toLowerCase().includes(needle) || c.path?.toLowerCase().includes(needle)),
  ).sort((a, b) => (b.modified_at || 0) - (a.modified_at || 0))
})
const selectedCases = computed(() =>
  visibleCases.value.filter((c) => selectedPaths.value.has(c.path)),
)
const selectedCount = computed(() => selectedCases.value.length)
const allVisibleSelected = computed(() =>
  visibleCases.value.length > 0 && visibleCases.value.every((c) => selectedPaths.value.has(c.path)),
)

// Selection follows the visible rows so a filtered-out Case can never be part of a
// bulk delete the user cannot see.
watch(visibleCases, rows => {
  const visible = new Set(rows.map(c => c.path))
  selectedPaths.value = new Set([...selectedPaths.value].filter(path => visible.has(path)))
  if (!visible.has(menuFor.value)) menuFor.value = ''
})

function clearFilters() {
  query.value = ''
  versionFilter.value = ''
  searchInput.value?.focus()
}

async function refresh() {
  refreshing.value = true
  error.value = ''
  try {
    const res = await axios.get('/api/case/list')
    cases.value = res.data.cases ?? []
  } catch (e) {
    error.value = e?.response?.data?.detail || e?.message || String(e)
  } finally {
    refreshing.value = false
  }
}

function syncDialog(open) {
  if (open) {
    dialog.value.showModal()
    refresh()
  } else {
    inspecting.value = null
    dialog.value.close()
  }
}

watch(() => props.open, syncDialog, { flush: 'post' })
onMounted(() => syncDialog(props.open))

async function loadCase(c) {
  if (checking.value) return
  if (c.native_browse && c.mesh_kind === 'blockMesh') {
    checking.value = true
    try {
      const { data } = await axios.get('/api/case/native-preview', { params: { case_path: c.path, check_mesh: true } })
      if (!props.open || inspecting.value) return
      if (data.browse_first) return browse(c)
    } catch (e) {
      error.value = e?.response?.data?.detail || e.message
      return
    } finally {
      checking.value = false
    }
  }
  emit('load', { mode: 'server', path: c.path, name: c.name })
}

async function createBlankCase(preset = 'blank') {
  await creation.create({ name: newName.value, preset: pendingCreation.value?.preset || preset })
  error.value = creation.error.value
}
async function checkCreationResult() {
  await creation.check()
  error.value = creation.error.value
}

function isSelected(c) {
  return selectedPaths.value.has(c.path)
}

function toggleCase(c) {
  const next = new Set(selectedPaths.value)
  if (next.has(c.path)) next.delete(c.path)
  else next.add(c.path)
  selectedPaths.value = next
}

function toggleAllVisible() {
  if (allVisibleSelected.value) {
    selectedPaths.value = new Set()
    return
  }
  selectedPaths.value = new Set(visibleCases.value.map((c) => c.path))
}

function toggleDetails(c) {
  const next = new Set(expanded.value)
  if (next.has(c.path)) next.delete(c.path)
  else next.add(c.path)
  expanded.value = next
}

async function deleteOne(c) {
  await axios.delete('/api/case/delete', {
    params: { case_path: c.path },
    timeout: 120_000,
  })
}

async function deleteCase(c) {
  menuFor.value = ''
  if (deletingBusy.value[c.path]) return
  const ok = window.confirm(uiText('project.confirmDelete', {name:c.name,path:c.path}))
  if (!ok) return
  deletingBusy.value = { ...deletingBusy.value, [c.path]: true }
  error.value = ''
  try {
    await deleteOne(c)
    cases.value = cases.value.filter((row) => row.path !== c.path)
  } catch (e) {
    error.value = e?.response?.data?.detail || e?.message || String(e)
  } finally {
    deletingBusy.value = { ...deletingBusy.value, [c.path]: false }
  }
}

async function deleteSelected() {
  if (batchDeleting.value) return
  const targets = selectedCases.value
  if (!targets.length) return
  const ok = window.confirm(uiText('project.confirmDeleteMany', {count:targets.length}))
  if (!ok) return
  batchDeleting.value = true
  error.value = ''
  const failures = []
  let remaining = cases.value
  try {
    for (const c of targets) {
      deletingBusy.value = { ...deletingBusy.value, [c.path]: true }
      try {
        await deleteOne(c)
        remaining = remaining.filter((row) => row.path !== c.path)
      } catch (e) {
        failures.push(`${c.name}: ${e?.response?.data?.detail || e?.message || e}`)
      } finally {
        deletingBusy.value = { ...deletingBusy.value, [c.path]: false }
      }
    }
    cases.value = remaining
    if (failures.length) error.value = uiText('project.deleteFailure', {errors:failures.join('; ')})
  } finally {
    batchDeleting.value = false
  }
}

function triggerFile() {
  fileInput.value?.click()
}

async function uploadFile(ev) {
  const file = ev.target.files?.[0]
  if (!file || importBusy.value) return
  ev.target.value = ''
  importBusy.value = true
  try {
    emit('load', { mode: 'file', file })
  } finally {
    importBusy.value = false
  }
}

function fmtBytes(n) {
  if (n == null) return '—'
  if (n < 1e3) return `${n} B`
  if (n < 1e6) return `${formatCount(n / 1e3, {minimumFractionDigits:1, maximumFractionDigits:1})} KB`
  if (n < 1e9) return `${formatCount(n / 1e6, {minimumFractionDigits:1, maximumFractionDigits:1})} MB`
  return `${formatCount(n / 1e9, {minimumFractionDigits:2, maximumFractionDigits:2})} GB`
}

// On-demand size for cases where `du -sb` timed out in the bulk list
// (huge runs with 100k+ files). Click-to-compute keeps the list snappy
// for the common case.
const sizingBusy = ref({})
async function computeSize(c) {
  if (sizingBusy.value[c.path]) return
  sizingBusy.value = { ...sizingBusy.value, [c.path]: true }
  try {
    const res = await axios.get('/api/case/size', {
      params: { case_path: c.path }, timeout: 120_000,
    })
    c.bytes_on_disk = res.data.bytes_on_disk
  } catch { /* surface as button label staying default */ }
  finally {
    sizingBusy.value = { ...sizingBusy.value, [c.path]: false }
  }
}

function fmtTime(t) {
  if (!t) return '—'
  const dt = new Date(t * 1000)
  return formatDate(dt)
}
</script>

<template>
  <dialog ref="dialog" :aria-labelledby="inspecting ? 'native-case-title' : 'load-case-title'"
    class="fixed inset-0 m-auto h-fit w-[calc(100%-2rem)] max-w-3xl rounded-lg border border-slate-200 bg-white p-0 shadow-xl backdrop:bg-slate-900/50"
    @keydown.esc.prevent.stop="inspecting ? backToList() : emit('close')"
    @cancel.prevent="inspecting ? backToList() : emit('close')" @click.self="emit('close')">
    <NativeCaseBrowser v-if="open && inspecting" :source="inspecting" @back="backToList" @close="emit('close')" />
    <div v-if="open" v-show="!inspecting" class="flex max-h-[88dvh] min-w-0 flex-col">
      <header class="flex min-h-10 flex-wrap items-center justify-between gap-2 border-b border-slate-200 bg-gray-50 px-4 py-2">
        <h2 id="load-case-title" class="text-sm font-semibold uppercase tracking-widest text-slate-900" data-testid="load-case-title">{{ uiText('project.loadCaseLower') }}</h2>
        <div class="flex items-center gap-2">
          <button type="button" @click="manageMode = !manageMode" :aria-pressed="manageMode"
            :title="uiText(manageMode ? 'common.doneAction' : 'common.manage')" :aria-label="uiText(manageMode ? 'common.doneAction' : 'common.manage')"
            :class="[iconButton, manageMode ? 'border-blue-500 bg-blue-50 text-blue-700' : '']">
            <Check v-if="manageMode" :size="16" :stroke-width="2" aria-hidden="true" />
            <Settings v-else :size="16" :stroke-width="2" aria-hidden="true" />
          </button>
          <button type="button" @click="refresh" :disabled="refreshing" :title="uiText('common.refresh')" :aria-label="uiText('common.refresh')"
            :class="iconButton">
            <RefreshCw :size="16" :stroke-width="2" :class="refreshing ? 'animate-spin' : ''" aria-hidden="true" />
          </button>
          <button type="button" :title="uiText('project.loadClose')" :aria-label="uiText('project.loadClose')" @click="emit('close')" :class="iconButton">
            <X :size="16" :stroke-width="2" aria-hidden="true" />
          </button>
        </div>
      </header>

      <div class="grid grid-cols-[minmax(0,1fr)_minmax(0,8rem)] items-end gap-2 border-b border-slate-200 px-4 py-2 sm:grid-cols-[minmax(0,1fr)_11rem]">
        <div class="min-w-0">
          <label for="case-picker-search" class="block text-[10px] font-medium uppercase tracking-wide text-slate-500">{{ uiText('common.search') }}</label>
          <input id="case-picker-search" ref="searchInput" v-model="query" type="search" autofocus
            :aria-label="uiText('project.searchCases')" :placeholder="uiText('project.searchPlaceholder')"
            class="mt-0.5 block h-7 w-full min-w-0 rounded border border-slate-300 px-2 text-xs focus-visible:outline-blue-600" />
        </div>
        <div class="min-w-0">
          <label for="case-picker-version" class="block text-[10px] font-medium uppercase tracking-wide text-slate-500">{{ uiText('project.caseVersion') }}</label>
          <select id="case-picker-version" v-model="versionFilter"
            class="mt-0.5 block h-7 w-full min-w-0 rounded border border-slate-300 bg-white px-1.5 text-xs focus-visible:outline-blue-600">
            <option value="">{{ uiText('project.caseVersionAll') }}</option>
            <option v-for="version in recordedVersions" :key="version" :value="version">{{ versionLabel(version) }}</option>
            <option v-if="hasUnrecordedVersion" :value="unrecordedVersion">{{ versionLabel(null) }}</option>
          </select>
        </div>
      </div>

      <div v-if="manageMode && selectedCount" class="flex items-center gap-2 border-b border-slate-200 bg-rose-50/60 px-4 py-2">
        <span class="text-[11px] text-slate-700">{{ uiText('common.selectedCount', {count: formatCount(selectedCount)}) }}</span>
        <button @click="deleteSelected" :disabled="batchDeleting"
          class="rounded border border-rose-300 px-2 py-0.5 text-[11px] text-rose-700 hover:bg-rose-50 disabled:opacity-50">
          {{ uiText(batchDeleting ? 'common.deleting' : 'project.deleteSelected') }}
        </button>
      </div>

      <div class="min-h-0 flex-1 overflow-auto">
        <p v-if="error" role="alert" class="p-4 text-xs text-rose-600">
          {{ error }}
          <button type="button" class="ml-2 underline" @click="refresh">{{ uiText('common.retry') }}</button>
        </p>
        <p v-else-if="refreshing && !cases.length" class="p-6 text-center text-sm text-slate-500" role="status">{{ uiText('project.loadingCases') }}</p>
        <p v-else-if="!cases.length" class="p-6 text-center text-sm text-slate-500">
          {{ uiText('project.emptyServer') }}
        </p>
        <p v-else-if="!visibleCases.length" class="p-6 text-center text-sm text-slate-500" data-testid="no-matches">
          {{ versionFilter ? uiText('project.noCaseFilterMatches') : uiText('common.noMatch', {query}) }}
          <button type="button" class="ml-1 underline" @click="clearFilters">{{ uiText(versionFilter ? 'project.clearCaseFilters' : 'project.clearSearch') }}</button>
        </p>
        <table v-else class="w-full table-fixed text-sm">
          <thead class="sticky top-0 bg-gray-50 text-[10px] uppercase tracking-widest text-slate-500">
            <tr>
              <th v-if="manageMode" class="w-8 px-3 py-2">
                <input type="checkbox" :checked="allVisibleSelected" :disabled="batchDeleting"
                  :aria-label="uiText('project.selectAll')" @change="toggleAllVisible" />
              </th>
              <th class="px-4 py-2 text-left">{{ uiText('common.name') }}</th>
              <th class="hidden w-36 px-2 py-2 text-left sm:table-cell">{{ uiText('project.modified') }}</th>
              <th class="w-16 px-2 py-2 text-right sm:w-24">{{ uiText('common.open') }}</th>
              <th v-if="!manageMode" class="w-11 px-2 py-2"><span class="sr-only">{{ uiText('project.caseActions') }}</span></th>
            </tr>
          </thead>
          <tbody>
            <template v-for="c in visibleCases" :key="c.path">
              <tr class="group border-t border-slate-200 hover:bg-blue-50/30" data-testid="case-row">
                <td v-if="manageMode" class="px-3 py-2">
                  <input type="checkbox" :checked="isSelected(c)" :disabled="batchDeleting || deletingBusy[c.path]"
                    :aria-label="uiText('project.selectCaseNamed', { name: c.name })" @change="toggleCase(c)" />
                </td>
                <td class="px-4 py-2" data-testid="case-name-cell">
                  <button type="button" :title="c.name" data-testid="case-name"
                    class="flex w-full min-w-0 items-start gap-1 rounded text-left focus-visible:outline-blue-600 sm:items-center"
                    :aria-expanded="expanded.has(c.path)" @click="toggleDetails(c)">
                    <ChevronDown v-if="expanded.has(c.path)" :size="14" :stroke-width="2" class="mt-0.5 shrink-0 text-slate-400 sm:mt-0" aria-hidden="true" />
                    <ChevronRight v-else :size="14" :stroke-width="2" class="mt-0.5 shrink-0 text-slate-400 sm:mt-0" aria-hidden="true" />
                    <span class="min-w-0 sm:flex sm:items-baseline sm:gap-2">
                      <span class="block min-w-0 truncate font-mono text-slate-900">{{ c.name }}</span>
                      <span class="block break-words text-[11px] text-slate-500 sm:shrink-0 sm:whitespace-nowrap">{{ versionLabel(c.openfoam_version) }}</span>
                    </span>
                  </button>
                </td>
                <td class="hidden px-2 py-2 text-[11px] text-slate-500 sm:table-cell">{{ fmtTime(c.modified_at) }}</td>
                <td class="px-2 py-2 text-right">
                  <button type="button" @click="loadCase(c)" :disabled="deletingBusy[c.path]"
                    :aria-label="uiText('common.openSource', {source:c.name})"
                    class="rounded bg-blue-600 px-2 py-0.5 text-[11px] text-white hover:bg-blue-500 disabled:opacity-50">{{ uiText('common.open') }}</button>
                </td>
                <td v-if="!manageMode" class="relative px-2 py-2 text-right">
                  <button type="button" :title="uiText('common.actionsNamed', {name:c.name})" :class="iconButton"
                    :aria-label="uiText('common.actionsNamed', {name:c.name})" :aria-expanded="menuFor === c.path"
                    @click="menuFor = menuFor === c.path ? '' : c.path">
                    <MoreHorizontal :size="16" :stroke-width="2" aria-hidden="true" />
                  </button>
                  <div v-if="menuFor === c.path"
                    class="absolute right-2 top-1 z-10 w-40 rounded border border-slate-300 bg-white py-1 text-left text-[11px] shadow-xl">
                    <button v-if="c.native_browse" type="button" class="block w-full px-3 py-1.5 text-left hover:bg-blue-50" @click="browse(c)">
                      {{ uiText('project.openReadOnly') }}
                    </button>
                    <button type="button" class="block w-full px-3 py-1.5 text-left text-rose-700 hover:bg-rose-50 disabled:opacity-50"
                      :disabled="!!deletingBusy[c.path]" @click="deleteCase(c)">
                      {{ uiText(deletingBusy[c.path] ? 'common.deleting' : 'project.deleteCase') }}
                    </button>
                  </div>
                </td>
              </tr>
              <tr v-if="expanded.has(c.path)" class="border-t border-slate-100 bg-slate-50/60" data-testid="case-details">
                <td colspan="4" class="px-4 py-2 text-[11px] text-slate-600">
                  <div class="font-mono break-all">{{ c.path }}</div>
                  <div class="mt-1 flex flex-wrap gap-x-4 gap-y-0.5 text-slate-500">
                    <span class="sm:hidden">{{ uiText('project.modified') }} <span class="text-slate-700">{{ fmtTime(c.modified_at) }}</span></span>
                    <span>{{ uiText('project.times') }} <span class="font-mono text-slate-700">{{ c.n_time_dirs ?? '—' }}</span></span>
                    <span>{{ uiText('project.size') }}
                      <span v-if="c.bytes_on_disk != null" class="font-mono text-slate-700">{{ fmtBytes(c.bytes_on_disk) }}</span>
                      <button v-else type="button" @click="computeSize(c)" :disabled="sizingBusy[c.path]"
                        class="text-blue-700 hover:underline disabled:opacity-50">
                        {{ sizingBusy[c.path] ? '…' : 'compute' }}
                      </button>
                    </span>
                  </div>
                </td>
              </tr>
            </template>
          </tbody>
        </table>
      </div>

      <footer class="flex flex-wrap items-center gap-2 border-t border-slate-200 bg-gray-50 px-4 py-2 text-xs">
        <button type="button" class="rounded border border-slate-300 bg-white px-2 py-1 text-blue-700 hover:border-blue-500"
          :aria-expanded="showCreate" @click="showCreate = !showCreate">{{ uiText('project.newCase') }}</button>
        <form v-if="showCreate" class="flex flex-wrap items-center gap-2" @submit.prevent="createBlankCase('blank')">
          <label for="new-manual-case" class="sr-only">{{ uiText('project.newCaseName') }}</label>
          <input id="new-manual-case" v-model.trim="newName" autocomplete="off" maxlength="64" placeholder="case_name"
            class="w-40 rounded border border-slate-300 bg-white px-2 py-1" />
          <button type="submit" :disabled="creating" class="rounded border border-slate-300 bg-white px-2 py-1 text-blue-700 disabled:opacity-50">
            {{ creating ? 'Creating…' : 'Create' }}
          </button>
          <button type="button" :disabled="creating || Boolean(pendingCreation)" @click="createBlankCase('backward-step-teaching')"
            class="rounded border border-slate-300 bg-white px-2 py-1 text-blue-700 disabled:opacity-50">{{ uiText('project.createStep') }}</button>
          <button v-if="pendingCreation" type="button" :disabled="creating" @click="checkCreationResult"
            class="rounded border border-slate-300 bg-white px-2 py-1 text-slate-700 disabled:opacity-50">{{ uiText('project.checkCreation') }}</button>
        </form>
        <input ref="fileInput" type="file" accept=".zip,.viscfd.zip,application/zip" class="hidden" @change="uploadFile" />
        <button type="button" :disabled="importBusy" @click="triggerFile"
          class="rounded border border-slate-300 bg-white px-2 py-1 text-slate-700 hover:border-blue-500 hover:text-blue-700 disabled:opacity-50">
          {{ importBusy ? 'uploading…' : 'Import archive…' }}
        </button>
      </footer>
    </div>
  </dialog>
</template>
