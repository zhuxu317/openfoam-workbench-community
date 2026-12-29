<script setup>
import { validToolCatalog } from '../lib/externalToolCatalog.js'
import axios from 'axios'
import { computed, onMounted, ref } from 'vue'
import { uiText } from '../i18n/index.js'
import { systemError } from '../lib/customSystems.js'

const emit = defineEmits(['profiles'])
const catalog = ref(null)
const busy = ref(false)
const error = ref('')
const manual = ref(false)
const host = ref('')
const version = ref('')
const product = ref('freecad')
const available = computed(() => (catalog.value?.detected || []).filter(tool =>
  !catalog.value.profiles.some(profile => profile.location === 'workbench' && profile.product === tool.product)))
const text = key => uiText('project.externalTools' + key)

async function run(operation) {
  busy.value = true
  error.value = ''
  try {
    const { data } = await operation()
    if (!validToolCatalog(data)) throw new Error(text('Unavailable'))
    catalog.value = data
    emit('profiles', catalog.value.profiles)
    return true
  } catch (reason) {
    error.value = reason.response?.data?.detail ? systemError(reason) : text('Unavailable')
    return false
  } finally { busy.value = false }
}
function discover() {
  return run(() => axios.get('/api/systems/external-tools', { timeout: 5000 }))
}
async function register(tool, location) {
  if (!catalog.value || busy.value) return
  const saved = await run(() => axios.post('/api/systems/external-tools', {
    expected_revision: catalog.value.revision, product: tool, location,
    ...(location === 'external' ? { host: host.value.trim(), version: version.value.trim() } : {}),
  }))
  if (saved && location === 'external') {
    manual.value = false
    host.value = ''
    version.value = ''
  }
}
onMounted(discover)
</script>

<template>
  <section class="tool-registry" data-testid="external-tools">
    <ul v-if="catalog?.profiles.length" class="external-profiles">
      <li v-for="profile in catalog.profiles" :key="profile.id">
        <strong>{{ profile.name }}</strong>
        <span>{{ [profile.host, profile.version].filter(Boolean).join(' · ') }}</span>
        <small>{{ text(profile.status === 'detected' ? 'Detected' : 'Exchange') }}</small>
      </li>
    </ul>
    <div class="external-actions">
      <button type="button" :disabled="busy" @click="discover">{{ text('Discover') }}</button>
      <button type="button" :disabled="busy" :aria-expanded="manual" @click="manual = !manual">{{ text('AddExternal') }}</button>
    </div>
    <ul v-if="available.length" class="external-profiles">
      <li v-for="tool in available" :key="tool.product">
        <strong>{{ tool.name }}</strong><span>{{ [catalog.host, tool.version].filter(Boolean).join(' · ') }}</span>
        <button type="button" :disabled="busy" @click="register(tool.product, 'workbench')">{{ text('Register') }}</button>
      </li>
    </ul>
    <p v-else-if="!error && catalog && !catalog.profiles.length" role="status">{{ text('NoneDetected') }}</p>
    <div v-if="manual" class="tool-fields">
      <label>{{ text('Software') }}
        <select v-model="product"><option value="freecad">{{ text('FreeCAD') }}</option><option value="fluent">{{ text('FluentMeshing') }}</option></select>
      </label>
      <label>{{ text('Host') }}<input v-model="host" type="text" maxlength="100"></label>
      <label>{{ text('Version') }}<input v-model="version" type="text" maxlength="60"></label>
      <button type="button" :disabled="busy || !catalog || !host.trim()" @click="register(product, 'external')">{{ text('Register') }}</button>
    </div>
    <p v-if="error" role="alert">{{ error }}</p>
  </section>
</template>

<style scoped>
.tool-registry, .tool-fields { display: grid; gap: .75rem; }
.external-profiles { list-style: none; padding: 0; margin: 0; display: grid; gap: .55rem; }
.external-profiles li { display: grid; grid-template-columns: 1fr auto; gap: .15rem .65rem; padding: .6rem .7rem; border: 1px solid #dce5ef; border-radius: 6px; align-items: center; }
.external-profiles li span { grid-row: 2; overflow-wrap: anywhere; color: #536983; }
.external-profiles li :is(button, small) { grid-row: 1 / 3; grid-column: 2; }
.external-actions { display: flex; flex-wrap: wrap; gap: .5rem; }
.tool-registry button { border: 1px solid #c8d6e5; border-radius: 5px; background: white; padding: .35rem .65rem; }
.tool-registry button:disabled { opacity: .6; }
.tool-fields label { display: grid; gap: .25rem; }
</style>
