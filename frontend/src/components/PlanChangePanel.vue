<script setup>
import { onBeforeUnmount, ref, watch } from 'vue'
import { ArrowUpRight, RefreshCw } from '@lucide/vue'
import { formatDate, uiText } from '../i18n/index.js'
import { simulationPlanClient } from '../lib/simulationPlan.js'
import { planUrl } from '../utils/caseGuide.js'

const props = defineProps({ casePath: { type: String, required: true }, blocked: Boolean })
const emit = defineEmits(['published'])
const rows = ref([])
const selected = ref(null)
const nextOffset = ref(null)
const busy = ref(false)
const error = ref('')
const notice = ref('')
let generation = 0

async function run(operation) {
  if (!props.casePath || busy.value) return
  const path = props.casePath, token = generation
  const current = () => path === props.casePath && token === generation
  busy.value = true
  error.value = ''
  try {
    await operation(path, current)
  } catch (failure) {
    if (current()) error.value = uiText(failure.response?.status === 409
      ? 'project.planChangeConflict' : 'project.planChangeRequestFailed')
  } finally {
    if (current()) busy.value = false
  }
}

async function readList(path, current, offset = 0) {
  const { data } = await simulationPlanClient.changes(path, offset)
  if (!current()) return
  if (offset) {
    const known = new Set(rows.value.map(row => row.id))
    rows.value.push(...data.changes.filter(row => !known.has(row.id)))
  } else rows.value = data.changes
  nextOffset.value = data.next_offset
}

async function readChange(path, current, id) {
  const { data } = await simulationPlanClient.change(path, id)
  if (current()) selected.value = data
}

function refresh() {
  const id = selected.value?.id
  return run(async (path, current) => {
    await readList(path, current)
    if (id && current()) await readChange(path, current, id)
  })
}
function select(id) {
  notice.value = ''
  return run((path, current) => readChange(path, current, id))
}
function decide(decision) {
  if (!selected.value || props.blocked) return
  const review = selected.value
  return run(async (path, current) => {
    const { data } = await simulationPlanClient.decide(path, review, decision)
    if (!current()) return
    selected.value = { ...review, ...data }
    notice.value = uiText(decision === 'confirm' ? 'project.planChangePublished' : 'project.planChangeDismissed')
    if (decision === 'confirm') emit('published')
    await readList(path, current)
  })
}
watch(() => props.casePath, () => {
  generation++
  rows.value = []
  selected.value = null
  nextOffset.value = null
  busy.value = false
  error.value = ''
  notice.value = ''
  void refresh()
}, { immediate: true })
onBeforeUnmount(() => { generation++ })
</script>

<template>
  <section class="document-updates" :aria-label="uiText('project.planChanges')" data-testid="plan-change-panel">
    <header class="updates-heading">
      <h3>{{ uiText('project.planChanges') }}</h3>
      <div class="update-actions">
        <a :href="planUrl(casePath)" target="_blank" rel="noopener">
          {{ uiText('project.cell_Document') }} <ArrowUpRight :size="14" aria-hidden="true" />
        </a>
        <button type="button" :disabled="busy" :aria-label="uiText('project.planChangeRefresh')" @click="refresh">
          <RefreshCw :size="15" aria-hidden="true" />
        </button>
      </div>
    </header>
    <p v-if="error" role="alert" class="update-error">{{ error }}</p>
    <p v-if="notice" role="status">{{ notice }}</p>
    <p v-if="!rows.length && !error" role="status">{{ uiText(busy ? 'project.planChangeLoading' : 'project.planChangesEmpty') }}</p>
    <ul v-if="rows.length" class="change-list">
      <li v-for="row in rows" :key="row.id">
        <button type="button" :disabled="busy" :aria-pressed="selected?.id === row.id" data-testid="plan-change-row" @click="select(row.id)">
          <span>{{ row.summary }}</span>
          <small :data-state="row.status">{{ uiText('project.planChange_' + row.status) }}</small>
        </button>
      </li>
    </ul>
    <button v-if="nextOffset !== null" type="button" :disabled="busy" @click="run((path, current) => readList(path, current, nextOffset))">{{ uiText('project.planChangeMore') }}</button>

    <div v-if="selected" class="change-detail" data-testid="plan-change-detail">
      <dl v-if="selected.status === 'confirmed'" class="change-revisions">
        <div><dt>{{ uiText('project.planChangeOriginalRevision') }}</dt><dd><code :title="selected.base_revision">{{ selected.base_revision.slice(0, 12) }}</code></dd></div>
        <div><dt>{{ uiText('project.planChangePublishedRevision') }}</dt><dd><code :title="selected.result_revision">{{ selected.result_revision?.slice(0, 12) }}</code></dd></div>
        <div><dt>{{ uiText('project.planChangeConfirmedAt') }}</dt><dd>{{ formatDate(selected.reviewed_at) }}</dd></div>
      </dl>
      <p v-if="selected.stale" role="status" class="update-error">{{ uiText('project.planChangeStale_' + selected.stale) }}</p>
      <p v-else-if="blocked && selected.status === 'pending'" role="status">{{ uiText('project.planChangeLocalDraft') }}</p>
      <section v-for="(change, field) in selected.changes" :key="field">
        <h4>{{ uiText('project.planChangeField_' + field) }}</h4>
        <div class="change-diff">
          <div><span>{{ uiText('project.planChangeBefore') }}</span><pre>{{ change.before || uiText('project.planChangeEmptySection') }}</pre></div>
          <div><span>{{ uiText('project.planChangeAfter') }}</span><pre>{{ change.after || uiText('project.planChangeEmptySection') }}</pre></div>
        </div>
      </section>
      <footer v-if="selected.status === 'pending'" class="update-actions">
        <button type="button" :disabled="busy || blocked" @click="decide('dismiss')">{{ uiText('project.planChangeDismiss') }}</button>
        <button type="button" class="confirm" :disabled="busy || blocked || Boolean(selected.stale)" @click="decide('confirm')">{{ uiText('project.planChangeConfirm') }}</button>
      </footer>
    </div>
  </section>
</template>

<style scoped>
.document-updates{display:grid;gap:12px;min-width:0;padding:12px;border:1px solid #dae3ee;border-radius:6px;background:#fff}
.updates-heading,.update-actions{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap}
.updates-heading h3,.change-detail h4{font-weight:650;margin:0}
.update-actions>a{display:inline-flex;align-items:center;gap:4px;color:#1755a0}
.document-updates button{border:1px solid #c6d3e2;border-radius:4px;padding:4px 8px;background:#fff}
.document-updates button:disabled{opacity:.55}
.document-updates button.confirm{color:#fff;background:#245bc4;border-color:#245bc4}
.document-updates p{margin:0;font-size:.86em}
.update-error{color:#923727}
.change-list{list-style:none;padding:0;margin:0;display:grid;gap:5px}
.change-list button{width:100%;display:flex;align-items:center;justify-content:space-between;gap:8px;text-align:left}
.change-list button[aria-pressed=true]{background:#eef5ff;border-color:#8daedf}
.change-list span{min-width:0;overflow-wrap:anywhere}
.change-list small{flex:none;color:#50617c}
.change-list small[data-state=pending]{color:#915009}
.change-list small[data-state=confirmed]{color:#126247}
.change-detail{display:grid;gap:10px}
.change-detail footer{justify-content:flex-end}
.change-revisions{display:flex;gap:10px 18px;flex-wrap:wrap;font-size:.86em;margin:0}
.change-revisions dt{color:#53657d}
.change-revisions dd{margin:2px 0 0}
.change-diff{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,230px),1fr));gap:8px;margin-top:4px}
.change-diff>div{min-width:0;padding:7px 9px;border:1px solid #e5dbe0;border-radius:5px;background:#fdf6f6}
.change-diff>div+div{border-color:#d7e9e0;background:#f2faf6}
.change-diff span{display:block;font-size:.86em;font-weight:600;margin-bottom:4px}
.change-diff pre{margin:0;max-height:260px;overflow:auto;font:inherit;white-space:pre-wrap;overflow-wrap:anywhere}
</style>
