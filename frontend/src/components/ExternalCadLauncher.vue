<script setup>
import SectionHelp from './SectionHelp.vue'
import { computed, nextTick, ref, watch } from 'vue'
import { externalCadSystem, useCustomSystems } from '../lib/customSystems.js'
import { openWorkspaceTab, workspaceTabUrl, workspaceTabName } from '../lib/workspaceNavigation.js'
import { uiText } from '../i18n/index.js'

const props = defineProps({ casePath: String })
const opened = ref(false), dialog = ref(null), error = ref('')
const library = useCustomSystems(() => opened.value ? props.casePath : '')
const entries = computed(() => library.state.document.instances.filter(row => !row.archived && row.type_id === 'workbench.external-cad'))
const workspace = id => ({ id: 'custom-system', instanceId: id, bound: true, cell: '' })
async function open() {
  error.value = ''; opened.value = true
  await nextTick(); dialog.value?.showModal()
}
function choose(id) {
  if (!library.state.ready || library.state.busy || library.dirty.value || library.state.conflict) return
  openWorkspaceTab(window, props.casePath, workspace(id)); opened.value = false
}
async function create() {
  if (!library.state.ready || library.state.busy || library.dirty.value || library.state.conflict) return
  const path = props.casePath
  const child = window.open('', 'ofw-cad-create-' + path)
  if (!child) { error.value = uiText('project.cadAllowPopups'); return }
  const plugin = library.state.document.plugins.find(row => row.manifest.id === 'workbench.external-cad') || externalCadSystem()
  const instance = library.add(plugin, uiText('project.externalCad'), [18, 70])
  if (!instance) { child.close(); return }
  instance.host = 'desktop'; instance.values = { cad_tool: '' }
  if (!await library.save()) { child.close(); return }
  if (path !== props.casePath) { child.close(); return }
  child.name = workspaceTabName(window.location.href, path, workspace(instance.id))
  child.location.href = workspaceTabUrl(window.location.href, path, workspace(instance.id)); opened.value = false
}
watch(opened, value => { if (!value) dialog.value?.close() })
watch(() => props.casePath, () => { opened.value = false; error.value = '' })
defineExpose({ open })
</script>

<template>
  <dialog ref="dialog" class="cad-launcher" :aria-label="uiText('project.externalCad')" @close="opened=false" @cancel="opened=false">
    <header><div class="flex items-center gap-1"><strong>{{ uiText('project.externalCad') }}</strong><SectionHelp :label="uiText('project.externalCad')" :summary="uiText('project.helpGeometry')" :details="[uiText('project.cadAuthoringScope')]" /></div><button autofocus type="button" :aria-label="uiText('common.close')" @click="opened=false">×</button></header>
    <p v-if="!casePath">{{ uiText('project.openCreate') }}</p>
    <p v-if="error || library.state.error" role="alert">{{ error || library.state.error }}</p>
    <p v-if="library.state.busy" role="status">{{ uiText('common.loading') }}</p>
    <template v-if="library.dirty.value || library.state.conflict">
      <p role="status">{{ uiText('project.solverSaveProjectFirst') }}</p>
      <button type="button" :disabled="library.state.busy" @click="library.exportDraft">{{ uiText('common.exportDraft') }}</button>
      <button type="button" :disabled="library.state.busy || library.state.conflict" @click="library.save">{{ uiText('project.saveSystems') }}</button>
      <button type="button" :disabled="library.state.busy" @click="library.load(true)">{{ uiText('project.replaceSystems') }}</button>
    </template>
    <button v-for="row in entries" :key="row.id" type="button" class="cad-entry" :disabled="!library.state.ready || library.state.busy || library.dirty.value || library.state.conflict" @click="choose(row.id)"><strong>{{ row.title }}</strong><span>{{ row.values.cad_tool || uiText('project.cadSelectSoftware') }} · {{ row.host_label || uiText('project.cadHostNotConnected') }}</span></button>
    <button type="button" :disabled="!casePath || !library.state.ready || library.state.busy || library.dirty.value || library.state.conflict" @click="create">＋ {{ uiText('project.cadNewModule') }}</button>
    <button type="button" @click="opened=false">{{ uiText('common.close') }}</button>
  </dialog>
</template>
<style scoped>.cad-launcher{width:min(560px,94vw);max-height:85vh;overflow:auto;padding:20px;border:1px solid #cbd5e1;border-radius:7px;color:#334155;font:13px/1.5 system-ui}.cad-launcher::backdrop{background:#0f172a66}.cad-launcher header{display:flex;justify-content:space-between;gap:12px}.cad-launcher p{margin:12px 0}.cad-launcher button{border:1px solid #cbd5e1;padding:7px 10px;border-radius:4px;background:white;font:inherit;margin:5px 5px 5px 0}.cad-launcher button:disabled{opacity:.5}.cad-entry{display:block;width:100%;text-align:left}.cad-entry span{display:block;color:#64748b;font-size:12px}.cad-launcher :focus-visible{outline:2px solid #2563eb}</style>
