<script setup>
import { ref } from 'vue'
import axios from 'axios'
import { uiText } from '../i18n/index.js'

const props = defineProps({ casePath: String, locationId: String, revision: String, inputRevision: String })
const busy = ref(false), response = ref(null), failed = ref(false)

async function inspect() {
  busy.value = true
  failed.value = false
  response.value = null
  try {
    const { data } = await axios.get('/api/results/section', { params: {
      case_path: props.casePath, location_id: props.locationId, document_revision: props.revision,
      input_revision: props.inputRevision,
    } })
    if (data.location?.id !== props.locationId || data.document_revision !== props.revision ||
        data.input_revision !== props.inputRevision) {
      failed.value = true
      return
    }
    response.value = data
  } catch {
    failed.value = true
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <div class="section-velocity" data-testid="section-velocity">
    <button type="button" :disabled="busy" @click="inspect">{{ uiText(busy?'results.reading':'results.readSection') }}</button>
    <p v-if="failed" role="alert">{{ uiText('results.sectionRefresh') }}</p>
    <template v-if="response">
      <output v-if="response.sample" :title="response.sample.method">
        <strong>{{ response.sample.field }}</strong>
        <span>{{ uiText('results.sectionNormal') }} · {{ response.sample.normal_u_m_s.toFixed(6) }} m/s</span>
        <span>{{ uiText('results.sectionFlow', { value: response.sample.flow_l_min.toFixed(6) }) }}</span>
        <span>{{ Number(response.sample.area_m2.toPrecision(6)) }} m² · {{ response.sample.cells }} {{ uiText('results.sectionCells') }}</span>
      </output>
      <p v-else role="status">{{ uiText('results.'+response.reason) }}</p>
      <details>
        <summary>{{ uiText('results.sectionDict') }}</summary>
        <pre>{{ response.dictionary }}</pre>
      </details>
    </template>
  </div>
</template>

<style scoped>
.section-velocity {display:grid;gap:6px;min-width:0;margin:6px 0}
output {display:grid;gap:3px;font-size:12px;font-variant-numeric:tabular-nums}
strong {font-weight:600}
details, p {min-width:0;font-size:12px;color:#475569}
summary, button {cursor:pointer}
pre {overflow:auto;max-height:210px;padding:8px;background:#f8fafc;font-size:11px}
button {justify-self:start;padding:5px 8px;border:1px solid #cbd5e1;border-radius:4px;color:#2456a0;background:white}
</style>
