<script setup>
import NativeFileButton from './NativeFileButton.vue'
import { computed, ref, watch } from 'vue'
import axios from 'axios'
import { ExternalLink } from '@lucide/vue'
import { catalogLabel, uiText } from '../i18n/index.js'
import { navigationNodes } from '../utils/caseNavigation.js'
import { numericsEntriesFor, registryNodesFor, registryPhysicsFor } from '../utils/treeNavigationModel.js'
import { setupActionRows, setupSectionTitle, setupTasks, setupTemplateRows, setupText } from '../utils/guidedSetup.js'
import GuidedTaskPanel from './GuidedTaskPanel.vue'

const props = defineProps({
  section: { type: String, required: true },
  casePath: { type: String, default: '' },
  saved: { type: Object, default: null },
  workflow: { type: Object, default: () => ({}) },
  navigation: { type: Object, default: null },
})
const emit = defineEmits(['reference', 'navigate', 'open-source', 'settings-menu'])
const saved = computed(() => props.casePath && props.saved?.case_path === props.casePath && props.saved.revision ? props.saved : null)
const nativeNavigation = computed(() => props.navigation?.casePath === props.casePath ? navigationNodes(props.navigation) : [])
const records = computed(() => registryNodesFor(props.navigation?.casePath === props.casePath ? props.navigation : null, props.workflow))
const models = computed(() => registryPhysicsFor(records.value, props.workflow))
const configuration = computed(() => saved.value?.configuration?.configuration)
const application = computed(() => saved.value?.controls?.application || saved.value?.workflow?.solverConfig?.application || '')
const tasks = computed(() => setupTasks(props.section, application.value))

const regionEvidence = ref(null)
const selectedRegion = ref('')
watch(() => props.casePath, () => { selectedRegion.value = '' })
const regionLoading = ref(false)
const regionUnavailable = ref(false)

watch([() => props.section, () => props.casePath, () => saved.value?.revision], async ([section, casePath, revision], _, cleanup) => {
  regionEvidence.value = null
  regionLoading.value = false
  regionUnavailable.value = false
  if (section !== 'regions_interfaces' || !casePath || !revision) return
  const controller = new AbortController()
  cleanup(() => controller.abort())
  regionLoading.value = true
  try {
    const { data } = await axios.get('/api/case/regions', {
      params: { case_path: casePath, time_name: '0' },
      signal: controller.signal,
    })
    if (controller.signal.aborted) return
    if (data?.revision === revision) regionEvidence.value = data
    else regionUnavailable.value = true
  } catch {
    if (!controller.signal.aborted) regionUnavailable.value = true
  } finally {
    if (!controller.signal.aborted) regionLoading.value = false
  }
}, { immediate: true })

function nativeRefs(section) {
  return nativeNavigation.value.find(node => node.id === section)?.refs || []
}

function sourceInspection(ref, context) {
  return { inspect: true, inspectLabel: setupText('Open source', '打开源文件'),
    inspectTitle: uiText('project.inspectFile', { path: ref.path }), sourceRef: ref, sourceContext: context }
}

function sourceRow(ref) {
  const context = props.section === 'numerics' ? numericEntries.value.find(row => row.path === ref.path)?.context
    : props.section === 'initial' ? 'ics' : props.section
  const readable = ['present', 'generated'].includes(ref.status)
  const detail = ref.status === 'unsupported'
    ? setupText('Cannot inspect this file', '无法检查此文件')
    : readable ? setupText('Saved file', '已保存文件') : setupText('File not found', '未找到文件')
  return { id: ref.path, label: ref.path, detail, ...(readable && ref.path !== '0' ? sourceInspection(ref, context) : {}) }
}

function physicsRows() {
  const rows = []
  if (application.value) rows.push({ label: uiText('run.application'), detail: application.value })
  const evidencedModels = nativeNavigation.value.find(node => node.id === 'physics')?.children || []
  for (const model of evidencedModels) {
    const files = model.refs.filter(ref => ['present', 'generated'].includes(ref.status))
    rows.push({
      id: model.id,
      label: catalogLabel('physics', 'node_' + model.id, model.label),
      detail: files.map(ref => ref.path).join(' · ') || setupText('No matching native file', '未找到对应原生文件'),
      ...(files.length ? sourceInspection(files[0], model.context || 'solver_physics') : {}),
    })
  }
  if (!evidencedModels.length) {
    const detail = nativeNavigation.value.length
      ? setupText('No model identified from saved files.', '未从已保存的文件识别物理模型。')
      : setupText('Native model catalog unavailable.', '暂未取得原生模型目录。')
    rows.push({ label: setupText('Model evidence', '模型依据'), detail })
  }
  return rows
}

function regionRows() {
  const evidence = regionEvidence.value
  const rows = []
  const hasMesh = saved.value?.has_mesh ?? saved.value?.case_status?.has_mesh
  const allRegions = evidence?.regions || []
  const regions = selectedRegion.value ? allRegions.filter(region => region.name === selectedRegion.value) : allRegions
  const hasRegionalPatches = regions.some(region => region.patches?.length)
  const label = setupText('Native mesh', '原生网格')
  if (hasMesh === false) rows.push({ label, detail: hasRegionalPatches
    ? setupText('Some regional meshes are available.', '部分区域已有网格。')
    : setupText('No saved mesh.', '尚无已保存的网格。') })
  for (const row of regions) {
    const type = { fluid: setupText('fluid', '流体'), solid: setupText('solid', '固体') }[row.kind] || setupText('type unknown', '类型未识别')
    const detail = row.patches?.length
      ? setupText(`${type} · ${row.patches.length} mesh patches`, `${type} · ${row.patches.length} 个网格面组`)
      : row.native_source
        ? setupText(`${type} · no mesh patches detected`, `${type} · 未识别网格面组`)
        : setupText(`${type} · saved assignment only`, `${type} · 仅保存了区域分配`)
    rows.push({ id: `region:${row.name}`, label: row.name, detail })
  }
  if (evidence && !regions.length && hasMesh) {
    const boundary = nativeRefs('regions_interfaces').find(ref => ref.path === 'constant/polyMesh/boundary' && ref.status === 'present')
    rows.push({ label, detail: boundary
      ? setupText('Single-region boundary detected.', '已识别单区域边界。')
      : setupText('Mesh exists. No named native regions were identified.', '已有网格，尚未识别命名的原生区域。') })
  }
  const model = configuration.value?.region_model
  for (const row of model?.regions || []) {
    if ((!selectedRegion.value || row.name === selectedRegion.value) && !allRegions.some(item => item.name === row.name))
      rows.push({ id: `assignment:${row.name}`, label: row.name, detail: setupText('Saved region assignment', '已保存的区域分配') })
  }
  const interfaces = evidence?.interfaces ?? model?.interfaces ?? []
  for (const pair of interfaces) {
    if (selectedRegion.value && ![pair.side_a.region, pair.side_b.region].includes(selectedRegion.value)) continue
    const sides = [pair.side_a, pair.side_b].map(side => `${side.region}/${side.patch}`).join(' ↔ ')
    const status = pair.status === 'patches_present'
      ? setupText('Both patches found', '已找到两侧面组')
      : pair.status === 'needs_mapping'
        ? setupText('Missing mesh patch', '缺少网格面组')
        : setupText('Saved interface assignment', '已保存的接口分配')
    rows.push({ id: `interface:${pair.name}`, label: pair.name, detail: `${sides} · ${status}` })
  }
  for (const pair of evidence?.native_interfaces || []) {
    if (selectedRegion.value && !pair.sides.some(side => side.region === selectedRegion.value)) continue
    const sides = pair.sides.map(side => `${side.region}/${side.patch}`)
    const mapping = pair.reciprocal
      ? setupText('Reciprocal mesh patch references', '网格面组相互引用')
      : setupText('Peer mesh patch reference needs review', '需核对对侧网格面组引用')
    const detail = pair.sides.map((side, index) => {
      const temperature = side.temperature
      const field = [temperature.path, temperature.type, temperature.kappaMethod, temperature.Tnbr && `Tnbr ${temperature.Tnbr}`].filter(Boolean)
      if (!temperature.type) field.push(setupText('No explicit T condition found', '未找到显式 T 边界条件'))
      return [sides[index], side.mesh_patch_type, ...field].filter(Boolean).join(' · ')
    })
    rows.push({ id: `native-region-interface:${sides.join(':')}`, label: sides.join(pair.reciprocal ? ' ↔ ' : ' → '), detail: [mapping, ...detail].join('\n') })
  }
  const nativeInterfaces = nativeNavigation.value.find(node => node.id === 'regions_interfaces')?.sectionEvidence?.patches || []
  for (const patch of nativeInterfaces) {
    rows.push({ id: `mesh-interface:${patch.name}`, label: patch.name,
      detail: [patch.type, patch.peer && `↔ ${patch.peer}`].filter(Boolean).join(' ') })
  }
  if (regionUnavailable.value) rows.push({ label, detail: setupText('Region evidence unavailable for this revision.', '暂时无法读取此版本的区域依据。') })
  return [...rows, ...nativeRefs('regions_interfaces').filter(ref => ref.status === 'present').map(sourceRow)]
}

function parameterRows(entries) {
  const parameters = configuration.value?.parameters || {}
  return entries.flatMap(([key, label]) => {
    const parameter = parameters[key]
    if (parameter?.value == null || parameter.value === '') return []
    const value = Array.isArray(parameter.value) ? `(${parameter.value.join(' ')})` : parameter.value
    const detail = [setupText('Saved intent', '已保存的设定'), [value, parameter.unit].filter(part => part !== undefined && part !== '').join(' ')]
    return [{ id: `parameter:${key}`, label, detail: detail.join(' · ') }]
  })
}

function numericsRows() {
  const controls = saved.value?.controls || {}
  const entries = [
    ['start_from', 'startFrom'], ['start_time', 'startTime'], ['end_time', 'endTime'], ['delta_t', 'deltaT'],
    ['write_control', 'writeControl'], ['write_interval', 'writeInterval'], ['adjust_time_step', 'adjustTimeStep'], ['max_co', 'maxCo'],
  ]
  return [
    ...entries.filter(([key]) => controls[key] !== undefined).map(([key, label]) => ({
      id: `control:${key}`, label, detail: String(controls[key]),
    })),
    ...parameterRows(configuration.value?.backward_step ? [
      ['max_iterations', setupText('Maximum SIMPLE iterations', 'SIMPLE 最大迭代数')],
      ['write_interval', setupText('Write fields every', '场量写出间隔')],
      ['residual_tolerance', setupText('Residual tolerance', '残差容差')],
      ['velocity_relaxation', setupText('Velocity relaxation', '速度松弛因子')],
      ['turbulence_relaxation', setupText('Turbulence relaxation', '湍流松弛因子')],
    ] : [
      ['end_time', 'endTime'], ['delta_t', 'deltaT'], ['write_interval', 'writeInterval'],
    ]),
    ...nativeRefs('numerics').map(sourceRow),
  ]
}

import { solverClient } from '../lib/solverClient'
import { fieldUnits } from '../lib/boundaryPresentation'
const initialFields = ref([])
watch(() => [props.section, props.casePath, saved.value?.revision], async (_, __, cleanup) => {
  initialFields.value = []
  if (props.section !== 'initial' || !props.casePath) return
  const controller = new AbortController()
  cleanup(() => controller.abort())
  try {
    const { data } = await solverClient.sourceFields({case_path:props.casePath, context:'bc_overview'}, {signal:controller.signal})
    if (controller.signal.aborted) return
    initialFields.value = data.fields.filter(row => row.internal_field || row.status === 'missing').map(row => {
      const units = fieldUnits[row.dimensions?.replace(/[\[\]]/g,'').trim().replace(/\s+/g,' ')] || ''
      const value = row.internal_field ? row.internal_field + ' ' + units : setupText('Required field missing','缺少必要场')
      return {id:row.relative_path, label:row.field, detail:value + ' · ' + row.relative_path,
        ...(row.internal_field ? sourceInspection({path:row.relative_path,status:'present'},'ics') : {})}
    })
  } catch { /* The saved source references remain available. */ }
}, {immediate:true})

function initialRows() {
  const initial = saved.value?.workflow?.initial || {}
  return [
    ...(initial.uniform_defaults || []).filter(row => row.field).map((row, index) => ({
      id: `uniform:${index}`, label: row.field,
      detail: setupText(`Saved intent · ${row.value ?? '—'}`, `已保存的设定 · ${row.value ?? '—'}`),
    })),
    ...(initial.regions || []).filter(row => row.name).map((row, index) => ({
      id: `localized:${index}`, label: row.name,
      detail: setupText('Saved localized setting', '已保存的局部设置'),
    })),
    ...parameterRows([
      ['initial_velocity', configuration.value?.backward_step ? 'Ux' : 'U'],
      ['initial_pressure', 'p'], ['initial_temperature', 'T'], ['initial_k', 'k'], ['initial_omega', 'omega'],
    ]),
    ...initialFields.value,
    ...nativeRefs('initial_conditions').filter(row => row.path !== '0' || !initialFields.value.length)
      .map(row => row.path === 'system/setFieldsDict' && row.status === 'missing'
        ? {id:row.path,label:row.path,detail:setupText('Optional · not configured','可选 · 未设置')} : sourceRow(row)),
  ]
}

const currentRows = computed(() => {
  if (!saved.value)
    return [{ label: setupText('Saved Case', '已保存算例'), detail: setupText('No saved evidence is available yet.', '暂未取得已保存的算例数据。') }]
  return { physics: physicsRows, regions_interfaces: regionRows, numerics: numericsRows, initial: initialRows }[props.section]()
})

const numericEntries = computed(() => numericsEntriesFor(records.value))
const readable = ref => ['present', 'generated'].includes(ref.status)

function showNumericsMenu(event, entry) {
  emit('settings-menu', {
    event,
    kind: 'solver',
    id: entry.regional ? entry.path : entry.context,
    label: entry.label,
    options: { file: entry.path, suggestion: !entry.regional },
  })
}

function showPhysicsMenu(event, model) {
  emit('settings-menu', {
    event,
    kind: 'solver',
    id: model.id,
    label: catalogLabel('physics', 'node_' + model.id, model.label),
    options: { suggestion: false },
  })
}

function contextMenuKey(event) {
  return event.key === 'ContextMenu' || (event.shiftKey && event.key === 'F10')
}

function openFile(ref, context = props.section, preferEditor = true) {
  emit('open-source', {
    context,
    title: setupSectionTitle(props.section),
    initialPath: ref.path,
    fileRefs: [ref],
    preferEditor: preferEditor && Boolean(ref.editable),
    readOnly: !ref.editable,
  })
}

function inspect(row) {
  if (row.sourceRef) openFile(row.sourceRef, row.sourceContext)
}
</script>

<template>
  <GuidedTaskPanel
    :key="casePath + section"
    :title="setupSectionTitle(section)"
    :case-path="casePath"
    :actions="setupActionRows(section, tasks.actionIds)"
    :action-group="section === 'physics' ? uiText('physics.selection') : undefined"
    :template-rows="setupTemplateRows(tasks.templateIds)"
    :current-rows="currentRows"
    :revision="saved?.revision || ''"
    :loading="regionLoading"
    @reference="emit('reference', $event)"
    @inspect="inspect"
  >
    <template #current-controls>
      <label v-if="section === 'regions_interfaces' && (regionEvidence?.regions?.length || 0) > 1"
        class="flex items-center gap-2 px-4 py-2 text-xs text-slate-700">
        {{ setupText('Region', '区域') }}
        <select v-model="selectedRegion" class="rounded border border-slate-300 bg-white px-2 py-1">
          <option value="">{{ setupText('All regions', '所有区域') }}</option>
          <option v-for="region in regionEvidence.regions" :key="region.name" :value="region.name">{{ region.name }}</option>
        </select>
      </label>
    </template>
    <div v-if="section === 'physics' && models.length" class="flex flex-wrap gap-2">
      <button v-for="model in models" :key="model.id" type="button"
        class="rounded border border-slate-300 px-2 py-1 text-slate-700 hover:border-blue-500"
        @click="emit('navigate', model.propertyNode || model.id)"
        @contextmenu="showPhysicsMenu($event, model)"
        @keydown="contextMenuKey($event) && showPhysicsMenu($event, model)">
        {{ catalogLabel('physics', 'node_' + model.id, model.label) }}
      </button>
    </div>

    <div v-else-if="section === 'numerics'" class="grid gap-1.5">
      <div v-for="entry in numericEntries" :key="entry.path" class="flex flex-wrap items-center gap-1.5">
        <NativeFileButton :source="entry.path" :disabled="entry.regional && !readable(entry)" :inspect-only="entry.editable === false"
          class="rounded border border-slate-300 px-2 py-1 text-slate-700 hover:border-blue-500 disabled:opacity-50"
          @open-source="(_, preferEditor) => entry.regional || preferEditor ? openFile({ ...entry, editable: entry.editable ?? true }, entry.context, preferEditor) : emit('navigate', entry.context)"
          @contextmenu="showNumericsMenu($event, entry)" @keydown="contextMenuKey($event) && showNumericsMenu($event, entry)">
          {{ entry.label }}
        </NativeFileButton>
        <button v-if="!entry.regional" type="button" :aria-label="uiText('project.inspectFile', {path: entry.path})"
          :title="uiText('project.inspectFile', {path: entry.path})" :disabled="entry.status === 'missing' || entry.status === 'unsupported'"
          @click="openFile({ ...entry, editable: entry.editable ?? true }, entry.context)">
          <ExternalLink :size="13" aria-hidden="true" />
        </button>
      </div>
    </div>

    <button v-else-if="section === 'initial'" type="button"
      class="rounded border border-slate-300 px-2 py-1 text-slate-700 hover:border-blue-500"
      @click="emit('navigate', 'ic_regions')">
      {{ uiText('physics.localized') }}
    </button>
    <slot />
  </GuidedTaskPanel>
</template>
