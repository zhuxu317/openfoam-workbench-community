import axios from 'axios'
import { computed, inject, reactive, watch } from 'vue'
import { regionalInventory, selectionSets, proposeSurfaceSets } from '../utils/regionalSelections.js'
import { saveGeometryGroup } from '../utils/geometryBrowser.js'
import { setupText as tr } from '../utils/guidedSetup.js'

export const surfaceKey = Symbol('regional surface selections')
export const useSurfaces = () => inject(surfaceKey, null)

export function createSurfaces({workflow, node, scope, generation, revision, selectNode, showMesh, reference}) {
  const endpoint = '/api/case/study/surface-selections'
  const inventory = computed(() => regionalInventory(workflow))
  const basis = computed(() => inventory.value.source + ':' + revision.value)
  const owned = computed(() => ({geometryGroups:state.saved}))
  const state = reactive({
    inventory, current:computed(() => node.value?.startsWith('bc_') ? node.value.slice(3) : ''),
    saved:[], documentRevision:'', loading:false, busy:false, undo:null,
    sets: computed(() => selectionSets(owned.value, {...inventory.value,stamp:basis.value})),
    available: computed(() => inventory.value.rows.length > 0),
    mapped: computed(() => inventory.value.source === 'mesh'),
    multi:false, chosen: [], collapsed: [], visibility: {}, isolation: null, menu: null, edit: null,
    error: '', request: null, preview: null,
    shown: computed(() => state.preview ?? state.chosen),
  })
  let sequence = 0
  function hydrate(data) {
    state.saved = data.groups.map(g => ({...g, entity_kind:'surface'}))
    state.documentRevision = data.document_revision
  }
  function failure(e) {
    const detail = e.response?.data?.detail
    state.error = typeof detail === 'string' ? detail : tr('Review the case revision and regional selection.', '请核对算例版本和分区选择。')
  }
  async function load() {
    const seq = ++sequence
    state.busy = state.loading = false
    state.documentRevision = ''
    state.saved = []
    state.undo = null
    if (!workflow.geometry?.case_path || !state.available || !revision.value) return
    if (!state.edit) state.error = ''
    state.loading = true
    try {
      const {data} = await axios.get(endpoint,{params:{case_path:workflow.geometry.case_path}})
      if (seq !== sequence) return
      if (data.revision !== revision.value) throw Error()
      hydrate(data)
    } catch(e) { if (seq === sequence) failure(e) }
    finally { if (seq === sequence) state.loading = false }
  }
  watch([scope, generation, revision, () => workflow.geometry?.case_path, () => state.available], load, {immediate:true})
  async function persist(groups, undo=false) {
    if (state.busy || !state.documentRevision || !state.available) return false
    const seq = sequence, previous = state.saved
    state.busy = true
    try {
      const {data} = await axios.put(endpoint, {case_path:workflow.geometry.case_path, expected_revision:revision.value,
        document_revision:state.documentRevision, groups:groups.map(({entity_kind, ...g}) => g)})
      if (seq !== sequence) return false
      state.undo = undo ? null : previous
      hydrate(data)
      close()
      return true
    } catch(e) { if(seq === sequence) failure(e); return false }
    finally { if(seq === sequence) state.busy = false }
  }
  function resetBasis() {
    state.visibility = Object.fromEntries([...inventory.value.surfaces].map(([id, surface]) => [id, surface.visible !== false]))
    state.multi = false
    state.chosen = []
    state.isolation = state.preview = state.menu = state.request = null
    if (state.edit) state.error = tr('Surfaces changed. Review your selection again.', '表面已变化，请重新核对选择。')
  }
  watch([scope, generation], () => {
    state.collapsed = []
    state.edit = null
    state.error = ''
    resetBasis()
  }, {flush:'sync'})
  watch([() => inventory.value.stamp, revision], resetBasis, {immediate:true, flush:'sync'})
  watch([node, () => inventory.value.stamp, revision], ([key]) => {
    const id = key?.startsWith('bc_') ? key.slice(3) : ''
    if (!inventory.value.index.has(id)) state.multi = false
    else if (!state.chosen.includes(id)) {
      state.chosen = [id]
      reveal([id])
    }
  }, {immediate:true})
  function reveal(ids) {
    const regions = ids.map(id => inventory.value.index.get(id)?.region)
    state.collapsed = state.collapsed.filter(region => !regions.includes(region))
    if (state.mapped) for (const id of ids) state.visibility[id] = true
  }
  async function select(ids, additive=false) {
    const stamp = inventory.value.stamp, key = scope.value, epoch = generation.value
    if (!ids.length || ids.some(id => !inventory.value.index.has(id))) return false
    if (state.edit || state.request) return false
    const next = new Set(additive ? state.chosen : [])
    for (const id of ids) {
      if (next.has(id) && next.size > 1 && ids.length === 1) next.delete(id)
      else next.add(id)
    }
    const target = 'bc_' + [...next].at(-1)
    await selectNode(target, state.mapped)
    if (node.value !== target || inventory.value.stamp !== stamp || key !== scope.value || epoch !== generation.value) return false
    state.chosen = [...next]
    reveal(state.chosen)
    return true
  }
  function visible(ids, show) {
    if (!state.mapped) return
    showMesh()
    for (const id of ids) if (inventory.value.index.has(id)) state.visibility[id] = show
  }
  function isolate(ids) {
    if (!state.mapped) return
    showMesh()
    if (state.isolation) {
      state.visibility = state.isolation
      state.isolation = null
    } else {
      state.isolation = {...state.visibility}
      state.visibility = Object.fromEntries(inventory.value.rows.map(row => [row.id, ids.includes(row.id)]))
    }
  }
  function close() {
    state.edit = state.preview = state.menu = state.request = null
    state.error = ''
  }
  function review(drafts) {
    state.menu = null
    if (state.mapped) showMesh()
    state.error = ''
    state.edit = { drafts, index:0, stamp: inventory.value.stamp, previous: state.documentRevision, basis:basis.value }
    show(0)
  }
  function show(index) {
    state.edit.index = index
    state.preview = state.edit.drafts[index].member_ids
  }
  function start(group=null, ids=group?.member_ids ?? state.chosen, name='') {
    if (state.busy || !state.documentRevision || state.edit || state.request || inventory.value.source === 'review') return
    review([{ group_id: group?.group_id, name: group?.name || name, member_ids: [...new Set(ids)] }])
  }
  async function save() {
    const edit = state.edit
    if (!edit || edit.stamp !== inventory.value.stamp || inventory.value.source === 'review' ||
        edit.previous !== state.documentRevision || edit.basis !== basis.value) {
      state.error = tr('Selection changed. Reopen and review.', '选择依据已变化，请重新打开核对。')
      return
    }
    let groups = state.saved
    try {
      for (const draft of edit.drafts) {
        groups = saveGeometryGroup({...workflow, geometryGroups: groups}, {...draft, entity_kind:'surface', surface_basis:edit.stamp})
        groups.at(-1).surface_basis = basis.value
      }
    } catch(error) {
      state.error = error.message
      return
    }
    const selected = [...state.preview]
    if (await persist(groups)) {
      state.multi = false
      if (selected.includes(state.current)) {
        state.chosen = selected
        reveal(selected)
      } else {
        await select(selected)
      }
    }
  }
  async function remove(group) {
    if (!window.confirm(tr('Delete selection only?', '只删除这个选择集？'))) return
    await persist(state.saved.filter(g => g.group_id !== group.group_id))
  }
  function ask(sourceElement,selected=state.chosen) {
    const current = inventory.value
    const id = crypto.randomUUID()
    const rows = current.rows.map(p => [p.id, p.mesh_patch_type, p.mesh_face_count, current.peers.get(p.id), p.fields?.T?.type, p.issues])
    if (new TextEncoder().encode(JSON.stringify([rows,selected])).length > 6400) {
      state.menu = null
      state.error = tr('Too many surfaces for a single reference.', '表面数量超出单次引用限制。')
      return
    }
    state.request = {id, stamp: current.stamp, input:'', previous:state.documentRevision}
    state.error = ''
    state.menu = null
    reference({ target:'recommendation', sourceElement,
      prompt:tr('Suggest selection sets using exact regional patch IDs. Return review JSON only. Flag unresolved features. Never edit the case.',
        '按完整区域和边界标识建议选择集。仅返回供核对的 JSON，无法定位的特征单独说明。不要修改算例。'),
      reference:{ kind:'geometry', source:'regional_surfaces', id:'surface-selections', label:'Regional selections',
        details:{ request:id, source:current.source, selected:[...selected], columns:['id','type','faces','paired_id','T','issues'],
          rows, format:{request:id,groups:[{name:'…',members:['region/patch'],basis:'…',unresolved:'…'}]},
          limits:'No CAD face correspondence. Do not split patches or infer details from a name. Exclude unknowns from members and list them under unresolved.' } } })
  }
  function importReply() {
    const ask = state.request
    try {
      if (!ask || ask.stamp !== inventory.value.stamp || ask.previous !== state.documentRevision) throw Error()
      const groups = proposeSurfaceSets(inventory.value, ask.input, ask.id)
      review(groups)
    } catch {
      state.error = tr('Check request ID, membership and evidence. Only exact region/patch pairs are allowed.',
        '请核对请求号、成员和依据，成员须精确到区域和边界名。')
    }
  }
  function menu(event, id, group=null) {
    event.preventDefault()
    if (state.busy || state.edit || state.request) return
    const rect = event.currentTarget.getBoundingClientRect()
    const ids = group?.member_ids || (state.chosen.includes(id) ? state.chosen : [id])
    state.menu = {id, group, ids:[...ids], x: event.clientX || rect.left, y:event.clientY || rect.bottom,
      trigger:event.currentTarget}
  }
  return Object.assign(state,{undoLast:()=>persist(state.undo,true),load,select, reveal, visible, isolate, close, show, start, save, remove, ask, importReply, menuFor:menu})
}
