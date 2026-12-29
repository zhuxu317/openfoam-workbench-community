<script setup>
import { uiText } from '../i18n/index.js'
import { computed } from 'vue'
import { X } from '@lucide/vue'
import PropertyRow from './PropertyRow.vue'
import PropertyGroup from './PropertyGroup.vue'
import PropertyNotice from './PropertyNotice.vue'
import InletFunctionPreview from './InletFunctionPreview.vue'
import BoundaryExplanation from './BoundaryExplanation.vue'
import { canonicalCasePath } from '../utils/caseScope'
import { supportedInletDefinition, insertInletKnot } from '../utils/inletPreview'
import { inletExplanationMarkdown } from '../utils/boundaryExplanation'

const props = defineProps({ workflow: Object, patch: String, editor: Object })
const context = computed(() => props.editor?.boundaryContext)
const sameCase = computed(() => Boolean(context.value?.case_id && context.value.case_path && props.workflow.geometry?.case_path
  && canonicalCasePath(context.value.case_path) === canonicalCasePath(props.workflow.geometry?.case_path)))
const configuration = computed(() => sameCase.value ? context.value.configuration : props.workflow.configurationDraft)
const boundary = computed(() => configuration.value?.boundaries?.find(row => row.name === props.patch))
const requestedDefinition = computed(() => boundary.value?.parameters?.role?.value === 'inlet'
  && configuration.value?.inlet_function?.patch === props.patch)
const definition = computed(() => {
  const inlet = configuration.value?.inlet_function
  return boundary.value?.parameters?.role?.value === 'inlet' && inlet?.patch === props.patch
    && supportedInletDefinition(inlet) && !(sameCase.value && context.value?.invalid) ? inlet : null
})
const form = computed(() => sameCase.value && props.patch === 'boundary_xmin' ? context.value.form : null)
function edit(changes) { props.editor?.editBoundary({ case_id: context.value.case_id, patch: props.patch, ...changes }) }
function value(event) { return event.target.value === '' ? '' : Number(event.target.value) }
function vectorValue(axis, event) {
  const vector = Array.isArray(form.value?.inletVector) ? [...form.value.inletVector] : [Number(form.value?.inletSpeed) || 0, 0, 0]
  vector[axis] = value(event)
  edit({ vector })
}
function scheduleValue(index, column, event) {
  const rows = form.value.inletSchedule.map(row => [...row])
  rows[index][column] = value(event)
  edit({ schedule: rows })
}
function addRow() {
  edit({ schedule: insertInletKnot(form.value.inletSchedule) })
}
</script>

<template>
  <section v-if="definition || form || requestedDefinition" class="boundary-inlet" data-testid="boundary-inlet-properties" data-case-configuration>
    <PropertyNotice v-if="sameCase && context.dirty" tone="warning">Unsaved boundary edits</PropertyNotice>
    <BoundaryExplanation v-if="definition" :markdown="inletExplanationMarkdown(definition)" />
    <InletFunctionPreview v-if="definition" :key="`${context?.case_id}:${patch}`" :definition="definition" compact
      :end-time="Number(configuration.parameters?.end_time?.value) || 0"
      :cells-y="configuration.parameters?.mesh_cells?.value?.[1] || 0" />
    <details v-if="form" :key="`${context.case_id}:${patch}:edit`" data-testid="boundary-inlet-edit">
      <summary aria-label="Edit boundary">{{ uiText('geometry.edit') }}</summary>
      <fieldset :disabled="context.busy || context.incoming">
        <PropertyRow :label="uiText('physics.role')" editor="select" :model-value="form.boundaries.xmin.role"
          :options="[{ value: 'inlet', label: 'Inlet' }, { value: 'outlet', label: 'Outlet' }, { value: 'wall', label: 'Wall' }, { value: 'symmetry', label: 'Symmetry' }]"
          @update:model-value="edit({ role: $event })" />
        <template v-if="form.boundaries.xmin.role === 'inlet'">
          <PropertyRow v-if="form.profile === 'pimpleFoam-v2206'" label="Velocity profile" editor="select" :model-value="form.inletMode"
            :options="[{ value: 'fixed', label: 'Uniform fixed value' }, { value: 'constant_uniform', label: 'Uniform constant schedule' }, { value: 'ramp_uniform', label: 'Uniform time table' }, { value: 'ramp_parabolic', label: 'Parabolic time table' }]"
            @update:model-value="edit({ mode: $event })" />
          <PropertyGroup v-if="form.inletMode === 'fixed'" title="Velocity">
            <PropertyRow v-for="(axis, index) in ['Ux', 'Uy', 'Uz']" :key="axis" :label="axis" unit="m/s">
              <input type="number" step="any" :aria-label="axis" :value="form.inletVector?.[index] ?? (index === 0 ? form.inletSpeed : 0)" @input="vectorValue(index, $event)" />
            </PropertyRow>
          </PropertyGroup>
          <template v-else>
            <div v-for="(row, index) in form.inletSchedule" :key="index" class="time-row">
              <label>Time · s<input type="number" min="0" step="any" :aria-label="`Time sample ${index + 1}`" :value="row[0]" @input="scheduleValue(index, 0, $event)" /></label>
              <label>Mean Ux · m/s<input type="number" min="0" max="10" step="any" :aria-label="`Mean speed sample ${index + 1}`" :value="row[1]" @input="scheduleValue(index, 1, $event)" /></label>
              <button v-if="index && form.inletSchedule.length > 2" type="button" :aria-label="`Remove time sample ${index + 1}`" @click="edit({ schedule: form.inletSchedule.filter((_, i) => i !== index) })"><X :size="12" /></button>
            </div>
            <button v-if="form.inletMode !== 'constant_uniform' && form.inletSchedule.length < 16" type="button" @click="addRow">Add time sample</button>
          </template>
        </template>
      </fieldset>
      <p class="subtle">Use Save above to update settings and review native file conflicts.</p>
    </details>
    <p v-if="sameCase && context.error" role="alert">{{ context.error }}</p>
    <p v-if="sameCase && context.incoming" role="alert">A newer saved version needs review in Advanced settings. Your edits are retained.</p>
    <p v-if="definition && !form" class="subtle">Saved definition · edit custom inputs in Advanced settings or the input file.</p>
    <p v-if="requestedDefinition && !definition && !form" class="subtle">This saved inlet definition is not supported by this preview. Review it in Advanced settings or the input file.</p>
  </section>
</template>

<style scoped>
.boundary-inlet{min-width:0;font-size:11px}.draft-state{color:#9a650b;margin:3px 0}.schedule-summary,.subtle{color:#536775;margin:5px 0}.boundary-inlet summary{cursor:pointer;font-weight:600;padding:5px 0}.boundary-inlet fieldset{border:0;padding:0;min-width:0}.boundary-inlet label{display:grid;gap:3px;margin:5px 0;min-width:0}.boundary-inlet input,.boundary-inlet select{width:100%;min-width:0;border:1px solid #cbd5e1;border-radius:4px;padding:4px;background:#fff;color:#213547}.vector-input{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:5px}.vector-label{grid-column:1/-1;color:#536775}.time-row{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr) 20px;gap:5px;align-items:end}.boundary-inlet button{border:1px solid #cbd5e1;border-radius:4px;padding:3px 5px;font-size:11px}.boundary-inlet [role=alert]{color:#b42318;overflow-wrap:anywhere}.boundary-inlet fieldset:disabled{opacity:.6}
</style>
