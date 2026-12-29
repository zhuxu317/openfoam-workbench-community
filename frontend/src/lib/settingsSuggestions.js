import { onBeforeUnmount, watch } from 'vue'
import axios from 'axios'
import { draftHash, settingLabels, settingValue } from '../utils/settingsSuggestions'

export function useSettingsSuggestions({ saved, dirty, captureDraft }) {
  const headers = { 'X-Workbench-UI': '1' }
  let generation = 0
  watch(() => saved()?.case_id, () => { generation++ }, { flush: 'sync' })
  onBeforeUnmount(() => { generation++ })
  async function submit(reference, instruction, options = {}) {
    const stamp = generation, snapshot = saved()
    const referenceOnly = options.referenceOnly === true
    if (reference.case_id !== snapshot?.case_id || reference.case_path !== snapshot?.case_path || reference.input_revision !== snapshot?.revision)
      throw new Error('Reference is stale or belongs to another Case. Select it again.')
    let preparedPayload = options.preparedPayload
    if (!preparedPayload) {
      const context = referenceOnly
        ? { case_id: snapshot.case_id, base_revision: snapshot.revision,
            draft_hash: await draftHash(JSON.stringify(snapshot.configuration?.configuration ?? null)), draft_dirty: false }
        : await captureDraft()
      if (stamp !== generation || context.case_id !== snapshot.case_id || context.base_revision !== snapshot.revision
          || saved()?.case_id !== snapshot.case_id || saved()?.revision !== reference.input_revision
          || options.isCurrentScope?.() === false)
        throw new Error('Case or revision changed while preparing the request.')
      const target = { kind: reference.kind, id: reference.id, label: reference.label }
      const scope = target.kind === 'mesh' ? 'mesh.' : target.kind === 'solver' ? 'solver.' : null
      const draft_overlay = {}
      if (context.draft_dirty && context.configuration.solver_profile === 'pimpleFoam-v2206' && scope)
        for (const key of Object.keys(settingLabels).filter(key => key.startsWith(scope))) {
          const value = settingValue(context.configuration, key)
          if (Number.isFinite(value) && value !== settingValue(snapshot.configuration?.configuration || {}, key)) draft_overlay[key] = value
        }
      const payload = { suggestion_request_id: options.requestId || crypto.randomUUID(), case_id: snapshot.case_id, base_revision: snapshot.revision,
        draft_hash: context.draft_hash, target,
        target_context: { value: reference.value ?? null, unit: reference.unit ?? null, source: reference.source ?? null, details: reference.details || {} },
        view_id: options.viewId || null, instruction: instruction.trim() || `Suggest reviewed settings for ${reference.label}.`,
        draft_dirty: context.draft_dirty, source_dirty: context.source_dirty || dirty(), draft_overlay,
        ...(referenceOnly ? { reference_only: true } : {}) }
      preparedPayload = JSON.stringify(payload)
      options.onPreparedPayload?.(preparedPayload)
    }
    const payload = JSON.parse(preparedPayload)
    if (stamp !== generation || saved()?.case_id !== payload.case_id || saved()?.revision !== payload.base_revision
        || options.isCurrentScope?.() === false || payload.suggestion_request_id !== (options.requestId || payload.suggestion_request_id)
        || payload.case_id !== reference.case_id || payload.base_revision !== reference.input_revision
        || payload.target.kind !== reference.kind || payload.target.id !== reference.id || payload.target.label !== reference.label
        || (payload.reference_only === true) !== referenceOnly)
      throw new Error('Prepared request belongs to different context; select the target again.')
    const { data } = await axios.post('/api/codex-bridge/suggestions', preparedPayload,
      { headers: { ...headers, 'Content-Type': 'application/json' } })
    if (stamp !== generation) throw new Error('Case changed; the request remains available in its original Case.')
    if (['suggestion_request_id', 'case_id', 'base_revision', 'draft_hash'].some(key => data[key] !== payload[key])
        || JSON.stringify(data.target) !== JSON.stringify(payload.target)
        || (referenceOnly && (data.reference_only !== true || data.status !== 'reference')))
      throw new Error('Durable response identity differs; preparation is not confirmed.')
    options.onRequest?.(data)
    return data
  }
  async function cancel(id, caseId) {
    await axios.post(`/api/codex-bridge/suggestions/${id}/cancel`, { case_id: caseId }, { headers })
  }
  return { submit, cancel }
}
