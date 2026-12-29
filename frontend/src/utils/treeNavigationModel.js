import { buildNavigationFallback, navigationNodes } from './caseNavigation.js'
import { resolvePhysicsNodes } from './openfoamWorkflowRegistry.js'

export const REGISTRY_ROOT_SECTION_IDS = Object.freeze([
  'regions_interfaces',
  'numerics',
])

export const REGISTRY_RESULT_SECTION_IDS = Object.freeze([
  'solution_history',
  'scenes',
  'plots_reports',
])

function nodeChildren(nodes, id) {
  const children = nodes.find(node => node.id === id)?.children
  return Array.isArray(children) ? children : []
}

/**
 * Normalise server-provided navigation while retaining the local fallback
 * used by Cases that predate the navigation registry.
 */
export function registryNodesFor(caseNavigation, workflow = {}) {
  const apiNodes = Array.isArray(caseNavigation?.nodes) ? caseNavigation.nodes : []
  const nodes = apiNodes.length ? [...apiNodes] : buildNavigationFallback(workflow)
  if (!nodes.some(node => node.id === 'numerics'))
    nodes.push({id:'numerics',label:'Numerics',semanticKey:'numerics',refs:[],children:[]})
  const normalized = navigationNodes({ nodes })
  const recordIds = new Set(['automation', 'validation', 'tools_provenance', 'workbench_records'])
  const numerics = normalized.find(node => node.id === 'numerics')
  numerics.description = 'OpenFOAM schemes, solution algorithms and time/output controls. Solver-dependent residualControl belongs to fvSolution: SIMPLE convergence termination and PIMPLE outer-corrector control have different meanings.'
  const stopping = normalized.find(node => node.id === 'stopping_criteria')
  numerics.refs = [...new Map([...numerics.refs, ...(stopping?.refs || [])].map(ref => [ref.path, ref])).values()]
  return normalized.filter(node => !recordIds.has(node.id) && node.id !== 'stopping_criteria')
}

/**
 * Merge the normalized selection with the server registry. The backend
 * registry owns labels and fileRefs for current Cases; the local metadata is
 * retained only as a compatibility fallback for pre-registry Cases.
 */
export function registryPhysicsFor(nodes = [], workflow = {}) {
  const apiChildren = nodeChildren(nodes, 'physics')
  const byModel = new Map(apiChildren.map(child => [child.relatedModelId, child]))
  const resolvedNodes = resolvePhysicsNodes(workflow) || []
  return resolvedNodes.map(node => {
    const api = byModel.get(node.modelId)
    return {
      ...node,
      relatedModelId: node.modelId,
      propertyNode: node.propertyNode || node.id,
      label: api?.label || api?.modelLabel || node.modelLabel || node.label || node.title || node.modelId || 'Unknown model',
      modelLabel: api?.modelLabel || api?.label || node.modelLabel || node.modelId || 'Unknown model',
      description: api?.description || node.description || '',
      fileEvidence: api && Array.isArray(api.refs) ? 'server-catalog' : 'unverified',
      context: api?.context || node.context || 'solver_physics',
      status: api?.status || (node.unsupported ? 'unsupported' : 'missing'),
      refs: (Array.isArray(api?.refs) && api.refs.length ? api.refs : (Array.isArray(node.fileRefs) ? node.fileRefs : [])),
    }
  })
}

export function registryChildrenFor(nodes = [], id) {
  return nodeChildren(nodes, id)
}

export function numericsEntriesFor(nodes = []) {
  const refs = nodes.find(node => node.id === 'numerics')?.refs || []
  const numerical = refs.filter(ref => /\/(controlDict|fvSchemes|fvSolution)$/.test(ref.path))
  return (numerical.length ? numerical : ['controlDict', 'fvSchemes', 'fvSolution'].map(name => ({ path: `system/${name}` })))
    .map(ref => {
      const parts = ref.path.split('/'), name = parts.at(-1)
      return { ...ref, label: parts.length > 2 ? `${parts[1]} / ${name}` : name,
        context: { controlDict: 'solver_controlDict', fvSchemes: 'solver_schemes', fvSolution: 'solver_solution' }[name],
        regional: parts.length > 2 }
    })
}

export function registrySectionsFor(nodes = [], ids = []) {
  const allowed = new Set(ids)
  return nodes.filter(node => allowed.has(node.id))
}

export function aggregateSectionStatus(nodes = [], { pending = false, conflict = false, checked = false, running = false } = {}) {
  const entries = nodes.filter(node => node && node.enabled !== false && node.optional !== true)
    .flatMap(node => [node, ...(node.refs || []).filter(ref => ref.required === true), ...(node.children || []).filter(child => child.enabled !== false && child.optional !== true)])
  const errors = entries.filter(node => ['conflict', 'invalid', 'failed', 'blocked'].includes(node.status))
  const missing = entries.filter(node => ['missing', 'required'].includes(node.status))
  const unsupported = entries.filter(node => node.status === 'unsupported')
  const changed = entries.filter(node => ['stale', 'pending', 'outdated'].includes(node.status))
  const issues = [...new Map([...errors, ...missing, ...changed, ...unsupported].map(node => {
    const name=node.label || node.path || node.id || 'Input'
    const summary=node.status==='unsupported' ? `${name}: compatibility needs review.`
      : ['missing','required'].includes(node.status) ? `${name} is not available yet.`
        : ['stale','pending','outdated'].includes(node.status) ? `${name} needs updating.` : `${name} has a conflict or failed check.`
    return [summary,{summary,next_step:'Review the related settings and source evidence.',sources:node.path?[node.path]:[]}]
  })).values()]
  const result=(key,label,summary,preferIssue=true)=>({key,label,summary:preferIssue && issues[0]?.summary || summary,
    detail:issues.slice(0,3).map(row=>row.summary).join(' ') || summary,issues})
  if (conflict || errors.length) return result('conflict','Input conflict','Resolve the saved input conflict before applying changes.',errors.length>0)
  if (running) return result('running','In progress','A task is active. Its result is not available yet.',false)
  if (missing.length) return result('warning','Needs input','Review the inputs that are not available yet.')
  if (pending || changed.length) return result('stale','Needs update','Inputs changed; review the affected settings and retained evidence.')
  if (unsupported.length) return result('review','Needs review','Compatibility needs review for this source or version.')
  if (checked) return result('complete','Inputs checked','Current static input checks passed; runtime validation remains separate.')
  return result('review','Not checked','No current check result for this section.')
}

export function statusHelpTarget(section,label,status,availability=null,draftKeys=[],draftToken='') {
  const kind={ics:'initial',run:'solver',physics:'solver'}[section]
    || (['mesh','solver','geometry','boundaries','monitor','results'].includes(section)?section:'parameter')
  return {kind,id:`status:${section}${availability?':generate':''}`,label:`${label}${availability?' Generate':' status'}`,
    source:'Workbench status',details:{section,state:status.key,summary:status.summary || status.detail,
      issues:(status.issues || []).slice(0,3),action:availability?{disabled:availability.disabled,busy:availability.busy,reason:availability.reason || ''}:null,
      draft_keys:draftKeys,draft_token:draftToken}}
}
