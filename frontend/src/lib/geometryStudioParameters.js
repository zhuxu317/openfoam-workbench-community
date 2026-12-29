import {computed,ref} from 'vue'
import {geometryStudioClient} from './geometryStudioClient.js'
const copy=value=>JSON.parse(JSON.stringify(value))

export function useGeometryStudioParameters({session,selectedOperation,selectedBodyId,selected,perform,captureScope,scopeIsCurrent,pendingTransform,notice}) {
const parameterDraft=ref(null),parameterSnapshot=ref('')
const parameterDirty=computed(()=>Boolean(parameterDraft.value && JSON.stringify(parameterDraft.value)!==parameterSnapshot.value))
function syncParameterDraft() {
  if (!session.value) {
    parameterDraft.value = null
    parameterSnapshot.value = ''
    return
  }
  const operation = selectedOperation.value ? copy(selectedOperation.value) : null
  if (operation) {
    operation.origin = vectorFor(operation, 'origin')
    if (['box', 'extrude'].includes(operation.type)) operation.size = vectorFor(operation, 'size', [1, 1, 1])
    if (operation.type === 'cylinder') operation.direction = vectorFor(operation, 'direction', [0, 0, 1])
    if (['translate', 'scale'].includes(operation.type)) operation.vector = vectorFor(operation, 'vector')
    if (operation.type === 'rotate') operation.axis = vectorFor(operation, 'axis', [0, 0, 1])
  }
  parameterDraft.value = {
    units: session.value.spec.units,
    tolerance: session.value.spec.tolerance,
    operation,
    sourceParameters: copy(session.value.spec.source?.parameters || {}),
    sourceText: session.value.source_text || '',
  }
  parameterSnapshot.value = JSON.stringify(parameterDraft.value)
}

function vectorFor(operation, field, fallback = [0, 0, 0]) {
  const value = operation?.[field]
  return Array.isArray(value) && value.length === 3 ? value : fallback
}

function ensureParameterDraft() {
  if (!parameterDraft.value) return null
  if (!parameterDraft.value.operation) return parameterDraft.value
  parameterDraft.value.operation.origin = vectorFor(parameterDraft.value.operation, 'origin')
  if (['box', 'extrude'].includes(parameterDraft.value.operation.type)) parameterDraft.value.operation.size = vectorFor(parameterDraft.value.operation, 'size', [1, 1, 1])
  if (parameterDraft.value.operation.type === 'cylinder') parameterDraft.value.operation.direction = vectorFor(parameterDraft.value.operation, 'direction', [0, 0, 1])
  if (parameterDraft.value.operation.type === 'cylinder' || parameterDraft.value.operation.type === 'sphere') parameterDraft.value.operation.radius = Number(parameterDraft.value.operation.radius)
  return parameterDraft.value
}

function convertedOperation(operation, conversion) {
  const next = copy(operation)
  for (const field of ['origin', 'size', 'vector']) {
    if (Array.isArray(next[field]) && (field !== 'vector' || next.type === 'translate')) next[field] = next[field].map(value => Number(value) * conversion)
  }
  for (const field of ['radius', 'height', 'module', 'bore_radius']) {
    if (next[field] !== undefined && next[field] !== null) next[field] = Number(next[field]) * conversion
  }
  return next
}

function changeParameterUnits(units) {
  if (!parameterDraft.value || session.value.spec.source) return
  const scale = { m: 1, cm: .01, mm: .001 }
  const conversion = scale[parameterDraft.value.units] / scale[units]
  if (parameterDraft.value.operation) parameterDraft.value.operation = convertedOperation(parameterDraft.value.operation, conversion)
  parameterDraft.value.tolerance *= conversion
  parameterDraft.value.units = units
}

async function applyParameters() {
  if(pendingTransform?.()){notice.value='Apply or reset the pending transform before rebuilding dimensions.';return}
  const draft = ensureParameterDraft()
  if (!draft || !session.value) return
  const sourceChanged=session.value.spec.source && draft.sourceText!==(session.value.source_text || '')
  if(sourceChanged && JSON.stringify(draft.operation)!==JSON.stringify(JSON.parse(parameterSnapshot.value).operation)){
    notice.value='Rebuild the construction source and edit a feature separately. Revert the source text before applying the feature edit, or reset both edits.'
    return
  }
  const unitScale = { m: 1, mm: 0.001, cm: 0.01 }
  const oldUnits = session.value.spec.units
  const conversion = unitScale[oldUnits] / unitScale[draft.units]
  const operations = session.value.spec.operations.map(operation => {
    if (operation.id === draft.operation?.id) return copy(draft.operation)
    return conversion === 1 ? copy(operation) : convertedOperation(operation, conversion)
  })
  const spec = { ...session.value.spec, units: draft.units, tolerance: Number(draft.tolerance), operations,
    ...(session.value.spec.source ? { source: { ...session.value.spec.source, parameters: copy(draft.sourceParameters) } } : {}) }
  const preferred = selectedBodyId.value
  const scope = captureScope()
  const payload={case_path:session.value.case_path || scope.casePath,session_id:scope.sessionId,version:scope.version}
  const action=sourceChanged
    ? ()=>geometryStudioClient.source({...payload,source_code:draft.sourceText,source_parameters:copy(draft.sourceParameters),tolerance:Number(draft.tolerance)})
    : ()=>geometryStudioClient.settings({...payload,spec})
  const data = await perform(action, 'parameters applied to draft', true)
  if (data && scopeIsCurrent(scope)) {
    selected.value = preferred
    syncParameterDraft()
  }
}

function resetParameters() {
  syncParameterDraft()
}

return {parameterDraft,parameterDirty,syncParameterDraft,applyParameters,resetParameters,changeParameterUnits}
}
