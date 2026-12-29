<script setup>
import SectionHelp from './SectionHelp.vue'
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import axios from 'axios'
import { uiText, labelById } from '../i18n/index.js'
import { Ellipsis, Wind } from '@lucide/vue'

const props = defineProps({ casePath: { type: String, default: '' }, application: { type: String, default: '' }, refreshKey: { type: Number, default: 0 }, observedRevision: { type: String, default: '' }, canPlace: Boolean })
const emit = defineEmits(['open-current', 'choose-case', 'open-templates', 'open-environment', 'place-solver', 'drag-solver', 'drag-current', 'end-drag'])
const state = ref(null), busy = ref(false), error = ref(''), opened = ref(false), dialog = ref(null)
const query = ref(''), category = ref(''), selectedApplication = ref('')
const referenceRows = ref([])
const palette = ref(null)
const shortlist = ref(null)
const rowCapacity = ref(1)
const recentsByRuntime = ref(new Map())
let generation = 0
let resizeObserver
const ready = computed(() => ['available', 'partial'].includes(state.value?.status))
const rows = computed(() => ready.value ? state.value.solvers : referenceRows.value)
const recentKey = computed(() => {
  const runtime = state.value?.runtime
  const scope = ready.value && runtime ? [runtime.distribution, runtime.id, runtime.version] : ['reference']
  return 'ofw:recent-solvers:v1:' + JSON.stringify(scope)
})
const ranked = computed(() => {
  if (!rows.value.length) return props.application ? [{ application: props.application, selected: true }] : []
  const recent = recentsByRuntime.value.get(recentKey.value) || []
  const ranks = new Map(recent.map((name, index) => [name, index]))
  const rank = row => ranks.get(row.application) ?? recent.length + (row.selected ? 0 : row.common ? 1 : 2)
  return [...rows.value].sort((a, b) => rank(a) - rank(b))
})
const showMore = computed(() => !rows.value.length || ranked.value.length > rowCapacity.value)
const shortcuts = computed(() => ranked.value.slice(0, rowCapacity.value - Number(showMore.value)))
const canBrowse = computed(() => rows.value.length > 0)
const categories = computed(() => [...new Set(rows.value.map(row => row.category))].sort())
const categoryLabel = value => labelById('project', 'solverCategory_' + value, value)
const filtered = computed(() => rows.value.filter(row => (!category.value || row.category === category.value)
  && (row.application + ' ' + categoryLabel(row.category)).toLowerCase().includes(query.value.trim().toLowerCase())))
const selected = computed(() => rows.value.find(row => row.application === selectedApplication.value))
const runtimeLabel = computed(() => state.value?.runtime ? state.value.runtime.version + (state.value.runtime.release_channel === 'prerelease' ? ' · RC' : '') : '')
const statusText = computed(() => error.value ? uiText('project.solverCatalogFailed') : busy.value ? uiText('project.solverCatalogLoading')
  : ready.value ? uiText('project.solverCatalogCount', { count: rows.value.length })
    : uiText(state.value?.status === 'migration_required' ? 'project.solverCatalogMigration' : state.value?.status === 'unbound' || !props.casePath ? 'project.solverCatalogUnbound' : 'project.solverCatalogNeedsReview'))

async function load() {
  const request = ++generation, path = props.casePath
  state.value = null; referenceRows.value = []; error.value = ''; selectedApplication.value = ''; query.value = ''; category.value = ''
  busy.value = true
  try {
    const data = path ? (await axios.get('/api/solver/runtime-catalog', { params: { case_path: path }, timeout: 25000 })).data : null
    if (request !== generation) return
    if (data && (data.requested_case_path !== path || typeof data.case_path !== 'string' || !Array.isArray(data.solvers))) throw new Error(uiText('project.solverCatalogInvalid'))
    state.value = data
    selectedApplication.value = data?.solvers.find(row => row.selected)?.application || ''
    if (!path || data.status === 'unbound') {
      const { data: profiles } = await axios.get('/api/solver/list', { timeout: 10000 })
      if (request !== generation || path !== props.casePath) return
      const application = data?.application || props.application
      const choices = new Set([application, ...profiles.solvers.filter(row => row.available).map(row => row.application)].filter(Boolean))
      const preferred = [application, 'simpleFoam', 'pimpleFoam', 'interFoam', 'chtMultiRegionSimpleFoam']
      referenceRows.value = [...choices].map(name => ({
        application: name, selected: name === application, category: 'reference',
        common: preferred.includes(name),
      })).sort((a, b) => preferred.indexOf(a.application) - preferred.indexOf(b.application))
      selectedApplication.value = application || referenceRows.value[0]?.application || ''
    }
  } catch (err) {
    if (request !== generation) return
    const detail = err.response?.data?.detail
    error.value = typeof detail === 'string' ? detail : err.message || uiText('project.solverCatalogFailed')
  } finally { if (request === generation) busy.value = false }
}
function openBrowser(application = '') {
  if (application) selectedApplication.value = application
  opened.value = true
}
function storedRecents(key) {
  try {
    const value = JSON.parse(window.localStorage.getItem(key))
    return Array.isArray(value) ? value.filter(name => typeof name === 'string').slice(0, 32) : []
  } catch { return [] }
}
function solverUseCompletion(application, binding) {
  const runtime = state.value?.runtime
  if (binding && (!ready.value || runtime?.id !== binding.runtime_id || runtime?.version !== binding.version)) return
  if (!rows.value.some(row => row.application === application)) return
  const key = recentKey.value
  return () => {
    const earlier = storedRecents(key)
    const local = recentsByRuntime.value.get(key) || []
    const recent = [...new Set([application, ...earlier, ...local])].slice(0, 32)
    recentsByRuntime.value.set(key, recent)
    try { window.localStorage.setItem(key, JSON.stringify(recent)) } catch { /* Keep the visible ordering in memory. */ }
  }
}

watch(recentKey, key => {
  if (!recentsByRuntime.value.has(key)) recentsByRuntime.value.set(key, storedRecents(key))
}, { immediate: true })
function updateRecents(event) {
  if (!event.key || !event.key.startsWith('ofw:recent-solvers:v1:')) return
  recentsByRuntime.value.set(event.key, storedRecents(event.key))
}
onMounted(() => {
  const element = palette.value
  resizeObserver = new ResizeObserver(([entry]) => {
    const style = getComputedStyle(element)
    const listStyle = getComputedStyle(shortlist.value)
    const border = parseFloat(listStyle.borderTopWidth) + parseFloat(listStyle.borderBottomWidth)
    const rowHeight = parseFloat(style.getPropertyValue('--solver-row-height'))
    rowCapacity.value = Math.max(1, Math.floor((entry.contentRect.height - border) / rowHeight))
  })
  resizeObserver.observe(element)
  window.addEventListener('storage', updateRecents)
})
function placement(solver) {
  return { application: solver.application, casePath: props.casePath, revision: state.value?.catalog_revision || '', reference: !ready.value }
}
function resolvePlacement({ application, casePath, revision, reference = false }) {
  if (casePath !== props.casePath || reference !== !ready.value ||
      revision !== (state.value?.catalog_revision || '')) return null
  const solver = rows.value.find(row => row.application === application)
  return solver ? { ...solver, runtime: runtimeLabel.value } : null
}
function placeSelected() {
  if (!selected.value || !props.canPlace) return
  opened.value = false
  emit('place-solver', placement(selected.value))
}
watch(() => [props.casePath, props.refreshKey, props.observedRevision], (current, previous) => {
  if (current[0] !== previous?.[0]) opened.value = false
  void load()
}, { immediate: true })
watch(opened, async value => { await nextTick(); if (value) dialog.value?.showModal(); else dialog.value?.close() })
onBeforeUnmount(() => {
  generation++
  resizeObserver?.disconnect()
  window.removeEventListener('storage', updateRecents)
})
defineExpose({ openBrowser, refresh: load, resolvePlacement, solverUseCompletion })
</script>

<template>
  <div ref="palette" class="runtime-solver-palette" data-testid="runtime-solver-palette">
    <p class="sr-only" role="status"><strong v-if="runtimeLabel">{{ runtimeLabel }}</strong> {{ statusText }}</p>
    <div ref="shortlist" class="solver-shortlist">
      <button v-for="solver in shortcuts" :key="solver.application" type="button" class="solver-shortcut"
        :title="solver.application" :draggable="canPlace && canBrowse"
        @dragstart="emit('drag-solver', $event, placement(solver))" @dragend="emit('end-drag')" @click="openBrowser(solver.application)">
        <Wind :size="19" /><span>{{ solver.application }}</span>
      </button>
      <button v-if="showMore" type="button" class="solver-shortcut catalog-more" :aria-label="uiText('project.solverCatalogBrowse')" :title="uiText('project.solverCatalogBrowse')" @click="openBrowser()"><Ellipsis :size="19" aria-hidden="true" /></button>
    </div>
    <Teleport to="body">
      <dialog ref="dialog" class="solver-catalog-dialog" :aria-label="uiText('project.solverCatalogTitle')" @cancel.prevent="opened=false" @close="opened=false">
        <header><strong>{{ uiText('project.solverCatalogTitle') }} <span>{{ runtimeLabel }}</span></strong><SectionHelp :label="uiText('project.solverCatalogTitle')" :summary="uiText('project.helpSolverCatalog')" :details="[uiText('project.solverCatalogScope')]" /><button autofocus type="button" :aria-label="uiText('project.solverCatalogClose')" @click="opened=false">×</button></header>
        <p class="catalog-summary" role="status">{{ statusText }}</p>
        <p v-if="error || (!ready && state?.reason)" role="alert" class="catalog-error">{{ error || state.reason }}</p>
        <p v-if="state?.status==='partial'" class="catalog-error">{{ uiText('project.solverCatalogPartial') }}</p>
        <div class="catalog-filters">
          <label>{{ uiText('project.solverCatalogSearch') }}<input v-model="query" type="search" :disabled="!canBrowse" :placeholder="uiText('project.solverCatalogSearchPlaceholder')"></label>
          <label>{{ uiText('project.solverCatalogCategory') }}<select v-model="category" :disabled="!canBrowse"><option value="">{{ uiText('project.solverCatalogAllCategories') }}</option><option v-for="value in categories" :key="value" :value="value">{{ categoryLabel(value) }}</option></select></label>
          <button type="button" :disabled="busy || !casePath" @click="load">{{ uiText('project.solverCatalogRefresh') }}</button>
        </div>
        <div class="catalog-content">
          <div class="catalog-results" :aria-label="uiText('project.solverCatalogResults')">
            <button v-for="solver in filtered" :key="solver.application" type="button" class="catalog-result" :aria-pressed="selectedApplication===solver.application" @click="selectedApplication=solver.application">
              <strong>{{ solver.application }}</strong><small>{{ categoryLabel(solver.category) }}<span v-if="solver.selected"> · {{ uiText('project.solverCatalogCurrent') }}</span></small>
            </button>
            <p v-if="ready && !filtered.length">{{ uiText('project.solverCatalogNoMatches') }}</p>
          </div>
          <section v-if="selected" class="catalog-details" :aria-label="uiText('project.solverCatalogDetails')">
            <h3>{{ selected.application }}</h3>
            <template v-if="ready">
              <p>{{ uiText('project.solverCatalogInstalled') }}</p>
              <p>{{ uiText('project.solverIntegration_' + selected.integration) }}</p>
            </template>
            <p v-else>{{ uiText('project.solverCatalogReference') }}</p>
            <p>{{ uiText('project.solverCatalogRunCheck') }}</p>
            <p v-if="!selected.selected">{{ uiText('project.solverCatalogOtherCase', { application: selected.application }) }}</p>
            <button type="button" :disabled="!canPlace" @click="placeSelected">{{ uiText('project.placeInSchematic') }}</button>
            <button v-if="selected.selected" type="button" @click="opened=false;emit('open-current')">{{ uiText('project.solverCatalogOpenSetup') }}</button>
            <template v-else><button type="button" @click="opened=false;emit('choose-case')">{{ uiText('project.solverCatalogChooseCase') }}</button><button type="button" @click="opened=false;emit('open-templates')">{{ uiText('project.solverCatalogTemplates') }}</button></template>
            <details v-if="ready"><summary>{{ uiText('project.solverCatalogEvidence') }}</summary><p>{{ state.runtime?.id }} · {{ state.runtime?.package_version || state.runtime?.version }}</p><p>{{ uiText('project.solverEvidence_' + selected.evidence) }}</p><code>{{ state.catalog_revision }}</code></details>
          </section>
        </div>
        <footer><button type="button" @click="opened=false;emit('open-environment')">{{ uiText('project.solverCatalogReviewEnvironment') }}</button><button type="button" @click="opened=false">{{ uiText('common.close') }}</button></footer>
      </dialog>
    </Teleport>
  </div>
</template>

<style scoped>
.runtime-solver-palette {
  --solver-row-height: 36px;
  position: relative;
  min-height: calc(var(--solver-row-height) + 2px);
  min-width: 0;
  font-size: 13px;
  color: #334155;
}
.solver-shortlist { position: absolute; inset: 0 0 auto; border: 1px solid #dce1e7; border-radius: 4px; overflow: hidden; }
.solver-shortcut {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  height: var(--solver-row-height);
  padding: 6px 8px;
  text-align: left;
  background: white;
  font: inherit;
}
.solver-shortcut + button { border-top: 1px solid #e3e7ed; }
.solver-shortcut:hover { background: #f1f5f9; }
.solver-shortcut:focus-visible { outline: 2px solid #2563eb; outline-offset: -2px; }
.solver-shortcut svg { flex: none; color: #1b6b8b; }
.solver-shortcut span { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.catalog-summary { font-size: 11px; line-height: 1.5; margin: 5px 0 8px; color: #64748b; }
.catalog-summary strong { color: #334155; margin-right: 4px; }
.solver-catalog-dialog{width:min(840px,94vw);max-height:88vh;padding:18px;border:1px solid #cbd5e1;border-radius:8px;background:white;color:#334155;font:13px/1.5 system-ui;overflow:auto}.solver-catalog-dialog::backdrop{background:#0f172a66}.solver-catalog-dialog header{display:flex;align-items:center;justify-content:space-between;gap:12px}.solver-catalog-dialog header strong{font-size:17px}.solver-catalog-dialog header span{font-size:13px;color:#64748b}.solver-catalog-dialog button{font:inherit;cursor:pointer}.solver-catalog-dialog button:disabled{opacity:.5;cursor:default}.solver-catalog-dialog header button,.catalog-filters button,.catalog-details>button,footer button{border:1px solid #cbd5e1;border-radius:4px;padding:6px 10px;background:white}.catalog-scope{margin:8px 0 14px;color:#64748b}.catalog-error{background:#fff7ed;color:#9a3412;padding:10px;overflow-wrap:anywhere}.catalog-filters{display:flex;align-items:flex-end;gap:10px;flex-wrap:wrap}.catalog-filters label{display:flex;flex-direction:column;gap:4px;flex:1;min-width:150px;font-weight:500}.catalog-filters input,.catalog-filters select{font:inherit;padding:7px;border:1px solid #cbd5e1;border-radius:4px;min-width:0;width:100%}.catalog-content{display:grid;grid-template-columns:minmax(180px,1fr) minmax(0,1fr);gap:18px;margin-top:14px}.catalog-results{max-height:45vh;overflow:auto;border:1px solid #e2e8f0;border-radius:4px}.catalog-result{display:block;text-align:left;width:100%;padding:8px 10px;border-bottom:1px solid #e2e8f0;overflow-wrap:anywhere}.catalog-result strong,.catalog-result small{display:block}.catalog-result small{color:#64748b;font-size:11px}.catalog-result[aria-pressed=true]{background:#eff6ff;box-shadow:inset 3px 0 #2563eb}.catalog-details h3{font-size:15px;margin:0 0 10px;overflow-wrap:anywhere}.catalog-details p{margin:10px 0}.catalog-details>button{margin:4px 6px 6px 0}.catalog-details details{margin-top:14px;color:#64748b;font-size:11px}.catalog-details code{overflow-wrap:anywhere}footer{display:flex;gap:8px;justify-content:flex-end;flex-wrap:wrap;margin-top:16px}@media(max-width:600px){.solver-catalog-dialog{padding:12px}.catalog-content{grid-template-columns:minmax(0,1fr)}.catalog-results{max-height:28vh}.catalog-filters label{min-width:110px}}
</style>
