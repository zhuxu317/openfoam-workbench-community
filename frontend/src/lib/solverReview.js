import { computed, onBeforeUnmount, ref, watch } from 'vue'
import axios from 'axios'
import { interactionReference } from '../utils/interactionReferences.js'
import { compactSuggestionReference, suggestionAnnotationContext, requestSuggestionAnnotation } from './suggestionAnnotation.js'

export function solverReviewDecision(draft, result) {
  return { flow_mode: draft.flowMode, compressibility: draft.compressibility, phase_model: draft.phaseModel,
    turbulence: draft.turbulence, enabled_models: [...result.physics.enabledModels],
    candidate: { profile: result.solver.profile || null, application: result.solver.application,
      version: result.solver.version, distribution: result.solver.distribution } }
}

export function decisionKey(value) {
  if (Array.isArray(value)) return `[${value.map(decisionKey).join(',')}]`
  if (value && typeof value === 'object') return `{${Object.keys(value).sort().map(key => `${JSON.stringify(key)}:${decisionKey(value[key])}`).join(',')}}`
  return JSON.stringify(value)
}

export function useSolverReview({ open, decision, saved, casePath, caseName, prepareRequest }) {
  const row = ref(null), phase = ref(''), error = ref(''), transport = ref(''), prompt = ref('')
  let generation = 0, timer, session
  const current = computed(() => Boolean(row.value && saved()?.case_path === casePath() && row.value.case_id === saved()?.case_id
    && row.value.base_revision === saved()?.revision && !row.value.stale && !row.value.solver_review?.basis_stale
    && decisionKey(row.value.solver_review?.decision) === decisionKey(decision())))
  const accepted = computed(() => current.value && row.value.status === 'review_accepted'
    && row.value.solver_review?.acceptance?.decision_hash === row.value.solver_review?.decision_hash
    && row.value.solver_review?.acceptance?.review_digest === row.value.solver_review?.review_digest)
  const busy = computed(() => phase.value === 'preparing')
  const headers = { 'X-Workbench-UI': '1' }
  const recoveryKey = () => `ofw:solver-review:${encodeURIComponent(casePath() || '')}`
  const stop = () => { clearTimeout(timer); timer = undefined }
  function retain() {
    try { sessionStorage.setItem(recoveryKey(), JSON.stringify({ id: row.value.suggestion_request_id, case_id: row.value.case_id, revision: row.value.base_revision })) }
    catch { error.value = 'Local review recovery is unavailable. Keep the WB reference before closing.' }
  }
  async function refresh() {
    const stamp = generation, selected = row.value
    if (!selected || !open()) return
    stop()
    try {
      const { data } = await axios.get(`/api/codex-bridge/suggestions/${selected.suggestion_request_id}`, { params: { case_id: selected.case_id }, headers })
      if (stamp !== generation || row.value?.suggestion_request_id !== data.suggestion_request_id) return
      if (data.case_id !== selected.case_id || data.base_revision !== selected.base_revision
          || data.solver_review?.decision_hash !== selected.solver_review?.decision_hash)
        throw new Error('Review identity changed; create a new request.')
      row.value = data; error.value = ''
    } catch (failure) { if (stamp === generation) error.value = failure.response?.data?.detail?.message || failure.message }
    if (stamp === generation && open() && current.value && ['pending', 'proposed', 'review_accepted'].includes(row.value?.status))
      timer = setTimeout(refresh, 2500)
  }
  async function persist(selected) {
    const stamp = generation
    phase.value = 'preparing'; error.value = ''
    try {
      const data = await prepareRequest()(selected.reference, selected.context.initialComment, selected.id,
        { preparedPayload: selected.payload, onPreparedPayload: value => { selected.payload = value } })
      if (stamp !== generation || selected !== session) return
      row.value = data; phase.value = 'ready'; retain(); void refresh()
    } catch (failure) {
      if (stamp === generation) { phase.value = 'failed'; error.value = failure.response?.data?.detail?.message || failure.message }
    }
  }
  function request(element) {
    if (busy.value || !saved()?.case_id || saved()?.case_path !== casePath() || !prepareRequest()) return
    stop(); generation++
    const reference = interactionReference({ kind: 'solver', id: 'solver_physics', label: 'Solver physical decision',
      source: 'Solver physical decision', details: { decision: decision() } },
    { caseName: caseName(), geometry: { case_path: casePath() } }, saved())
    const id = crypto.randomUUID(), context = suggestionAnnotationContext(reference, id)
    session = { id, reference, context, element }
    row.value = null; prompt.value = compactSuggestionReference(reference, id)
    transport.value = requestSuggestionAnnotation(element, context).status
    void persist(session)
  }
  function addReference() { if (phase.value === 'ready' && session) transport.value = requestSuggestionAnnotation(session.element, session.context).status }
  async function copy() {
    try { await navigator.clipboard.writeText(prompt.value); transport.value = 'copied' }
    catch { transport.value = 'manual_copy' }
  }
  watch([open, casePath, () => saved()?.case_id, () => saved()?.revision, () => decisionKey(decision())], async (value, previous) => {
    generation++; stop()
    if (phase.value === 'preparing') { phase.value = 'stale'; error.value = 'Context changed during preparation. Request a new review.' }
    if (previous && value.slice(1,4).some((item, index) => item !== previous[index+1])) {
      row.value = null; session = null; prompt.value = ''; phase.value = ''; error.value = ''
    }
    if (!open()) return
    if (row.value) {
      if (current.value) void refresh()
      return
    }
    try {
      const retained = JSON.parse(sessionStorage.getItem(recoveryKey()) || 'null')
      if (retained?.case_id !== saved()?.case_id || retained.revision !== saved()?.revision) return
      const stamp = generation
      const { data } = await axios.get(`/api/codex-bridge/suggestions/${retained.id}`, { params: { case_id: retained.case_id }, headers })
      if (stamp === generation && data.solver_review && data.case_id === retained.case_id && data.base_revision === retained.revision) {
        row.value = data; phase.value = 'ready'
        prompt.value = `${data.case_name} › Solver physical decision. Review the exact request using the Workbench plugin. Reference ${data.reference}`
        void refresh()
      }
    } catch { /* Missing local recovery never selects a different pending request. */ }
  })
  onBeforeUnmount(() => { generation++; stop() })
  return { row, phase, error, transport, prompt, current, accepted, busy, request, refresh, copy, addReference,
    retry: () => session && persist(session) }
}
