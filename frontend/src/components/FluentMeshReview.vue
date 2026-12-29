<script setup>
import axios from 'axios'
import { computed, onMounted, ref, watch } from 'vue'
import { uiText } from '../i18n/index.js'
import { systemError } from '../lib/customSystems.js'

const props = defineProps({ casePath: String, library: Object, artifact: Object })
const emit = defineEmits(['adopted'])
const runtimes = ref([])
const runtime = ref('')
const receipt = ref(null)
const busy = ref(false)
const error = ref('')
const failedLog = ref('')
const text = key => uiText('project.externalTools' + key)
const locked = computed(() => busy.value || props.library.dirty.value || props.library.state.busy || props.library.state.conflict)
watch([runtime, () => props.library.state.revision, () => props.library.state.inputRevision], () => {
  if (receipt.value?.status === 'preview') receipt.value = null
})
onMounted(async () => {
  try {
    const [available, recorded] = await Promise.all([
      axios.get('/api/systems/fluent-mesh-runtimes'),
      axios.get('/api/systems/fluent-mesh-review', { params: { case_path: props.casePath, artifact_id: props.artifact.id } }),
    ])
    runtimes.value = available.data.runtimes
    receipt.value = recorded.data.receipt
    if (runtimes.value.length === 1) runtime.value = runtimes.value[0].id
  } catch (reason) { error.value = systemError(reason) }
})

async function review(adopt = false) {
  if (locked.value || !runtime.value || (adopt && !receipt.value?.preview_hash)) return
  const hash = adopt ? receipt.value.preview_hash : ''
  receipt.value = null
  busy.value = true
  error.value = ''
  failedLog.value = ''
  const inputRevision = props.library.state.inputRevision
  const projectRevision = props.library.state.revision
  try {
    const { data } = await axios.post('/api/systems/fluent-mesh', {
      case_path: props.casePath, artifact_id: props.artifact.id, input_revision: inputRevision,
      expected_revision: projectRevision, runtime_id: runtime.value, preview_hash: hash,
    }, { timeout: 125000 })
    if (data.case_inputs_changed) {
      receipt.value = data
      await props.library.load()
      emit('adopted')
    } else if (inputRevision === props.library.state.inputRevision && projectRevision === props.library.state.revision) {
      receipt.value = data
    }
  } catch (reason) {
    error.value = systemError(reason)
    failedLog.value = reason.response?.data?.detail?.log || ''
  } finally { busy.value = false }
}
</script>

<template>
  <section class="fluent-review" data-testid="fluent-mesh-review">
    <label v-if="runtimes.length && !['adopted', 'outdated'].includes(receipt?.status)">
      <span>{{ text('ConversionRuntime') }}</span>
      <select v-model="runtime" :disabled="locked">
        <option value="">{{ text('ChooseRuntime') }}</option>
        <option v-for="row in runtimes" :key="row.id" :value="row.id">{{ row.version }} · {{ row.id }}</option>
      </select>
    </label>
    <p v-else-if="!runtimes.length">{{ text('RuntimeNeeded') }}</p>
    <div v-if="receipt" class="mesh-evidence">
      <strong>{{ text(receipt.status === 'adopted' ? 'MeshAdopted' : receipt.status === 'outdated' ? 'ReviewOutdated' : 'MeshChecked') }}</strong>
      <ul :aria-label="text('ImportedPatches')"><li v-for="patch in receipt.patches" :key="patch.name">
        <code>{{ patch.name }}</code> <span>{{ patch.source_type ? patch.source_type + ' → ' : '' }}{{ patch.mesh_patch_type }}</span>
      </li></ul>
      <details><summary>{{ text('CheckMesh') }}</summary><pre>{{ receipt.log }}</pre></details>
    </div>
    <div v-if="runtimes.length && !['adopted', 'outdated'].includes(receipt?.status)" class="review-actions">
      <button type="button" :disabled="locked || !runtime" @click="review()">{{ text('PreviewMesh') }}</button>
      <button v-if="receipt?.status === 'preview'" type="button" :disabled="locked" @click="review(true)">{{ text('AdoptMesh') }}</button>
    </div>
    <p v-if="busy" role="status">{{ text('ConvertingMesh') }}</p>
    <p v-if="error" role="alert">{{ error }}</p>
    <details v-if="failedLog"><summary>{{ text('OpenFOAMLog') }}</summary><pre>{{ failedLog }}</pre></details>
  </section>
</template>

<style scoped>
.fluent-review, .mesh-evidence { display: grid; gap: .45rem; }
.fluent-review label, .review-actions { display: flex; flex-wrap: wrap; align-items: center; gap: .45rem; }
.fluent-review :is(button, select) { border: 1px solid #c8d6e5; border-radius: 5px; background: white; padding: .3rem .6rem; }
.fluent-review button:disabled { opacity: .6; }
.mesh-evidence ul { display: flex; flex-wrap: wrap; padding: 0; gap: .4rem; list-style: none; }
.mesh-evidence li { background: #edf4fa; padding: .2rem .4rem; border-radius: 4px; }
.mesh-evidence li span { color: #536983; }
.fluent-review pre { max-height: 15rem; overflow: auto; white-space: pre-wrap; }
</style>
