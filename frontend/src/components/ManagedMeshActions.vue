<script setup>
import { admissionReason } from '../lib/nativeAdmission.js'
import { setupText as tr } from '../utils/guidedSetup'
import { watch } from 'vue'
import { uiText } from '../i18n/index.js'
import PropertyRow from './PropertyRow.vue'
import PropertyGroup from './PropertyGroup.vue'
import PropertyNotice from './PropertyNotice.vue'
import PropertyActions from './PropertyActions.vue'
const props = defineProps({ editor: Object, taskTestId: { type: String, default: 'managed-mesh-task' } })
watch(() => props.editor?.boundaryContext?.case_id, () => { void props.editor?.refreshMeshJob() }, { immediate: true })
</script>

<template>
  <div data-testid="managed-mesh-actions" class="space-y-2">
    <PropertyActions>
      <button v-if="editor?.meshBlockReason" type="button" data-primary @click="editor.open('preparation')">{{ tr('Review mesh inputs','核对网格输入') }}</button>
      <button :data-primary="!editor?.meshBlockReason || undefined" :disabled="!editor || !!editor.meshBlockReason" @click="editor.generateSmallMesh()">Generate mesh</button>
      <button v-if="editor?.meshBlocking" @click="editor.cancelMeshJob()">{{ uiText('run.meshCancel') }}</button>
      <button :disabled="!editor || editor.meshRefreshing" @click="editor.refreshMeshJob()">Refresh task status</button>
    </PropertyActions>
    <PropertyNotice v-if="editor?.meshBlockReason" tone="warning">{{ editor.meshBlockReason }}</PropertyNotice>
    <PropertyGroup v-if="editor?.meshJob" title="Mesh task" :data-testid="taskTestId">
      <PropertyRow label="State" :model-value="editor.meshStateText(editor.meshJob.status)" />
      <PropertyRow label="Stage" :model-value="editor.meshJob.stage" />
      <PropertyGroup title="Task details" :open="false">
        <PropertyRow label="Task ID" :model-value="editor.meshJob.job_id" />
      </PropertyGroup>
      <PropertyGroup v-if="editor.meshJob.execution" :title="uiText('run.resources')" :open="false">
        <p>{{ uiText('run.meshProfile') }}</p>
        <p>{{ uiText('run.meshProcessLimits') }}</p>
        <details><summary>{{ uiText('run.nativeRequestedLimits') }}</summary><pre>{{ editor.meshJob.execution.requested_limits }}</pre></details>
        <details v-if="editor.meshJob.execution.resources"><summary>{{ uiText('run.nativeAggregateLimits') }}</summary><pre>{{ editor.meshJob.execution.resources }}</pre></details>
        <details v-if="editor.meshJob.execution.terminal_receipt"><summary>{{ uiText('run.meshTerminalReceipt') }}</summary><pre>{{ editor.meshJob.execution.terminal_receipt }}</pre></details>
        <p>{{ uiText('run.queueJobExit', { exitCode: editor.meshJob.return_code ?? uiText('run.queueUnknown'), error: editor.meshJob.error || '' }) }}</p>
      </PropertyGroup>
      <PropertyNotice v-if="editor.meshJob.execution?.queue_management === 'uncorrelated'" tone="warning">{{ uiText('run.queueJobUncorrelated') }}</PropertyNotice>
      <PropertyNotice v-if="editor.meshJob.publication?.state === 'intent' || editor.meshJob.publication?.state === 'interrupted_or_failed'" tone="warning">{{ uiText('run.meshPublicationUnknown') }}</PropertyNotice>
      <PropertyNotice v-if="editor.meshJob.error" tone="error">{{ editor.meshJob.error }}</PropertyNotice>
      <details v-if="editor.meshJob.stage_log_tail" class="px-2 py-1 text-[10px]"><summary>{{ uiText('run.liveLog') }}</summary><pre>{{ editor.meshJob.stage_log_tail }}</pre></details>
      <details v-if="editor.meshJob.log_tail" class="px-2 py-1 text-[10px]"><summary>Task log</summary><pre>{{ editor.meshJob.log_tail }}</pre></details>
    </PropertyGroup>
    <PropertyNotice v-if="editor?.meshAdmission && !editor.meshAdmission.can_queue" tone="warning">{{ admissionReason(editor.meshAdmission) || uiText('run.nativeAdmissionMissing') }}</PropertyNotice>
    <PropertyNotice v-if="editor?.meshError && editor.meshError !== admissionReason(editor.meshAdmission)" tone="error" :detail="editor.meshError">Task status unavailable</PropertyNotice>
  </div>
</template>

<style scoped>pre { max-height:180px; overflow:auto; white-space:pre-wrap; overflow-wrap:anywhere; }</style>
