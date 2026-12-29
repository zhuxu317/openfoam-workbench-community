<script setup>
import { computed } from 'vue'
import BoundaryInletProperties from './BoundaryInletProperties.vue'
import PropertyGroup from './PropertyGroup.vue'
import PropertyRow from './PropertyRow.vue'
import PropertyNotice from './PropertyNotice.vue'
const props = defineProps({ workflow: Object, patch: String, editor: Object })
const context = computed(() => props.editor?.boundaryContext || {})
const form = computed(() => context.value.case_path === props.workflow.geometry?.case_path ? context.value.form : null)
const boundary = computed(() => context.value.configuration?.boundaries?.find(row => row.name === props.patch))
const side = computed(() => boundary.value?.target)
const role = computed(() => form.value?.boundaries[side.value]?.role)
const thermal = computed(() => form.value?.profile === 'buoyantPimpleFoam-v2206')
const disabled = computed(() => context.value.busy || context.value.incoming)
function edit(patch) { props.editor?.editBoundary({ case_id: context.value.case_id, patch: props.patch, ...patch }) }
function vector(axis, value) {
  const values = [...form.value.inletVector]
  values[axis] = value
  edit({ vector: values })
}
</script>

<template>
  <BoundaryInletProperties v-if="!form || side === 'xmin' && (!thermal || role === 'inlet')" :workflow="workflow" :patch="patch" :editor="editor" />
  <div v-else data-case-configuration data-testid="managed-boundary-properties" class="space-y-2">
    <PropertyGroup title="Boundary inputs">
      <PropertyRow label="Role" editor="select" :model-value="role" :disabled="disabled"
        :options="['wall', 'inlet', 'outlet', 'symmetry']" @update:model-value="edit({ role: $event })" />
      <PropertyRow v-if="role === 'wall'" label="U" model-value="Stationary wall" />
      <template v-if="role === 'wall' && thermal">
        <PropertyRow label="Thermal condition" editor="select" :disabled="disabled" :model-value="form.boundaries[side].thermalCondition"
          :options="[{ value: 'adiabatic', label: 'Adiabatic' }, { value: 'fixed_temperature', label: 'Fixed temperature' }]"
          @update:model-value="edit({ thermalCondition: $event })" />
        <PropertyRow v-if="form.boundaries[side].thermalCondition === 'fixed_temperature'" label="Wall temperature" unit="K"
          editor="number" :disabled="disabled" :model-value="form.wallTemperature"
          hint="This profile shares one temperature across its fixed-temperature walls."
          @update:model-value="edit({ temperature: $event })" />
      </template>
      <template v-if="role === 'outlet'">
        <PropertyRow label="Outlet pressure" :unit="thermal ? 'Pa' : 'm²/s²'" editor="number" :disabled="disabled"
          :model-value="form.outletPressure" @update:model-value="edit({ pressure: $event })" />
        <PropertyRow v-if="thermal" label="Backflow temperature" unit="K" editor="number" :disabled="disabled"
          :model-value="form.backflowTemperature" @update:model-value="edit({ backflowTemperature: $event })" />
      </template>
      <template v-if="role === 'inlet'">
        <PropertyRow v-for="(axis, i) in ['Ux', 'Uy', 'Uz']" :key="axis" :label="axis" unit="m/s" editor="number"
          :disabled="disabled" :model-value="form.inletVector[i]" @update:model-value="vector(i, $event)" />
        <PropertyRow v-if="thermal" label="Inlet temperature" unit="K" editor="number" :disabled="disabled"
          :model-value="form.inletTemperature" @update:model-value="edit({ temperature: $event })" />
      </template>
    </PropertyGroup>
    <PropertyNotice v-if="context.error" tone="error">{{ context.error }}</PropertyNotice>
  </div>
</template>
