import { computed, nextTick, ref } from 'vue'

const cellNodes = Object.freeze({
  Geometry: 'geom_params', Source: 'geom_params', Mesh: 'mesh_overview',
  Setup: 'solver_select', Solution: 'run_execution', Results: 'results_fields',
  'Results view': 'results_vtk',
  // File-only Report tabs open the read-only file viewer without activating VTK.
  Parameters: 'geom_params', Reports: 'geom_params', Knowledge: 'geom_params', Plots: 'results_quantities', History: 'geom_params',
})
const systemNodes = Object.freeze({
  'custom-system':'geom_params',
  geometry: 'geom_params', parameters: 'geom_params', report: 'results_vtk',
  simplefoam: 'solver_select', firefoam: 'solver_select', 'foam-generic': 'solver_select',
})
const workspacePageKey = 'ofw:workspace-page'

export function workspaceTabUrl(href, casePath, system, navigationId = '', sourcePageId = '') {
  if (!casePath || !system?.bound || !Object.hasOwn(systemNodes, system.id)) return null
  const url = new URL(href)
  url.search = ''
  url.hash = ''
  url.searchParams.set('workspace', system.id)
  url.searchParams.set('case_path', casePath)
  if(system.id==='custom-system')url.searchParams.set('system_id',system.instanceId || '')
  const target = new URLSearchParams()
  if (Object.hasOwn(cellNodes, system.cell) || (system.id === 'custom-system' && system.cell === 'Files')) target.set('cell', system.cell)
  if (navigationId) target.set('nav', navigationId)
  if (sourcePageId) target.set('from', sourcePageId)
  url.hash = target.toString()
  return url.toString()
}

export function workspaceTabName(href, casePath, system) {
  const url = new URL(workspaceTabUrl(href, casePath, system))
  const viewer = system.id==='custom-system'?'custom-system:'+system.instanceId:system.id === 'report' && system.cell !== 'Plots' ? 'report-files' : system.id
  return `ofw:${encodeURIComponent(url.origin + url.pathname)}:${encodeURIComponent(casePath)}:${viewer}`
}

export function openWorkspaceTab(host, casePath, system) {
  const url = workspaceTabUrl(host.location.href, casePath, system, host.crypto.randomUUID(), initializeWorkspacePage(host))
  if (!url) return
  const child = host.open(url, workspaceTabName(host.location.href, casePath, system))
  if (!child) return
  // Chromium permits tab activation from the opener; do not sever that link.
  child.focus()
  return true
}

export function initializeWorkspacePage(host) {
  const url = new URL(host.location.href)
  const source = new URLSearchParams(url.hash.slice(1)).get('from')
  let id = host.sessionStorage.getItem(workspacePageKey)
  // Only a newly cloned session has the source page's identity. A reload or a
  // reused workspace keeps its own storage, including unsaved recovery drafts.
  if (source && source === id && workspaceEntryFromLocation(url.search, url.hash)) {
    host.sessionStorage.clear()
    id = null
  }
  if (!id) {
    id = host.crypto.randomUUID()
    host.sessionStorage.setItem(workspacePageKey, id)
  }
  return id
}

export function workspaceEntryFromLocation(query = '', hash = '') {
  const params = new URLSearchParams(query)
  const id = params.get('workspace'), casePath = params.get('case_path')
  if (params.get('geometry-studio') === '1' || !casePath || !Object.hasOwn(systemNodes, id)) return null
  const selected = new URLSearchParams(hash.replace(/^#/, '')).get('cell') || params.get('cell')
  if(id==='custom-system' && !/^[A-Za-z][A-Za-z0-9_.-]{0,79}$/.test(params.get('system_id') || ''))return null
  const cell = Object.hasOwn(cellNodes, selected) || (id === 'custom-system' && selected === 'Files') ? selected : ''
  return { casePath, system: { id, bound: true, ...(id==='custom-system'?{instanceId:params.get('system_id')}:{}), cell } }
}

export function initialNodeForWorkflow(workflow) {
  return workflow?.solverConfig?.application ? 'geom_params' : 'solver_select'
}

export function workspaceNode(system) {
  return cellNodes[system.cell] || systemNodes[system.id] || 'solver_select'
}

// Shell navigation never hydrates, clears or saves a Case. CaseSession owns that
// lifecycle; passive host synchronization must not choose the user's workspace.
export function useWorkspaceNavigation({ query = '', hash = '', resize = () => {} } = {}) {
  const geometryStudioQuery = new URLSearchParams(query)
  const geometryStudioStandalone = geometryStudioQuery.get('geometry-studio') === '1'
  const workspaceEntry = workspaceEntryFromLocation(query, hash)
  const practice = geometryStudioQuery.get('practice') === 'pool-fire-2d'
    && !geometryStudioQuery.has('case_path') && !geometryStudioQuery.has('project_case')
  const view = ref(geometryStudioStandalone ? 'studio' : (workspaceEntry || practice) ? 'workspace' : 'project')
  const templatesOpen = ref(false)
  const currentNode = ref('')
  const navigationEpoch = ref(0)
  const schematicMode = computed(() => view.value === 'project')

  function showProject() { view.value = 'project'; navigationEpoch.value++ }
  async function showWorkspace(node) {
    if (node) currentNode.value = node
    view.value = 'workspace'
    navigationEpoch.value++
    await nextTick()
    resize()
  }
  function openTemplates() { templatesOpen.value = true }
  function closeTemplates() { templatesOpen.value = false }
  function caseLoaded({ preserveUi = false, destination = 'workspace' } = {}) {
    if (preserveUi || geometryStudioStandalone) return
    if (destination === 'project') showProject()
    else void showWorkspace()
  }
  function openSystem(system) {
    if (!system.bound) { openTemplates(); return }
    return showWorkspace(workspaceNode(system))
  }
  return { currentNode, schematicMode, navigationEpoch, templatesOpen, geometryStudioStandalone,
    geometryStudioQuery, workspaceEntry, showProject, showWorkspace, openTemplates, closeTemplates,
    caseLoaded, openSystem }
}
