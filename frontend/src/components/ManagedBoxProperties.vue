<script setup>
import { setupText as tr } from '../utils/guidedSetup'
import { uiText } from '../i18n/index.js'
import SectionHelp from './SectionHelp.vue'
import { computed } from 'vue'
import PropertyRow from './PropertyRow.vue'
import PropertyGroup from './PropertyGroup.vue'
import PropertyNotice from './PropertyNotice.vue'
import PropertyActions from './PropertyActions.vue'
import MeshProperties from './MeshProperties.vue'
import MeshResolution from './MeshResolution.vue'
import ManagedMeshActions from './ManagedMeshActions.vue'
import RunControlFields from './RunControlFields.vue'
import { boxPropertyGroups, MESH_PROPERTY_NODES, propertySource } from '../utils/propertyPanels.js'
import { boxFormFromConfiguration } from '../utils/nativeBoxSetup.js'
const props = defineProps({ workflow: Object, selected: String, editor: Object, session: Object })
const emit = defineEmits(['open-source'])
const context = computed(() => props.editor?.boundaryContext || {})
const form = computed(() => context.value.form)
const groups = computed(() => boxPropertyGroups(form.value, props.selected))
const mesh = computed(() => Boolean(MESH_PROPERTY_NODES[props.selected]))
const source = computed(() => ({ solver_schemes: 'system/fvSchemes', solver_solution: 'system/fvSolution' }[props.selected]))
const baseline = computed(() => boxFormFromConfiguration(props.workflow.configurationDraft))
const counts = box => [box?.nx,box?.ny,box?.nz]
const value = key => key.startsWith('initialU:') ? form.value.initialU[Number(key.split(':')[1])] : form.value[key]
function state(key) {
  const current = value(key)
  if (current == null || current === '') return 'warning'
  const saved = key.startsWith('initialU:') ? baseline.value?.initialU[Number(key.split(':')[1])] : baseline.value?.[key]
  return baseline.value && JSON.stringify(current) !== JSON.stringify(saved) ? 'modified' : ''
}
function stage(key, value) { props.editor?.editSetup({ case_id: context.value.case_id, key, value }) }
function openSource(path, preferEditor = false) { emit('open-source', { ...propertySource(path, props.selected, 'Related files'), preferEditor }) }
</script>

<template>
  <div data-case-configuration data-testid="managed-box-properties" class="space-y-2">
    <PropertyGroup v-if="selected === 'bc_overview'" title="Configured boundaries" data-testid="compact-box-boundary-roles">
      <PropertyRow v-for="row in context.configuration?.boundaries || []" :key="row.name" :label="row.name"
        :model-value="row.parameters?.role?.value || 'Unspecified'" />
    </PropertyGroup>
    <MeshProperties v-else-if="mesh" :workflow="workflow" :selected="selected" :preparation="session?.evidence?.preparation" @open-source="emit('open-source', $event)" @edit-controls="editor.open()">
      <template v-if="form" #controls>
        <MeshResolution kind="box" :base="counts(baseline)" :cells="counts(form)" :sampled="form.inletMode!=='fixed'"
          :disabled="context.busy || context.incoming" @change="stage('mesh_cells',$event)" />
        <button v-if="counts(form).join()!==counts(baseline).join()" type="button" data-testid="reset-block-counts"
          class="text-xs text-blue-700" :disabled="context.busy || context.incoming" @click="stage('mesh_cells',counts(baseline))">
          {{ tr('Restore saved divisions','恢复已保存分段') }}
        </button>
        <PropertyGroup v-for="group in groups" :key="group.title" :title="group.title">
          <PropertyRow v-for="field in group.fields" :key="field.key" :label="field.label" :model-value="value(field.key)" :state="state(field.key)"
            :editor="field.editor" :unit="field.unit" :step="field.step" :min="field.min" :disabled="context.busy || context.incoming"
            @update:model-value="stage(field.key, $event)" />
        </PropertyGroup>
      </template>
      <ManagedMeshActions v-if="selected === 'mesh_overview'" :editor="editor" />
    </MeshProperties>
    <template v-else-if="form && groups.length">
      <PropertyGroup v-for="group in groups" :key="group.title" :title="group.title">
        <PropertyRow v-for="field in group.fields" :key="field.key" :label="field.label" :model-value="value(field.key)" :state="state(field.key)"
          :editor="field.editor" :unit="field.unit" :source="field.source" :disabled="context.busy || context.incoming"
          @update:model-value="stage(field.key, $event)" @open-source="openSource" />
      </PropertyGroup>
    </template>
    <RunControlFields v-else-if="selected === 'solver_controlDict'" :workflow="workflow" :editor="editor" @open-source="emit('open-source',$event)" />
    <template v-else>
      <div class="flex items-center gap-1"><span>{{ uiText('project.advanced') }}</span><SectionHelp :label="uiText('project.advanced')" :summary="uiText('project.helpAdvanced')" /></div>
      <PropertyActions>
        <button v-if="source" type="button" @click="openSource(source, true)">{{ uiText('mesh.openInEditor') }}</button>
        <button type="button" @click="editor.open()">Advanced settings</button>
      </PropertyActions>
    </template>
    <PropertyNotice v-if="context.incoming" tone="warning">Saved inputs changed. Review the current revision before editing.</PropertyNotice>
    <PropertyNotice v-if="context.error" tone="error">{{ context.error }}</PropertyNotice>
    <PropertyGroup title="Case context" :open="false">
      <PropertyRow label="Profile" :model-value="workflow.configurationDraft?.solver_profile" />
      <PropertyRow label="Editing" model-value="Versioned configuration draft" />
    </PropertyGroup>
  </div>
</template>
