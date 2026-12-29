<script setup>
import { uiText } from '../i18n/index.js'
import { computed, onScopeDispose, ref, watch } from 'vue'
import axios from 'axios'
import PropertyTabs from './PropertyTabs.vue'
import PropertyGroup from './PropertyGroup.vue'
import PropertyRow from './PropertyRow.vue'
import PropertyNotice from './PropertyNotice.vue'
import PropertyActions from './PropertyActions.vue'
import ChtVerification from './ChtVerification.vue'
import { twoLayerConfiguration } from '../utils/regionalBoundaries.js'

const props = defineProps({ workflow: Object, editor: Object })
const emit = defineEmits(['open-source'])
const page = ref('regions'), evidence = ref(null), error = ref(''), loading = ref(false), time = ref('0')
const pages = [{ id: 'regions', label: 'Regions' }, { id: 'interfaces', label: 'Interfaces' }, { id: 'files', label: 'Fields & checks' }]
const context = computed(() => props.editor?.boundaryContext)
const configuration = computed(() => context.value?.configuration || props.workflow.configurationDraft)
const model = computed(() => configuration.value?.region_model || { schema_version: 1, regions: [], interfaces: [] })
const disabled = computed(() => !context.value?.case_id || context.value.busy || context.value.incoming || context.value.invalid || !!configuration.value?.editor_origin)
let generation = 0, controller
async function inspect() {
  const stamp = ++generation
  controller?.abort(); controller = new AbortController()
  error.value = ''; evidence.value = null
  if (!props.workflow.geometry?.case_path) return
  loading.value = true
  try {
    const { data } = await axios.get('/api/case/regions', { params: { case_path: props.workflow.geometry.case_path, time_name: time.value }, signal: controller.signal })
    if (stamp === generation) evidence.value = data
  } catch (e) { if (stamp === generation && e.code !== 'ERR_CANCELED') error.value = String(e.response?.data?.detail || e.message) }
  finally { if (stamp === generation) loading.value = false }
}
watch([() => props.workflow.geometry?.case_path, () => props.workflow.configurationDraft, time], inspect, { immediate: true })
onScopeDispose(() => { generation++; controller?.abort() })
function change(edit) {
  if (disabled.value) return
  try {
    const next = structuredClone(JSON.parse(JSON.stringify(model.value)))
    edit(next)
    props.editor.stageRegionModel({ case_id: context.value.case_id, model: next })
    error.value = ''
  } catch (e) { error.value = e.message }
}
function setRegion(index, key, value) {
  change(next => {
    if (key === 'name') for (const pair of next.interfaces) for (const side of [pair.side_a, pair.side_b])
      if (side.region === next.regions[index].name) side.region = value
    next.regions[index][key] = ['physics', 'body_ids'].includes(key) ? value.split(',').map(s => s.trim()).filter(Boolean) : value
  })
}
function addRegion() {
  change(next => {
    let index = 1; while (next.regions.some(r => r.name === `region_${index}`)) index++
    next.regions.push({ name: `region_${index}`, kind: 'fluid', material: '', properties: {}, physics: [], body_ids: [], cell_zone: '', geometry_revision: props.workflow.geometry?.params?.studio_revision || '' })
  })
}
function addInterface() {
  change(next => {
    if (next.regions.length < 2) throw new Error('Assign two regions before pairing their patches.')
    let index = 1; while (next.interfaces.some(r => r.name === `interface_${index}`)) index++
    next.interfaces.push({ name: `interface_${index}`, kind: 'thermal', side_a: { region: next.regions[0].name, patch: 'interface' }, side_b: { region: next.regions[1].name, patch: 'interface' }, model: 'compressible::turbulentTemperatureCoupledBaffleMixed', parameters: {} })
  })
}
function open(path, preferEditor = false) { emit('open-source', { preferEditor, context: 'regions_interfaces', initialPath: path, title: 'Regions & Interfaces' }) }
</script>
<template>
  <div data-testid="region-properties" class="space-y-2">
    <PropertyTabs v-model="page" :items="pages" id="regions" panel-id="regions-panel" label="Region property pages" />
    <div id="regions-panel" role="tabpanel" :aria-labelledby="`regions-tab-${page}`" class="space-y-2">
      <PropertyNotice v-if="error" tone="error">{{ error }}</PropertyNotice>
      <template v-if="page === 'regions'">
        <PropertyGroup v-for="(region, index) in model.regions" :key="index" :title="region.name">
          <PropertyRow :label="uiText('common.name')" editor="text" :model-value="region.name" :disabled="disabled" @update:model-value="setRegion(index, 'name', $event)" />
          <PropertyRow :label="uiText('common.type')" editor="select" :options="['fluid', 'solid']" :model-value="region.kind" :disabled="disabled" @update:model-value="setRegion(index, 'kind', $event)" />
          <PropertyRow label="Material" editor="text" :model-value="region.material" placeholder="Not assigned" :disabled="disabled" @update:model-value="setRegion(index, 'material', $event)" />
          <PropertyRow label="Physics IDs" editor="text" :model-value="region.physics.join(', ')" :disabled="disabled" @update:model-value="setRegion(index, 'physics', $event)" />
          <PropertyRow label="CAD body IDs" editor="text" :model-value="region.body_ids.join(', ')" :disabled="disabled" @update:model-value="setRegion(index, 'body_ids', $event)" />
          <PropertyRow label="Cell zone" editor="text" :model-value="region.cell_zone" :disabled="disabled" @update:model-value="setRegion(index, 'cell_zone', $event)" />
          <PropertyRow v-for="(property, key) in region.properties" :key="key" :label="key" :unit="property.unit" :model-value="property.value" :hint="property.source" />
          <PropertyActions><button :disabled="disabled || model.interfaces.some(i => [i.side_a.region, i.side_b.region].includes(region.name))" @click="change(next => next.regions.splice(index, 1))">Remove region</button></PropertyActions>
        </PropertyGroup>
        <p v-if="!model.regions.length" class="text-xs text-slate-600">No region assignments. Native regions, if present, are listed under Fields & checks.</p>
        <PropertyActions><button :disabled="disabled" @click="addRegion">Add region</button></PropertyActions>
        <PropertyNotice>Assignments are configuration drafts. Save through the common Save action. CAD bodies, cell zones and physical regions keep separate identities; no mesh or native dictionary is generated here.</PropertyNotice>
      </template>
      <template v-else-if="page === 'interfaces'">
        <PropertyGroup v-for="(pair, index) in model.interfaces" :key="index" :title="pair.name">
          <PropertyRow :label="uiText('common.name')" editor="text" :model-value="pair.name" :disabled="disabled" @update:model-value="change(next => next.interfaces[index].name = $event)" />
          <PropertyRow label="Coupling" editor="text" :model-value="pair.kind" :disabled="disabled" @update:model-value="change(next => next.interfaces[index].kind = $event)" />
          <template v-for="side in ['side_a', 'side_b']" :key="side">
            <PropertyRow :label="side === 'side_a' ? 'Region A' : 'Region B'" editor="select" :options="model.regions.map(r => r.name)" :model-value="pair[side].region" :disabled="disabled" @update:model-value="change(next => next.interfaces[index][side].region = $event)" />
            <PropertyRow :label="side === 'side_a' ? 'Patch A' : 'Patch B'" editor="text" :model-value="pair[side].patch" :disabled="disabled" @update:model-value="change(next => next.interfaces[index][side].patch = $event)" />
          </template>
          <PropertyRow label="Native model" editor="text" :model-value="pair.model" :disabled="disabled" @update:model-value="change(next => next.interfaces[index].model = $event)" />
          <PropertyActions><button :disabled="disabled" @click="change(next => next.interfaces.splice(index, 1))">Remove interface</button></PropertyActions>
        </PropertyGroup>
        <PropertyActions><button :disabled="disabled || model.regions.length < 2" @click="addInterface">Pair regions</button></PropertyActions>
        <PropertyNotice>Custom model IDs remain editable. Mapping, compatible fields and conservation require native validation; a saved pair alone does not establish coupling.</PropertyNotice>
      </template>
      <template v-else>
        <ChtVerification v-if="twoLayerConfiguration(configuration)" :case-path="workflow.geometry?.case_path" :draft-dirty="context?.dirty || disabled" />
        <PropertyActions><button :disabled="loading" @click="inspect">Refresh evidence</button><select v-model="time" aria-label="Region field time"><option value="0">Initial time</option><option value="latest">Latest available</option></select></PropertyActions>
        <p v-if="loading" class="text-xs">Reading saved native files…</p>
        <PropertyGroup v-for="region in evidence?.regions || []" :key="region.name" :title="`${region.name} · ${region.kind}`">
          <PropertyRow label="Native source" :model-value="region.native_source" />
          <PropertyRow label="Mesh patches" :model-value="region.patches.length" :source="`constant/${region.name}/polyMesh/boundary`" @open-source="open" />
          <PropertyRow v-for="field in region.fields.fields" :key="field.relative_path" :label="field.field" :model-value="`${field.field_class || 'Unknown'} · ${field.status}`" :state="field.status === 'missing' ? 'warning' : ''" :source="['0', '0.orig'].includes(field.time_name) && field.status !== 'missing' ? field.relative_path : ''" :hint="`${field.relative_path} · ${field.dimensions || 'Unknown dimensions'}`" @open-source="open" />
        </PropertyGroup>
        <PropertyGroup v-if="evidence?.issues.length" title="Needs review">
          <div v-for="issue in evidence.issues" :key="`${issue.object}:${issue.field}`" class="p-2 text-xs"><strong>{{ issue.object }}</strong> · {{ issue.message }}<p>{{ issue.action }}</p><button class="text-blue-700" @click="open(issue.field)">{{ issue.field }}</button></div>
        </PropertyGroup>
        <p v-if="evidence && !evidence.regions.length" class="text-xs text-slate-600">No physical regions found. A single-region Case does not require regionProperties.</p>
      </template>
    </div>
  </div>
</template>
