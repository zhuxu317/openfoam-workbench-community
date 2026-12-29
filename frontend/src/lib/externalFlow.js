import { computed, onBeforeUnmount, reactive, watch } from 'vue'
import { simulationPlanClient } from './simulationPlan'
import { solverClient } from './solverClient'
import { startFlow, domain, unit, inletFor } from './flowDomain'
import { describeBoundaryFields } from './boundaryPresentation'
import { setupText as tr } from '../utils/guidedSetup'

const copy = value => JSON.parse(JSON.stringify(value))
export const flowKey = Symbol('external-flow')
export const hasCad = params => params?.source === 'geometry-studio' && !!params.studio_geometry_hash && params.modules?.some(isSolid)
function isSolid(m) { return m.source_kind === 'cad' && m.bbox_min?.length === 3 && m.bbox_max?.length === 3 }
const conflict = () => tr('Plan or CAD changed. Your draft is retained. Review the saved version before continuing.', '计划或 CAD 已更新。草稿已保留，请核对已保存版本。')

function evidence(fields) {
  const rows = describeBoundaryFields(fields)
  const u = rows.find(r => r.row.field === 'U')
  const p = rows.find(r => r.row.field === 'p')
  const type = u?.row.patch_type
  const value = u?.row.entries?.find(e => e.key === 'value')?.value
  const vector = value?.match(/^uniform\s+\(([^()]+)\)$/)?.[1].trim().split(/\s+/).map(Number)
  const velocity = type === 'fixedValue' && u.parameters[0]?.unit === 'm/s' && unit(vector) ? vector : null
  const pressure = p?.parameters.find(e => e.key === 'value')
  let summary = ''
  if (rows.some(r => r.row.status === 'missing')) summary = tr('Missing field', '缺少场')
  else if (velocity) summary = 'U = ' + Number(Math.hypot(...velocity).toPrecision(5)) + ' m/s'
  else if (['slip','noSlip'].includes(type)) summary = type
  else if (p?.row.patch_type === 'fixedValue' && pressure?.text) summary = 'p = ' + pressure.text + ' ' + (pressure.unit || '')
  return { summary, velocity }
}

export function useExternalFlow(geometry, inputRevision) {
  const params = computed(() => geometry.value?.params)
  const bodies = computed(() => (params.value?.modules || []).filter(isSolid))
  const state = reactive({ path:'', draft:null, saved:null, baseline:null, error:'', notice:'', busy:false,
    historical:false, proposal:null, dirty:false, conflict:false, selected:'inlet', evidence:{}, bodies,
    body:computed(() => bodies.value.find(m => m.body_id === state.draft?.body_id)),
    box:computed(() => domain(state.body, state.draft)),
    stale:computed(() => params.value?.mesh_freshness !== 'current'),
    valid:computed(() => !!state.box && Number.isFinite(state.draft.speed) && state.draft.speed > 0 && state.draft.speed <= 1e6),
  })
  let generation = 0, key = '', last = null
  const matches = draft => draft?.geometry_hash === params.value?.studio_geometry_hash && draft?.revision === params.value?.studio_revision
    && bodies.value.some(m => m.body_id === draft.body_id)
  function initialize(body) {
    const initial = startFlow(params.value, body, state.evidence.inlet?.velocity)
    const saved = state.saved.document.external_flow
    state.historical = initial.historical && !saved
    state.baseline = saved || null
    state.draft = saved?.body_id === body.body_id && matches(saved) ? copy(saved) : initial.draft
  }
  async function loadProposal() {
    if (state.dirty || state.busy || !state.saved) return
    const token = generation
    state.busy = true
    try {
      const {data} = await simulationPlanClient.changes(state.path)
      if (token !== generation) return
      const row = data.changes.find(r => r.external_flow && r.status === 'pending' && !r.stale)
      if (!row) {
        state.notice = tr('No current external flow suggestion. Check Simulation Plan for earlier changes.', '暂无可用的外流域建议。历史提议请在仿真方案中查看。')
        return
      }
      const {data:change} = await simulationPlanClient.change(state.path, row.id)
      if (token !== generation) return
      const draft = JSON.parse(change.changes.external_flow.after)
      if (!matches(draft) || change.stale || change.status !== 'pending' || change.base_revision !== state.saved.revision || state.dirty)
        throw Error(conflict())
      state.draft = draft
      state.proposal = {id:change.id,revision:change.revision,summary:change.summary}
      retain()
    } catch (e) { if (token === generation) state.error = e.message }
    finally { if (token === generation) state.busy = false }
  }
  function retain() {
    state.dirty = true
    state.notice = ''
    try {
      if (localStorage.getItem(key) !== last) { state.conflict = true; state.error = conflict(); return }
      const next = JSON.stringify({ revision:state.saved.revision, draft:state.draft, proposal:state.proposal })
      localStorage.setItem(key, next)
      last = next
    } catch { state.notice = tr('Local storage unavailable. Keep this page open.', '无法暂存，请保留此页面。') }
  }
  function update(patch) {
    if (!state.draft || state.busy || state.conflict) return
    if (patch.body_id) initialize(bodies.value.find(m => m.body_id === patch.body_id))
    if (patch.direction && unit(patch.direction)) patch.inlet_face = inletFor(patch.direction)
    state.proposal = null
    Object.assign(state.draft, patch)
    retain()
  }
  function restore(raw) {
    last = raw
    const saved = JSON.parse(raw || 'null')
    if (!saved) return
    if (!matches(saved.draft) || saved.revision !== state.saved.revision) {
      state.conflict = true
      state.error = conflict()
    }
    state.proposal = saved.proposal || null
    if (matches(saved.draft)) state.draft = saved.draft
    state.dirty = true
  }
  async function load() {
    const token = ++generation
    const path = geometry.value?.case_path
    Object.assign(state,{ path, draft:null, saved:null, baseline:null, error:'', notice:'', busy:false,
      historical:false, proposal:null, dirty:false, conflict:false, selected:'inlet', evidence:{} })
    if (!path || !hasCad(params.value)) return
    key = 'ofw:external-flow:v1:' + path
    try {
      const [plan] = await Promise.all([simulationPlanClient.read(path), inspect(token)])
      if (token !== generation) return
      if (plan.data.status === 'invalid') throw Error(plan.data.detail)
      state.saved = plan.data
      const previous = state.saved.document.external_flow
      initialize(bodies.value.find(m => m.body_id === previous?.body_id) || bodies.value[0])
      if (previous && !matches(previous)) state.notice = tr('CAD changed. Review the new dimensions.', 'CAD 已变动，请重新核对尺寸。')
      try { restore(localStorage.getItem(key)) } catch { state.notice = tr('Could not read the local draft.', '无法读取本地草稿。') }
    } catch (e) { if (token === generation) state.error = String(e.response?.data?.detail || e.message) }
  }
  async function inspect(token) {
    const names = ['inlet','outlet','farfield', ...bodies.value.slice(0, 4).map(m => m.body_id)]
    const entries = await Promise.allSettled(names.map(async name => {
      const { data } = await solverClient.sourceFields({ case_path:state.path, context:'bc:'+name, inspect_patch:true },{timeout:10000})
      return [name,evidence(data.fields)]
    }))
    if (token === generation) state.evidence = Object.fromEntries(entries.filter(x => x.status === 'fulfilled').map(x => x.value))
  }
  async function save() {
    if (!state.valid || state.conflict || state.busy || !state.saved) return
    const token = generation
    if (state.dirty) {
      try {
        if (localStorage.getItem(key) !== last) { state.conflict = true; state.error = conflict(); return }
      } catch { /* Storage is optional. Plan and geometry revisions remain mandatory. */ }
    }
    const draft = copy(state.draft)
    draft.direction = unit(draft.direction)
    state.busy = true
    state.error = ''
    try {
      let data
      if (state.proposal) {
        const {data:check} = await simulationPlanClient.change(state.path, state.proposal.id)
        if (token !== generation) return
        if (check.stale || check.status !== 'pending' || check.revision !== state.proposal.revision ||
            Object.keys(check.changes).length !== 1 || JSON.stringify(JSON.parse(check.changes.external_flow.after)) !== JSON.stringify(state.draft))
          throw Error(conflict())
        await simulationPlanClient.decide(state.path, check, 'confirm')
        if (token !== generation) return
        data = (await simulationPlanClient.read(state.path)).data
      } else {
        data = (await simulationPlanClient.save(state.path, state.saved.revision, { ...state.saved.document, external_flow:draft })).data
      }
      if (token !== generation) return
      state.saved = data
      state.proposal = null
      state.baseline = data.document.external_flow
      state.draft = copy(state.baseline)
      state.historical = false
      state.dirty = false
      state.notice = tr('Plan saved. Native files and mesh unchanged.', '已保存计划。原生文件和网格未改动。')
      try {
        if (localStorage.getItem(key) === last) localStorage.removeItem(key)
        localStorage.setItem(key + ':revision', data.revision)
        last = null
      } catch { /* Saved plan remains authoritative. */ }
    } catch (e) {
      if (token !== generation) return
      state.conflict = e.response?.status === 409
      state.error = state.conflict ? conflict() : String(e.response?.data?.detail || e.message)
    } finally { if (token === generation) state.busy = false }
  }
  function sync(e) {
    if (!state.saved || !key || state.busy || state.conflict) return
    if (e.key === key + ':revision' || (e.key === key && !e.newValue)) {
      if (e.key === key && e.oldValue !== last) { state.conflict = true; state.error = conflict(); return }
      load()
      return
    }
    if (e.key !== key || localStorage.getItem(key) !== e.newValue) return
    if (e.oldValue !== last) { state.conflict = true; state.error = conflict(); return }
    restore(e.newValue)
  }
  function discard() {
    if (!window.confirm(tr('Discard the local external-flow draft and reload the saved plan?', '放弃本地外流域草稿并重新加载已保存的计划？'))) return
    if (localStorage.getItem(key) === last) localStorage.removeItem(key)
    load()
  }
  watch([() => geometry.value?.case_path, () => params.value?.studio_geometry_hash], load, {immediate:true})
  if (inputRevision) watch(inputRevision, () => { if (state.saved) inspect(generation) })
  window.addEventListener('storage',sync)
  onBeforeUnmount(() => { ++generation; window.removeEventListener('storage',sync) })
  return Object.assign(state,{ update, save, discard, loadProposal, reload:load })
}
