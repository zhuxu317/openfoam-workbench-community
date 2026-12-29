<script setup>
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import axios from 'axios'
import { ExternalLink, X } from '@lucide/vue'
import { uiText } from '../i18n/index.js'
import { caseGuideUrl } from '../utils/caseGuide.js'
import SurfaceLoadPlot from './SurfaceLoadPlot.vue'
import PlanChangePanel from './PlanChangePanel.vue'

const props = defineProps({
  casePath: { type: String, required: true },
  link: { type: Object, required: true },
  initialView: { type: String, default: 'history' },
})
const emit = defineEmits(['close'])
const dialog = ref(null)
const report = ref(null)
const selected = ref(0)
const selectedFace = ref(0)
const view = ref(props.initialView)
const planParticipant = ref('source')
const plottedCase = ref('original')
const component = ref('x')
const faceQuantity = ref('traction')
const failed = ref(false)
const operatingData = computed(() => plottedCase.value === 'comparison' && report.value?.cavity?.comparison
  ? report.value.cavity.comparison : report.value)
const sample = computed(() => operatingData.value?.samples[selected.value])
const distribution = computed(() => operatingData.value?.distribution)
const face = computed(() => distribution.value?.faces[selectedFace.value])
const views = ['history', 'faces', 'setup', 'comparison']
const axes = ['x', 'y', 'z']
const components = [...axes, 'magnitude']
const fluidColor = '#2366c5'
const solidColor = '#a64a18'
let request
const number = value => Number(value.toPrecision(7)).toString()

const forceCurves = computed(() => {
  const value = vector => component.value === 'magnitude' ? Math.hypot(...vector) : vector[axes.indexOf(component.value)]
  return [
    { color: fluidColor, points: operatingData.value.samples.map(row => ({ x:row.time, y:value(row.fluid_force) })) },
    { color: solidColor, dashed:true, points: operatingData.value.samples.map(row => ({ x:row.time, y:value(row.solid_force) })) },
  ]
})
const faceValues = computed(() => distribution.value.faces.map(row => ({
  traction: Math.hypot(...row.solid_traction), pressure:row.gauge_pressure, residual:row.mismatch,
}[faceQuantity.value])))
const faceRange = computed(() => [Math.min(...faceValues.value), Math.max(...faceValues.value)])
const faceSeries = computed(() => {
  const [low, high] = faceRange.value
  return [{ points: distribution.value.faces.map((row, index) => {
    const level = high > low ? (faceValues.value[index] - low) / (high - low) : 0
    return { x:row.center[0], y:row.center[1], color:`hsl(${211 - 183 * level} 69% ${41 + 7 * level}%)` }
  }) }]
})
const operatingPoints = computed(() => report.value.cavity
  ? [report.value.cavity.original, report.value.cavity.comparison].filter(Boolean)
  : [])

async function load() {
  failed.value = false
  const controller = new AbortController()
  request = controller
  try {
    const { data } = await axios.get('/api/systems/surface-loads', {
      params: { case_path: props.casePath, source: props.link.source, target: props.link.target },
      signal: controller.signal,
      timeout: 20000,
    })
    report.value = data
    selected.value = data.samples.length - 1
  } catch {
    if (!controller.signal.aborted) failed.value = true
  }
}
onMounted(() => { dialog.value.showModal(); void load() })
onBeforeUnmount(() => request?.abort())
</script>

<template>
  <Teleport to="body">
    <dialog ref="dialog" class="surface-load-dialog" aria-labelledby="surface-load-title" @close="emit('close')">
      <header>
        <h2 id="surface-load-title">{{ uiText('project.surfaceLoads') }}</h2>
        <button autofocus type="button" :aria-label="uiText('common.close')" @click="dialog.close()"><X :size="19" /></button>
      </header>
      <div class="surface-load-content">
        <template v-if="failed">
          <p role="alert">{{ uiText('project.surfaceLoadFailed') }}</p>
          <button type="button" @click="load">{{ uiText('project.surfaceLoadRetry') }}</button>
        </template>
        <p v-else-if="!report" role="status">{{ uiText('project.surfaceLoadLoading') }}</p>
        <template v-else-if="sample">
          <p class="runtime">{{ report.runtime }} · {{ report.engine }}</p>
          <dl class="transfer">
            <div><dt>{{ uiText('project.surfaceLoadFluid') }}</dt><dd>{{ report.source.solver }} · <code>{{ report.source.patch }}</code></dd></div>
            <div><dt>{{ uiText('project.surfaceLoadSolid') }}</dt><dd>{{ report.target.solver }} · <code>{{ report.target.patch }}</code></dd></div>
            <div><dt>{{ uiText('project.surfaceLoadMapping') }}</dt><dd><code>{{ report.mapping }}</code></dd></div>
            <div><dt>{{ uiText('project.surfaceLoads') }}</dt><dd>{{ uiText('project.surfaceLoadQuantity_' + report.quantities) }} · {{ uiText('project.surfaceLoadDensity', { value: report.density }) }}</dd></div>
          </dl>
          <p v-if="!report.current" class="stale" role="status">{{ uiText(
            report.source.input_current === false ? 'project.surfaceLoadRefreshFluid' :
            report.target.input_current === false ? 'project.surfaceLoadRefreshSolid' : 'project.surfaceLoadStale'
          ) }}</p>
          <dl class="transfer" data-testid="transfer-validation-summary">
            <div><dt>{{ uiText('project.surfaceLoadTime') }}</dt><dd>{{ sample.time }} s</dd></div>
            <div><dt>{{ uiText('project.surfaceLoadMapping') }}</dt><dd>{{ uiText('project.surfaceLoadFaceCount', {
              matched: distribution.faces.length, source: distribution.source_count, target: distribution.target_count,
            }) }} · {{ distribution.time }} s</dd></div>
            <div><dt>{{ uiText('project.surfaceLoadResidual') }}</dt><dd>{{ number(sample.mismatch) }} N / {{ number(sample.tolerance) }} N</dd></div>
          </dl>
          <details>
            <summary>{{ uiText('project.surfaceLoadRevisions') }}</summary>
            <dl class="transfer">
              <div v-for="side in ['source', 'target']" :key="side">
                <dt>{{ uiText(side === 'source' ? 'project.surfaceLoadFluid' : 'project.surfaceLoadSolid') }}</dt>
                <dd><code :title="report[side].input_revision">{{ report[side].input_revision?.slice(0, 12) }}</code>
                  <template v-if="report[side].input_current === false"> → <code :title="report[side].observed_revision">{{ report[side].observed_revision?.slice(0, 12) || '—' }}</code></template>
                </dd>
              </div>
            </dl>
          </details>
          <nav class="load-views" :aria-label="uiText('project.surfaceLoadViews')">
            <button v-for="name in views" :key="name" type="button" :aria-pressed="view === name" @click="view = name">
              {{ uiText('project.surfaceLoadView_' + name) }}
            </button>
            <button type="button" :aria-pressed="view === 'plan-changes'" @click="view = 'plan-changes'">{{ uiText('project.planChanges') }}</button>
          </nav>
          <label v-if="report.cavity?.comparison && ['history', 'faces'].includes(view)" class="sample-time operating">
            {{ uiText('project.surfaceLoadLidSpeed') }}
            <select v-model="plottedCase">
              <option value="original">{{ uiText('project.surfaceLoadSpeedValue', { value:report.cavity.original.lid_speed }) }}</option>
              <option value="comparison">{{ uiText('project.surfaceLoadSpeedValue', { value:report.cavity.comparison.lid_speed }) }}</option>
            </select>
          </label>
          <section v-if="view === 'history'" class="load-pane" :aria-label="uiText('project.surfaceLoadView_history')">
            <div class="sample-time">
              <label>{{ uiText('project.surfaceLoadComponent') }}
                <select v-model="component">
                  <option v-for="part in components" :key="part" :value="part">{{ part === 'magnitude' ? uiText('project.surfaceLoadMagnitude') : part.toUpperCase() }}</option>
                </select>
              </label>
              <label class="sample-time">
                {{ uiText('project.surfaceLoadTime') }}
                <select v-model="selected">
                  <option v-for="(row, index) in operatingData.samples" :key="row.time" :value="index">{{ row.time }} s</option>
                </select>
              </label>
            </div>
            <div class="curve-legend">
              <span><i :style="{ background: fluidColor }"></i>{{ uiText('project.surfaceLoadFluid') }}</span>
              <span><i :style="{ borderColor: solidColor }" class="dashed"></i>{{ uiText('project.surfaceLoadSolid') }}</span>
            </div>
            <SurfaceLoadPlot :series="forceCurves" :selected="selected" :label="uiText('project.surfaceLoadHistoryChart')"
              :x-label="uiText('project.surfaceLoadTimeAxis')" :y-label="uiText('project.surfaceLoadForceAxis')" @select="selected = $event" />
            <table>
              <caption>{{ uiText('project.surfaceLoadForce') }} ({{ report.force_unit }})</caption>
              <thead><tr><td></td><th scope="col">X</th><th scope="col">Y</th><th scope="col">Z</th></tr></thead>
              <tbody>
                <tr><th scope="row">{{ uiText('project.surfaceLoadFluid') }}</th><td v-for="(value, index) in sample.fluid_force" :key="index">{{ number(value) }}</td></tr>
                <tr><th scope="row">{{ uiText('project.surfaceLoadSolid') }}</th><td v-for="(value, index) in sample.solid_force" :key="index">{{ number(value) }}</td></tr>
              </tbody>
            </table>
            <div class="force-check">
              <strong :class="{ 'check-failed': !sample.within_tolerance }">{{ uiText(sample.within_tolerance ? 'project.surfaceLoadPass' : 'project.surfaceLoadOutOfTolerance') }}</strong>
              <span>{{ uiText('project.surfaceLoadResidual') }} {{ number(sample.mismatch) }} N / {{ number(sample.tolerance) }} N</span>
            </div>
            <p class="normal-note">{{ uiText('project.surfaceLoadNormals') }}</p>
          </section>
          <section v-else-if="view === 'faces' && face" class="load-pane" :aria-label="uiText('project.surfaceLoadView_faces')">
            <h3>{{ uiText('project.surfaceLoadFaceCheck', { time: distribution.time }) }}</h3>
            <div class="force-check">
              <strong :class="{ 'check-failed': !distribution.within_tolerance }">
                {{ uiText('project.surfaceLoadFaceCount', { matched: distribution.faces.length, source: distribution.source_count, target: distribution.target_count }) }}
              </strong>
              <span>{{ uiText('project.surfaceLoadMaxMismatch', { residual: number(distribution.max_mismatch), limit: number(distribution.tolerance) }) }}</span>
            </div>
            <div class="sample-time">
              <label>{{ uiText('project.surfaceLoadFaceQuantity') }}
                <select v-model="faceQuantity">
                  <option value="traction">{{ uiText('project.surfaceLoadSolidMagnitude') }}</option>
                  <option value="pressure">{{ uiText('project.surfaceLoadGaugePressure') }}</option>
                  <option value="residual">{{ uiText('project.surfaceLoadFaceResidual') }}</option>
                </select>
              </label>
              <label>
                {{ uiText('project.surfaceLoadFace') }}
                <select v-model="selectedFace">
                  <option v-for="(row, index) in distribution.faces" :key="row.fluid_face" :value="index">{{ row.fluid_face }} → {{ row.solid_face }}</option>
                </select>
              </label>
            </div>
            <SurfaceLoadPlot :series="faceSeries" :selected="selectedFace" :label="uiText('project.surfaceLoadFaceChart')"
              :x-label="uiText('project.surfaceLoadXAxis')" :y-label="uiText('project.surfaceLoadYAxis')" spatial @select="selectedFace = $event" />
            <div class="face-range">
              <span>{{ uiText('project.surfaceLoadPressureValue', { value: number(faceRange[0]) }) }}</span>
              <i aria-hidden="true"></i>
              <span>{{ uiText('project.surfaceLoadPressureValue', { value: number(faceRange[1]) }) }}</span>
            </div>
            <dl class="transfer">
              <div><dt>{{ uiText('project.surfaceLoadCenter') }}</dt><dd>{{ face.center.map(number).join(', ') }}</dd></div>
              <div><dt>{{ uiText('project.surfaceLoadArea') }}</dt><dd>{{ number(face.area) }}</dd></div>
              <div><dt>{{ uiText('project.surfaceLoadGaugePressure') }}</dt><dd>{{ uiText('project.surfaceLoadPressureValue', { value: number(face.gauge_pressure) }) }}</dd></div>
            </dl>
            <table>
              <caption>{{ uiText('project.surfaceLoadTraction') }}</caption>
              <thead><tr><td></td><th scope="col">X</th><th scope="col">Y</th><th scope="col">Z</th></tr></thead>
              <tbody>
                <tr><th scope="row">{{ uiText('project.surfaceLoadFluid') }}</th><td v-for="(value, index) in face.fluid_traction" :key="index">{{ number(value) }}</td></tr>
                <tr><th scope="row">{{ uiText('project.surfaceLoadSolid') }}</th><td v-for="(value, index) in face.solid_traction" :key="index">{{ number(value) }}</td></tr>
              </tbody>
            </table>
            <p class="normal-note">{{ uiText('project.surfaceLoadFaceSources') }}</p>
            <p class="normal-note">{{ uiText('project.surfaceLoadPressureDatum', { cell: report.pressure_reference_cell, value: report.pressure_reference_kinematic }) }}</p>
          </section>
          <section v-else-if="view === 'setup' && report.cavity" class="load-pane" :aria-label="uiText('project.surfaceLoadView_setup')">
            <div class="run-settings">
              <div>
                <h3>{{ uiText('project.surfaceLoadFluid') }}</h3>
                <dl class="transfer">
                  <div><dt>{{ uiText('project.surfaceLoadLidSpeed') }}</dt><dd>{{ uiText('project.surfaceLoadSpeedValue', { value:report.cavity.original.lid_speed }) }}</dd></div>
                  <div><dt>{{ uiText('project.surfaceLoadViscosity') }}</dt><dd>{{ uiText('project.surfaceLoadViscosityValue', { value:report.cavity.kinematic_viscosity }) }}</dd></div>
                  <div><dt>{{ uiText('project.surfaceLoadCells') }}</dt><dd>{{ report.cavity.fluid_cells }}</dd></div>
                </dl>
                <a :href="caseGuideUrl(report.source.case_path)" :aria-label="uiText('project.openParticipantDocument', { role: uiText('project.surfaceLoadFluid') })"
                  class="case-document" target="_blank" rel="noopener">{{ uiText('project.cell_Document') }} <ExternalLink :size="13" aria-hidden="true" /></a>
              </div>
              <div>
                <h3>{{ uiText('project.surfaceLoadSolid') }}</h3>
                <dl class="transfer">
                  <div><dt>{{ uiText('project.surfaceLoadMaterial') }}</dt><dd>{{ uiText('project.surfaceLoadElasticSteel') }}</dd></div>
                  <div><dt>{{ uiText('project.surfaceLoadYoungsModulus') }}</dt><dd>{{ uiText('project.surfaceLoadModulusValue', { value: report.cavity.youngs_modulus / 1e9 }) }}</dd></div>
                  <div><dt>{{ uiText('project.surfaceLoadPoissonRatio') }}</dt><dd>{{ report.cavity.poisson_ratio }}</dd></div>
                  <div><dt>{{ uiText('project.surfaceLoadSolidDensity') }}</dt><dd>{{ uiText('project.surfaceLoadDensity', { value: report.cavity.solid_density }) }}</dd></div>
                  <div><dt>{{ uiText('project.surfaceLoadCells') }}</dt><dd>{{ report.cavity.solid_cells }}</dd></div>
                </dl>
                <a :href="caseGuideUrl(report.target.case_path)" :aria-label="uiText('project.openParticipantDocument', { role: uiText('project.surfaceLoadSolid') })"
                  class="case-document" target="_blank" rel="noopener">{{ uiText('project.cell_Document') }} <ExternalLink :size="13" aria-hidden="true" /></a>
              </div>
            </div>
            <p class="normal-note">{{ uiText('project.surfaceLoadTimeRange', { end: report.samples.at(-1).time, step:report.cavity.time_step, count:report.samples.length }) }}</p>
            <p class="normal-note">{{ uiText('project.surfaceLoadWorkflow') }}</p>
          </section>
          <section v-else-if="view === 'comparison' && operatingPoints.length" class="load-pane" :aria-label="uiText('project.surfaceLoadView_comparison')">
            <h3>{{ uiText('project.surfaceLoadOperatingPoints', { time:report.samples.at(-1).time }) }}</h3>
            <p v-if="operatingPoints.length > 1" class="normal-note">{{ uiText('project.surfaceLoadOperatingChange') }}</p>
            <table>
              <thead>
                <tr>
                  <td></td>
                  <th v-for="point in operatingPoints" :key="point.lid_speed" scope="col">{{ uiText('project.surfaceLoadSpeedValue', { value:point.lid_speed }) }}</th>
                </tr>
              </thead>
              <tbody>
                <tr>
                  <th scope="row">{{ uiText('project.surfaceLoadResultantValue') }}</th>
                  <td v-for="point in operatingPoints" :key="point.lid_speed">{{ number(Math.hypot(...point.final_solid_force)) }}</td>
                </tr>
                <tr>
                  <th scope="row">{{ uiText('project.surfaceLoadDisplacement') }}</th>
                  <td v-for="point in operatingPoints" :key="point.lid_speed">{{ number(point.final_max_displacement * 1e6) }}</td>
                </tr>
                <tr>
                  <th scope="row">{{ uiText('project.surfaceLoadVonMises') }}</th>
                  <td v-for="point in operatingPoints" :key="point.lid_speed">{{ number(point.final_max_von_mises / 1e3) }}</td>
                </tr>
              </tbody>
            </table>
          </section>
          <div v-else-if="view === 'plan-changes'" class="load-pane">
            <label class="sample-time">{{ uiText('project.planChangeParticipant') }}
              <select v-model="planParticipant">
                <option value="source">{{ uiText('project.surfaceLoadFluid') }}</option>
                <option value="target">{{ uiText('project.surfaceLoadSolid') }}</option>
              </select>
            </label>
            <PlanChangePanel :case-path="report[planParticipant].case_path" />
          </div>
          <p v-else class="normal-note">{{ uiText('project.surfaceLoadNoRunRecord') }}</p>
          <details>
            <summary>{{ uiText('project.surfaceLoadEvidence') }}</summary>
            <dl class="transfer files">
              <div v-for="participant in [report.source, report.target]" :key="participant.port">
                <dt>{{ participant.solver }}</dt><dd v-for="path in participant.result_paths" :key="path"><code>{{ path }}</code></dd>
              </div>
            </dl>
          </details>
        </template>
      </div>
    </dialog>
  </Teleport>
</template>

<style scoped>
.surface-load-dialog { width: min(760px, calc(100vw - 24px)); max-height: calc(100dvh - 24px); padding: 0; border: 1px solid #cbd5e1; border-radius: 10px; color: #17273e; background: white; box-shadow: 0 12px 45px #17273e2b; }
.surface-load-dialog::backdrop { background: #17273e59; }
header { display: flex; align-items: center; justify-content: space-between; gap: 14px; padding: 12px 18px; border-bottom: 1px solid #dae3ee; background: #f8fafc; }
h2 { margin: 0; font-size: 1rem; font-weight: 650; }
button, select { padding: 5px 8px; border: 1px solid #cbd5e1; border-radius: 5px; background: white; }
button, summary { cursor: pointer; }
.surface-load-content { padding: 16px 18px; display: grid; gap: 14px; }
.runtime, .normal-note { margin: 0; font-size: .86rem; color: #455468; }
.transfer { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 200px), 1fr)); margin: 0; gap: 10px 14px; }
.transfer dt { color: #455468; font-size: .82rem; }
.transfer dd { margin: 2px 0 0; overflow-wrap: anywhere; }
.sample-time { display: flex; flex-wrap: wrap; align-items: center; gap: 12px; }
table { width: 100%; border-collapse: collapse; font-size: .86rem; font-variant-numeric: tabular-nums; }
caption { text-align: left; font-weight: 650; padding-bottom: 6px; }
th, td { padding: 6px clamp(4px, 2vw, 12px); border-bottom: 1px solid #dfe7ee; text-align: right; overflow-wrap: anywhere; }
th[scope=row] { text-align: left; }
thead { background: #f1f5f9; }
.force-check { display: flex; justify-content: space-between; gap: 6px 14px; flex-wrap: wrap; font-size: .86rem; }
.force-check strong { color: #126247; }
.force-check .check-failed, .stale { color: #994616; }
.stale { margin: 0; }
.files { margin-top: 8px; }
.load-views { display: flex; flex-wrap: wrap; gap: 6px; padding-bottom: 8px; border-bottom: 1px solid #dbe5f0; }
.load-views button[aria-pressed="true"] { background: #eaf2ff; color: #164a98; border-color: #92b2e3; font-weight: 600; }
.load-pane { display: grid; min-width: 0; gap: 12px; }
.operating { padding: 8px 10px; background: #f1f5f9; border-radius: 6px; }
.load-pane h3 { margin: 0; font-size: .94rem; font-weight: 650; }
.run-settings { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 240px), 1fr)); gap: 12px; }
.run-settings > div { display: grid; align-content: start; gap: 8px; padding: 10px; border: 1px solid #dbe5f0; border-radius: 6px; }
.run-settings dl { grid-template-columns: repeat(auto-fit, minmax(min(100%, 135px), 1fr)); }
.case-document { display: inline-flex; justify-self: start; align-items: center; gap: 4px; color: #1755a0; text-decoration: underline; text-underline-offset: 2px; }
.curve-legend { display: flex; flex-wrap: wrap; gap: 12px; font-size: .82rem; }
.curve-legend span, .face-range { display: flex; align-items: center; gap: 6px; }
.curve-legend i { width: 24px; height: 2px; }
.curve-legend i.dashed { border-top: 2px dashed; }
.face-range { font-size: .78rem; font-variant-numeric: tabular-nums; justify-content: space-between; }
.face-range i { flex: 1; height: 7px; border-radius: 4px; background: linear-gradient(to right, hsl(211 69% 41%), hsl(120 69% 45%), hsl(28 69% 48%)); }
</style>
