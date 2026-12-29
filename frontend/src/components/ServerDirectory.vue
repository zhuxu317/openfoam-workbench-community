<script setup>
import { computed, ref } from 'vue'
import { Copy, ExternalLink, Pencil, Plus, Server, X } from '@lucide/vue'
import { uiText } from '../i18n/index.js'
import { browserServer, readBrowserServers, serverDirectoryKey, serverScopes, updateBrowserServer } from '../lib/serverDirectory.js'

const props = defineProps({ workspace: String, version: String, status: String })
const dialog = ref(null)
const servers = ref([])
const editor = ref(null)
const original = ref('')
const error = ref('')
const copiedUrl = ref('')
const origin = window.location.origin
const current = computed(() => servers.value.find(server => server.url === origin))
const available = computed(() => Boolean(props.version && props.status !== 'offline'))
const scopeLabel = scope => uiText('project.serverScope_' + scope)

function open() {
  try { servers.value = readBrowserServers(window.localStorage) } catch { servers.value = [] }
  editor.value = null
  error.value = ''
  copiedUrl.value = ''
  dialog.value?.showModal()
}
function startEdit(server = null) {
  error.value = ''
  original.value = server?.url || ''
  editor.value = server ? { ...server } : { name: '', url: '', scope: 'lan' }
}
function saveCurrent() {
  const scope = ['127.0.0.1', 'localhost', '[::1]'].includes(window.location.hostname) ? 'local' : 'public'
  const draft = { name: scope === 'local' ? scopeLabel(scope) : window.location.hostname, url: origin, scope }
  try { browserServer(draft); startEdit(draft); original.value = '' }
  catch { error.value = 'address' }
}
function persist(rows) {
  window.localStorage.setItem(serverDirectoryKey, JSON.stringify(rows))
  servers.value = rows
}
function save() {
  try {
    const rows = updateBrowserServer(servers.value, editor.value, original.value)
    try { persist(rows) } catch { error.value = 'storage'; return }
    editor.value = null
    error.value = ''
  } catch (failure) { error.value = failure.message }
}
function remove() {
  try {
    persist(servers.value.filter(server => server.url !== original.value))
    editor.value = null
    error.value = ''
  } catch { error.value = 'storage' }
}
async function copyCodexRequest(server) {
  error.value = ''
  try {
    await navigator.clipboard.writeText(uiText('project.serverCodexRequest', {
      name: server.name, address: server.url, scope: scopeLabel(server.scope),
    }))
    copiedUrl.value = server.url
  } catch { error.value = 'clipboard' }
}
defineExpose({ open })
</script>

<template>
  <dialog ref="dialog" class="server-directory" :aria-label="uiText('project.servers')">
    <header>
      <h2><Server :size="19" />{{ uiText('project.servers') }}</h2>
      <button type="button" autofocus :aria-label="uiText('common.close')" @click="dialog.close()"><X :size="18" /></button>
    </header>
    <div class="current">
      <div>
        <strong>{{ current?.name || uiText('project.currentServer') }}</strong>
        <span>{{ origin }}</span>
      </div>
      <div class="service">
        <span :class="{ unavailable: !available }">{{ uiText(available ? 'project.serverConnected' : 'project.serverStatusUnknown') }}</span>
        <span v-if="version">v{{ version }}</span>
      </div>
    </div>
    <details v-if="workspace" class="workspace">
      <summary>{{ uiText('project.serverWorkspace') }}</summary>
      <code>{{ workspace }}</code>
    </details>

    <ul v-if="servers.length" class="servers">
      <li v-for="server in servers" :key="server.url">
        <div class="server-label"><strong>{{ server.name }}</strong><span>{{ scopeLabel(server.scope) }} · {{ server.url }}</span></div>
        <a :href="server.url" target="_blank" rel="noopener noreferrer"><ExternalLink :size="14" />{{ uiText('project.serverOpen') }}</a>
        <button type="button" :aria-label="uiText('project.serverCopyRequest')" :title="uiText('project.serverCopyRequest')"
          @click="copyCodexRequest(server)"><Copy :size="15" /></button>
        <button type="button" :aria-label="uiText('project.serverEdit', { name: server.name })" @click="startEdit(server)"><Pencil :size="15" /></button>
      </li>
    </ul>
    <div v-if="!editor" class="actions">
      <button type="button" @click="startEdit()"><Plus :size="16" />{{ uiText('project.serverAdd') }}</button>
      <button v-if="!current" type="button" @click="saveCurrent">{{ uiText('project.serverAddCurrent') }}</button>
    </div>
    <form v-else class="entry" @submit.prevent="save">
      <label>{{ uiText('project.serverName') }}<input v-model="editor.name" type="text" required maxlength="80"></label>
      <label>{{ uiText('project.serverNetwork') }}
        <select v-model="editor.scope">
          <option v-for="scope in serverScopes" :key="scope" :value="scope">{{ scopeLabel(scope) }}</option>
        </select>
      </label>
      <label class="address">{{ uiText('project.serverAddress') }}
        <input v-model="editor.url" type="url" required maxlength="500" :placeholder="editor.scope === 'local' ? 'http://127.0.0.1:5173' : 'https://workbench.example.org'">
      </label>
      <div class="actions address">
        <button type="submit" class="primary">{{ uiText('common.save') }}</button>
        <button type="button" @click="editor = null; error = ''">{{ uiText('common.cancel') }}</button>
        <button v-if="original" type="button" class="remove" @click="remove">{{ uiText('project.serverRemove') }}</button>
      </div>
    </form>
    <p v-if="copiedUrl" class="copied" role="status">{{ uiText('project.serverRequestCopied') }}</p>
    <p v-if="error" class="error" role="alert">{{ uiText('project.serverError_' + error) }}</p>
    <details class="usage">
      <summary>{{ uiText('project.serverConnectCodex') }}</summary>
      <p>{{ uiText('project.serverConnectCodexHelp') }}</p>
    </details>
  </dialog>
</template>

<style scoped>
.server-directory { position: fixed; margin: auto; width: min(34rem, 94vw); max-height: 86vh; padding: 16px; overflow: auto; background: white; border: 1px solid #d7dfea; border-radius: 12px; color: #17253a; box-shadow: 0 18px 50px #15264133; }
.server-directory::backdrop { background: #15264155; }
header, h2, .actions, li, a, button { display: flex; align-items: center; gap: 8px; }
header { justify-content: space-between; margin-bottom: 12px; }
h2 { font-size: 17px; font-weight: 650; }
button, a { border: 1px solid #c8d5e6; border-radius: 6px; padding: 5px 9px; font-size: 14px; color: #234879; }
button:hover, a:hover { background: #f0f5fb; }
.current { display: flex; justify-content: space-between; gap: 12px; padding: 12px; background: #f4f7fb; border-radius: 7px; }
.current strong, .server-label strong { display: block; font-size: 14px; margin-bottom: 3px; }
.current span, .server-label span { display: block; font-size: 13px; color: #54647a; overflow-wrap: anywhere; }
.service { text-align: right; flex-shrink: 0; }
.service span:first-child { color: #08715d; }
.service span.unavailable:first-child { color: #8a5213; }
.servers { margin-top: 10px; }
li { padding: 8px 0; border-bottom: 1px solid #e5eaf1; justify-content: flex-end; }
.server-label { margin-right: auto; min-width: 0; }
.entry { display: grid; grid-template-columns: 1fr 1fr; gap: 9px; margin-top: 12px; }
.entry label { display: grid; gap: 4px; min-width: 0; font-size: 14px; }
.address { grid-column: 1 / -1; }
input, select { border: 1px solid #c8d5e6; border-radius: 6px; padding: 6px 8px; width: 100%; }
.actions { flex-wrap: wrap; margin-top: 10px; }
button.primary { background: #2458c8; border-color: #2458c8; color: white; }
button.remove, .error { color: #a42239; }
.workspace, .usage, .error, .copied { margin-top: 9px; font-size: 13px; }
code { overflow-wrap: anywhere; }
summary { cursor: pointer; }
.usage p { padding: 6px 0; line-height: 1.5; }
@media (max-width: 460px) { .entry { grid-template-columns: 1fr; } }
</style>
