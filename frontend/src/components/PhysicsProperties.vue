<script setup>
import { uiText } from '../i18n/index.js'
import { computed } from 'vue'
import PropertyRow from './PropertyRow.vue'
import PropertyGroup from './PropertyGroup.vue'
import PropertyNotice from './PropertyNotice.vue'
import PropertyActions from './PropertyActions.vue'
import { propertySource } from '../utils/propertyPanels.js'
const props = defineProps({ node: Object, workflow: Object })
const emit = defineEmits(['open-source'])
const refs = computed(() => props.node.refs || props.node.fileRefs || [])
const solver = computed(() => props.workflow.solver || props.workflow.solverConfig || {})
function openSource(path = '', preferEditor = false) {
  emit('open-source', { preferEditor, ...propertySource(path, props.node.context || 'solver_physics', `${props.node.modelLabel || props.node.label} files`),
    fileRefs: props.node.fileEvidence === 'server-catalog' ? refs.value : [] })
}
</script>

<template>
  <div data-testid="physics-properties" class="space-y-2">
    <PropertyGroup :title="uiText('common.definition')">
      <PropertyRow :label="uiText('common.model')" :model-value="node.modelLabel || node.label || node.modelId" />
      <PropertyRow :label="uiText('common.identifier')" :model-value="node.modelId || node.relatedModelId" />
      <PropertyRow :label="uiText('run.application')" :model-value="solver.application" />
      <PropertyRow :label="uiText('common.version')" :model-value="solver.openfoam_version || solver.version || workflow.solverConfig?.openfoam_version" />
    </PropertyGroup>
    <PropertyNotice v-if="node.unsupported">This model has no dedicated form yet. Inspect its native files or extend its adapter.</PropertyNotice>
    <PropertyGroup v-if="refs.length" :title="uiText('common.nativeFiles')">
      <PropertyRow v-for="ref in refs" :key="ref.path" :label="ref.path"
        :model-value="node.fileEvidence === 'server-catalog' ? ref.status : 'Not checked'" :source="ref.path"
        :state="node.fileEvidence === 'server-catalog' && ref.status === 'missing' ? 'warning' : ''" @open-source="openSource" />
    </PropertyGroup>
    <PropertyActions><button type="button" @click="openSource()">Open related files</button></PropertyActions>
    <PropertyGroup v-if="node.description" title="Model details" :open="false">
      <p class="px-2 py-1 text-[10px] text-slate-600">{{ node.description }}</p>
    </PropertyGroup>
  </div>
</template>
