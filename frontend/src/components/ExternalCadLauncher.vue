<script setup>
import { computed, ref, watch } from 'vue'
import SectionHelp from './SectionHelp.vue'
import CustomSystemPanel from './CustomSystemPanel.vue'
import { externalCadSystem, useCustomSystems } from '../lib/customSystems.js'
import { uiText } from '../i18n/index.js'
import { setupText as tr } from '../utils/guidedSetup'

const props = defineProps({ active: Boolean, geometry: Object, casePath: String, saved: Object, createReviewRequest: Function })
const emit = defineEmits(['close', 'dirty', 'inputs-changed'])
const selected = ref('')
const loaded = ref(false)
const library = useCustomSystems(() => loaded.value ? props.casePath : '')
const entries = computed(() => library.state.document.instances.filter(row =>
  !row.archived && ['workbench.external-cad', 'workbench.freecad'].includes(row.type_id)))
const bodies = computed(() => (props.geometry?.params?.modules || [])
  .map(body => body?.display_name || body?.name).filter(Boolean))
const current = computed(() => entries.value.find(row => row.id === selected.value))
const locked = computed(() => !library.state.ready || library.state.busy || library.dirty.value || library.state.conflict)
watch([() => props.casePath, () => props.active], ([path, active], previous) => {
  if (path !== previous?.[0]) { loaded.value = false; selected.value = '' }
  if (active && path) loaded.value = true
}, { immediate:true })
watch(library.dirty, value => emit('dirty', value), {flush:'sync'})

async function create() {
  if (locked.value) return
  const path = props.casePath
  const plugin = library.state.document.plugins.find(row => row.manifest.id === 'workbench.external-cad') || externalCadSystem()
  const instance = library.add(plugin, uiText('project.externalCad'), [18, 70])
  if (!instance) return
  instance.host = 'desktop'
  instance.values = { cad_tool: '' }
  selected.value = instance.id
  await library.save()
  if (path !== props.casePath) selected.value = ''
}
</script>

<template>
  <section v-if="loaded" v-show="active" class="cad-launcher" data-testid="settings-cad" :aria-label="uiText('project.externalCad')">
    <header>
      <button v-if="current" type="button" :aria-label="tr('Back to CAD modules','返回 CAD 模块列表')" @click="selected=''">←</button>
      <strong>{{ uiText('project.externalCad') }}</strong>
      <SectionHelp :label="uiText('project.externalCad')" :summary="uiText('project.helpGeometry')" :details="[uiText('project.cadAuthoringScope')]" />
      <button type="button" :aria-label="uiText('common.close')" @click="emit('close')">×</button>
    </header>
    <div class="cad-content">
      <CustomSystemPanel v-if="current" :key="current.id" :saved="saved" :create-review-request="createReviewRequest"
        :library="library" :case-path="casePath" :instance-id="current.id"
        @close="selected=''" @inputs-changed="emit('inputs-changed', $event)" />
      <template v-else>
        <div v-if="bodies.length" class="cad-source">
          <span>{{ tr('Current geometry', '当前几何') }}</span>
          <span v-for="(name,index) in bodies.slice(0,3)" :key="index">{{ name }}</span>
          <span v-if="bodies.length > 3">+{{ bodies.length-3 }}</span>
        </div>
        <p v-if="library.state.error" role="alert">{{ library.state.error }}</p>
        <p v-if="library.state.busy" role="status">{{ uiText('common.loading') }}</p>
        <template v-if="library.dirty.value || library.state.conflict">
          <p role="status">{{ uiText('project.solverSaveProjectFirst') }}</p>
          <button type="button" :disabled="library.state.busy" @click="library.exportDraft">{{ uiText('common.exportDraft') }}</button>
          <button type="button" :disabled="library.state.busy || library.state.conflict" @click="library.save">{{ uiText('project.saveSystems') }}</button>
          <button type="button" :disabled="library.state.busy" @click="library.load(true)">{{ uiText('project.replaceSystems') }}</button>
        </template>
        <button v-for="row in entries" :key="row.id" type="button" class="cad-entry"
          :disabled="library.state.busy" @click="selected=row.id">
          <strong>{{ row.title }}</strong>
          <span>{{ row.values?.cad_tool || uiText('project.cadSelectSoftware') }} · {{ row.host_label || uiText('project.cadHostNotConnected') }}</span>
        </button>
        <button v-if="library.state.error && !library.state.ready" type="button" @click="library.load()">{{ tr('Retry','重试') }}</button>
        <button type="button" :disabled="locked" @click="create">＋ {{ uiText('project.cadNewModule') }}</button>
      </template>
    </div>
  </section>
</template>
<style scoped>
.cad-launcher { flex:1; overflow:auto; min-height:0; font-size:13px; color:#253950; overflow-wrap:anywhere; }
header { position:sticky; top:0; background:#f5f8fc; z-index:1; display:flex; gap:6px; align-items:center; padding:6px 10px; border-bottom:1px solid #dbe4f0; }
header strong { flex:1; }
button { border-radius:4px; padding:4px 8px; min-height:28px; }
.cad-content { padding:10px; display:grid; grid-template-columns:minmax(0,1fr); gap:8px; }
.cad-source { background:#f3f5f8; border-radius:4px; padding:8px; display:grid; gap:3px; }
.cad-source span:first-child { color:#556883; font-size:12px; }
.cad-content > button { text-align:left; border:1px solid #cdd9e8; }
button:enabled:hover { background:#eef5ff; color:#1d4ed8; }
button:disabled { opacity:.55; }
.cad-entry span { display:block; color:#56667b; font-size:12px; }
.cad-launcher :deep(.system-panel) { min-width:0; grid-template-columns:minmax(0,1fr); }
.cad-launcher :deep(:is(input,select,textarea)) { max-width:100%; min-width:0; }
</style>
