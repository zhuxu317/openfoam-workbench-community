<script setup>
import { uiText } from '../i18n/index.js'
import { computed } from 'vue'
import PropertyRow from './PropertyRow.vue'
import PropertyGroup from './PropertyGroup.vue'
import PropertyNotice from './PropertyNotice.vue'
import PropertyActions from './PropertyActions.vue'
import { nativePropertyGroups, propertySource } from '../utils/propertyPanels.js'
const props = defineProps({ name: String, context: String, values: Object, warnings: Array, state: Object, externalSourceConflict: Boolean })
const emit = defineEmits(['update', 'apply', 'open-source'])
const groups = computed(() => nativePropertyGroups(props.name, props.values))
function openSource(path = `system/${props.name}`, preferEditor = false) {
  emit('open-source', { ...propertySource(path, props.context, props.name), preferEditor })
}
</script>

<template>
  <div data-testid="native-numerics-properties" class="space-y-2">
    <PropertyNotice v-for="warning in warnings || []" :key="warning" tone="warning">{{ warning }}</PropertyNotice>
    <PropertyGroup v-for="group in groups" :key="group.title" :title="group.title">
      <PropertyRow v-for="field in group.fields" :key="field.key" :label="field.label" :model-value="values[field.key]"
        :editor="field.editor" :options="field.options" :min="field.min" :step="field.step" :unit="field.unit"
        @update:model-value="emit('update', { key: field.key, value: $event })" />
    </PropertyGroup>
    <PropertyActions>
      <button type="button" data-primary :disabled="!!state.busy || externalSourceConflict" @click="emit('apply')">
        {{ state.busy === name ? 'Validating…' : `Apply Properties to ${name}` }}
      </button>
      <button type="button" @click="openSource(undefined, true)">{{ uiText('mesh.openInEditor') }}</button>
    </PropertyActions>
    <PropertyNotice v-if="state.target === name && state.message" tone="success">{{ state.message }}</PropertyNotice>
    <PropertyNotice v-if="state.target === name && state.error" tone="error">{{ state.error }}</PropertyNotice>
    <PropertyGroup title="Source mapping" :open="false" :help="uiText('project.helpNumerics')">
      <PropertyRow label="File" :model-value="`system/${name}`" :source="`system/${name}`" @open-source="openSource" />
    </PropertyGroup>
  </div>
</template>
