<script setup>
import { validToolCatalog } from '../lib/externalToolCatalog.js'
import SectionHelp from './SectionHelp.vue'
import axios from 'axios'
import { uiText, labelById } from '../i18n/index.js'
import { BookOpen, Pencil, FolderOpen, ExternalLink, Box, Grid3X3, Settings2, Play, BarChart3, FileText, History, SlidersHorizontal, Wind, Flame, Gauge, Check, RefreshCw, CircleDashed, CircleHelp, TriangleAlert, ChevronDown, ChevronUp, Maximize2, LayoutGrid, Trash2, Plus } from '@lucide/vue'
import { computed, nextTick, onMounted, onUnmounted, reactive, ref, watch } from 'vue'

import { activeSchematicAnalysis, projectSchematicSystems, customSchematicSystems, allocateSystemPosition, schematicCanvasSystems, restoreSchematicLayout, schematicConnectionValid, schematicPaletteGroups, schematicPositions } from '../utils/projectSchematic.js'
import {externalCadSystem, registeredToolSystem, solverPlanSystem, systemError, useCustomSystems} from '../lib/customSystems.js'
import CustomSystemPanel from './CustomSystemPanel.vue'
import EditCadModelDialog from './EditCadModelDialog.vue'
import SurfaceLoadDialog from './SurfaceLoadDialog.vue'
import FirstProject from './FirstProject.vue'
import cadDocumentIcon from '../assets/cad-document.svg'
import TurbomachineryLauncher from './TurbomachineryLauncher.vue'
import { version as frontendVersion } from '../../package.json'
import CaseSaveControl from './CaseSaveControl.vue'
import SimulationPlanEditor from './SimulationPlanEditor.vue'
import ProjectDeployment from './ProjectDeployment.vue'
import RuntimeSolverPalette from './RuntimeSolverPalette.vue'
import SolverSystemDialog from './SolverSystemDialog.vue'
import { useSolverSystems, solverWorkspace } from '../lib/solverSystems.js'
import ParameterStudyPanel from './ParameterStudyPanel.vue'
import { parameterStudySystem, studyType, useParameterStudies } from '../lib/parameterStudies.js'
import LanguageSelector from './LanguageSelector.vue'
import {planUrl} from '../utils/caseGuide.js'
import { defineAsyncComponent } from 'vue'
import { setupText as tr } from '../utils/guidedSetup'
const ProjectPlanner=defineAsyncComponent(()=>import('./ProjectPlanner.vue'))
const planEntry=new URLSearchParams(location.search)
const planning=ref(['guided','tutorials'].includes(planEntry.get('plan')))
const planGallery=ref(planEntry.get('plan')==='tutorials')
function openGuidedPlan(){
  const url=new URL(location.href)
  const path=props.workflow.geometry?.case_path
  if(path)url.searchParams.set('project_case',path)
  url.searchParams.set('plan',path?'guided':'tutorials')
  planGallery.value=!path
  history.replaceState(history.state,'',url)
  planning.value=true
}
function closePlan(){
  planning.value=false
  const url=new URL(location.href)
  if(url.searchParams.has('plan')){
    url.searchParams.delete('plan')
    history.replaceState(history.state,'',url)
  }
  nextTick(()=>resizeWorld())
}

const props = defineProps({
  active: { type: Boolean, default: true },
  workflow: { type: Object, required: true },
  evidence: { type: Object, default: () => ({}) },
  details: { type: Object, default: () => ({}) },
  fileNodes: { type: Array, default: () => [] },
  editState: { type: Object, default: () => ({}) },
  saveControlState: { type: Object, required: true },
  saveInputs: Function,
  createReviewRequest: { type: Function, default: null },
})
const emit = defineEmits(['open-workspace', 'load-case', 'edit-geometry-source', 'open-templates', 'review-save', 'environment-saved', 'open-editor', 'configure-solver', 'open-case-identity', 'open-servers'])

const storageKey = computed(() => `ofw:schematic:v2:${encodeURIComponent(props.workflow.geometry?.case_path || 'unbound')}`)
const canvas = ref(null)
const world = ref(null)
const selectedSystemId = ref('')
const cadEditor = ref('')
const selectedConnectionId = ref(null)
const inspectedLoad = ref(null)
const inspectedLoadView = ref('history')
const zoom = ref(1)
const panX = ref(0)
const panY = ref(0)
const renderTick = ref(0)
const dragging = ref(null)
const panState = ref(null)
const paletteDrag = ref(null)
const placementError = ref('')
const parametersPlaced = ref(false)
const activeConnection = ref(null)
const planState = ref({}), planEditing = ref(false)
const externalProfiles = ref([])
async function refreshExternalProfiles() {
  try {
    const { data } = await axios.get('/api/systems/external-tools', { timeout: 5000 })
    if (validToolCatalog(data)) externalProfiles.value = data.profiles
  } catch {
    // Registration reports service errors in the drawer; the palette can still load.
  }
}
onMounted(refreshExternalProfiles)
const customSystems=useCustomSystems(()=>props.workflow.geometry?.case_path || '')
const projectSaving = ref(false), partialSave = ref(false)
let saveGeneration = 0
watch(() => props.saveControlState.caseKey, () => {
  saveGeneration++
  projectSaving.value = false
  partialSave.value = false
}, { flush:'sync' })
const projectSaveState = computed(() => {
  const base = props.saveControlState, systems = customSystems.state
  const dirty = customSystems.dirty.value
  const error = ((dirty || !systems.ready) && systems.error) || (systems.conflict && uiText('project.retainedDraft')) || base.error
  const busy = projectSaving.value || base.busy || (systems.busy && dirty)
  const statusKey = busy ? 'common.saving' : error ? 'common.saveFailed' : dirty ? 'common.unsaved' : base.statusKey
  const detail = [partialSave.value && uiText('project.partialProjectSave'), systems.error,
    dirty && uiText('project.dirtySystems'), base.detail].filter(Boolean).join(' · ')
  return { ...base, statusKey, busy, error, detail, title:uiText('project.saveProjectInputs'),
    disabled:base.disabled || busy || systems.busy || systems.conflict || !systems.ready,
    unsaved:base.unsaved || dirty, review:base.review && (!dirty || base.unsaved) }
})
async function saveProject() {
  if (projectSaveState.value.disabled || !props.saveInputs) return
  const stamp = ++saveGeneration
  const path = props.workflow.geometry?.case_path
  const current = () => stamp === saveGeneration && path === props.workflow.geometry?.case_path
  const includeSystems = customSystems.dirty.value
  projectSaving.value = true
  partialSave.value = false
  try {
    // Systems check both revisions. Saving them first keeps the Case input revision stable.
    if (includeSystems && !await customSystems.save()) return
    if (!current() || customSystems.dirty.value) return
    const previous = props.evidence?.revision
    await props.saveInputs()
    await nextTick()
    if (!current()) return
    partialSave.value = includeSystems && Boolean(props.saveControlState.error || props.saveControlState.unsaved)
    if (!props.saveControlState.error && previous && previous !== props.evidence?.revision &&
        customSystems.state.inputRevision === previous) customSystems.state.inputRevision = props.evidence.revision
  } finally {
    if (current()) projectSaving.value = false
  }
}
const solverSystems=useSolverSystems(()=>props.workflow.geometry?.case_path || '',()=>customSystems.state.revision,
  ()=>customSystems.state.ready && customSystems.state.document.instances.some(row=>!row.archived && row.type_id==='workbench.solver-plan'))
const studyEditor=ref(''),studyTab=ref('points')
const studyStates=useParameterStudies(()=>props.workflow.geometry?.case_path || '',()=>customSystems.state.revision,()=>customSystems.state.ready && customSystems.state.document.instances.some(row=>row.type_id===studyType && !row.archived))
async function addStudy(point){
  if(!props.workflow.geometry?.case_path)return emit('load-case')
  await addPaletteInstance(parameterStudySystem(),uiText('project.studyTitle'),point,{},'server')
}
const solverEditor=ref({open:false,id:'',application:'',stage:'Setup',position:[50,10]})
function editSolver(id,stage='Setup'){
  const system=systemMap[id]
  if(!system || system.kind!=='analysis')return
  systemMenu.value=null
  solverEditor.value={open:true,id,application:system.application || props.workflow.solverConfig?.application || '',stage,position:positions.value[id] || [50,10]}
}
async function solverChanged(result){
  await customSystems.load()
  await solverSystems.refresh()
  if(result?.instance_id && systemMap[result.instance_id])selectedSystemId.value=result.instance_id
}
const canAddFromPalette = computed(() => customSystems.state.ready && !customSystems.state.busy && !customSystems.state.conflict)
const systemDialog=ref(null),addingSystem=ref(false)
const projectMenu = ref(null)
const turbomachineryLauncher=ref(null)
async function openGeneratorInstance(id,casePath){
  await nextTick()
  if(casePath!==props.workflow.geometry?.case_path || customSystems.state.path!==casePath || !customSystems.state.ready)return
  if(!customSystems.state.document.instances.some(instance=>instance.id===id && !instance.archived))return
  openWorkspace(id)
}
const deploymentPanel=ref(null),solverPalette=ref(null),environmentGeneration=ref(0)
const observedEnvironmentRevision=computed(()=>props.evidence.case_path===props.workflow.geometry?.case_path ? props.evidence.revision || '' : '')
function environmentSaved(path) {
  environmentGeneration.value++
  if (path === props.workflow.geometry?.case_path) void customSystems.load()
  emit('environment-saved', path)
}
function openCurrentSolver(){openWorkspace(activeSchematicAnalysis(props.workflow),'Setup')}
function setSolverPalette(value){solverPalette.value=value}
watch(addingSystem,async open=>{await nextTick();if(open && !systemDialog.value?.open)systemDialog.value?.showModal();else if(!open)systemDialog.value?.close()})
async function systemCreated(id){addingSystem.value=false;selectedSystemId.value=id;await nextTick();fitView();if(customSystems.dirty.value)await customSystems.save()}
function placeInstance(point, cardHeight){
  const bounds=canvasSystems.value.map(s=>({id:s.id,w:cards.get(s.id)?.offsetWidth || 228,h:cards.get(s.id)?.offsetHeight || 180}))
  const placement=allocateSystemPosition(positions.value,bounds,worldSize.value.width,worldSize.value.height,point,cardHeight)
  positions.value=placement.positions;worldSize.value={...worldSize.value,height:placement.height}
  return placement.point
}
function startPaletteDrag(event, type, item = null) {
  if (!event.dataTransfer) return
  event.dataTransfer.setData('application/x-workbench-system', type)
  event.dataTransfer.effectAllowed = type === 'system' ? 'move' : 'copyMove'
  paletteDrag.value = { type, item, casePath: props.workflow.geometry?.case_path }
}
function acceptPaletteDrag(event) {
  if (!paletteDrag.value || !event.dataTransfer?.types.includes('application/x-workbench-system')) return
  event.preventDefault()
  event.dataTransfer.dropEffect = paletteDrag.value.type === 'system' ? 'move' : 'copy'
}
function dropPosition(event, id) {
  const point = canvasPoint(event.clientX, event.clientY)
  const { width, height } = worldSize.value
  const card = cards.get(id)
  const margin = (card?.offsetWidth || 228) / 2 + 12
  const x = Math.max(margin, Math.min(width - margin, point.x))
  const y = Math.max(12, Math.min(height - (card?.offsetHeight || 160) - 24, point.y))
  return [100 * x / width, 100 * y / height]
}
async function positionSystem(id, point) {
  const system = systemMap[id]
  if (!system?.bound) {
    openWorkspace(id)
    return
  }
  const casePath = storageKey.value
  if (customSystems.state.document.hidden_systems.includes(id) && !await customSystems.restore(id, true)) return
  if (casePath !== storageKey.value) return
  if (id === 'parameters') parametersPlaced.value = true
  positions.value[id] = point || positions.value[id]
  saveState(true)
  await nextTick()
  if (casePath !== storageKey.value) return false
  selectSystem(id)
  return true
}
async function addPaletteInstance(plugin, title, point, values, host, hostLabel = '') {
  placementError.value = ''
  if (!canAddFromPalette.value) return
  try {
    const type = customSystems.state.document.plugins.find(p => p.manifest.id === plugin.manifest.id) || plugin
    // Solver plans and studies render six and three rows, respectively.
    const height = type.manifest.id === 'workbench.solver-plan' ? 304 : type.manifest.id === studyType ? 188 : 160
    const position = placeInstance(point, height)
    const row = customSystems.add(type, title, position)
    if (!row) return
    row.host = host
    row.host_label = hostLabel
    row.values = values
    positions.value[row.id] = position
    saveState(true)
    const casePath = storageKey.value
    await nextTick()
    if (casePath === storageKey.value) {
      selectSystem(row.id)
      return await customSystems.save()
    }
  } catch (error) {
    placementError.value = systemError(error)
  }
}
function addExternalCad(point) {
  if (!props.workflow.geometry?.case_path) return emit('load-case')
  return addPaletteInstance(externalCadSystem(), uiText('project.externalCad'), point, {}, 'desktop')
}
function addRegisteredTool(profileId, point) {
  const profile = externalProfiles.value.find(row => row.id === profileId)
  if (!profile || !canAddFromPalette.value) return
  return addPaletteInstance(registeredToolSystem(profile), profile.name, point,
    { tool_profile: profile.id }, profile.location === 'external' ? 'desktop' : 'server', profile.host)
}
async function placeSolver(choice, point) {
  const solver = solverPalette.value?.resolvePlacement(choice)
  if (!solver) return
  const completeUse = solverPalette.value.solverUseCompletion(solver.application)
  if (solver.selected) {
    if (await positionSystem(activeSchematicAnalysis(props.workflow), point)) completeUse?.()
    return
  }
  const existing = customSystems.state.document.instances.find(row => !row.archived && row.type_id === 'workbench.solver-plan'
    && row.values.application === solver.application && row.values.runtime === solver.runtime)
  const placed = existing ? await positionSystem(existing.id, point)
    : await addPaletteInstance(solverPlanSystem(), solver.application, point, { application: solver.application, runtime: solver.runtime }, 'manual')
  if (placed) completeUse?.()
}
function dropPaletteItem(event) {
  const drag = paletteDrag.value
  paletteDrag.value = null
  if (!drag || drag.casePath !== props.workflow.geometry?.case_path ||
      event.dataTransfer?.getData('application/x-workbench-system') !== drag.type) return
  event.preventDefault()
  const point = dropPosition(event, drag.type === 'system' ? drag.item : undefined)
  if (drag.type === 'parameter-study') return addStudy(point)
  if (drag.type === 'external-cad') return addExternalCad(point)
  if (drag.type === 'registered-tool') return addRegisteredTool(drag.item, point)
  if (drag.type === 'turbomachinery') return turbomachineryLauncher.value?.open(point)
  if (drag.type === 'solver') return placeSolver(drag.item, point)
  return positionSystem(drag.item, point)
}
const systemMenu=ref(null)
const removalBlocked=computed(()=>!customSystems.state.ready || customSystems.state.busy || customSystems.state.conflict)
const removalHint=computed(()=>customSystems.state.conflict?'Refresh the conflicting saved Systems first':customSystems.state.busy?'Saving Systems…':'Delete from Project; files and unsaved settings are retained')
async function removeSystem(id){
  systemMenu.value=null
  const system=systemMap[id]
  if(system?.bound && await customSystems.remove(id,!system.custom)){selectedSystemId.value='';await nextTick();saveState()}
}
async function restoreSystem(id,builtin=false){
  systemMenu.value=null
  if(await customSystems.restore(id,builtin)){await nextTick();selectedSystemId.value=id;fitView()}
}
function openSystemMenu(event,id){
  if(!systemMap[id]?.bound)return
  const bounds=event.currentTarget.getBoundingClientRect()
  selectedSystemId.value=id;systemMenu.value={id,x:Math.max(8,Math.min(Number.isFinite(event.clientX)?event.clientX:bounds.left+20,window.innerWidth-220)),y:Math.max(8,Math.min(Number.isFinite(event.clientY)?event.clientY:bounds.top+35,window.innerHeight-150))}
}
function systemMenuKey(event,id){if(event.key==='ContextMenu' || event.shiftKey && event.key==='F10'){event.preventDefault();event.stopPropagation();openSystemMenu(event,id)}}
function dismissSystemMenu(event){
  if(!event.target.closest('.system-context-menu'))systemMenu.value=null
  if(projectMenu.value && !projectMenu.value.contains(event.target))projectMenu.value.open=false
}

const icons = { plan: BookOpen, geometry: Box, mesh: Grid3X3, setup: Settings2, solution: Play, results: BarChart3, report: FileText, history: History, parameters: SlidersHorizontal, flow: Wind, fire: Flame, analysis: Gauge }
const statusIcons = { complete: Check, update: RefreshCw, stale: RefreshCw, conflict: TriangleAlert, waiting: CircleDashed, review: CircleHelp }
const attentionLabels = { conflict: 'Conflict', stale: 'Changed inputs', update: 'Update needed' }
const worldSize = ref({ width: 1000, height: 840 })
const cards = new Map(), ports = new Map()
let sizeObserver
const systems = reactive(projectSchematicSystems(props.workflow, props.evidence, props.details, props.fileNodes, props.editState, planState.value))
const canvasSystems = computed(() => schematicCanvasSystems(systems, parametersPlaced.value).filter(s=>!customSystems.state.document.hidden_systems.includes(s.id)))
const removedSystems=computed(()=>[
  ...systems.filter(s=>!s.custom && customSystems.state.document.hidden_systems.includes(s.id)).map(s=>({id:s.id,label:s.label,builtin:true})),
  ...customSystems.state.document.instances.filter(i=>i.archived).map(i=>({id:i.id,label:i.title,builtin:false})),
])
const paletteGroups = computed(() => schematicPaletteGroups.map(group => ({
  ...group, systems: systems.filter(system => system.paletteGroup === group.id && (group.id !== 'solvers' || system.custom)
    && system.kind !== 'coupling-participant'
    && !['workbench.external-cad', 'workbench.turbomachinery', 'workbench.solver-plan', 'workbench.parameter-study', 'workbench.freecad', 'workbench.fluent-meshing'].includes(system.type_id)),
})).filter(group => group.id==='solvers' || group.systems.length))
const systemMap = reactive(Object.fromEntries(systems.map(system => [system.id, system])))
const extraPorts=computed(()=>systems.filter(s=>s.custom).flatMap(s=>s.ports))
const defaultPositions = schematicPositions
const positions = ref(structuredClone(defaultPositions))
const collapsed = ref({})
const connections = ref([])
watch(() => [props.workflow, props.evidence, props.details, props.fileNodes, props.editState, planState.value,customSystems.state.document,customSystems.state.artifactStates,customSystems.dirty.value,solverSystems.systems.value,studyStates.states.value,customSystems.state.surfaceLoads], () => {
  const rows=[...projectSchematicSystems(props.workflow, props.evidence, props.details, props.fileNodes, props.editState, planState.value),...customSchematicSystems(customSystems.state.document,customSystems.state.artifactStates,customSystems.dirty.value,solverSystems.systems.value,studyStates.states.value,customSystems.state.surfaceLoads)]
  for(const [index,system] of rows.entries())if(!positions.value[system.id])positions.value[system.id]=customSystems.state.document.positions[system.id] || [20+(index%3)*28,Math.min(80,10+Math.floor(index/3)*22)]
  for(const id of Object.keys(systemMap))if(!rows.some(s=>s.id===id))delete systemMap[id]
  for(const system of rows){if(systemMap[system.id])Object.assign(systemMap[system.id],system);else systemMap[system.id]=system}
  if(systems.map(s=>s.id).join(',')!==rows.map(s=>s.id).join(','))systems.splice(0,systems.length,...rows.map(s=>systemMap[s.id]))
  void nextTick(() => { renderTick.value++ })
}, { deep: true })
watch(storageKey, () => { dragging.value = null; panState.value = null; paletteDrag.value = null; placementError.value = ''; parametersPlaced.value = false; solverEditor.value.open=false; studyEditor.value=''; cadEditor.value=''; inspectedLoad.value=null; if(projectMenu.value)projectMenu.value.open=false }, { flush: 'sync' })
watch([storageKey, () => customSystems.state.ready, ()=>canvasSystems.value.map(system => system.id).join(',')], () => {
  cancelConnection(true);systemMenu.value=null; loadState(); selectedConnectionId.value = null; selectedSystemId.value = ''
}, { flush: 'post' })
watch(positions, () => { renderTick.value++ }, { deep: true, flush: 'post' })

const selectedSystem = computed(() => systemMap[selectedSystemId.value] || canvasSystems.value[0] || null)
const previewPath = computed(() => {
  renderTick.value
  const current = activeConnection.value
  if (!current?.pointer || !world.value) return ''
  const start = portAnchor(current.mode === 'reconnect-source' ? current.target : current.source)
  if (!start) return ''
  const a = start
  const b = current.pointer
  const bend = Math.max(34, Math.abs(b.x - a.x) * .32)
  return current.mode === 'reconnect-source'
    ? `M ${b.x} ${b.y} C ${b.x + bend} ${b.y}, ${a.x - bend} ${a.y}, ${a.x} ${a.y}`
    : `M ${a.x} ${a.y} C ${a.x + bend} ${a.y}, ${b.x - bend} ${b.y}, ${b.x} ${b.y}`
})

function saveState(editLayout = false) {
  if (editLayout) {
    customSystems.layout(positions.value, connections.value.map(({source,target}) => ({source,target})),
      canvasSystems.value.map(system => system.id))
  }
  try {
    // Changed layouts are recovered per tab by useCustomSystems. Shared view preferences
    // must never leak a pending layout into another tab or override server positions.
    const view = {worldSize:worldSize.value, collapsed:collapsed.value, zoom:zoom.value, panX:panX.value, panY:panY.value,
      visibleSystems:canvasSystems.value.map(system => system.id), connectionCount:connections.value.length}
    if (!customSystems.dirty.value && !Object.keys(customSystems.state.document.positions).some(id => Object.hasOwn(schematicPositions, id))) {
      Object.assign(view, {parametersPlaced:parametersPlaced.value,
        positions:positions.value, connections:connections.value})
    }
    localStorage.setItem(storageKey.value, JSON.stringify(view))
  } catch {}
}

function loadState() {
  if (props.workflow.geometry?.case_path && !customSystems.state.ready) return
  let saved
  try { saved = JSON.parse(localStorage.getItem(storageKey.value) || 'null') } catch {}
  if (Number.isFinite(saved?.worldSize?.width) && Number.isFinite(saved?.worldSize?.height)) {
    worldSize.value = { width: Math.max(900,saved.worldSize.width), height: Math.max(840,saved.worldSize.height) }
  }
  const project = props.workflow.projectDescription
  const document = customSystems.state.document
  // Earlier Systems documents only stored custom positions. A built-in position marks
  // a complete saved layout, including an intentionally empty list of connections.
  const members = Object.keys(document.positions)
  const hasLayout = members.some(id => Object.hasOwn(schematicPositions, id))
  parametersPlaced.value = hasLayout ? members.includes('parameters') : saved?.parametersPlaced === true
  const base = { ...(project?.status === 'available' ? project.layout : {}), ...saved }
  const links = hasLayout ? document.links : [...document.links,
    ...(base.connections || []).filter(link => !link.source.includes(':') && !link.target.includes(':'))]
  const layout = restoreSchematicLayout({
    ...base, positions:{ ...base.positions, ...document.positions },
    ...(hasLayout ? {visibleSystems:members} : {}),
    ...(hasLayout || Array.isArray(base.connections) || links.length ? {connections:links} : {}),
  }, activeSchematicAnalysis(props.workflow), canvasSystems.value.map(system => system.id), extraPorts.value)
  positions.value = layout.positions
  collapsed.value = layout.collapsed
  connections.value = layout.connections
  zoom.value = layout.zoom
  panX.value = layout.panX
  panY.value = layout.panY
  renderTick.value++
  if (!saved && !members.length && project?.status !== 'available' && !customSystems.state.surfaceLoads) void autoLayout(false)
  else if (!saved) void nextTick(fitView)
  else if ((saved.connectionCount ?? saved.connections?.length) !== layout.connections.length
    || saved.visibleSystems?.join(',') !== canvasSystems.value.map(system => system.id).join(',')) void nextTick(fitView)
}

function selectSystem(id) {
  if (systemMap[id]) selectedSystemId.value = id
}

function openWorkspace(id = selectedSystemId.value, cell = '') {
  if (!systemMap[id]) return
  selectSystem(id)
  const participant = systemMap[id].kind === 'coupling-participant' && systemMap[id].participant
  if (participant) {
    if (surfaceLoadConnection.value && ['Plan', 'Solution'].includes(cell)) {
      inspectConnection(surfaceLoadConnection.value, cell === 'Plan' ? 'setup' : 'comparison')
      return
    }
    emit('open-workspace', { id: 'foam-generic', bound: true, targetCasePath: participant.case_path,
      cell: ['Geometry', 'Mesh', 'Setup'].includes(cell) ? cell : 'Results view' })
    return
  }
  if (systemMap[id].launchFreeCad && (!cell || cell === 'Edit model')) {
    cadEditor.value = id
    return
  }
  if(systemMap[id].type_id===studyType){studyTab.value=cell==='Baseline'?'definition':cell==='Comparison'?'compare':'points';studyEditor.value=id;return}
  if(systemMap[id].type_id==='workbench.solver-plan'){
    const observed=solverSystems.systems.value[id],workspace=solverWorkspace(observed,cell)
    if(!workspace)return editSolver(id,cell || 'Setup')
    if(cell==='Plan'){window.open(planUrl(workspace.targetCasePath),'_blank','noopener');return}
    const binding = customSystems.state.document.solver_bindings[id]
    const completeUse = cell === 'Setup' && binding ? solverPalette.value?.solverUseCompletion(observed.application, binding) : undefined
    emit('open-workspace', workspace, completeUse)
    return
  }
  if(systemMap[id].custom){emit('open-workspace',{id:'custom-system',instanceId:id,label:systemMap[id].label,bound:true,cell});return}
  if (id === 'simulation-plan' || cell === 'Plan') {
    const path = props.workflow.geometry?.case_path
    if (path) window.open(planUrl(path), '_blank', 'noopener')
    else emit('open-templates')
    return
  }
  const system = systemMap[id]
  if (system.bound && system.kind === 'analysis' && cell === 'Setup') {
    const completeUse = solverPalette.value?.solverUseCompletion(props.workflow.solverConfig?.application)
    emit('open-workspace', { ...system, cell }, completeUse)
  } else {
    emit('open-workspace', { ...system, cell })
  }
}

function setCardRef(id, element) {
  const previous = cards.get(id)
  if (previous === element) return
  if (previous) sizeObserver?.unobserve(previous)
  if (element) { cards.set(id, element); sizeObserver?.observe(element) }
  else cards.delete(id)
}
function setPortRef(id, element) {
  if (element) ports.set(id, element)
  else ports.delete(id)
}
function portsForCell(system, label) { return system.ports.filter(port => port.row === label) }

function canvasPoint(clientX, clientY) {
  const rect = canvas.value?.getBoundingClientRect()
  if (!rect) return { x: 0, y: 0 }
  return { x: (clientX - rect.left - panX.value) / zoom.value, y: (clientY - rect.top - panY.value) / zoom.value }
}

function startNodeDrag(event, id) {
  if (!customSystems.state.ready || event.button !== 0 || event.target.closest('.port,button')) return
  event.stopPropagation()
  dragging.value = { id, start: canvasPoint(event.clientX, event.clientY), position: [...positions.value[id]] }
  event.currentTarget.setPointerCapture?.(event.pointerId)
}

function moveNodeDrag(event) {
  if (!dragging.value) return
  const point = canvasPoint(event.clientX, event.clientY)
  const card = cards.get(dragging.value.id)
  if (!card || !world.value) return
  const width = worldSize.value.width, height = worldSize.value.height
  const rawX = dragging.value.position[0] / 100 * width + point.x - dragging.value.start.x
  const rawY = dragging.value.position[1] / 100 * height + point.y - dragging.value.start.y
  const x = Math.max(card.offsetWidth / 2 + 12, Math.min(width - card.offsetWidth / 2 - 12, rawX)) / width * 100
  const y = Math.max(12, Math.min(height - card.offsetHeight - 24, rawY)) / height * 100
  positions.value[dragging.value.id] = [Number(x.toFixed(2)), Number(y.toFixed(2))]
  renderTick.value++
}

function endNodeDrag(event) {
  if (!dragging.value) return
  event.currentTarget.releasePointerCapture?.(event.pointerId)
  const moved = positions.value[dragging.value.id]?.some((n, i) => n !== dragging.value.position[i])
  dragging.value = null
  if (moved) saveState(true)
}

function startPan(event) {
  if (event.button !== 0 || event.target.closest('.system-card,.connection-path,.zoom-controls')) return
  panState.value = { startX: event.clientX, startY: event.clientY, panX: panX.value, panY: panY.value }
  canvas.value?.setPointerCapture?.(event.pointerId)
}

function movePan(event) {
  if (!panState.value) return
  panX.value = panState.value.panX + event.clientX - panState.value.startX
  panY.value = panState.value.panY + event.clientY - panState.value.startY
  renderTick.value++
}

function endPan(event) {
  if (!panState.value) return
  canvas.value?.releasePointerCapture?.(event.pointerId)
  panState.value = null
  saveState()
}

function setZoom(next, clientX = null, clientY = null) {
  const rect = canvas.value?.getBoundingClientRect()
  if (!rect) return
  const anchorX = clientX ?? rect.left + rect.width / 2
  const anchorY = clientY ?? rect.top + rect.height / 2
  const before = canvasPoint(anchorX, anchorY)
  zoom.value = Math.max(.4, Math.min(1.65, next))
  panX.value = anchorX - rect.left - before.x * zoom.value
  panY.value = anchorY - rect.top - before.y * zoom.value
  renderTick.value++
  saveState()
}

function portAnchor(id) {
  const port = ports.get(id)
  const worldRect = world.value?.getBoundingClientRect()
  if (!port || !worldRect?.width || !worldRect.height) return null
  const rect = port.getBoundingClientRect()
  // Reactive zoom can be newer than the DOM transform during this render.
  const scaleX = worldRect.width / world.value.offsetWidth
  const scaleY = worldRect.height / world.value.offsetHeight
  return { x: (rect.left + rect.width / 2 - worldRect.left) / scaleX, y: (rect.top + rect.height / 2 - worldRect.top) / scaleY }
}

const surfaceLoadConnection = computed(() => {
  const evidence = customSystems.state.surfaceLoads
  if (!evidence) return null
  return connections.value.find(link => link.source === evidence.source.port && link.target === evidence.target.port)
})
const surfaceLoadStatus = computed(() => {
  const evidence = customSystems.state.surfaceLoads
  if (evidence?.unverified) return 'surfaceLoadUnverified'
  if (evidence?.source.input_current === false || evidence?.target.input_current === false) return 'surfaceLoadOutdated'
  return ''
})
function refreshSurfaceLoadStatus() {
  if (props.active && !document.hidden) void customSystems.refreshSurfaceLoads()
}
watch([() => props.evidence?.revision, () => props.active], refreshSurfaceLoadStatus)
const surfaceLoadLabelPosition = computed(() => {
  renderTick.value
  const link = surfaceLoadConnection.value
  if (!link) return null
  const start = portAnchor(link.source)
  const end = portAnchor(link.target)
  if (!start || !end) return null
  return { left: `${(start.x + end.x) / 2}px`, top: `${(start.y + end.y) / 2}px` }
})
function inspectConnection(link, view = 'history') {
  selectedConnectionId.value = link.id
  if (link.id === surfaceLoadConnection.value?.id) {
    inspectedLoadView.value = view
    inspectedLoad.value = link
  }
}

function pathFor(link) {
  renderTick.value
  const start = portAnchor(link.source)
  const end = portAnchor(link.target)
  if (!start || !end || !world.value) return ''
  const x1 = start.x, y1 = start.y, x2 = end.x, y2 = end.y
  const bend = Math.max(34, Math.abs(x2 - x1) * .32)
  return `M ${x1} ${y1} C ${x1 + bend} ${y1}, ${x2 - bend} ${y2}, ${x2} ${y2}`
}

const invalidConnection = ref(false)
let connectionNoticeTimer
function clearConnectionNotice() {
  clearTimeout(connectionNoticeTimer)
  invalidConnection.value = false
}

function beginConnection(event, port) {
  if (!customSystems.state.ready) return
  clearConnectionNotice()
  event.preventDefault(); event.stopPropagation()
  const portId = port.id
  const kind = port.kind
  const existing = event.shiftKey ? null : (kind === 'out'
    ? connections.value.find(link => link.source === portId)
    : connections.value.find(link => link.target === portId))
  if (kind !== 'out' && !existing) return
  activeConnection.value = existing
    ? { mode: kind === 'out' ? 'reconnect-target' : 'reconnect-source', source: existing.source, target: existing.target, reconnectId: existing.id, pointer: null }
    : { mode: 'create', source: portId, target: null, reconnectId: null, pointer: null }
  port.active = true
  renderTick.value++
}

function updateConnectionPreview(event) {
  if (!activeConnection.value) return
  activeConnection.value.pointer = canvasPoint(event.clientX, event.clientY)
  renderTick.value++
}

function completeConnection(event, port) {
  if (!activeConnection.value) return
  event.preventDefault(); event.stopPropagation()
  const current = activeConnection.value
  const source = current.mode === 'reconnect-source' ? port.id : current.source
  const target = current.mode === 'create' || current.mode === 'reconnect-target' ? port.id : current.target
  if (!schematicConnectionValid({ source, target },extraPorts.value) || port.kind !== (current.mode === 'reconnect-source' ? 'out' : 'in')) {
    cancelConnection()
    invalidConnection.value = true
    connectionNoticeTimer = setTimeout(clearConnectionNotice, 4000)
    return
  }
  const duplicate = connections.value.find(link => link.source === source && link.target === target && link.id !== current.reconnectId)
  if (duplicate) { selectedConnectionId.value = duplicate.id; return cancelConnection() }
  const id = current.reconnectId || `${source}-${target}-${Date.now()}`
  connections.value = connections.value.filter(link => link.id !== current.reconnectId && link.target !== target)
  connections.value.push({ id, source, target })
  selectedConnectionId.value = id
  cancelConnection(false)
  saveState(true)
}

function cancelConnection(clear = false) {
  activeConnection.value = null
  if (clear) {
    clearConnectionNotice()
    selectedConnectionId.value = null
  }
  renderTick.value++
}

function onPointerUp(event) {
  if (!activeConnection.value) return
  const element = document.elementFromPoint(event.clientX, event.clientY)
  const portEl = element?.closest?.('[data-port-id]')
  const port = systems.flatMap(system => system.ports).find(item => item.id === portEl?.dataset.portId)
  if (port) completeConnection(event, port)
  else cancelConnection()
}

function deleteSelectedConnection() {
  if (!customSystems.state.ready || !selectedConnectionId.value) return
  connections.value = connections.value.filter(link => link.id !== selectedConnectionId.value)
  selectedConnectionId.value = null
  saveState(true)
}

async function toggleCollapsed(id) {
  collapsed.value[id] = !collapsed.value[id]
  saveState()
  await nextTick()
  renderTick.value++
}

async function autoLayout(edited = true) {
  const key = storageKey.value
  await nextTick()
  if (storageKey.value !== key) return
  resizeWorld()
  worldSize.value.height=Math.max(worldSize.value.height,Math.ceil(canvasSystems.value.length/3)*250)
  const { width, height } = worldSize.value
  const cardWidth = cards.get('geometry')?.offsetWidth || 228
  const x = [cardWidth / 2 + 28, width / 2, width - cardWidth / 2 - 28]
  const point = (column, y) => [x[column] / width * 100, y / height * 100]
  const geometryY = 24 + (cards.get('simulation-plan')?.offsetHeight || 100) + 32
  positions.value = { ...defaultPositions, 'simulation-plan': point(0, 24), geometry: point(0, geometryY), report: point(2, 24),
    parameters: point(0, geometryY + (cards.get('geometry')?.offsetHeight || 100) + 32) }
  let y = 24
  for (const { id } of canvasSystems.value.filter(system => system.kind === 'analysis')) {
    positions.value[id] = point(1, y)
    y += (cards.get(id)?.offsetHeight || 240) + 24
  }
  let customY=Math.max(geometryY+220,y+40)
  for(const [index,system] of canvasSystems.value.filter(s=>s.custom).entries()){
    positions.value[system.id]=point(index%3,Math.min(height-180,customY+Math.floor(index/3)*210))
  }
  await nextTick()
  if (storageKey.value !== key) return
  if (edited) saveState(true)
  fitView()
}

function fitView() {
  const elements = [...cards.entries()]
  if (!elements.length || !canvas.value) return
  const { width, height } = worldSize.value
  const left = Math.min(...elements.map(([id, el]) => positions.value[id][0] / 100 * width - el.offsetWidth / 2))
  const right = Math.max(...elements.map(([id, el]) => positions.value[id][0] / 100 * width + el.offsetWidth / 2))
  const top = Math.min(...elements.map(([id]) => positions.value[id][1] / 100 * height))
  const bottom = Math.max(...elements.map(([id, el]) => positions.value[id][1] / 100 * height + el.offsetHeight))
  zoom.value = Math.max(.4, Math.min(1, (canvas.value.clientWidth - 40) / (right - left), (canvas.value.clientHeight - 56) / (bottom - top)))
  panX.value = (canvas.value.clientWidth - (right - left) * zoom.value) / 2 - left * zoom.value
  panY.value = 24 - top * zoom.value
  renderTick.value++
  saveState()
}
function resizeWorld() {
  if (!canvas.value) return
  worldSize.value = { width: Math.max(900, canvas.value.clientWidth), height: Math.max(worldSize.value.height,840, canvas.value.clientHeight) }
  void nextTick(() => { renderTick.value++ })
}

function onWheel(event) {
  event.preventDefault()
  setZoom(zoom.value + (event.deltaY < 0 ? .1 : -.1), event.clientX, event.clientY)
}

function keydown(event) {
  if (planning.value || !props.active || document.querySelector('dialog[open]')) return
  if ((event.key === 'Delete' || event.key === 'Backspace') && !event.target.matches('input,textarea,select,[contenteditable="true"]')) {
    if(selectedConnectionId.value){event.preventDefault();deleteSelectedConnection()}
    else if(selectedSystemId.value && !removalBlocked.value && !customSystems.state.document.hidden_systems.includes(selectedSystemId.value)){event.preventDefault();void removeSystem(selectedSystemId.value)}
  }
  if (event.key === 'Escape'){cancelConnection(true);systemMenu.value=null}
}

const resizeHandler = () => resizeWorld()
onMounted(async () => {
  resizeWorld()
  loadState()
  await nextTick()
  sizeObserver = new ResizeObserver(() => { resizeWorld() })
  sizeObserver.observe(canvas.value)
  for (const element of cards.values()) sizeObserver.observe(element)
  window.addEventListener('pointermove', updateConnectionPreview)
  window.addEventListener('pointerup', onPointerUp)
  window.addEventListener('keydown', keydown)
  window.addEventListener('pointerdown',dismissSystemMenu)
  window.addEventListener('resize', resizeHandler)
  window.addEventListener('focus', refreshSurfaceLoadStatus)
  document.addEventListener('visibilitychange', refreshSurfaceLoadStatus)
})
onUnmounted(() => {
  saveGeneration++
  clearConnectionNotice()
  sizeObserver?.disconnect()
  window.removeEventListener('pointermove', updateConnectionPreview)
  window.removeEventListener('pointerup', onPointerUp)
  window.removeEventListener('keydown', keydown)
  window.removeEventListener('pointerdown',dismissSystemMenu)
  window.removeEventListener('resize', resizeHandler)
  window.removeEventListener('focus', refreshSurfaceLoadStatus)
  document.removeEventListener('visibilitychange', refreshSurfaceLoadStatus)
})
</script>

<template>
  <div class="schematic-window" :class="{ 'first-project-view': !workflow.geometry?.case_path && !canvasSystems.length }">
    <header class="schematic-topbar" v-show="!planning">
      <div class="schematic-brand"><span class="brand-logo"><Box :size="24" /></span><span><strong>OpenFOAM Workbench</strong><small>{{uiText('project.title')}} · v{{ frontendVersion }}</small></span></div>
      <div class="schematic-meta">
        <LanguageSelector />
        <button type="button" class="toolbar-button" data-testid="project-plan-entry" @click="openGuidedPlan"><Pencil :size="16"/>{{tr('Plan & tutorials','规划与教程')}}</button>
        <button type="button" class="toolbar-button solver-catalog-shortcut" :title="uiText('project.solverCatalogTitle')" :aria-label="uiText('project.solverCatalogTitle')" @click="solverPalette?.openBrowser()"><Gauge :size="16" /><span>{{ uiText('project.solverCatalogTitle') }}</span></button>
        <CaseSaveControl :state="projectSaveState" @save="saveProject" @review="emit('review-save')" />
        <button type="button" :aria-label="uiText('project.templates')" class="toolbar-button primary" @click="emit('open-templates')"><BookOpen :size="16" />{{ uiText('project.templates') }}</button>
        <button type="button" :aria-label="uiText('project.loadCase')" data-testid="home-load-case" class="toolbar-button" @click="emit('load-case')"><FolderOpen :size="16" />{{ uiText('project.loadCase') }}</button>
        <button type="button" class="toolbar-button generator-mobile-entry" :title="uiText('project.turboLauncher')" :aria-label="uiText('project.turboLauncher')" @click="turbomachineryLauncher.open()"><Settings2 :size="16" /><span>{{ uiText('project.turboLauncher') }}</span></button>
        <button type="button" class="toolbar-button external-cad-mobile-entry" :title="uiText('project.externalCad')" :aria-label="uiText('project.externalCad')" :disabled="Boolean(workflow.geometry) && !canAddFromPalette" @click="addExternalCad()"><Box :size="16" /><span>{{ uiText('project.externalCad') }}</span></button>
        <button type="button" class="toolbar-button study-mobile-entry" :disabled="!canAddFromPalette" @click="addStudy()"><SlidersHorizontal :size="16" />{{ uiText('project.studyTitle') }}</button>
        <button type="button" class="toolbar-button new-system-mobile-entry" @click="addingSystem=true"><Plus :size="15" />{{ uiText('project.newSystem') }}</button>
      </div>
    </header>
    <p v-if="studyStates.error.value" role="status" class="text-xs text-amber-800 p-2">{{ uiText('project.studyObservationUnavailable') }} {{ studyStates.error.value }}</p>
    <p v-if="partialSave" data-testid="project-partial-save" role="alert" class="text-xs text-amber-800">{{ uiText('project.partialProjectSave') }}</p>
    <p v-if="customSystems.state.error" role="alert" class="text-xs text-rose-800">{{customSystems.state.error}}</p>
    <div v-if="customSystems.state.conflict" class="text-xs text-rose-800">{{ uiText('project.retainedDraft') }}<button class="toolbar-button" type="button" @click="customSystems.exportDraft()">{{ uiText('common.exportDraft') }}</button><button class="toolbar-button" type="button" @click="customSystems.load(true)">{{ uiText('project.replaceSystems') }}</button></div>
    <ProjectPlanner v-if="planning" :key="workflow.geometry?.case_path||'unbound'" :path="workflow.geometry?.case_path||''" :workflow="workflow"
      :initial-gallery="planGallery" :blocked="Boolean(editState.dirty||editState.conflict||saveControlState.busy||customSystems.dirty.value)"
      @load="closePlan();emit('load-case')" @close="closePlan" @changed="emit('environment-saved',workflow.geometry?.case_path)"
      @environment="closePlan();nextTick(()=>deploymentPanel?.open('runtime'))"/>
    <main class="schematic-layout" v-show="!planning">
      <aside class="schematic-pane palette-pane">
        <nav :aria-label="uiText('project.projectSystems')">
          <section v-for="group in paletteGroups" :key="group.id" class="palette-group" :class="{ 'palette-group--solvers': group.id === 'solvers' }" :aria-labelledby="`palette-group-${group.id}`">
            <h2 :id="`palette-group-${group.id}`" class="palette-group-title">{{ labelById('project', 'group_' + group.id, group.label) }}</h2>
            <RuntimeSolverPalette v-if="group.id==='solvers'" :ref="setSolverPalette" :case-path="workflow.geometry?.case_path || ''" :application="workflow.solverConfig?.application || ''" :refresh-key="environmentGeneration" :observed-revision="observedEnvironmentRevision" :can-place="canAddFromPalette"
              @open-current="openCurrentSolver" @choose-case="emit('load-case')" @open-templates="emit('open-templates')" @open-environment="deploymentPanel?.open('runtime')"
              @place-solver="placeSolver" @drag-solver="(event, item) => startPaletteDrag(event, 'solver', item)"
              @drag-current="startPaletteDrag($event, 'system', activeSchematicAnalysis(workflow))" @end-drag="paletteDrag = null" />
            <button v-if="group.id==='solvers' && workflow.geometry && !workflow.solverConfig?.application"
              type="button" class="toolbar-button" data-testid="solver-profile-trigger" @click="emit('configure-solver')">{{ uiText('project.configureProjectSolver') }}</button>
            <div v-if="group.systems.length" class="palette-list">
              <button v-for="system in group.systems" :key="system.id" class="palette-item" :aria-pressed="system.id === selectedSystemId" :title="system.bound ? uiText('project.dragSystemHint') : 'Double-click to choose a template'"
                :draggable="system.bound" @dragstart="startPaletteDrag($event, 'system', system.id)" @dragend="paletteDrag = null"
                @click="selectSystem(system.id)" @dblclick="openWorkspace(system.id)" @contextmenu.prevent.stop="openSystemMenu($event,system.id)" @keydown="systemMenuKey($event,system.id)">
                <span :class="['glyph', system.accent]"><component :is="icons[system.icon]" :size="22" /></span><span>{{ system.custom ? system.label : labelById('project', 'system_' + system.id, system.label) }}</span>
              </button>
              <button v-if="group.id==='planning'" type="button" class="palette-item" data-testid="parameter-study-palette" :disabled="!canAddFromPalette" draggable="true" @dragstart="startPaletteDrag($event,'parameter-study')" @dragend="paletteDrag=null" @click="addStudy()"><span class="glyph indigo"><Settings2 :size="22" /></span><span>{{ uiText('project.studyTitle') }}</span></button>
              <button v-if="group.id==='geometry'" type="button" class="palette-item" data-testid="turbomachinery-palette-entry" draggable="true"
                @dragstart="startPaletteDrag($event, 'turbomachinery')" @dragend="paletteDrag = null" @click="turbomachineryLauncher.open()"><span class="glyph violet"><Settings2 :size="22" /></span><span>{{ uiText('project.turboLauncher') }}</span></button>
              <button v-if="group.id==='geometry'" type="button" class="palette-item" :disabled="Boolean(workflow.geometry) && !canAddFromPalette" draggable="true"
                @dragstart="startPaletteDrag($event, 'external-cad')" @dragend="paletteDrag = null" @click="addExternalCad()"><span class="glyph violet"><Box :size="22" /></span><span>{{ uiText('project.externalCad') }}</span></button>
            </div>
          </section>
          <section v-if="externalProfiles.length" class="palette-group" aria-labelledby="registered-tools-title">
            <h2 id="registered-tools-title" class="palette-group-title">{{ uiText('project.externalToolsTitle') }}</h2>
            <div class="palette-list">
              <button v-for="profile in externalProfiles" :key="profile.id" type="button" class="palette-item"
                :data-external-tool="profile.product" :disabled="!canAddFromPalette" :title="profile.host" draggable="true"
                @dragstart="startPaletteDrag($event, 'registered-tool', profile.id)" @dragend="paletteDrag = null"
                @click="addRegisteredTool(profile.id)">
                <span class="glyph violet">
                  <img v-if="profile.product === 'freecad'" :src="cadDocumentIcon" width="22" height="22" alt="">
                  <Grid3X3 v-else :size="22" />
                </span>
                <span>{{ profile.name }}</span>
              </button>
            </div>
          </section>
        </nav>
        <button type="button" class="toolbar-button new-system" :aria-label="uiText('project.newSystem')" @click="addingSystem=true"><Plus :size="15" />{{ uiText('project.newSystem') }}<span v-if="customSystems.dirty.value" aria-hidden="true">•</span></button>
      </aside>
      <section class="canvas-panel">
        <div class="canvas-toolbar">
          <div class="project-heading">
            <span class="kicker">{{ uiText('project.schematicHeading') }}</span>
            <details v-if="workflow.geometry?.case_path" ref="projectMenu" class="project-menu" @keydown.esc="projectMenu.open=false">
              <summary class="project-pill" :title="workflow.geometry.case_path">{{ workflow.caseName }}<ChevronDown :size="13" /></summary>
              <div class="project-menu-items"><button type="button" @click="projectMenu.open=false;emit('open-editor')"><ExternalLink :size="14" />{{ uiText('project.openSidebarEditor') }}</button>
                <button type="button" @click="projectMenu.open=false;emit('open-case-identity')"><FileText :size="14" />{{ uiText('project.caseIdentity') }}</button></div>
            </details>
          </div>
          <div class="toolbar-actions">
            <button v-if="customSystems.state.undoRemoval" type="button" class="toolbar-button" :disabled="!customSystems.canUndoRemove.value" @click="customSystems.undoRemove()">{{ uiText('project.undoDelete') }}</button>
            <details v-if="removedSystems.length" class="removed-systems" data-testid="removed-systems"><summary class="toolbar-button">Removed systems ({{removedSystems.length}})</summary><div class="removed-list"><button v-for="system in removedSystems" :key="system.id" type="button" :disabled="removalBlocked" :title="removalHint" @click="restoreSystem(system.id,system.builtin)">Restore {{system.label}}</button><p>{{ uiText('project.retainedFiles') }}</p></div></details>
            <button class="toolbar-button icon-button" :disabled="!selectedConnectionId" :aria-label="uiText('project.deleteConnection')" :title="uiText('project.deleteSelectedConnection')" @click="deleteSelectedConnection"><Trash2 :size="16" /></button>
            <button class="toolbar-button icon-button" :disabled="!workflow.geometry?.case_path" :aria-label="uiText('project.editGeometrySource')" :title="uiText('project.editGeometrySource')" @click="emit('edit-geometry-source')"><Box :size="16" /></button>
            <button class="toolbar-button" :disabled="!canvasSystems.length || !customSystems.state.ready" @click="autoLayout()"><LayoutGrid :size="15" />{{ uiText('project.layout') }}</button>
            <button class="toolbar-button" :disabled="!canvasSystems.length" @click="fitView()"><Maximize2 :size="15" />{{ uiText('project.fit') }}</button>
          </div>
        </div>
        <p v-if="placementError" role="alert" class="px-4 py-2 text-rose-800">{{ placementError }}</p>
        <ProjectDeployment ref="deploymentPanel" :case-path="workflow.geometry?.case_path || ''"
          :evidence="evidence" :create-request="createReviewRequest"
          :observed-revision="observedEnvironmentRevision" @external-profiles="externalProfiles = $event" @environment-saved="environmentSaved" @open-servers="emit('open-servers')" />
        <div ref="canvas" class="schematic-canvas" @dragover="acceptPaletteDrag" @drop="dropPaletteItem" @pointerdown="startPan" @pointermove="movePan" @pointerup="endPan" @pointercancel="endPan" @wheel="onWheel">
          <p v-if="invalidConnection" class="connection-notice" role="status">{{ uiText('project.invalidConnection') }}</p>
          <div ref="world" class="canvas-world" :style="{ width: `${worldSize.width}px`, height: `${worldSize.height}px`, transform: `translate(${panX}px, ${panY}px) scale(${zoom})` }">
            <svg class="links" :viewBox="`0 0 ${worldSize.width} ${worldSize.height}`" aria-hidden="true">
              <defs><marker id="schematic-arrow" markerWidth="8" markerHeight="8" refX="8" refY="4" markerUnits="userSpaceOnUse" orient="auto"><path d="M0,0 L8,4 L0,8 z" fill="#64748b" /></marker></defs>
              <path v-for="link in connections" :key="link.id" class="connection-path" :class="{ selected: link.id === selectedConnectionId }" :data-source="link.source" :data-target="link.target" :d="pathFor(link)" marker-end="url(#schematic-arrow)" @pointerdown.stop @click.stop="inspectConnection(link)" />
              <path v-if="previewPath" class="connection-preview" :d="previewPath" marker-end="url(#schematic-arrow)" />
            </svg>
            <button v-if="surfaceLoadLabelPosition" type="button" class="surface-load-link" :class="{ outdated: surfaceLoadStatus }" :style="surfaceLoadLabelPosition"
              @pointerdown.stop @click.stop="inspectConnection(surfaceLoadConnection)">{{ uiText('project.surfaceLoads') }}<template v-if="surfaceLoadStatus"> · {{ uiText('project.' + surfaceLoadStatus) }}</template></button>
            <article v-for="system in canvasSystems" :key="system.id" :ref="element => setCardRef(system.id, element)" class="system-card" :data-system="system.id" :data-bound="system.bound" :data-attention="system.attention?.key" :class="[`node-${system.accent}`, { selected: system.id === selectedSystemId, dragging: dragging?.id === system.id, collapsed: collapsed[system.id] }]"
              :style="{ left: `${positions[system.id][0]}%`, top: `${positions[system.id][1]}%` }" tabindex="0" @click="selectSystem(system.id)" @dblclick="openWorkspace(system.id)" @contextmenu.prevent.stop="openSystemMenu($event,system.id)" @keydown="systemMenuKey($event,system.id)" @pointerdown="startNodeDrag($event, system.id)" @pointermove="moveNodeDrag" @pointerup="endNodeDrag" @pointercancel="endNodeDrag">
              <header class="system-header">
                <span :class="['system-icon', system.accent]"><img v-if="system.freeCad" :src="cadDocumentIcon" width="22" height="22" alt="FreeCAD" :title="system.cadHost || 'FreeCAD'"><component :is="icons[system.icon]" v-else :size="22" /></span>
                <h2>{{ system.custom ? system.label : labelById('project', 'system_' + system.id, system.label) }}</h2>
                <button v-if="system.id === 'simulation-plan'" type="button" class="collapse-toggle" :aria-label="uiText('project.editSimulationPlan')" :title="uiText('project.editPlan')" @pointerdown.stop @dblclick.stop @click.stop="planEditing = true"><Pencil :size="14" /></button>
                <span v-if="system.attention" role="img" class="cell-state system-attention" :class="`state-${system.attention.key}`" :aria-label="system.attention.label" :title="system.attention.label"><component :is="statusIcons[system.attention.key]" :size="14" :stroke-width="2.6" /></span>
                <button type="button" class="delete-system" :aria-label="uiText('common.deleteNamed', {name: system.custom ? system.label : labelById('project', 'system_' + system.id, system.label)})" :title="removalHint" :disabled="removalBlocked" @pointerdown.stop @dblclick.stop @click.stop="removeSystem(system.id)"><Trash2 :size="13"/></button>
                <button type="button" class="collapse-toggle" :aria-label="`${collapsed[system.id] ? 'Expand' : 'Collapse'} ${system.label}`" :aria-expanded="!collapsed[system.id]" @dblclick.stop @click.stop="toggleCollapsed(system.id)"><component :is="collapsed[system.id] ? ChevronDown : ChevronUp" :size="15" /></button>
              </header>
              <div v-if="!collapsed[system.id]" class="cell-list">
                <button v-if="system.id==='simulation-plan'" type="button" class="plan-launch" data-testid="plan-card-start" @pointerdown.stop @dblclick.stop @click.stop="openGuidedPlan"><Pencil :size="16"/>{{tr('Guided plan','分步规划')}}</button>
                <button v-for="row in system.cells" :key="row.label" type="button" class="cell" :data-stage="row.label" :data-state="row.status.key" :aria-label="`${system.custom ? system.label : labelById('project', 'system_' + system.id, system.label)} ${labelById('project', 'cell_' + row.label, row.label)}`" :title="row.label === 'Edit model' ? uiText('project.cadEditHint') : `${row.status.label}. ${system.bound ? 'Open or switch to this workspace tab; unsaved edits stay in their tab.' : 'Choose a matching template.'}`" @pointerdown.stop @dblclick.stop @click.stop="openWorkspace(system.id, row.label)">
                  <span class="cell-icon" :class="`icon-${row.icon}`"><component :is="icons[row.icon]" :size="20" :stroke-width="1.9" /></span><span>{{ labelById('project', 'cell_' + row.label, row.label) }}</span>
                  <span role="img" class="cell-state" :class="`state-${row.status.key}`" :aria-label="row.status.label"><component :is="statusIcons[row.status.key]" :size="15" :stroke-width="2.7" /></span>
                  <span v-for="port in portsForCell(system, row.label)" :key="port.id" :ref="element => setPortRef(port.id, element)" :data-port-id="port.id" :class="['port', `port-${port.kind}`, { active: activeConnection && (activeConnection.source === port.id || activeConnection.target === port.id) }]" :title="`${port.kind === 'out' ? 'Output' : 'Input'} · ${row.label}`" @pointerdown="beginConnection($event, port)" @pointermove="updateConnectionPreview" @pointerup="completeConnection($event, port)" @click.stop.prevent @dblclick.stop />
                </button>
              </div>
              <template v-else>
                <span v-for="(port, index) in system.ports" :key="port.id" :ref="element => setPortRef(port.id, element)" :data-port-id="port.id" :class="['port', `port-${port.kind}`, 'collapsed-port']" :style="{ top: `${18 + index * 9}px` }" :title="port.row" @pointerdown="beginConnection($event, port)" @pointermove="updateConnectionPreview" @pointerup="completeConnection($event, port)" @click.stop.prevent />
              </template>
            </article>
          </div>
          <section v-if="!canvasSystems.length" data-testid="project-empty-state" class="empty-project" @wheel.stop :aria-label="uiText('project.empty')" @pointerdown.stop>
            <FirstProject @plan="openGuidedPlan" v-if="!workflow.geometry?.case_path" @templates="emit('open-templates')" @load="emit('load-case')" />
            <div v-else class="my-auto">
              <Box :size="30" class="mx-auto mb-3 text-slate-400" aria-hidden="true" />
              <h2 class="text-base font-semibold">{{ uiText('project.start') }}</h2>
              <p class="mt-2 mb-4 text-xs text-slate-500">{{ uiText('project.chooseStart') }}</p>
              <div class="flex justify-center gap-2"><button type="button" class="toolbar-button primary" @click="emit('open-templates')">{{ uiText('project.chooseTemplate') }}</button><button type="button" class="toolbar-button" @click="emit('load-case')">{{ uiText('project.openCase') }}</button></div>
            </div>
          </section>
          <div v-if="canvasSystems.length" class="zoom-controls"><button :aria-label="uiText('project.zoomOut')" @click="setZoom(zoom - .1)">−</button><span>{{ Math.round(zoom * 100) }}%</span><button :aria-label="uiText('project.zoomIn')" @click="setZoom(zoom + .1)">＋</button></div>
        </div>
        <footer v-if="canvasSystems.length" class="bottom-bar">
          <span class="state-legend" :title="uiText('project.iconHelp')"><span class="cell-state state-complete"><Check :size="12" /></span>{{ uiText('common.present') }} <span class="cell-state state-update"><RefreshCw :size="12" /></span>{{ uiText('common.update') }} <span class="cell-state state-stale"><RefreshCw :size="12" /></span>{{ uiText('common.changed') }} <span class="cell-state state-conflict"><TriangleAlert :size="12" /></span>{{ uiText('common.conflict') }} <span class="cell-state state-waiting"><CircleDashed :size="12" /></span>{{ uiText('common.pending') }}</span>
          <SectionHelp :label="uiText('project.helpLayoutTitle')" :summary="uiText('project.layoutOnly')" />
        </footer>
      </section>
      <aside class="schematic-pane inspector-pane">
        <div class="kicker">{{ uiText('project.details') }}</div>
        <div v-if="selectedSystem" class="inspector-card">
          <div class="inspector-heading"><span :class="['glyph', selectedSystem.accent]"><img v-if="selectedSystem.freeCad" :src="cadDocumentIcon" width="22" height="22" alt="FreeCAD" :title="selectedSystem.cadHost || 'FreeCAD'"><component :is="icons[selectedSystem.icon]" v-else :size="22" /></span><strong>{{ selectedSystem.custom ? selectedSystem.label : labelById('project', 'system_' + selectedSystem.id, selectedSystem.label) }}</strong><SectionHelp v-if="selectedSystem.summary" :key="selectedSystem.id" :label="selectedSystem.label" :summary="selectedSystem.summary" /></div>
          <div class="inspector-row"><span>{{ uiText('project.case') }}</span><b>{{ selectedSystem.kind === 'coupling-participant' ? selectedSystem.participant.case_path.split('/').at(-1) : workflow.caseName || '—' }}</b></div>
          <div class="inspector-row"><span>{{ uiText('project.revision') }}</span><b>{{ selectedSystem.revision ? String(selectedSystem.revision).slice(0, 12) : '—' }}</b></div>
          <div class="inspector-row"><span>{{ uiText('common.status') }}</span><b :title="selectedSystem.attention?.label">{{ selectedSystem.attention ? attentionLabels[selectedSystem.attention.key] : selectedSystem.status }}</b></div>
          <button type="button" class="open-module" @click="openWorkspace(selectedSystem.id)"><ExternalLink v-if="selectedSystem.bound" :size="16" /><FolderOpen v-else :size="16" />{{ selectedSystem.launchFreeCad ? uiText('project.cell_Edit model') : selectedSystem.bound ? selectedSystem.id === 'simulation-plan' ? 'Open document' : 'Open workspace' : 'Choose template' }}</button>
          <button v-if="selectedSystem.id === 'simulation-plan' && selectedSystem.bound" type="button" class="open-module" @click="planEditing = true">{{ uiText('project.editPlan') }}</button>
          <button v-if="selectedSystem.bound && customSystems.state.document.hidden_systems.includes(selectedSystem.id)" type="button" class="open-module" :disabled="removalBlocked" @click="restoreSystem(selectedSystem.id,true)">{{ uiText('project.restore') }}</button>
          <button v-else-if="selectedSystem.bound" type="button" class="open-module delete-module" :disabled="removalBlocked" :title="removalHint" @click="removeSystem(selectedSystem.id)"><Trash2 :size="14"/>{{ uiText('project.deleteSystem') }}</button>
        </div>
        <p v-else class="mt-3 text-xs text-slate-500">{{ uiText('project.catalogStart') }}</p>
        <section v-if="workflow.projectDescription?.status === 'available'" class="tutorial-guide" data-testid="project-tutorial-guide">
          <div class="flex items-center gap-1"><h2>{{ workflow.projectDescription.title }}</h2><SectionHelp :label="workflow.projectDescription.title" :summary="workflow.projectDescription.summary" :details="[...workflow.projectDescription.steps.map(step=>step.title+': '+step.description),...workflow.projectDescription.assumptions,...workflow.projectDescription.sources]" /></div>
        </section>
        <p v-else-if="workflow.projectDescription?.status === 'invalid'" role="status" class="text-xs text-amber-800">{{ workflow.projectDescription.detail }}</p>
      </aside>
    </main>
    <SimulationPlanEditor :case-path="workflow.geometry?.case_path || ''" :saved="evidence" :create-review-request="createReviewRequest" :open="planEditing" @close="planEditing = false" @state="planState = $event" />
    <EditCadModelDialog v-if="active && cadEditor && systemMap[cadEditor]?.launchFreeCad" :case-path="workflow.geometry?.case_path || ''" :instance-id="cadEditor" @close="cadEditor = ''" @settings="openWorkspace(cadEditor, 'Settings'); cadEditor = ''" />
    <SurfaceLoadDialog v-if="active && inspectedLoad" :case-path="workflow.geometry.case_path" :link="inspectedLoad"
      :initial-view="inspectedLoadView" @close="inspectedLoad = null" />
    <dialog ref="systemDialog" class="system-manager-dialog" :aria-label="uiText('project.newSystem')" @close="addingSystem=false">
      <div class="system-manager-actions">
        <button type="button" class="toolbar-button" :disabled="customSystems.state.busy || !workflow.geometry" @click="customSystems.load()">{{ uiText('project.refreshSystems') }}</button>
        <button type="button" class="toolbar-button" :disabled="!customSystems.dirty.value || customSystems.state.busy || customSystems.state.conflict" @click="customSystems.save()">{{ uiText('project.saveSystems') }}</button>
      </div>
      <CustomSystemPanel v-if="addingSystem" :library="customSystems" :case-path="workflow.geometry?.case_path || ''" :place-instance="placeInstance" creating @created="systemCreated" @close="addingSystem=false" @open-case="addingSystem=false;emit('load-case')"/>
    </dialog>
    <TurbomachineryLauncher ref="turbomachineryLauncher" :library="customSystems" :case-path="workflow.geometry?.case_path || ''" :place-instance="placeInstance" @open-instance="openGeneratorInstance" @open-case="emit('load-case')" />
    <ParameterStudyPanel v-if="studyEditor" :initial-tab="studyTab" :case-path="workflow.geometry?.case_path || ''" :instance-id="studyEditor" @close="studyEditor=''" @changed="studyStates.refresh()" @open-workspace="emit('open-workspace',$event)" />
    <SolverSystemDialog v-if="solverEditor.open" :open="solverEditor.open" :case-path="workflow.geometry?.case_path || ''" :instance-id="solverEditor.id" :application="solverEditor.application" :stage="solverEditor.stage" :position="solverEditor.position" :library="customSystems" :observed="solverSystems.systems.value[solverEditor.id]" @close="solverEditor.open=false" @changed="solverChanged" @open-workspace="emit('open-workspace',$event)" />
    <div v-if="systemMenu" role="menu" :aria-label="uiText('project.systemActions')" class="system-context-menu" :style="{left:systemMenu.x+'px',top:systemMenu.y+'px'}" @pointerdown.stop @contextmenu.prevent>
      <button v-if="systemMap[systemMenu.id]?.kind==='analysis'" type="button" role="menuitem" :disabled="removalBlocked" @click="editSolver(systemMenu.id)">{{ uiText('project.solverChange') }}</button>
      <button v-if="systemMap[systemMenu.id]?.kind==='analysis' && systemMap[systemMenu.id].bound && !systemMap[systemMenu.id].custom"
        type="button" role="menuitem" :disabled="removalBlocked" @click="systemMenu=null;emit('configure-solver')">{{ uiText('project.configureSolverPhysics') }}</button>
      <button v-if="customSystems.state.document.hidden_systems.includes(systemMenu.id)" role="menuitem" :disabled="removalBlocked" @click="restoreSystem(systemMenu.id,true)">{{ uiText('project.restore') }}</button>
      <button v-else role="menuitem" :disabled="removalBlocked" :title="removalHint" @click="removeSystem(systemMenu.id)"><Trash2 :size="14"/>{{ uiText('project.deleteSystem') }}</button>
      <button role="menuitem" @click="systemMenu=null">{{ uiText('common.cancel') }}</button>
    </div>
  </div>
</template>

<style scoped>
.plan-launch{display:flex;gap:9px;align-items:center;font-size:13px;font-weight:600;color:#1a52ac;background:#edf4ff;border-radius:5px;padding:8px 10px;width:100%}
.plan-launch:hover{background:#deebff}
.schematic-topbar :is(.generator-mobile-entry,.external-cad-mobile-entry,.new-system-mobile-entry,.study-mobile-entry){display:none}@media(max-width:800px){.schematic-topbar :is(.generator-mobile-entry,.external-cad-mobile-entry,.new-system-mobile-entry,.study-mobile-entry){display:inline-flex}}
.system-manager-actions{display:flex;gap:8px;flex-wrap:wrap;margin-bottom:16px}
.palette-pane{display:flex;flex-direction:column}
.palette-pane nav{display:flex;flex:1 0 0;flex-direction:column}
.palette-pane .palette-group{flex:none}
.palette-pane .palette-group--solvers{display:flex;flex:1 0 auto;flex-direction:column}
.palette-group--solvers > .runtime-solver-palette{flex:1 0 auto}
.new-system{flex:none;align-self:stretch;margin-top:20px;justify-content:flex-start}
.project-heading{display:flex;align-items:center;gap:12px;min-width:0;flex:1}
.project-menu{position:relative;min-width:0}.project-menu summary{display:flex;gap:5px;align-items:center;cursor:pointer;list-style:none}
.project-menu summary::-webkit-details-marker{display:none}.project-menu .project-pill{max-width:min(330px,40vw)}
.project-menu summary:focus-visible{outline:2px solid #2563eb;border-radius:3px}
.project-menu-items{position:absolute;z-index:20;left:0;top:26px;min-width:240px;max-width:90vw;padding:5px;background:#fff;border:1px solid #d8e0eb;border-radius:5px;box-shadow:0 4px 16px #0002}
.project-menu-items button{display:flex;align-items:center;gap:8px;padding:7px 9px;text-align:left;width:100%;font-size:12px}.project-menu-items button:hover{background:#eff6ff}
.schematic-window .solver-catalog-shortcut{display:none}@media(max-width:800px){.schematic-window .solver-catalog-shortcut{display:inline-flex}}
.removed-systems{position:relative;font-size:11px}.removed-list{position:absolute;right:0;top:100%;z-index:30;min-width:220px;max-height:260px;overflow:auto;padding:10px;background:white;border:1px solid #cbd5e1;border-radius:4px;box-shadow:0 5px 20px #0f172a26}.removed-systems summary{cursor:pointer;color:#475569}.removed-systems button{display:block;text-align:left;padding:6px;color:#2456a0}.removed-systems p{color:#64748b;font-size:10px;margin-top:5px}.delete-system{display:grid;place-items:center;padding:3px;color:#94a3b8;border-radius:3px}.delete-system:hover{color:#b4233f;background:#fff1f2}.delete-system:disabled,.delete-module:disabled{opacity:.4;cursor:not-allowed}.delete-module{background:white;color:#b4233f;border:1px solid #f0c4cd}.system-context-menu{position:fixed;z-index:1000;min-width:190px;padding:5px;background:white;border:1px solid #cbd5e1;border-radius:5px;box-shadow:0 5px 20px #0f172a26}.system-context-menu button{display:flex;gap:8px;align-items:center;width:100%;padding:8px 10px;text-align:left;font-size:12px}.system-context-menu button:hover{background:#f1f5f9}.system-context-menu button:disabled{opacity:.5}.system-header h2{min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.system-manager-dialog{width:min(920px,94vw);max-height:90vh;overflow:auto;padding:24px;border:1px solid #cbd5e1;border-radius:7px}.system-manager-dialog::backdrop{background:#0f172a55}
.schematic-window { width: 100%; min-width: 0; height: 100%; display: flex; flex-direction: column; overflow: hidden; color: #172033; background: #f5f7fa; font-size: 12px; }
.empty-project { position: absolute; inset: 0; display: flex; flex-direction: column; justify-content: center; align-items: center; text-align: center; padding: 24px; }
.schematic-topbar,.schematic-brand,.schematic-meta,.toolbar-actions,.system-header,.inspector-heading { display: flex; align-items: center; }
.schematic-topbar { min-height: 58px; flex: none; gap: 12px; justify-content: space-between; padding: 10px 18px; background: white; border-bottom: 1px solid #dce2eb; }
.schematic-brand { gap: 10px; }.brand-logo { display: grid; place-items: center; width: 32px; height: 32px; color: #245edb; --symbol-fill: #b7d3ff; background: transparent; }
.schematic-brand strong,.schematic-brand small { display: block; }.schematic-brand strong { font-size: 14px; color: #2454ad; }.schematic-brand small { font-size: 10px; color: #7a879b; margin-top: 1px; }
.schematic-meta,.toolbar-actions { gap: 7px; }.schematic-meta { min-width:0; flex:1; flex-wrap:wrap; justify-content:flex-end; }.project-pill { max-width: 230px; overflow: hidden; white-space: nowrap; text-overflow: ellipsis; font-size: 11px; color: #52627a; }
.toolbar-button { display: inline-flex; align-items: center; justify-content: center; gap: 6px; min-height: 30px; padding: 5px 9px; border: 1px solid #d8e0eb; border-radius: 5px; color: #41536d; background: white; font-size: 11px; cursor: pointer; }
.toolbar-button:hover { border-color: #7ca7ed; color: #1d56b5; background: #f3f7ff; }.toolbar-button:disabled { opacity: .4; cursor: default; }.primary { background: #2461da; border-color: #2461da; color: white; }.primary:hover { background: #174db5; color: white; }.icon-button { width: 30px; padding: 5px; }
.schematic-layout { display: grid; grid-template-columns: 186px minmax(0,1fr) 232px; flex: 1; min-height: 0; }.schematic-pane { padding: 17px 12px; background: white; overflow-y: auto; }.palette-pane { border-right: 1px solid #dde3ec; }.inspector-pane { border-left: 1px solid #dde3ec; }
.tutorial-guide{margin-top:18px;padding-top:12px;border-top:1px solid #dbe3ee;font-size:11px;color:#475569}.tutorial-guide h2{font-size:13px;font-weight:600;color:#1e293b}.tutorial-guide p{margin:5px 0 9px}.tutorial-guide ol{padding-left:17px;list-style:decimal}.tutorial-guide li{padding-left:2px;margin:8px 0}.tutorial-guide strong{font-weight:600;color:#334155}.tutorial-guide summary{cursor:pointer}
.kicker { display: block; color: #7a889d; font-size: 10px; font-weight: 700; letter-spacing: .08em; }.palette-pane > .kicker { margin: 0 8px 8px; }
.palette-group + .palette-group { margin-top: 12px; }.palette-group-title { margin: 0 7px 5px; color: #526176; font-size: 10px; font-weight: 650; line-height: 16px; }
.palette-list { overflow: hidden; border: 1px solid #dce1e7; border-radius: 4px; }
.palette-item { display: flex; align-items: center; width: 100%; min-height: 36px; gap: 8px; padding: 5px 7px; text-align: left; font-size: 12px; font-weight: 550; }.palette-item + .palette-item { border-top: 1px solid #e3e7ed; }.palette-item:hover { background: #f5f6f8; }.palette-item[aria-pressed="true"] { background: #edf0f3; box-shadow: inset 3px 0 #64748b; font-weight: 650; }.palette-item .glyph { width: 24px; height: 24px; }
.palette-help { display: flex; align-items: center; gap: 7px; margin: 12px 8px; color: #8390a3; font-size: 10px; }
.glyph,.system-icon { display: inline-grid; place-items: center; width: 30px; height: 30px; flex: none; background: transparent; }
.indigo { color: #4659a0; --symbol-fill: #b5bfea; }.violet { color: #69439a; --symbol-fill: #bda6e4; }.blue { color: #225f9a; --symbol-fill: #8cb9e9; }.orange { color: #b85c0f; --symbol-fill: #f5a142; }.slate { color: #52657b; --symbol-fill: #b4c0cf; }.cyan { color: #14788c; --symbol-fill: #88c9d5; }.teal { color: #287c62; --symbol-fill: #8ecfb7; }
:is(.glyph,.system-icon,.cell-icon,.brand-logo) :deep(:is(rect,circle,ellipse,polygon,path[d$="z" i])) { fill: var(--symbol-fill); }
/* Lucide's flame contour returns to its start without a close-path command. */
:is(.glyph,.system-icon).orange :deep(path) { fill: var(--symbol-fill); }
.canvas-panel { display: flex; flex-direction: column; min-width: 0; }.canvas-toolbar { display: flex; align-items: center; flex-wrap: wrap; justify-content: space-between; min-height: 49px; padding: 8px 14px; gap: 8px; border-bottom: 1px solid #dde3ec; background: #fbfcfe; }
.schematic-canvas { position: relative; flex: 1; min-height: 0; overflow: hidden; cursor: grab; background-image: radial-gradient(#d5dce7 1px,transparent 1px); background-size: 18px 18px; }.schematic-canvas:active { cursor: grabbing; }.canvas-world { position: absolute; left: 0; top: 0; transform-origin: 0 0; }
.links { position: absolute; inset: 0; width: 100%; height: 100%; overflow: visible; }.connection-path,.connection-preview { fill: none; stroke: #7c8da6; stroke-width: 1.8; pointer-events: stroke; cursor: pointer; }.connection-path:hover,.connection-path.selected { stroke: #2563eb; stroke-width: 3; }.connection-preview { stroke: #2563eb; stroke-dasharray: 4 4; pointer-events: none; }
.system-card { position: absolute; width: 228px; transform: translateX(-50%); padding: 10px; border: 1px solid #c9cfd7; border-top-width: 3px; border-radius: 7px; background: white; box-shadow: 0 3px 10px #1e32480d; cursor: grab; user-select: none; touch-action: none; }
.surface-load-link { position: absolute; transform: translate(-50%, -50%); padding: 4px 10px; border: 1px solid #9fb2ca; border-radius: 5px; color: #1755a0; background: white; font-size: .82rem; font-weight: 600; white-space: nowrap; cursor: pointer; }
.surface-load-link.outdated { color: #92400e; border-color: #d7a55d; background: #fffbeb; }
.surface-load-link:hover { border-color: #2563eb; background: #eff6ff; }
.system-card.selected { border-color: #7199d6; box-shadow: 0 0 0 2px #2d6cce14; }.system-card.dragging { z-index: 5; cursor: grabbing; }
.system-header { gap: 7px; min-height: 32px; }.system-header h2 { flex: 1; margin: 0; font-size: 13px; font-weight: 650; }.system-icon { width: 28px; height: 28px; }.collapse-toggle { display: grid; place-items: center; padding: 3px; border-radius: 4px; color: #8290a3; }.collapse-toggle:hover { background: #eff4fc; color: #2355a0; }
.cell-list { display: flex; flex-direction: column; gap: 3px; margin-top: 9px; }.cell { position: relative; display: grid; grid-template-columns: 24px minmax(0,1fr) 22px; align-items: center; gap: 7px; width: 100%; min-height: 36px; padding: 5px 8px; border-radius: 4px; background: #f3f4f6; text-align: left; font-size: 12px; font-weight: 550; cursor: pointer; }.cell:hover { background: #e5e7eb; }
.cell-icon { display: grid; place-items: center; width: 24px; height: 24px; color: #52657b; --symbol-fill: #b4c0cf; background: transparent; }.icon-geometry { color: #69439a; --symbol-fill: #bda6e4; }.icon-mesh { color: #225f9a; --symbol-fill: #8cb9e9; }.icon-setup { color: #1b7766; --symbol-fill: #83cbbb; }.icon-solution { color: #455696; --symbol-fill: #abb2e4; }.icon-results { color: #a45e16; --symbol-fill: #e99c55; }.icon-report { color: #287c62; --symbol-fill: #8ecfb7; }
.cell-state { display: grid; place-items: center; width: 22px; height: 22px; border-radius: 6px; color: white; flex: none; }.state-complete { background: #168361; }.state-update { background: #b8790d; }.state-stale { background: #c25266; }.state-conflict { background: #b4233f; }.state-waiting { color: #8090a4; background: #e2e8f0; }.state-review { background: #557b9e; }.system-attention { width: 19px; height: 19px; border-radius: 5px; }
.port { position: absolute; top: 50%; width: 9px; height: 9px; transform: translateY(-50%); border: 2px solid white; border-radius: 50%; background: #7b8fae; box-shadow: 0 0 0 1px #8da0b9; cursor: crosshair; z-index: 3; }.port-in { left: -16px; }.port-out { right: -16px; }.port:hover,.port.active { background: #2563eb; box-shadow: 0 0 0 3px #c6d9f7; }.collapsed-port.port-in { left: -5px; }.collapsed-port.port-out { right: -5px; }
.zoom-controls { position: absolute; bottom: 12px; right: 14px; display: flex; align-items: center; gap: 3px; padding: 4px; border: 1px solid #d8e0eb; border-radius: 6px; background: #ffffffed; z-index: 10; }.zoom-controls button { width: 25px; height: 23px; color: #55708e; }.zoom-controls span { width: 39px; text-align: center; color: #6c7b91; font-size: 10px; }
.bottom-bar { display: flex; align-items: center; justify-content: space-between; gap: 10px; padding: 8px 15px; border-top: 1px solid #dde3ec; background: white; }.state-legend { display: inline-flex; flex-wrap: wrap; align-items: center; gap: 6px; font-size: 10px; color: #69788d; }.state-legend .cell-state { width: 17px; height: 17px; border-radius: 4px; }.state-legend .cell-state:not(:first-child) { margin-left: 7px; }.layout-info { flex: none; color: #8896ab; }
.inspector-card { margin-top: 15px; }.inspector-heading { gap: 9px; }.inspector-card p { margin: 14px 0; font-size: 11px; line-height: 1.6; color: #7a879a; overflow-wrap: anywhere; }.inspector-row { display: flex; justify-content: space-between; gap: 10px; padding: 9px 0; font-size: 10px; border-top: 1px solid #edf0f5; color: #8a97a9; }.inspector-row b { color: #53637b; font-weight: 500; max-width: 130px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }.open-module { display: flex; align-items: center; justify-content: center; gap: 8px; width: 100%; margin-top: 18px; padding: 9px; border-radius: 5px; color: white; background: #2863cc; font-size: 11px; }
button:focus-visible { outline: 2px solid #2563eb; outline-offset: 2px; }
@media(max-width:1200px) { .schematic-layout { grid-template-columns: 166px minmax(0,1fr); }.inspector-pane { display: none; } }
@media(max-width:800px) { .schematic-layout { grid-template-columns: minmax(0,1fr); }.palette-pane { display: none; }.schematic-topbar { flex-wrap: wrap; }.schematic-meta { flex-wrap: wrap; }.canvas-toolbar { gap: 7px; }.toolbar-actions { flex-wrap: wrap; } }
.connection-notice {
  position: absolute; top: 8px; left: 50%; transform: translateX(-50%); z-index: 5;
  width: max-content; max-width: 96%; pointer-events: none; margin: 0;
  padding: 6px 10px; background: #fffbeb; border: 1px solid #fcd34d; border-radius: 5px;
  color: #92400e; font-size: 13px;
}
@media (max-width: 1000px) {
  /* Keep the status inside the Save group when the toolbar wraps. */
  .schematic-meta :deep(.save-control) { align-items: center; gap: 4px; }
  .schematic-meta :deep(.save-success-host),
  .schematic-meta :deep(.save-status) { position: static; transform: none; }
}
@media (max-width:620px) {
  .first-project-view .schematic-topbar {
    display:grid; grid-template-columns:repeat(3,36px) minmax(0,1fr); gap:6px; padding:9px 12px;
  }
  .first-project-view .schematic-meta { display:contents; }
  .first-project-view .schematic-brand { grid-area:1 / 1 / 2 / -1; justify-self:start; }
  .first-project-view .schematic-meta > button,
  .first-project-view .schematic-meta :deep(.save-control) { display:none; }
  .first-project-view .schematic-meta :is(.solver-catalog-shortcut,.generator-mobile-entry,.external-cad-mobile-entry,.new-system-mobile-entry) {
    display:inline-flex; min-height:34px; min-width:34px;
  }
  .first-project-view .schematic-meta :is(.solver-catalog-shortcut,.generator-mobile-entry,.external-cad-mobile-entry) span {
    display:none;
  }
  .first-project-view .schematic-meta .new-system-mobile-entry { justify-self:end; }
  .first-project-view .schematic-meta .language-selector { grid-area:1 / 4; justify-self:end; }
}
</style>
