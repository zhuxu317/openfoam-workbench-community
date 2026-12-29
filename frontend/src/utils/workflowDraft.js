import { formatDate } from '../i18n/index.js'
const prefix = 'ofw:workflow-draft:v1:'
const limit = 64_000
export const workflowDraftFields = {
  solverConfig: ['profile', 'application', 'openfoam_version', 'transient', 'description', 'capability_bundle', 'fire_phase'],
  snapshots: ['enabled', 'interval'],
  runExecution: ['target', 'working_directory', 'cpu_processes', 'double_precision', 'gpu_enabled'],
}
const copy = value => JSON.parse(JSON.stringify(value))
const equal = (a, b) => JSON.stringify(a) === JSON.stringify(b)
export function workflowDraftValues(workflow) {
  return Object.fromEntries(Object.entries(workflowDraftFields).map(([key, fields]) => [key,
    workflow[key] == null ? null : Object.fromEntries(fields.filter(field => Object.hasOwn(workflow[key], field))
      .map(field => [field, workflow[key][field]])),
  ]))
}
export function workflowDraftKey(identity) {
  return identity?.workspace_id && identity?.case_id && identity?.case_path
    ? prefix + encodeURIComponent(JSON.stringify([identity.workspace_id, identity.case_id, identity.case_path])) : null
}
export function makeWorkflowDraft(identity, baseRevision, base, current) {
  const changes = Object.keys(workflowDraftFields).filter(key => !equal(base[key], current[key]))
    .map(field => ({ field, base: copy(base[field]), value: copy(current[field]) }))
  return { version: 1, identity: { workspace_id: identity.workspace_id, case_id: identity.case_id, case_path: identity.case_path },
    baseRevision, updatedAt: new Date().toISOString(), changes }
}
function validValues(field, value) {
  return value === null || (value && typeof value === 'object' && !Array.isArray(value)
    && Object.entries(value).every(([key, item]) => {
      if (!workflowDraftFields[field].includes(key)) return false
      if (field === 'runExecution') {
        if (key === 'cpu_processes') return Number.isSafeInteger(item) && item >= 1 && item <= 128
        if (key === 'double_precision' || key === 'gpu_enabled') return typeof item === 'boolean'
        if (key === 'target') return ['local', 'remote', 'hpc'].includes(item)
        return typeof item === 'string' && item.length <= 4096 && !/[\0\r\n]/.test(item)
      }
      if (field === 'snapshots') return key === 'enabled' ? typeof item === 'boolean' : item === null || (typeof item === 'number' && Number.isFinite(item))
      return item === null || (key === 'transient' ? typeof item === 'boolean' : typeof item === 'string')
    }))
}
export function readWorkflowDraft(storage, identity) {
  const key = workflowDraftKey(identity)
  if (!key) return { draft: null, error: 'Workflow recovery requires a verified workspace and Case identity.' }
  try {
    const text = storage.getItem(key)
    if (text === null) return { draft: null, error: '' }
    const draft = text.length <= limit && JSON.parse(text)
    if (!draft || draft.version !== 1 || workflowDraftKey(draft.identity) !== key
        || typeof draft.baseRevision !== 'string' || !draft.baseRevision
        || typeof draft.updatedAt !== 'string' || !Number.isFinite(Date.parse(draft.updatedAt))
        || !Array.isArray(draft.changes) || !draft.changes.length
        || new Set(draft.changes.map(row => row.field)).size !== draft.changes.length
        || draft.changes.some(row => !Object.hasOwn(workflowDraftFields, row.field)
          || !validValues(row.field, row.base) || !validValues(row.field, row.value) || equal(row.base, row.value)))
      throw new Error('Invalid workflow draft')
    return { draft, error: '' }
  } catch { return { draft: null, error: 'Workflow recovery content is unavailable or corrupt. Keep this page open; review before discarding stored content.' } }
}
export function writeWorkflowDraft(storage, identity, draft, expected) {
  const key = workflowDraftKey(identity)
  if (!key) return false
  try {
    if (expected !== undefined && storage.getItem(key) !== expected) return false
    if (!draft?.changes.length) storage.removeItem(key)
    else {
      const text = JSON.stringify(draft)
      if (text.length > limit) return false
      storage.setItem(key, text)
    }
    return true
  } catch { return false }
}
export function workflowRestoreBlock(draft, saved, current, dirty) {
  if (!draft || workflowDraftKey(draft.identity) !== workflowDraftKey(saved)) return 'Waiting for the matching saved Case identity.'
  if (draft.baseRevision !== saved.revision && !draft.changes.every(row => row.field === 'runExecution')) return 'Saved revision changed. Review base and edited values below; stale draft restore is blocked.'
  if (dirty) return 'Current local edits must be reviewed first. Restore will not overwrite them.'
  if (draft.changes.some(row => !equal(current[row.field], row.base)))
    return 'Current values differ from the draft base. Review them before restoring.'
  return ''
}

const fieldLabels = {
  profile: 'Solver profile', application: 'Solver application', openfoam_version: 'OpenFOAM version',
  transient: 'Time mode', description: 'Solver description', capability_bundle: 'Physics package',
  target: 'Execution target', working_directory: 'Working directory', cpu_processes: 'CPU processes',
  double_precision: 'Double precision', gpu_enabled: 'GPU requested',
  fire_phase: 'Validation stage', enabled: 'Snapshots', interval: 'Snapshot interval',
}
const valueLabels = {
  'fm-firefoam-v2306': 'FM FireFOAM v2306', 'fm-charring-rack': 'FM charring rack',
  free_burn: 'Free burn', startup: 'Startup', suppression: 'Suppression',
  'pimpleFoam-v2206': 'pimpleFoam v2206', 'buoyantPimpleFoam-v2206': 'buoyantPimpleFoam v2206',
}
function readableValue(field, value) {
  if (value == null || value === '') return 'Not set'
  if (typeof value === 'boolean') return field === 'transient' ? (value ? 'Transient' : 'Steady') : (value ? 'Enabled' : 'Disabled')
  return valueLabels[value] || String(value).replaceAll('_', ' ')
}
export function workflowDraftRows(draft, savedWorkflow) {
  return (draft?.changes || []).flatMap(change => workflowDraftFields[change.field]
    .filter(field => !equal(change.base?.[field], change.value?.[field]))
    .map(field => ({ key: `${change.field}.${field}`, label: fieldLabels[field],
      base: readableValue(field, change.base?.[field]), draft: readableValue(field, change.value?.[field]),
      saved: savedWorkflow && Object.hasOwn(savedWorkflow, change.field)
        ? readableValue(field, savedWorkflow[change.field]?.[field]) : 'Unavailable',
    })))
}
export function shortDraftRevision(revision) { return revision ? revision.slice(0, 8) : 'Unavailable' }
export function draftTimestamp(value) {
  return formatDate(value)
}
