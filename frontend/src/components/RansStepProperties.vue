<script setup>
import { computed, ref, watch } from 'vue'
import MeshProperties from './MeshProperties.vue'
import MeshResolution from './MeshResolution.vue'
import ManagedMeshActions from './ManagedMeshActions.vue'
import PropertyRow from './PropertyRow.vue'
import PropertyGroup from './PropertyGroup.vue'
import PropertyNotice from './PropertyNotice.vue'
import PropertyActions from './PropertyActions.vue'
import { MESH_PROPERTY_NODES, propertySource } from '../utils/propertyPanels.js'
import { changeStepSetting, stepFields, stepPatchNames, stepMonitorNames } from '../utils/ransStepSetup'
const props = defineProps({ configuration: Object, editor: Object, selected: String, workflow: Object, session: Object })
const emit = defineEmits(['open-source'])
const error = ref('')
const config = computed(() => props.editor?.stepDraft || props.configuration)
const group = computed(() => ({ geom_materials: 'material', ic_overview: 'initial', ic_defaults: 'initial',
  bc_inlet: 'inlet', bc_outlet: 'outlet', solver_controlDict: 'control', solver_solution: 'solution' }[props.selected] || 'summary'))
const patch = computed(() => props.selected.startsWith('bc_') ? props.selected.slice(3) : '')
const patchRole = computed(() => config.value.boundaries?.find(row => row.name === patch.value)?.parameters.role?.value)
const fixedBoundary = computed(() => stepPatchNames.includes(patch.value) && !['inlet', 'outlet'].includes(patch.value))
const fixedConditions = computed(() => Object.fromEntries(['U', 'p', 'k', 'omega', 'nut'].map(field => [field,
  patchRole.value === 'empty' ? 'empty' : patchRole.value === 'symmetry' ? 'symmetryPlane'
    : ({ U: 'noSlip', p: 'zeroGradient', k: 'kqRWallFunction', omega: 'omegaWallFunction', nut: 'nutUBlendedWallFunction' }[field]) ])))
const fields = computed(() => Object.entries(stepFields).filter(([, field]) => field[2] === group.value))
const compactBoundary = computed(() => props.selected.startsWith('bc_') && props.selected !== 'bc_overview')
const expandedBoundaryGroups = ref(new Set())
const boundaryGroupLabel = (key, field) => ({
  inlet_velocity: 'U', inlet_k: 'k', inlet_omega: 'omega', outlet_pressure: 'p',
}[key] || field[0])
const boundaryFieldLabel = (key, field) => ({
  inlet_velocity: 'Ux', inlet_k: 'k', inlet_omega: 'omega', outlet_pressure: 'p',
}[key] || field[0])
const compactBoundaryGroups = computed(() => {
  if (fixedBoundary.value) return patchRole.value ? Object.entries(fixedConditions.value).map(([field, condition]) => ({
    key: field,
    label: field,
    summary: '',
    rows: [{ key: field, label: 'Field type', value: condition, unit: '', editable: false }],
  })) : []
  const grouped = new Map()
  for (const [key, field] of fields.value) {
    const label = boundaryGroupLabel(key, field)
    if (!grouped.has(label)) grouped.set(label, { key: label, label, summary: '', rows: [] })
    grouped.get(label).rows.push({
      key,
      label: boundaryFieldLabel(key, field),
      ariaLabel: field[0],
      value: config.value.parameters?.[key]?.value ?? '',
      unit: field[1],
      editable: true,
    })
  }
  return [...grouped.values()]
})
const allBoundaryGroupsExpanded = computed(() => compactBoundaryGroups.value.length > 0
  && compactBoundaryGroups.value.every(group => expandedBoundaryGroups.value.has(group.key)))
const boundaryGroupExpanded = key => expandedBoundaryGroups.value.has(key)
function toggleBoundaryGroup(key) {
  const next = new Set(expandedBoundaryGroups.value)
  if (next.has(key)) next.delete(key)
  else next.add(key)
  expandedBoundaryGroups.value = next
}
function toggleAllBoundaryGroups() {
  expandedBoundaryGroups.value = allBoundaryGroupsExpanded.value
    ? new Set()
    : new Set(compactBoundaryGroups.value.map(group => group.key))
}
const mesh = computed(() => Boolean(MESH_PROPERTY_NODES[props.selected]))
function stageCounts(cells) {
  try {
    props.editor.stageStep(cells.reduce((draft,n,i)=>changeStepSetting(draft,'cells:'+i,n),config.value))
    error.value=''
  } catch (e) { error.value=e.message }
}
const geometry = computed(() => props.selected === 'geom_params')
const compactGeometry = computed(() => geometry.value || props.selected === 'geom_materials'
  || props.selected === 'bc_overview' || props.selected.startsWith('bc_'))
const boundaryRows = computed(() => stepPatchNames.map(name => ({
  name,
  role: config.value.boundaries?.find(row => row.name === name)?.parameters.role?.value || 'unknown',
})))
const monitors = computed(() => props.selected === 'monitor_overview')
watch(() => props.selected, () => { expandedBoundaryGroups.value = new Set() })
function stage(key, value) {
  try { props.editor.stageStep(changeStepSetting(config.value, key, value)); error.value = '' }
  catch (e) { error.value = e.message }
}
function settingState(key, value) {
  if (value == null || value === '') return 'warning'
  const saved = key === 'fluid' ? props.configuration.intent.fluid?.value
    : key === 'step_height_m' ? props.configuration.backward_step.step_height_m
      : key.startsWith('cells:') ? props.configuration.backward_step.cells[Number(key.split(':')[1])]
        : props.configuration.parameters[key]?.value
  return JSON.stringify(value) === JSON.stringify(saved) ? '' : 'modified'
}
function openSource(path, preferEditor = false) { emit('open-source', { ...propertySource(path, props.selected, 'Related files'), preferEditor }) }
const cellLabels = ['Startup cells X', 'Upstream cells X', 'Near-step cells X', 'Downstream cells X', 'Upper cells Y', 'Lower cells Y']
function fieldSource(key) {
  if (group.value === 'material') return 'constant/transportProperties'
  if (group.value === 'control') return 'system/controlDict'
  if (group.value === 'solution') return 'system/fvSolution'
  if (key.includes('pressure')) return '0/p'
  if (key.includes('omega')) return '0/omega'
  if (key.endsWith('_k')) return '0/k'
  return '0/U'
}
</script>
<template>
  <div data-case-configuration data-testid="rans-step-properties" class="space-y-2">
    <section v-if="mesh" :data-testid="selected === 'mesh_overview' ? 'sst-mesh-overview' : undefined">
    <MeshProperties :workflow="workflow" :selected="selected" :preparation="session?.evidence?.preparation"
      @open-source="emit('open-source', $event)">
      <template #controls>
        <MeshResolution kind="step" :base="configuration.backward_step.cells" :cells="config.backward_step.cells" @change="stageCounts" />
        <PropertyGroup title="Cell counts">
          <PropertyRow v-for="(label, i) in cellLabels" :key="label" :label="label" :model-value="config.backward_step.cells[i]" :state="settingState(`cells:${i}`, config.backward_step.cells[i])"
            editor="number" :step="1" :min="1" :max="200" @update:model-value="stage(`cells:${i}`, $event === '' ? null : $event)" />
        </PropertyGroup>
      </template>
      <ManagedMeshActions v-if="selected === 'mesh_overview'" :editor="editor" task-test-id="sst-mesh-task" />
    </MeshProperties>
    </section>
    <template v-else-if="geometry">
      <PropertyGroup title="Definition">
        <PropertyRow label="Step height" input-label="Step height (m)" :model-value="config.backward_step.step_height_m" :state="settingState('step_height_m', config.backward_step.step_height_m)" unit="m"
          editor="number" :min="0" :max="10" @update:model-value="stage('step_height_m', $event === '' ? null : $event)" />
      </PropertyGroup>
      <PropertyGroup title="Cell counts">
        <PropertyRow v-for="(label, i) in cellLabels" :key="label" :label="label" :model-value="config.backward_step.cells[i]" :state="settingState(`cells:${i}`, config.backward_step.cells[i])"
          editor="number" :step="1" :min="1" :max="200" @update:model-value="stage(`cells:${i}`, $event === '' ? null : $event)" />
      </PropertyGroup>
    </template>
    <template v-else-if="monitors">
      <PropertyGroup title="Monitors">
        <PropertyRow label="Residual fields" model-value="p, U, k, omega" />
        <PropertyRow label="Volume flow" model-value="inlet + outlet" unit="m³/s" />
        <PropertyRow label="Downstream probe" model-value="U, kinematic p" />
      </PropertyGroup>
      <PropertyGroup title="Definitions" :open="false">
        <p class="px-2 py-1 text-[10px]">{{ stepMonitorNames.join(', ') }}. Flow uses outward flux; the inlet is negative. The finite empty-direction thickness is included. The downstream probe is at (4h, 0.5h, 0.5h). Startup alone does not establish convergence or reattachment.</p>
      </PropertyGroup>
    </template>
    <PropertyGroup v-else-if="selected === 'bc_overview'" title="Boundary roles" data-testid="compact-boundary-roles">
      <PropertyRow v-for="row in boundaryRows" :key="row.name" :label="row.name" :model-value="row.role" />
    </PropertyGroup>
    <section v-else-if="compactBoundary" data-testid="compact-boundary-properties" class="space-y-2">
      <PropertyRow label="Role" :model-value="patchRole || 'unknown'" />
      <button type="button" class="text-[10px] text-blue-700" data-testid="expand-boundary-groups" :disabled="!compactBoundaryGroups.length" @click="toggleAllBoundaryGroups">
        {{ allBoundaryGroupsExpanded ? 'Collapse all' : 'Expand all' }}
      </button>
      <section v-for="fieldGroup in compactBoundaryGroups" :key="fieldGroup.key" class="field-group">
        <button type="button" class="field-heading" :aria-expanded="boundaryGroupExpanded(fieldGroup.key)"
          :aria-label="boundaryGroupExpanded(fieldGroup.key) ? 'Collapse ' + fieldGroup.label + ' fields' : 'Expand ' + fieldGroup.label + ' fields'"
          data-testid="boundary-field-group" @click="toggleBoundaryGroup(fieldGroup.key)">
          <span aria-hidden>{{ boundaryGroupExpanded(fieldGroup.key) ? '▾' : '▸' }}</span>{{ fieldGroup.label }}
        </button>
        <template v-if="boundaryGroupExpanded(fieldGroup.key)">
          <PropertyRow v-for="row in fieldGroup.rows" :key="row.key" :label="row.label" :input-label="row.ariaLabel"
            :model-value="row.value" :state="row.editable ? settingState(row.key, row.value) : ''" :editor="row.editable ? 'number' : ''" :unit="row.unit"
            :source="`0/${fieldGroup.label}`" @open-source="openSource" @update:model-value="stage(row.key, $event)" />
        </template>
      </section>
    </section>
    <PropertyGroup v-else-if="selected === 'solver_schemes'" title="Discretization">
      <PropertyRow label="Time" model-value="steadyState" />
      <PropertyRow label="Gradient" model-value="Gauss linear" />
      <PropertyRow label="U, k, omega convection" model-value="bounded Gauss upwind" />
      <PropertyRow label="Laplacian / snGrad" model-value="corrected" />
      <PropertyRow label="Wall distance" model-value="meshWave" />
      <PropertyRow label="Source" model-value="system/fvSchemes" source="system/fvSchemes" @open-source="openSource" />
    </PropertyGroup>
    <template v-else>
      <PropertyGroup :title="group === 'material' ? 'Material' : group === 'control' ? 'Iteration and output' : group === 'solution' ? 'Convergence' : 'Initial values'">
        <PropertyRow v-if="group === 'material'" label="Fluid name" :model-value="config.intent.fluid?.value || ''" editor="text" @update:model-value="stage('fluid', $event)" />
        <PropertyRow v-for="[key, field] in fields" :key="key" :label="field[0]" :unit="field[1]"
          :model-value="config.parameters[key]?.value" :state="settingState(key, config.parameters[key]?.value)" editor="number" :step="group === 'control' ? 1 : 'any'"
          :source="fieldSource(key)" @open-source="openSource" @update:model-value="stage(key, $event)" />
      </PropertyGroup>
      <PropertyNotice v-if="group === 'control'">SIMPLE uses iteration indices; write cadence is measured in iterations.</PropertyNotice>
      <PropertyNotice v-if="group === 'initial' || group === 'outlet'">Pressure is kinematic p (m²/s²).</PropertyNotice>
    </template>
    <template v-if="!mesh && !compactGeometry">
      <PropertyActions>
        <button :disabled="!editor || editor.stepBusy || editor.stepDirty" @click="editor.prepare('preview')">Show file changes</button>
        <button :disabled="!editor || editor.stepBusy || editor.stepDirty" @click="editor.readNativeValues()">Read file values</button>
      </PropertyActions>
      <template v-if="editor?.stepPreview">
        <details v-for="change in editor.stepPreview.changes" :key="change.name"><summary>{{ change.name }}</summary><pre>{{ change.diff || change }}</pre></details>
        <PropertyActions><button data-primary :disabled="editor.stepBusy || editor.stepDirty" @click="editor.prepare('apply')">Apply reviewed native files</button></PropertyActions>
      </template>
      <template v-if="editor?.stepAdoption">
        <details><summary>Review native values</summary><pre>{{ editor.stepAdoption.adoption }}</pre></details>
        <PropertyActions><button v-if="editor.stepAdoption.adoption?.status === 'review_required'" :disabled="editor.stepBusy || editor.stepDirty" @click="editor.adoptNativeValues()">Adopt reviewed values</button></PropertyActions>
      </template>
    </template>
    <PropertyGroup title="Case context" :open="false">
      <PropertyRow label="Application" model-value="simpleFoam" />
      <PropertyRow label="Physics" model-value="k–ω SST" />
      <PropertyRow label="Version" model-value="OpenFOAM v2206" />
    </PropertyGroup>
    <PropertyNotice v-if="editor?.stepError || error" tone="error">{{ editor?.stepError || error }}</PropertyNotice>
  </div>
</template>
<style scoped>
.field-group { min-width:0; container-type:inline-size; }
.field-heading { display:flex; align-items:center; gap:5px; width:100%; min-height:26px; padding:3px 0; font-size:12px; color:#364763; font-weight:var(--wb-weight-heading); text-align:left; }
.field-heading::after { content:''; flex:1; border-top:1px solid #dce4ef; }
.field-heading:hover { color:#1d4ed8; }
pre { white-space:pre-wrap; overflow-wrap:anywhere; max-height:180px; overflow:auto; font-size:10px; }
</style>
