import {ref} from 'vue'
import {geometryStudioClient} from './geometryStudioClient.js'
import {publishGeometryRevision} from './geometrySynchronization.js'

export function detailOf(err) {
  const detail = err?.response?.data?.detail
  if (typeof detail === 'string') return detail
  if (detail?.message) return detail.message
  return detail ? JSON.stringify(detail) : (err?.message || String(err))
}

export function useGeometryStudioSession({props,emit,onReset,onRefresh,reviewEdits,preferredSelection,localDraftSession=()=>null}) {
const busy=ref(false),error=ref(''),notice=ref(''),capabilities=ref(null),examples=ref([]),legacySources=ref([])
const session=ref(null),recoverableSessions=ref([]),adapter=ref('build123d')
const committedRevision=ref(''),currentRevision=ref(''),impactReport=ref(null)
let requestGeneration=0
function requestPayload(extra={}) {return {case_path:props.casePath,session_id:session.value.session_id,version:session.value.version,...extra}}
async function refreshSession(data,preferredSelection=null,acknowledge=false) {
  session.value=data;committedRevision.value=data.committed_revision || ''
  await onRefresh(data,preferredSelection,acknowledge)
}
async function openSession({ newDraft = false, resumeId = '' } = {}) {
  if(!newDraft && !resumeId && typeof window!=='undefined'){
    const query=new URLSearchParams(window.location.search)
    if(query.get('case_path')===props.casePath)resumeId=query.get('session_id') || ''
  }
  const generation = ++requestGeneration
  session.value = null
  recoverableSessions.value = []
  onReset()
  committedRevision.value = ''
  impactReport.value = null
  if (!props.casePath || !props.open) { busy.value = false; return }
  busy.value = true; error.value = ''; notice.value = ''
  try {
    const [capabilityResponse, currentResponse, exampleResponse, sessionsResponse, legacyResponse] = await Promise.all([
      geometryStudioClient.capabilities(),
      geometryStudioClient.current(props.casePath),
      geometryStudioClient.examples(),
      geometryStudioClient.sessions(props.casePath),
      geometryStudioClient.legacySources(props.casePath),
    ])
    if (generation !== requestGeneration) return
    capabilities.value = capabilityResponse.data
    examples.value = exampleResponse.data?.examples || []
    legacySources.value = legacyResponse.data?.sources || []
    currentRevision.value = currentResponse.data?.revision || ''
    adapter.value = 'build123d'
    if (!newDraft && !resumeId) {
      const retained=localDraftSession()
      recoverableSessions.value = (sessionsResponse.data?.sessions || []).filter(item => item.status === 'open' && (item.edits > 0 || retained?.has?.(item.session_id)))
      if (recoverableSessions.value.length) return
    }
    const response = resumeId ? await geometryStudioClient.get(props.casePath, resumeId) : await geometryStudioClient.open({
      case_path: props.casePath,
      case_id: props.caseId || props.casePath.split('/').filter(Boolean).at(-1),
      adapter: adapter.value,
      revision_id: currentResponse.data?.revision || props.baseRevision || null,
    })
    if (generation !== requestGeneration) return
    await refreshSession(response.data, props.initialOperationId || null)
    if (resumeId && (response.data.base_revision || '') !== currentRevision.value) notice.value = 'Draft recovered. Active geometry changed; inspect the new base before committing.'
  } catch (err) {
    if (generation === requestGeneration) error.value = detailOf(err)
  } finally {
    if (generation === requestGeneration) busy.value = false
  }
}

function captureScope() {
  return { generation: requestGeneration, casePath: props.casePath, sessionId: session.value?.session_id, version: session.value?.version }
}

async function discardRecovery(draft) {
  if (busy.value || !window.confirm('Discard this geometry draft? Saved geometry revisions are kept.')) return
  const generation = requestGeneration, casePath = props.casePath
  busy.value = true; error.value = ''
  try {
    await geometryStudioClient.close({ case_path: casePath, session_id: draft.session_id, version: draft.version })
    if (generation !== requestGeneration || casePath !== props.casePath) return
    recoverableSessions.value = recoverableSessions.value.filter(item => item.session_id !== draft.session_id)
    if (!recoverableSessions.value.length) await openSession({ newDraft: true })
  } catch (err) { if (generation === requestGeneration) error.value = detailOf(err) }
  finally { if (generation === requestGeneration) busy.value = false }
}

function scopeIsCurrent(scope, checkVersion = false) {
  return props.open && scope.generation === requestGeneration && scope.casePath === props.casePath
    && scope.sessionId === session.value?.session_id && (!checkVersion || scope.version === session.value?.version)
}

async function perform(action, success = '', allowParameters = false) {
  if (!session.value || busy.value || (!allowParameters && reviewEdits())) return
  const scope = captureScope()
  busy.value = true; error.value = ''; notice.value = ''
  try {
    const response = await action()
    if (!scopeIsCurrent(scope, true)) return null
    const updated = response?.data?.session_id ? response.data : response?.data?.session
    if (updated?.session_id === scope.sessionId) await refreshSession(updated, preferredSelection(),true)
    if (!scopeIsCurrent(scope)) return null
    if (success) notice.value = success
    return response?.data
  } catch (err) {
    if (scopeIsCurrent(scope)) error.value = detailOf(err)
    return null
  } finally { if (scopeIsCurrent(scope)) busy.value = false }
}

async function commit() {
  const scope = captureScope()
  const data = await perform(() => geometryStudioClient.commit(requestPayload({ confirm: true })))
  if (data?.revision && scopeIsCurrent(scope)) {
    committedRevision.value = data.revision
    impactReport.value = data.impact || null
    notice.value = `${data.revision} committed; import it into Workbench to invalidate the mesh`
  }
}

async function importToWorkbench() {
  if (!committedRevision.value || busy.value || reviewEdits()) return
  const scope = captureScope()
  busy.value = true; error.value = ''
  try {
    const response = await geometryStudioClient.importRevision({ case_path: props.casePath, session_id: scope.sessionId, version: scope.version, revision: committedRevision.value, expected_revision: currentRevision.value || null, confirm: true })
    if (!scopeIsCurrent(scope, true)) return
    if (response.data?.session) await refreshSession(response.data.session, preferredSelection(),true)
    if (!scopeIsCurrent(scope)) return
    currentRevision.value = response.data.revision
    impactReport.value = response.data?.impact || impactReport.value
    const mesh = response.data.mesh_stale ? 'mesh marked stale' : 'mesh inputs unchanged'
    const boundary = impactReport.value?.boundary_conditions === 'stale' ? ' · review boundary assignments' : ''
    notice.value = `${committedRevision.value} imported · ${mesh}${boundary}`
    publishGeometryRevision(window, scope.casePath, response.data.revision)
    emit('imported', response.data)
  } catch (err) { if (scopeIsCurrent(scope)) error.value = detailOf(err) }
  finally { if (scopeIsCurrent(scope)) busy.value = false }
}

function invalidate(){requestGeneration++;busy.value=false}
async function applyToWorkbench(){
  if(busy.value || reviewEdits())return
  const scope=captureScope()
  if(!committedRevision.value)await commit()
  if(scopeIsCurrent(scope) && committedRevision.value && !error.value)await importToWorkbench()
}
return {busy,error,notice,capabilities,examples,legacySources,session,recoverableSessions,adapter,committedRevision,currentRevision,
  impactReport,openSession,refreshSession,captureScope,scopeIsCurrent,perform,discardRecovery,commit,importToWorkbench,applyToWorkbench,invalidate}
}
