<script setup>
import NativeFileButton from './NativeFileButton.vue'
import SectionHelp from './SectionHelp.vue'
import { uiText } from '../i18n/index.js'
import { computed } from 'vue'
import { FileCode2 } from '@lucide/vue'
import PropertyRow from './PropertyRow.vue'
import PropertyGroup from './PropertyGroup.vue'
import PropertyNotice from './PropertyNotice.vue'
import PropertyActions from './PropertyActions.vue'
import { meshPropertySummary, propertySource } from '../utils/propertyPanels.js'
import { sizes } from '../lib/flowDomain'
import { setupText as tr } from '../utils/guidedSetup'
const props = defineProps({ airDomain: String, workflow: Object, selected: { type: String, default: 'mesh_overview' }, preparation: Object })
const emit = defineEmits(['open-source', 'edit-controls'])
const summary = computed(() => meshPropertySummary(props.workflow, props.preparation))
const openSource = (path, preferEditor = false) => emit('open-source', { ...propertySource(path, 'mesh', 'Mesh files'), preferEditor })
</script>

<template>
  <div class="space-y-2" data-testid="mesh-properties" :data-mesh-view="selected">
    <dl v-if="selected === 'mesh_overview'" class="mesh-overview" data-testid="mesh-overview-summary">
      <div v-if="summary.cells != null"><dt>{{ uiText('mesh.cells') }}</dt><dd>{{ summary.cells }}</dd></div>
      <div v-if="summary.points != null"><dt>{{ uiText('mesh.points') }}</dt><dd>{{ summary.points }}</dd></div>
      <div>
        <dt>{{ uiText('mesh.method') }}</dt>
        <dd>{{ summary.method || '—' }}</dd>
      </div>
      <template v-if="airDomain && workflow.geometry.bounds">
        <div><dt>{{ tr('CAD size','零件尺寸') }}</dt><dd>{{ sizes(workflow.geometry.bounds.min,workflow.geometry.bounds.max) }} {{ 'mm' }}</dd></div>
        <div><dt>{{ tr('Air domain','空气域') }}</dt><dd>{{ airDomain }} {{ 'mm' }}</dd></div>
      </template>
      <div v-else-if="summary.domain">
        <dt>{{ uiText('mesh.domain') }}</dt>
        <dd>{{ Array.isArray(summary.domain) ? summary.domain.join(' × ') : summary.domain }} <span class="unit">m</span></dd>
      </div>
      <div>
        <dt>{{ uiText('mesh.nativeInputs') }}</dt>
        <dd :class="{ 'needs-review': summary.needsPreparation }">{{ summary.preparation }}</dd>
      </div>
      <div v-if="summary.source">
        <dt>{{ uiText('common.source') }}</dt>
        <dd>
          <button v-if="summary.source==='system/blockMeshDict' && workflow.caseStatus?.has_blockmesh===false" class="mesh-source" @click="openSource(summary.source)">
            {{ tr('blockMeshDict · Pending','blockMeshDict · 待准备') }}
          </button>
          <NativeFileButton v-else :source="summary.source" class="mesh-source" :aria-label="uiText('common.openSource', { source: summary.source })"
            @open-source="openSource">
            <code><span>{{ summary.source.slice(0, summary.source.lastIndexOf('/') + 1) }}</span>{{ summary.source.split('/').pop() }}</code>
            <FileCode2 :size="14" aria-hidden="true" />
          </NativeFileButton>
        </dd>
      </div>
    </dl>
    <p v-if="selected === 'mesh_overview' && summary.cells && summary.needsPreparation" class="text-xs text-slate-600">
      {{ tr('The mesh is on disk. Review native inputs before running.', '已有网格文件。运行前仍需核对原生输入。') }}
    </p>
    <PropertyGroup v-if="selected === 'mesh_method'" :title="uiText('common.definition')">
      <PropertyRow :label="uiText('mesh.method')" :model-value="summary.method" />
      <PropertyRow v-if="summary.source" :label="uiText('common.source')" :model-value="summary.source" :source="summary.source" @open-source="openSource" />
      <PropertyRow :label="uiText('mesh.nativeInputs')" :model-value="summary.preparation" />
      <PropertyRow v-if="airDomain || summary.domain" :label="airDomain ? tr('Air domain','空气域') : uiText('mesh.domain')" :model-value="airDomain || summary.domain" :unit="airDomain ? 'mm' : 'm'" />
    </PropertyGroup>
    <template v-if="selected === 'mesh_controls'">
      <slot name="controls">
        <div class="flex items-center gap-1"><span>{{ uiText('mesh.controls') }}</span><SectionHelp :label="uiText('mesh.controls')" :summary="uiText('project.helpMeshControls')" :details="[uiText('mesh.sourceVersion')]" /></div>
        <PropertyActions>
          <button type="button" data-primary @click="emit('edit-controls')">{{ uiText('mesh.controls') }}</button>
          <button v-if="summary.source" type="button" @click="emit('open-source', { ...propertySource(summary.source, 'mesh', 'Mesh files'), preferEditor: true })">{{ uiText('mesh.openInEditor') }}</button>
        </PropertyActions>
      </slot>
    </template>
    <template v-if="selected === 'mesh_quality'">
      <PropertyGroup :title="uiText('mesh.evidence')">
        <PropertyRow :label="uiText('mesh.title')" :model-value="summary.status" :state="summary.state" />
        <PropertyRow label="checkMesh" :model-value="summary.quality?.check_mode || 'Not checked'" />
        <PropertyRow v-for="row in summary.checks" :key="row.label" :label="row.label" :model-value="row.value" :unit="row.unit" />
      </PropertyGroup>
      <PropertyNotice v-if="!summary.quality">{{ uiText('mesh.noCheck') }}</PropertyNotice>
      <PropertyNotice v-if="summary.pending" tone="warning">{{ uiText('mesh.stale') }}</PropertyNotice>
      <PropertyGroup v-if="summary.quality?.issues?.length" :title="uiText('mesh.findings')">
        <PropertyNotice v-for="issue in summary.quality.issues" :key="issue" tone="warning">{{ issue }}</PropertyNotice>
      </PropertyGroup>
    </template>
    <template v-if="selected === 'mesh_validation'">
      <PropertyGroup :title="uiText('common.validation')" :help="uiText('project.helpMeshValidation')" :help-details="[uiText('mesh.checkHelp')]">
        <PropertyRow :label="uiText('mesh.savedCheck')" :model-value="workflow.caseStatus?.inspection_status || 'Not checked'" />
        <PropertyRow :label="uiText('mesh.nativeInputs')" :model-value="summary.preparation" />
        <PropertyRow :label="uiText('mesh.title')" :model-value="summary.status" :state="summary.state" />
      <PropertyRow :label="uiText('mesh.checkEvidence')" :model-value="summary.quality?.check_mode || 'Not checked'" />
      <PropertyRow v-if="summary.quality?.source" :label="uiText('mesh.evidenceSource')" :model-value="summary.quality.source" :source="summary.quality.source" @open-source="openSource" />
      </PropertyGroup>
      <PropertyNotice v-if="summary.pending" tone="warning">{{ uiText('mesh.stale') }}</PropertyNotice>
      <slot name="validation" />
    </template>
    <slot />
  </div>
</template>

<style scoped>
.mesh-overview { container-type:inline-size; color:#172033; font-size:var(--wb-text-body); line-height:var(--wb-line-body); }
.mesh-overview > div { display:grid; grid-template-columns:minmax(84px, 34%) minmax(0, 1fr); align-items:center; gap:5px; min-height:32px; padding:3px 0; }
.mesh-overview > div + div { border-top:1px solid #edf1f7; }
dt, dd { min-width:0; overflow-wrap:anywhere; }
dt, .unit { font-size:12px; color:#526580; }
dd { font-variant-numeric:tabular-nums; }
.needs-review { color:#924900; }
.mesh-source { display:flex; align-items:center; justify-content:space-between; gap:4px; width:100%; min-height:24px; color:#1d4ed8; }
.mesh-source code { font-size:12px; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
.mesh-source code span { color:#526580; }
.mesh-source svg { flex:none; }
.mesh-source:hover code { text-decoration:underline; }
@container (max-width:264px) {
  .mesh-source code span { display:none; }
}
@container (max-width:214px) {
  .mesh-overview > div { grid-template-columns:minmax(0, 1fr); gap:0; padding-block:4px; }
}
</style>
