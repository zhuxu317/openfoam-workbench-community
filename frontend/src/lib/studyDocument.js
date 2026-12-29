import { computed, onScopeDispose, reactive, ref, watch } from 'vue'
import axios from 'axios'

export const reportFields = [['summary', 'Summary'], ['method', 'Method'], ['findings', 'Findings'], ['limitations', 'Limitations'], ['conclusion', 'Conclusion']]
const copy = value => JSON.parse(JSON.stringify(value))
const errorText = e => typeof e.response?.data?.detail === 'string' ? e.response.data.detail : JSON.stringify(e.response?.data?.detail || e.message)

export function useStudyDocuments(casePath, http = axios, storage = () => window.sessionStorage) {
  const state = reactive({ report: null, knowledge: null }), error = ref(''), warning = ref(''), busy = ref(false)
  const reports = ref([]), inputRevision = ref('')
  let generation = 0, loadedPath = ''
  const key = (path, kind) => `ofw:study-document:v1:${encodeURIComponent(path)}:${kind}`
  const dirty = computed(() => Object.values(state).some(row => row && JSON.stringify(row.form) !== JSON.stringify(row.saved.document)))
  function retain() {
    if (!loadedPath) return
    for (const [kind, row] of Object.entries(state)) {
      if (!row) continue
      try {
        if (JSON.stringify(row.form) !== JSON.stringify(row.saved.document)) storage()?.setItem(key(loadedPath, kind), JSON.stringify({ revision: row.baseRevision, document: row.form }))
        else storage()?.removeItem(key(loadedPath, kind))
      } catch { warning.value = 'Browser recovery is unavailable. Export the draft before leaving.' }
    }
  }
  watch(state, retain, { deep: true, flush: 'sync' })
  async function load(discardKind = '') {
    const stamp = ++generation, path = casePath()
    loadedPath = ''; state.report = null; state.knowledge = null
    reports.value = []; error.value = ''; warning.value = ''; busy.value = true
    if (!path) { busy.value = false; return }
    try {
      const responses = await Promise.all(['report', 'knowledge'].map(kind => http.get('/api/case/study/document', { params: { case_path: path, kind } })))
      const history = await http.get('/api/case/study/reports', { params: { case_path: path } })
      if (stamp !== generation || path !== casePath()) return
      const next = {}
      for (const [index, kind] of ['report', 'knowledge'].entries()) {
        const saved = responses[index].data
        const row = { saved, form: copy(saved.document), baseRevision: saved.revision, conflict: saved.status === 'invalid' }
        try {
          const draft = discardKind === kind ? null : JSON.parse(storage()?.getItem(key(path, kind)) || 'null')
          if (draft?.document) { row.form = draft.document; row.baseRevision = draft.revision; row.conflict ||= draft.revision !== saved.revision }
          if (discardKind === kind) storage()?.removeItem(key(path, kind))
        } catch { warning.value = 'Local recovery could not be read. The saved document is available.' }
        next[kind] = row
      }
      state.report = next.report; state.knowledge = next.knowledge; loadedPath = path
      reports.value = history.data.reports; inputRevision.value = responses[0].data.input_revision
    } catch (e) { if (stamp === generation) error.value = errorText(e) }
    finally { if (stamp === generation) busy.value = false }
  }
  async function save(kind) {
    const row = state[kind], stamp = generation, path = loadedPath
    if (!row || busy.value || row.conflict) return false
    const document = copy(row.form)
    busy.value = true; error.value = ''
    try {
      const { data } = await http.put('/api/case/study/document', { case_path: path, kind, expected_revision: row.baseRevision, document })
      if (stamp !== generation || path !== casePath()) return false
      row.saved = data; row.baseRevision = data.revision; retain(); return true
    } catch (e) { if (stamp === generation) { row.conflict = e.response?.status === 409; error.value = errorText(e) } return false }
    finally { if (stamp === generation) busy.value = false }
  }
  async function freeze() {
    const row = state.report, stamp = generation, path = loadedPath
    if (!row || busy.value || row.conflict || JSON.stringify(row.form) !== JSON.stringify(row.saved.document)) return
    busy.value = true; error.value = ''
    try {
      const { data: current } = await http.get('/api/case/study/document', { params: { case_path: path, kind: 'report' } })
      if (stamp !== generation || path !== casePath()) return
      const { data } = await http.post('/api/case/study/reports', { case_path: path, expected_revision: current.input_revision, draft_revision: row.saved.revision })
      if (stamp === generation && path === casePath()) reports.value.unshift({ id: data.id, title: data.document.title || data.case_name, created_at: data.created_at, input_revision: data.evidence.input_revision })
    } catch (e) { if (stamp === generation) error.value = errorText(e) }
    finally { if (stamp === generation) busy.value = false }
  }
  watch(casePath, () => { retain(); void load() }, { immediate: true })
  onScopeDispose(() => { retain(); generation++ })
  return { state, error, warning, busy, reports, inputRevision, dirty, load, save, freeze }
}
