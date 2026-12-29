<script setup>
import {uiText} from '../i18n/index.js'
import NativeFileButton from './NativeFileButton.vue'
import {computed} from 'vue'
import PropertyGroup from './PropertyGroup.vue'
import PropertyRow from './PropertyRow.vue'
import PropertyNotice from './PropertyNotice.vue'
import PropertyActions from './PropertyActions.vue'
import {runControlFields,runControlIssues} from '../utils/runControls.js'
import {propertySource} from '../utils/propertyPanels.js'
const props=defineProps({workflow:Object,editor:Object})
const emit=defineEmits(['open-source'])
const context=computed(()=>props.editor?.boundaryContext || {})
const configuration=computed(()=>context.value.configuration || props.workflow.configurationDraft)
const fields=computed(()=>runControlFields(props.workflow,configuration.value))
const issues=computed(()=>runControlIssues(configuration.value))
const editable=computed(()=>Boolean(context.value.case_id && context.value.configuration && props.editor?.editRunControl)
  && !context.value.busy && !context.value.incoming)
function stage(field,value){props.editor?.editRunControl({case_id:context.value.case_id,key:field.key,value,unit:field.unit})}
</script>
<template>
  <div data-testid="run-control-fields" data-case-configuration class="space-y-2">
    <PropertyGroup title="Simulation controls">
      <PropertyRow v-for="field in fields" :key="field.key" :label="field.label" :input-label="field.inputLabel" :model-value="field.value"
        :editor="editable && !field.readOnly ? 'number' : ''" placeholder="Not set" :unit="field.unit" :min="field.min" :step="field.step" :hint="field.hint"
        :state="field.value == null ? 'warning' : ''" @update:model-value="stage(field,$event)" />
    </PropertyGroup>
    <PropertyNotice v-for="issue in issues" :key="issue" tone="error">{{ issue }}</PropertyNotice>
    <PropertyNotice v-if="context.incoming" tone="warning">Saved inputs changed. Review the current revision before editing.</PropertyNotice>
    <PropertyNotice v-if="context.error" tone="error">{{ context.error }}</PropertyNotice>
    <PropertyNotice v-if="!editable && !workflow.configurationDraft">Edit the native dictionary through Numerics; unknown entries remain in the source file.</PropertyNotice>
    <PropertyActions>
      <button v-if="configuration && editor?.open" type="button" @click="editor.open()">Advanced settings</button>
      <NativeFileButton source="system/controlDict" :disabled="!workflow.controlDict"
        @open-source="(path, preferEditor) => emit('open-source', { ...propertySource(path,'solver_controlDict','Run controls'), preferEditor })">
        {{ uiText('common.openSource', {source:'controlDict'}) }}
      </NativeFileButton>
    </PropertyActions>
  </div>
</template>
