<script setup>
import { uiText } from '../i18n/index.js'
import SectionHelp from './SectionHelp.vue'
import { computed, ref, watch } from 'vue'
import axios from 'axios'
import { reportFields, useStudyDocuments } from '../lib/studyDocument.js'
import PropertyTabs from './PropertyTabs.vue'
import CaseOverview from './CaseOverview.vue'

const props = defineProps({ casePath: String, initialPage: { type: String, default: 'document' } })
const emit = defineEmits(['close', 'state', 'open-folder'])
const page = ref(props.initialPage), reloadKind = ref(''), query = ref(''), matches = ref([]), searchError = ref('')
const { state, error, warning, busy, reports, dirty, load, save, freeze } = useStudyDocuments(() => props.casePath)
const pages = [{ id: 'document', label: 'Document' }, { id: 'knowledge', label: 'Knowledge' }, { id: 'references', label: 'References' }, { id: 'evidence', label: 'Raw evidence' }]
const kind = computed(() => page.value === 'knowledge' ? 'knowledge' : 'report')
const row = computed(() => state[kind.value])
const currentDirty = computed(() => row.value && JSON.stringify(row.value.form) !== JSON.stringify(row.value.saved.document))
watch(() => props.initialPage, value => { page.value = value })
watch([dirty, error], () => emit('state', { casePath: props.casePath, dirty: dirty.value, error: error.value }), { immediate: true })
function url(id, download = false) { return `/api/case/study/report?${new URLSearchParams({ case_path: props.casePath, report_id: id, ...(download ? { download: 'true' } : {}) })}` }
const knowledgeExportUrl = computed(() => `/api/case/study/knowledge/export?${new URLSearchParams({ case_path: props.casePath })}`)
function referenceUrl(match) { return `/api/case/study/report/reference?${new URLSearchParams({ case_id: match.case_id, report_id: match.entry.report_id })}` }
function addEntry() {
  const source = reports.value[0]
  if (!source || !state.knowledge || state.knowledge.conflict) return
  state.knowledge.form.entries.push({ title: '', applicability: '', observation: '', recommendation: '', limitations: '', review: 'draft', reviewer: '', report_id: source.id, evidence_paths: [], tags: [] })
}
function exportDraft() {
  const blob = new Blob([JSON.stringify({ base_revision: row.value.baseRevision, document: row.value.form }, null, 2)], { type: 'application/json' })
  const href = URL.createObjectURL(blob), link = document.createElement('a')
  link.href = href; link.download = `${kind.value}-draft.json`; link.click(); setTimeout(() => URL.revokeObjectURL(href), 1000)
}
let searchGeneration = 0
async function search() {
  const stamp = ++searchGeneration; searchError.value = ''
  try { const { data } = await axios.get('/api/case/study/knowledge/search', { params: { q: query.value } }); if (stamp === searchGeneration) matches.value = data.matches }
  catch (e) { if (stamp === searchGeneration) searchError.value = e.message }
}
</script>
<template>
  <section class="study-workspace" aria-label="Study reports and knowledge">
    <header><div><strong>Report & Knowledge</strong><p>{{ casePath?.split('/').at(-1) }}</p></div><button @click="emit('close')">Project</button></header>
    <PropertyTabs v-model="page" :items="pages" id="study" panel-id="study-panel" label="Report pages" />
    <main id="study-panel" role="tabpanel" :aria-labelledby="`study-tab-${page}`">
      <p v-if="error" role="alert" class="study-error">{{ error }}</p><p v-if="warning" role="status">{{ warning }}</p>
      <p v-if="busy" role="status">Reading or saving study documents…</p>
      <template v-if="['document', 'knowledge'].includes(page) && row">
        <div v-if="row.conflict" class="study-error" role="alert">The saved document changed or is invalid. Your local draft is retained. Export it before loading the saved version.</div>
        <form @submit.prevent="save(kind)">
          <fieldset :disabled="busy || row.conflict">
            <template v-if="page === 'document'">
              <div class="flex items-center gap-1"><strong>{{ uiText('project.system_report') }}</strong><SectionHelp :label="uiText('project.system_report')" :summary="uiText('project.helpReport')" :details="[uiText('project.helpReportDetail')]" /></div>
              <label>Report title<input v-model="row.form.title" maxlength="160" /></label>
              <label v-for="[key, label] in reportFields" :key="key">{{ label }}<textarea v-model="row.form[key]" rows="4" :maxlength="key === 'summary' ? 4000 : 16000" /></label>
            </template>
            <template v-else>
              <div class="flex items-center gap-1"><strong>{{ uiText('project.cell_Knowledge') }}</strong><SectionHelp :label="uiText('project.cell_Knowledge')" :summary="uiText('project.helpKnowledge')" :details="[uiText('project.helpKnowledgeDetail')]" /></div>
              <article v-for="(entry, index) in row.form.entries" :key="index" class="knowledge-entry">
                <label>Entry {{ index + 1 }} title<input v-model="entry.title" required maxlength="160" /></label>
                <label v-for="[key, label] in [['applicability', 'Applicability'], ['observation', 'Observation'], ['recommendation', 'Recommendation'], ['limitations', 'Limitations']]" :key="key">{{ label }}<textarea v-model="entry[key]" :required="key === 'applicability'" rows="3" maxlength="4000" /></label>
                <label>Source report<select v-model="entry.report_id"><option v-for="report in reports" :key="report.id" :value="report.id">{{ report.title }} · {{ report.created_at }}</option></select></label>
                <label>Evidence paths (one per line)<textarea :value="entry.evidence_paths.join('\n')" rows="2" @input="entry.evidence_paths = $event.target.value.split('\n').map(s => s.trim()).filter(Boolean)" /></label>
                <label>Review status<select v-model="entry.review"><option>draft</option><option>reviewed</option><option>rejected</option></select></label>
                <label>Reviewer<input v-model="entry.reviewer" :required="entry.review === 'reviewed'" maxlength="160" /></label>
                <button type="button" @click="row.form.entries.splice(index, 1)">Remove entry</button>
              </article>
              <button type="button" :disabled="!reports.length" @click="addEntry">Add knowledge entry</button><p v-if="!reports.length">Freeze a source report before adding knowledge.</p>
            </template>
          </fieldset>
          <footer><span role="status">{{ currentDirty ? 'Unsaved draft retained in this tab' : 'Saved document' }}</span><button :disabled="busy || !currentDirty || row.conflict" type="submit">Save document</button><button type="button" @click="exportDraft">Export draft</button><button type="button" @click="reloadKind = kind">Load saved version</button></footer>
        </form>
        <div v-if="reloadKind"><p>Loading the saved version replaces this local {{ reloadKind }} draft. Export it first if needed.</p><button @click="load(reloadKind); reloadKind = ''">Replace local draft</button><button @click="reloadKind = ''">Keep draft</button></div>
        <section v-if="page === 'document'" aria-label="Frozen reports" class="report-history"><h2>Frozen reports</h2><button :disabled="busy || currentDirty || row.conflict" @click="freeze">Freeze saved evidence</button>
          <article v-for="report in reports" :key="report.id"><strong>{{ report.title }}</strong><p>{{ report.created_at }}</p><a :href="url(report.id)" target="_blank" rel="noopener">Open HTML</a> · <a :href="url(report.id, true)">Download HTML</a><p class="revision">{{ report.input_revision }}</p></article>
        </section>
        <a v-else :href="knowledgeExportUrl">Export saved Knowledge as Markdown</a>
      </template>
      <section v-else-if="page === 'references'" aria-label="Knowledge references">
        <h2>Reviewed workspace knowledge</h2><form @submit.prevent="search"><label>Search applicability or observation<input v-model="query" maxlength="200" /></label><button>Search</button></form><p v-if="searchError" role="alert">{{ searchError }}</p>
        <article v-for="(match, index) in matches" :key="index" class="knowledge-entry"><h3>{{ match.entry.title }}</h3><p>{{ match.case_name }} · Reviewed by {{ match.entry.reviewer }}</p><p>{{ match.entry.applicability }}</p><p>{{ match.entry.observation }}</p><p>{{ match.entry.recommendation }}</p><p>Limitations: {{ match.entry.limitations }}</p><a :href="referenceUrl(match)" target="_blank" rel="noopener">Source report</a></article>
      </section>
      <CaseOverview v-else-if="page === 'evidence'" open standalone :case-path="casePath" @close="page = 'document'" @open-folder="emit('open-folder', $event)" />
    </main>
  </section>
</template>
<style scoped>
.study-workspace{position:fixed;inset:0;z-index:80;background:#f8fafc;display:flex;flex-direction:column;color:#172033}.study-workspace>header{display:flex;justify-content:space-between;align-items:center;padding:12px 24px;background:white;border-bottom:1px solid #dce3eb}.study-workspace p{margin:6px 0;font-size:13px}.study-workspace main{overflow:auto;flex:1;padding:20px max(20px,calc((100vw - 1040px)/2))}.study-workspace fieldset{border:0;padding:0;display:grid;gap:16px}.study-workspace label{display:grid;gap:6px;font-size:13px;font-weight:600}.study-workspace input,.study-workspace textarea,.study-workspace select{width:100%;border:1px solid #cbd5e1;border-radius:4px;padding:8px 10px;background:white;font-size:14px;font-weight:400}.study-workspace button{padding:6px 10px;background:white;border:1px solid #bdcadd;border-radius:4px;color:#2056a7;font-size:13px}.study-workspace button:disabled{opacity:.5}.study-workspace footer{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin:20px 0;padding:12px 0;border-top:1px solid #dce3eb}.study-workspace footer span{margin-right:auto;font-size:12px}.study-note{color:#52647a;line-height:1.6}.study-error{padding:10px;background:#fff1f2;border:1px solid #fecdd3;color:#9f1239}.knowledge-entry,.report-history article{border:1px solid #dce3eb;padding:16px;margin:16px 0;background:white;display:grid;gap:12px}.report-history{margin-top:28px}.study-workspace h2{font-size:18px}.study-workspace a{color:#2056a7}.revision{overflow-wrap:anywhere;font-family:monospace;font-size:11px!important}
</style>
