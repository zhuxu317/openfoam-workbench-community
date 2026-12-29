<script setup>
import { computed, nextTick, onScopeDispose, reactive, ref, watch } from 'vue'
import axios from 'axios'
import { Sparkles } from '@lucide/vue'
import { setupText as tr } from '../utils/guidedSetup.js'
import { physicsLabel, physicsUnits, physicsDraft, currentPreset, physicsDetails } from '../utils/physicsPresets.js'
import PropertyGroup from './PropertyGroup.vue'
import PropertyRow from './PropertyRow.vue'
import PropertyActions from './PropertyActions.vue'
import PropertyNotice from './PropertyNotice.vue'

const props = defineProps({ group:Object, editor:Object, casePath:String, blocked:Boolean })
const emit = defineEmits(['navigate','reference'])
const section = computed(() => props.group?.details.setup_task)
const context = computed(() => props.editor?.boundaryContext)
const config = computed(() => context.value?.configuration)
const revision = computed(() => context.value?.case_path === props.casePath && context.value?.revision)
const catalog = ref(null), loading = ref(false), error = ref(''), reviewing = ref(null), reviewCard = ref(null)
const regions = computed(() => {
  const rows = catalog.value?.regions || []
  const eligible = rows.filter(row => row[section.value]?.length)
  return eligible.length ? eligible : rows
})
const regionNames = reactive(new Map()), proposals = reactive(new Map())
const sectionKey = computed(() => JSON.stringify([props.casePath, context.value?.case_id, section.value]))
const region = computed(() => regions.value.find(row => row.name === regionNames.get(sectionKey.value)) || regions.value[0])
const scope = computed(() => JSON.stringify([sectionKey.value, region.value?.name]))
const local = computed(() => proposals.get(scope.value))
const current = computed(() => region.value && section.value ? currentPreset(config.value, section.value, region.value) : '')
const preset = computed(() => local.value?.preset ?? current.value)
const choices = computed(() => region.value?.[section.value] || [])
const draft = computed(() => region.value && section.value && config.value
  ? physicsDraft(config.value, catalog.value, section.value, region.value, preset.value, local.value?.edits)
  : {rows:[],changes:[],errors:[],checks:[],required:[]})
const identityChanged = computed(() => {
  const saved = catalog.value?.regions || []
  const assigned = config.value?.region_model?.regions || []
  return saved.filter(row => row.name).length !== assigned.length || assigned.some(item => !saved.some(row =>
    row.name === item.name && row.kind === item.kind && row.material === (item.material || '') &&
    JSON.stringify(row.physics) === JSON.stringify(item.physics || [])))
})
const stale = computed(() => !!local.value && (local.value.revision !== revision.value || local.value.captured !== JSON.stringify(config.value)))
const blocked = computed(() => !config.value || !catalog.value?.adapter || !context.value?.case_id ||
  props.blocked || identityChanged.value || context.value.busy || context.value.invalid || context.value.incoming ||
  catalog.value.profile !== config.value.solver_profile || catalog.value.revision !== revision.value ||
  (catalog.value.adapter === 'box' && !context.value.form) || stale.value)
const native = computed(() => region.value?.native)
const title = computed(() => props.group?.label)
const numbers = computed(() => draft.value.rows.filter(row => row.key !== 'turbulence_model'))
const showNumber = value => Number.isFinite(value) ? Number(value.toPrecision(7)) : value ?? '—'
const canPreview = computed(() => !blocked.value && draft.value.changes.length && !draft.value.errors.length)
const savedRegion = computed(() => config.value?.region_model?.regions?.find(r => r.name === region.value?.name))
const reviewText = {
  sst:['Check inlet k and ω, kqRWallFunction, omegaWallFunction, nut and wall resolution.', '核对入口 k、ω，kqRWallFunction、omegaWallFunction、nut 及近壁分辨率。'],
  epsilon:['Check inlet k and ε, epsilonWallFunction, nut and wall resolution.', '核对入口 k、ε，epsilonWallFunction、nut 及近壁分辨率。'],
  intensity:['Uniform inlet estimate with Cμ = 0.09. Check the inlet speed and length scale.', '均匀入口估算，Cμ = 0.09。请核对入口速度与长度尺度。'],
  no_speed:['No verified inlet speed. Enter direct turbulence values and check the patch.', '没有可核实的入口速度，请直接输入湍流量并核对边界。'],
  laminar:['Check viscosity and the laminar assumption.', '核对黏度和层流假设。'],
  les:['Check 3D mesh resolution, time step, inlet fluctuations and cubeRootVol filter width before use.', '请先核对三维网格分辨率、时间步长、入口脉动和 cubeRootVol 滤波尺度。'],
  inactive:['Other model coefficients stay in the configuration. Review fields and boundary conditions separately.', '其他模型系数保留在配置内。请单独核对场与边界条件。'],
  isothermal:['Check fluid properties. This solver has no temperature equation.', '核对流体物性。此求解器无温度方程。'],
  single:['Check energy, inlet temperature and thermal walls.', '核对能量方程、入口温度与壁面热条件。'],
  conjugate:['Review both coupled temperature patches and heat balance before native preparation.', '准备原生文件前请检查双侧温度耦合面和热平衡。'],
  fixed:['The two-layer adapter fixes laminar flow and material properties.', '双层板适配器限定层流及固定物性。'],
  heat_source:['Verify the aluminium heat_source wall, power mode and energy equation.', '核对 aluminium 的 heat_source 壁面、功率模式和能量方程。'],
  rack_heat_load:['Per rack. No zone mapping yet. Check each heat source and the energy equation.', '每个机架的功率，尚未映射到区域。请核对各热源与能量方程。'],
  historical:['Historical FM Case. Inspect saved files only.', '历史 FM 算例，仅供检查已保存文件。'],
  identity:['Solver, runtime or time mode conflict. Review the profile and native files.', '求解器、运行版本或稳瞬态不一致，请核对配置及原生文件。'],
  model:['Custom or conflicting model. Inspect the current settings before changing physics.', '自定义模型或证据冲突，请先核对现有设置。'],
  regions:['Review fluid and solid regions, interfaces, inlet and thermal field evidence.', '请核对流固区域、接口、入口和温度场证据。'],
  unresolved:['Native input could not be verified. Inspect the dictionaries.', '无法核实原生输入，请检查字典。'],
  range:['Enter finite positive values. Intensity may not exceed 100%.', '请输入有限正数，强度不超过 100%。'],
  units:['Existing values or units conflict. Inspect the configuration first.', '已有数值或单位冲突，请先检查配置。'],
  plate:['Review the two-layer inputs. Use 250 ≤ cold < hot ≤ 600 K.', '核对双层板输入，要求 250 ≤ 冷壁 < 热壁 ≤ 600 K。'],
}
function message(key) {
  const row = reviewText[key]
  return row ? tr(...row) : tr('No matching preset. Review current files and advanced settings.', '无匹配预设，请查看当前文件及高级设置。')
}
let controller, generation = 0
async function inspect() {
  const stamp = ++generation
  controller?.abort()
  error.value = ''; catalog.value = null; reviewing.value = null; loading.value = false
  if (!section.value || !props.casePath || !revision.value) return
  controller = new AbortController()
  loading.value = true
  try {
    const { data } = await axios.get('/api/case/physics-presets', {
      params:{case_path:props.casePath,expected_revision:revision.value},signal:controller.signal,
    })
    if (stamp !== generation) return
    if (data.revision !== revision.value) throw new Error(tr('Case changed. Review the saved inputs.', '算例已变更，请核对保存版本。'))
    catalog.value = data
  } catch (e) {
    if (stamp === generation && !axios.isCancel(e)) error.value = String(e.response?.data?.detail?.message || e.response?.data?.detail || e.message)
  } finally { if (stamp === generation) loading.value = false }
}
watch([() => Boolean(section.value), () => props.casePath, revision, () => context.value?.case_id], inspect, {immediate:true})
watch(scope, () => { reviewing.value = null; if (catalog.value) error.value = '' })
onScopeDispose(() => { generation++; controller?.abort() })

function change(model, key, value) {
  if (blocked.value || !choices.value.includes(model)) return
  reviewing.value = null
  error.value = ''
  const edits = key ? { ...local.value?.edits, [key]:value } : {}
  proposals.set(scope.value, { preset:model, edits, revision:revision.value, captured:JSON.stringify(config.value) })
}
function cancel() {
  proposals.delete(scope.value)
  reviewing.value = null
  error.value = ''
}
async function preview() {
  if (!canPreview.value) return
  reviewing.value = { case_id:context.value.case_id, revision:revision.value, captured:local.value.captured, draft:draft.value }
  await nextTick()
  reviewCard.value?.scrollIntoView({ block:'nearest' })
}
function confirm() {
  if (!canPreview.value || !reviewing.value) return
  try {
    props.editor.stagePhysics(reviewing.value)
    cancel()
  } catch (e) { error.value = e.message }
}
function ask(event) {
  const group = props.group
  const details = physicsDetails(catalog.value, section.value, region.value, preset.value, draft.value, context.value.dirty)
  if (new TextEncoder().encode(JSON.stringify(details)).length > 7000) {
    error.value = tr('The physics selection is too large to reference. Review the current files.', '所选物理设置过大，请核对当前文件。')
    return
  }
  emit('reference', { target:'recommendation', casePath:props.casePath, sourceElement:event.currentTarget,
    prompt:tr('Review the attached Physics draft with units and dependencies. Suggest edits to this same group only. Wait for confirmation. No writes or runs.',
      '请根据所附物理设置草稿、单位和依赖，仅建议如何调整当前分组。等我确认，不要写入或运行。'),
    reference:{kind:group.kind, id:group.id, label:group.label, source:'physics', details} })
}
</script>
<template>
  <section v-if="section" data-case-configuration data-testid="physics-setup" class="physics-setup space-y-2">
    <PropertyNotice v-if="error" tone="error">{{ error }}</PropertyNotice>
    <PropertyNotice v-if="loading">{{ tr('Reading saved physics…', '读取已保存的物理设置…') }}</PropertyNotice>
    <PropertyNotice v-else-if="!revision" tone="warning">{{ tr('Open the saved Case to review physics.', '请打开已保存的算例以核对物理设置。') }}</PropertyNotice>
    <template v-if="catalog">
      <p class="caption">{{ catalog.profile || catalog.application || '—' }} · {{ catalog.mode === 'steady' ? tr('Steady', '稳态') : catalog.mode === 'transient' ? tr('Transient', '瞬态') : '—' }}
        · {{ catalog.version_source === 'environment_binding' ? tr('Bound', '已绑定') : tr('Target', '目标版本') }} {{ catalog.version || '—' }}</p>
      <PropertyNotice v-if="catalog.issues.length" tone="warning">{{ message(catalog.issues[0]) }}</PropertyNotice>
      <template v-if="region">
        <PropertyGroup :title="title">
          <PropertyRow v-if="region.name" :label="tr('Region', '区域')" :editor="regions.length > 1 ? 'select' : ''"
            :model-value="region.name" :options="regions.map(row => row.name)" @update:model-value="regionNames.set(sectionKey, $event)" />
          <PropertyRow v-if="section === 'thermal' && (savedRegion?.material || config?.materials?.length === 1 || config?.intent?.fluid?.value)"
            :label="tr('Material', '材料')" :model-value="savedRegion?.material || config?.materials?.[0]?.name || config?.intent?.fluid?.value" />
          <PropertyRow v-if="section === 'flow' && native.model" :label="tr('Native model', '原生模型')" :model-value="native.model" />
          <PropertyRow v-if="choices.length" :label="tr('Preset', '预设')" :editor="choices.length > 1 ? 'select' : ''"
            :options="[...(!current ? [{ value:'', label:tr('Choose model', '选择模型') }] : []), ...choices.map(value => ({value,label:physicsLabel(value)}))]"
            :model-value="choices.length > 1 ? preset : physicsLabel(preset)" :disabled="blocked"
            @update:model-value="$event ? change($event) : cancel()" />
          <PropertyRow v-if="section === 'flow' && native.speed" :label="tr('Inlet speed', '入口速度')" :model-value="showNumber(native.speed)" unit="m/s" />
          <PropertyRow v-if="section === 'thermal' && native.temperature" :label="tr('Native initial T', '原生初温')" :model-value="native.temperature" unit="K" />
          <PropertyRow v-if="section === 'other' && native.power != null" :label="tr('Native heat_source', '原生 heat_source')" :model-value="native.power" unit="W" />
          <PropertyRow v-if="section === 'other' && native.radiation && native.radiation !== 'none'" :label="tr('Radiation', '辐射')" :model-value="native.radiation" />
          <PropertyRow v-if="section === 'other' && native.mrf_zones?.length" :label="tr('MRF · cellZone', '旋转参考系 · cellZone')" :model-value="native.mrf_zones.join(', ')" />
          <PropertyRow v-for="row in numbers" :key="row.key" :label="physicsLabel(row.key)" :unit="physicsUnits(row.unit)"
            :state="row.changed ? 'modified' : ''" :editor="row.readOnly ? '' : 'number'" :disabled="blocked"
            :model-value="row.readOnly ? showNumber(row.value) : row.value" @update:model-value="change(preset, row.key, $event)" />
        </PropertyGroup>
        <PropertyNotice v-if="stale" tone="warning">{{ tr('Inputs changed. Cancel this preview and check the current values.', '输入已变更，请取消本次预览后核对当前值。') }}</PropertyNotice>
        <PropertyNotice v-else-if="!choices.length && !catalog.issues.length">{{ message('unsupported') }}</PropertyNotice>
        <PropertyNotice v-else-if="choices.length && blocked" tone="warning">{{ tr('Review pending edits and saved inputs before changing physics.', '请先核对未完成的编辑和已保存输入。') }}</PropertyNotice>
        <PropertyNotice v-else-if="draft.errors.length && preset" tone="warning">{{ message(draft.errors[0]) }}</PropertyNotice>
        <PropertyNotice v-if="section === 'flow' && catalog.mode === 'steady'">{{ tr('LES requires a transient solver, a 3D mesh, a time step and a filter scale.', 'LES 需要瞬态求解器、三维网格、时间步长和滤波尺度。') }}</PropertyNotice>
        <PropertyNotice v-if="preset === 'rack_heat_load'" tone="warning">{{ message(preset) }}</PropertyNotice>
        <div v-if="reviewing && !stale" ref="reviewCard" data-testid="physics-diff" class="space-y-2">
          <PropertyGroup :title="tr('Review changes', '核对变更') + ' · ' + (region.name || tr('Fluid', '流体'))">
            <PropertyRow v-for="row in draft.changes" :key="row.key" :label="physicsLabel(row.key)" :unit="physicsUnits(row.unit)"
              :model-value="(row.initial ?? '—') + ' → ' + row.value" />
            <p v-if="draft.required.length" class="caption">{{ tr('Check fields', '检查字段') }} · {{ draft.required.join(', ') }}</p>
            <p v-for="key in draft.checks" :key="key" class="caption">{{ message(key) }}</p>
            <p v-for="pair in config?.region_model?.interfaces || []" :key="pair.name" class="caption">{{ pair.side_a.patch }} ↔ {{ pair.side_b.patch }}</p>
          </PropertyGroup>
          <PropertyNotice>{{ tr('Adds to the engineering draft. Save stores configuration only. Native inputs and execution require separate review.', '确认后加入工程草稿。保存仅更新配置，原生输入与执行需单独核对。') }}</PropertyNotice>
        </div>
        <PropertyActions :class="{ 'review-actions':reviewing }">
          <button v-if="reviewing" data-primary data-testid="physics-confirm" :disabled="!canPreview" @click="confirm">{{ tr('Add to draft', '加入草稿') }}</button>
          <button v-else-if="choices.length && (numbers.some(r => !r.readOnly) || choices.length > 1)" data-primary data-testid="physics-preview" :disabled="!canPreview" @click="preview">{{ tr('Preview changes', '预览修改') }}</button>
          <button v-if="local" data-testid="physics-cancel" @click="cancel">{{ tr('Cancel', '取消') }}</button>
          <button data-testid="physics-ask" :disabled="stale || context?.incoming || context?.busy" @click="ask"><Sparkles :size="13" />{{ tr('Ask Codex','询问 Codex') }}</button>
        </PropertyActions>
        <PropertyNotice v-if="context?.dirty && !local">{{ tr('Unsaved configuration. Use Save to store the draft.', '配置尚未保存。请用顶部保存按钮保存草稿。') }}</PropertyNotice>
        <PropertyGroup v-if="section === 'flow' && native.fields?.length || section === 'thermal' && native.temperature"
          :title="tr('Native evidence', '原生证据')" :open="false">
          <PropertyRow :label="native.initial" :model-value="native.fields.join(', ')" />
          <template v-if="section === 'thermal'">
            <PropertyRow v-for="(property, key) in native.properties" :key="key" :label="key" :model-value="property.value" :unit="physicsUnits(property.unit)" />
          </template>
          <template v-else>
            <PropertyRow v-for="(walls, key) in native.walls" :key="key" :label="key" :model-value="walls.join(', ')" />
          </template>
        </PropertyGroup>
      </template>
    </template>
    <PropertyActions>
      <button @click="emit('navigate', 'solver_physics')">{{ tr('Current & advanced', '当前设置与高级选项') }}</button>
      <button v-if="error" @click="inspect">{{ tr('Retry','重试') }}</button>
    </PropertyActions>
  </section>
</template>
<style scoped>
.physics-setup { overflow-wrap:anywhere; }
.review-actions { position:sticky; bottom:-12px; padding-bottom:6px; background:white; }
.caption { padding:4px 8px; color:#475569; line-height:1.5; }
</style>
