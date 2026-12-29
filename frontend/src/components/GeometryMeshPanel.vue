<script setup>
import { uiText, reasonMessage } from '../i18n/index.js'
import { flowKey } from '../lib/externalFlow'
import { sizes, faces } from '../lib/flowDomain'
import { setupText as tr } from '../utils/guidedSetup'
import { inject, computed, onUnmounted, ref, watch } from 'vue'
import axios from 'axios'
import MeshProperties from './MeshProperties.vue'
import MeshResolution from './MeshResolution.vue'
import PropertyNotice from './PropertyNotice.vue'
import PropertyRow from './PropertyRow.vue'

const props = defineProps({ workflow: Object, selected: String, blocked: Boolean })
const emit = defineEmits(['mesh-published', 'open-source'])
const path = computed(() => props.workflow.geometry?.case_path)
const plan = ref(null), previousPlan = ref(null), reviewed = ref(null), task = ref(null), error = ref(''), busy = ref(false)
let generation = 0, timer
const flow = inject(flowKey, null)
const runtimeConfigured = ref(null)
const bodyPicker = ref(null)
const baseCells = ref([])
const bodies = computed(() => props.workflow.geometry?.params?.modules?.filter(b => b.source_kind === 'cad') || [])
const prerequisites = computed(() => tr('Set PREPFOAM_GEOMETRY_MESH_BASHRC for OpenFOAM v2306 on the Workbench host before native preview.', '原生预览前，请在 Workbench 主机配置 OpenFOAM v2306 的 PREPFOAM_GEOMETRY_MESH_BASHRC。'))
function useFlow() {
  if (!flow?.valid || flow.conflict) return
  plan.value = {...plan.value, ...flow.box}
}
watch(() => props.selected, node => {
  if (node === 'mesh_controls' && !plan.value?.bodies.length && bodyPicker.value) {
    bodyPicker.value.open = true
    bodyPicker.value.scrollIntoView({block:'nearest'})
  }
}, {flush:'post'})

const generationState = computed(() => {
  if (runtimeConfigured.value === false && plan.value?.bodies.length && !props.blocked)
    return {disabled:true, busy:false, reason:prerequisites.value}
  const running=busy.value || task.value?.status === 'running'
  const key=props.blocked ? 'mesh.saveFirst' : running ? 'mesh.generating'
    : !plan.value ? 'mesh.reviewBounds' : !plan.value.bodies?.length ? 'mesh.selectBody'
      : !reviewed.value ? 'mesh.previewCurrent' : ''
  return {disabled:!!key,busy:running,...(key ? reasonMessage(key) : {reason:''})}
})
function detail(err) { return err.response?.data?.detail?.message || err.response?.data?.detail || err.message }
function reset() {
  runtimeConfigured.value = null
  generation++; clearTimeout(timer); plan.value = null; previousPlan.value = null; reviewed.value = null; task.value = null; error.value = ''; busy.value = false
  const geometry = props.workflow.geometry, bounds = geometry?.bounds
  if (!bounds) return
  const size = bounds.min.map((value, axis) => Math.max(bounds.max[axis] - value, .01))
  const domain_min = bounds.min.map((value, axis) => value - size[axis] * (axis === 0 ? 3 : 2))
  const domain_max = bounds.max.map((value, axis) => value + size[axis] * (axis === 0 ? 6 : 2))
  baseCells.value = [24, 16, 16]
  plan.value = { revision: geometry.params.studio_revision,
    bodies: [], inlet_face:'-X',
    domain_min, domain_max, cells: [...baseCells.value], refinement: 1, snap: true, max_cells: 150000,
    location: domain_min.map((value, axis) => value + .1 * (domain_max[axis] - value)) }
  const token = generation
  axios.get('/api/geometry-studio/mesh/status', { params: { case_path: path.value } }).then(({ data }) => {
    if (token !== generation) return
    runtimeConfigured.value = data.runtime_configured
    previousPlan.value = data.evidence?.plan || null
    if (previousPlan.value && data.status === 'current') reusePreviousSettings()
    else if (previousPlan.value?.domain_min && previousPlan.value?.domain_max && previousPlan.value?.location) {
      // The old envelope is a starting point only. Obstacle selection still requires a reviewed match.
      const { domain_min,domain_max,location,inlet_face } = previousPlan.value
      Object.assign(plan.value, { domain_min:[...domain_min], domain_max:[...domain_max], location:[...location], inlet_face:inlet_face || '-X' })
    }
    task.value = data.job || null
    if (data.job?.status === 'running') { busy.value = true; poll(data.job.job_id, token) }
  }).catch(err => { if (token === generation) error.value = detail(err) })
}
function reusePreviousSettings() {
  const previous = previousPlan.value
  if (!previous || !plan.value) return
  const { domain_min, domain_max, cells, location, refinement, snap, max_cells } = previous
  baseCells.value = [...cells]
  const confirmed = !!props.workflow.geometry.params.studio_geometry_hash && previous.revision === plan.value.revision && previous.bodies?.every(id =>
    bodies.value.some(m => m.body_id === id)) && props.workflow.geometry.params.studio_geometry_hash ===
    props.workflow.geometry.params.geometry_mesh_evidence?.evidence?.geometry_hash
  plan.value = { ...plan.value, bodies: confirmed ? [...previous.bodies] : plan.value.bodies,
    inlet_face: previous.inlet_face || '-X', domain_min: [...domain_min], domain_max: [...domain_max],
    cells: [...cells], location: [...location], refinement, snap, max_cells }
}
async function preview() {
  if (props.blocked || busy.value || !plan.value?.bodies.length) return
  const captured=JSON.stringify(plan.value)
  const token = generation; busy.value = true; error.value = ''; reviewed.value = null
  try {
    const { data } = await axios.post('/api/geometry-studio/mesh/preview', { case_path: path.value, plan: plan.value })
    if (token === generation && !props.blocked && captured===JSON.stringify(plan.value)) reviewed.value = data
  } catch (err) { if (token === generation) error.value = detail(err) }
  finally { if (token === generation) busy.value = false }
}
async function poll(job, token) {
  try {
    const { data } = await axios.get('/api/geometry-studio/mesh/status', { params: { case_path: path.value, job_id: job } })
    if (token !== generation) return
    previousPlan.value = data.evidence?.plan || previousPlan.value
    task.value = data.job
    if (data.job?.status === 'running') timer = setTimeout(() => poll(job, token), 2000)
    else {
      busy.value = false
      if (data.job?.status !== 'done' || data.status !== 'current' || data.evidence?.job_id !== job) { error.value = data.job?.error || 'This task has no current mesh publication receipt'; return }
      emit('mesh-published', { casePath: path.value, jobId: job })
    }
  } catch (err) { if (token === generation) { error.value = detail(err); busy.value = false } }
}
async function generate() {
  if (generationState.value.disabled) return
  const token = generation; busy.value = true; error.value = ''
  try {
    const { data } = await axios.post('/api/geometry-studio/mesh/start', { case_path: path.value,
      preview_id: reviewed.value.preview_id, expected_revision: reviewed.value.case_revision, confirm: true })
    if (token !== generation) return
    await poll(data.job_id, token)
  } catch (err) { if (token === generation) { error.value = detail(err); busy.value = false } }
}
watch(() => [path.value, props.workflow.geometry?.params?.studio_revision], reset, { immediate: true })
watch(plan, () => { reviewed.value = null }, { deep: true })
onUnmounted(() => { generation++; clearTimeout(timer) })
defineExpose({generate,generationState})
</script>

<template>
  <div class="space-y-2" data-testid="geometry-mesh-panel" data-local-plan>
    <MeshProperties :air-domain="plan && sizes(plan.domain_min,plan.domain_max)" :workflow="workflow" :selected="selected" @open-source="emit('open-source', $event)" />
    <PropertyNotice v-if="blocked" tone="warning">{{ uiText('mesh.saveBeforeGenerate') }}</PropertyNotice>
    <template v-if="['mesh_overview', 'mesh_controls', 'mesh_method'].includes(selected) && plan">
      <div class="geometry-mesh-controls rounded border border-slate-200 text-xs">
        <div class="px-2 pt-2 text-[15px] font-semibold">{{ uiText('mesh.external') }}</div>
        <p v-if="runtimeConfigured === false" class="my-1 px-2 text-amber-700 break-words">{{ prerequisites }}</p>
        <p v-if="!plan.bodies.length" class="my-1 px-2 text-amber-700">{{ tr('Select a solid before native preview.', '请先选择实体，再预览原生网格输入。') }}</p>
        <fieldset :disabled="busy || blocked">
          <button v-if="previousPlan" type="button" class="m-2 rounded border border-slate-300 px-2 py-1"
            @click="reusePreviousSettings">{{ uiText('mesh.reusePreviousSettings') }}</button>
          <button v-if="flow?.box" type="button" class="m-2 text-blue-700" :disabled="!flow.valid || flow.conflict" @click="useFlow">{{ tr('Use planned domain','使用计划外域') }}</button>
          <details ref="bodyPicker" :open="!plan.bodies.length" class="px-2 py-1"><summary class="cursor-pointer font-semibold">Selected bodies · {{ plan.bodies.length }}</summary><label v-for="body in workflow.geometry.params.modules.filter(item => item.source_kind === 'cad')" :key="body.body_id" class="flex items-center gap-1 py-1"><input v-model="plan.bodies" :value="body.body_id" :aria-label="`Mesh obstacle ${body.body_id}`" type="checkbox" /><span :title="body.body_id">{{ body.display_name || body.body_id }}</span></label></details>
          <label class="block px-2">{{ tr('Inlet face','入口面') }} <select v-model="plan.inlet_face"><option v-for="face in faces" :key="face">{{ face }}</option></select></label>
          <MeshResolution kind="cad" :base="baseCells" :cells="plan.cells" :max-cells="plan.max_cells" @change="plan.cells=$event" />
          <PropertyRow v-for="(label, key) in {domain_min:'Domain min',domain_max:'Domain max',cells:'Background cells',location:'Fluid point'}" :key="key"
            :label="label" :unit="key === 'cells' ? '' : 'm'" :model-value="plan[key]" editor="vector" :step="key === 'cells' ? 1 : 'any'" @update:model-value="plan[key] = $event" />
          <PropertyRow :label="uiText('mesh.refinement')" v-model="plan.refinement" editor="number" :min="0" :max="3" :step="1" />
          <PropertyRow :label="uiText('mesh.snap')" v-model="plan.snap" editor="boolean" />
          <p v-if="!plan.snap" class="text-amber-700">{{ uiText('mesh.stairStep') }}</p>
          <PropertyRow :label="uiText('mesh.maximumCells')" v-model="plan.max_cells" editor="number" :min="1000" :max="500000" :step="1" />
          <button class="m-2 rounded border border-blue-300 px-2 py-1 text-blue-700 disabled:opacity-40" :disabled="!plan.bodies.length || runtimeConfigured === false" @click="preview">{{ uiText('mesh.previewNative') }}</button>
        </fieldset>
      </div>
      <div v-if="reviewed" class="space-y-1 text-xs">
        <p>{{ reviewed.effects }}</p>
        <details v-for="(content, name) in reviewed.files" :key="name"><summary class="cursor-pointer font-mono">{{ name }}</summary><pre class="max-h-48 overflow-auto whitespace-pre-wrap bg-slate-50 p-1 text-[10px]">{{ content }}</pre></details>
        <button :disabled="busy || blocked" class="rounded bg-blue-600 px-2 py-1 text-white disabled:opacity-40" @click="generate">{{ uiText('mesh.generateReviewed') }}</button>
      </div>
    </template>
    <p v-if="task" class="text-xs">{{ task.stage }} · {{ task.status }}</p>
    <PropertyNotice v-if="error" tone="warning">{{ error }}</PropertyNotice>
  </div>
</template>

<style scoped>.geometry-mesh-controls { container-type:inline-size; }</style>
