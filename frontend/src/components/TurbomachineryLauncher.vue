<script setup>
import SectionHelp from './SectionHelp.vue'
import { computed, nextTick, ref, watch } from 'vue'
import { uiText } from '../i18n/index.js'
import CustomSystemPanel from './CustomSystemPanel.vue'

const props = defineProps({ library: Object, casePath: String, placeInstance: Function })
const emit = defineEmits(['open-instance', 'open-case'])
const dialog = ref(null), opened = ref(false), creating = ref(false)
const placement = ref(null)
const instances = computed(() => props.library.state.document.instances.filter(instance => instance.type_id === 'workbench.turbomachinery' && !instance.archived))
const unavailable = computed(() => props.library.state.busy || props.library.state.conflict)
const saving = computed(() => props.library.state.ready && props.library.state.busy)

async function open(point = null) {
  if (opened.value) return
  placement.value = point
  creating.value = Boolean(point) || instances.value.length === 0
  opened.value = true
  await nextTick()
  dialog.value?.showModal()
}
function reset() { opened.value = false; placement.value = null; dialog.value?.close() }
function close() { if (!saving.value) reset() }
function openInstance(id, casePath = props.casePath) {
  if (casePath !== props.casePath || casePath !== props.library.state.path) return
  reset(); emit('open-instance', id, casePath)
}
async function openExisting(id) {
  const path = props.casePath
  if (props.library.dirty.value && !await props.library.save()) return
  openInstance(id, path)
}
watch(() => props.casePath, reset)
watch(() => props.library.state.ready, ready => { if (opened.value && ready) creating.value = Boolean(placement.value) || instances.value.length === 0 })
defineExpose({ open })
</script>

<template>
  <dialog ref="dialog" class="generator-dialog" :aria-label="uiText('project.turboLauncher')" @cancel.prevent="close" @close="opened=false">
    <template v-if="opened">
      <header><div class="flex items-center gap-1"><h2>{{ uiText('project.turboLauncher') }}</h2><SectionHelp :label="uiText('project.turboLauncher')" :summary="uiText('project.helpTurbomachinery')" :details="[uiText('project.turboConcept')]" /></div><button autofocus type="button" :aria-label="uiText('common.close')" :disabled="saving" @click="close">×</button></header>
      <p v-if="saving" role="status">{{ uiText('project.turboSaving') }}</p>
      <template v-if="!casePath">
        <p>{{ uiText('project.turboOpenCase') }}</p>
        <button type="button" @click="close();emit('open-case')">{{ uiText('project.openCreate') }}</button>
      </template>
      <template v-else-if="!library.state.ready">
        <p role="status">{{ uiText('project.turboLoading') }}</p>
        <p v-if="library.state.error" role="alert">{{ library.state.error }}</p>
        <button v-if="library.state.error" type="button" :disabled="library.state.busy" @click="library.load()">{{ uiText('common.retry') }}</button>
      </template>
      <template v-else-if="!creating">
        <p>{{ uiText('project.turboChooseExisting') }}</p>
        <p v-if="library.dirty.value">{{ uiText('project.turboSaveDraftsFirst') }}</p>
        <p v-if="library.state.error" role="alert">{{ library.state.error }}</p>
        <ul class="generator-instances"><li v-for="instance in instances" :key="instance.id"><button type="button" :disabled="library.state.busy || library.state.conflict" @click="openExisting(instance.id)">{{ uiText(library.dirty.value?'project.turboSaveOpenNamed':'project.turboOpenNamed', { name: instance.title }) }}</button></li></ul>
        <p v-if="library.state.conflict" role="alert">{{ uiText('project.retainedDraft') }}</p>
        <button type="button" :disabled="unavailable" @click="creating=true">{{ uiText('project.turboCreateNew') }}</button>
      </template>
      <template v-else>
        <CustomSystemPanel :library="library" :case-path="casePath" :place-instance="() => placeInstance(placement)" initial-template="workbench.turbomachinery" creating @created="openInstance" @close="close" />
        <button v-if="instances.length" type="button" class="generator-back" :disabled="library.state.busy" @click="creating=false">{{ uiText('project.turboBackToExisting') }}</button>
      </template>
    </template>
  </dialog>
</template>

<style scoped>
.generator-dialog{width:min(720px,94vw);max-height:90vh;overflow:auto;padding:20px;border:1px solid #cbd5e1;border-radius:7px;color:#172033;background:white;font:inherit;font-size:var(--wb-text-body,13px);line-height:var(--wb-line-body,1.5)}.generator-dialog::backdrop{background:#0f172a55}header{display:flex;justify-content:space-between;align-items:center;gap:16px}h2{font-size:17px;font-weight:600}button{border:1px solid #cbd5e1;border-radius:4px;padding:6px 10px;color:#2456a0;background:white;white-space:normal;overflow-wrap:anywhere;text-align:left}button:disabled{opacity:.5;cursor:default}p{margin:12px 0;color:#64748b}.generator-description{font-size:12px}.generator-instances{display:grid;gap:8px;padding:0;margin:14px 0;list-style:none}.generator-instances button{width:100%}.generator-back{margin-top:14px}
</style>
