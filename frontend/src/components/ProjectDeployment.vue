<script setup>
import WorkspaceIcon from './WorkspaceIcon.vue'
import { Check, ChevronDown, Copy, ExternalLink, FolderCode, FolderOpen, Monitor, Server, Cpu, Sparkles, X } from '@lucide/vue'
import axios from 'axios'
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { setupText as tr } from '../utils/guidedSetup'
import { uiText } from '../i18n/index.js'
import { mergeBrowserServers, parseBrowserServers, readBrowserServers } from '../lib/serverDirectory.js'
import { normalizeDeploymentBrowserUrl, useProjectDeployment } from '../lib/projectDeployment.js'
import { editorWorkspaceUrl, prepareLocalEditor, probeEditorPage, resolveCaseEditor } from '../lib/editorWorkspace.js'
import { interactionReference } from '../utils/interactionReferences.js'
import { requestSuggestionAnnotation } from '../lib/suggestionAnnotation.js'
import ProjectEnvironment from './ProjectEnvironment.vue'
import ExternalToolsPanel from './ExternalToolsPanel.vue'
import SuggestionReference from './SuggestionReference.vue'
import EditorWindowNotice from './EditorWindowNotice.vue'

const props = defineProps({ dialogOnly:Boolean, casePath: String, observedRevision: String, evidence: Object, createRequest: Function })
const emit = defineEmits(['open-servers', 'environment-saved', 'external-profiles'])
const dialog = ref(null)
const section = ref('workbench')
const runtime = ref('')
const savedServers = ref([])
const configuredServers = parseBrowserServers(import.meta.env.VITE_WORKBENCH_CONNECTIONS)
const browserServers = computed(() => mergeBrowserServers(configuredServers, savedServers.value))
const manualOpen = ref(false)
const runtimePanel = ref(null)
const browsing = ref(false)
const firstSetup = ref(false)
const setupNeeded = computed(() => !props.casePath || (runtimePanel.value?.setup && runtimePanel.value.setup.status !== 'ready'))
function browse() {
  browsing.value = true
  dialog.value?.close()
}
function finishBinding(path) {
  emit('environment-saved', path)
  if (props.dialogOnly || firstSetup.value) dialog.value?.close()
}
const connectionRequest = ref('')
const connectionCopied = ref(false)
const namingProfile = ref(false)
const profileName = ref('')
const nameInput = ref(null)
const recommendation = ref(null)
const directoryCopied = ref(false)
const editorSetup = ref(false)
const blockedEditorEntry = ref('')
const defaultWorkbenchName = 'Workbench-1'
const slurm = { name: 'Slurm', submit: 'sbatch', queue: 'squeue', accounting: 'sacct' }
const actions = {
  tools: [{ choice: 'discover', label: 'ExternalToolsCodex', prompt: 'SetupExternalTools' }],
  files: [
    { choice: 'local', label: 'LocalFiles', prompt: 'SetupLocalFiles' },
    { choice: 'workbench', label: 'SameWorkbench', prompt: 'SetupWorkbenchFiles' },
    { choice: 'remote', label: 'OtherStorage', prompt: 'SetupRemoteFiles' },
  ],
  compute: [
    { choice: 'workbench', label: 'SameWorkbench', prompt: 'SetupWorkbenchCompute' },
    { choice: 'direct', label: 'DirectSsh', prompt: 'SetupDirectCompute' },
    { choice: 'slurm', label: 'SlurmCluster', prompt: 'SetupSlurmCompute' },
  ],
  runtime: [
    { choice: 'installed', label: 'InstalledRuntime', prompt: 'SetupInstalledRuntime' },
    { choice: 'other', label: 'OtherRuntime', prompt: 'SetupOtherRuntime' },
  ],
}
const editorAction = { choice: 'editor', label: 'SetupEditor', prompt: 'SetupEditorRequest' }
const { saved, draft, dirty, busy, error, conflict, updated, load, save, saveAs, activateProfile, revertDraft } =
  useProjectDeployment(() => props.casePath || '')
const title = key => uiText('project.deployment' + key)
const observed = computed(() => saved.value?.observed || {})
const settings = computed(() => saved.value?.document)
const group = computed(() => settings.value?.profiles[section.value])
const currentProfile = computed(() => group.value?.active ?? '')
const profileNames = computed(() => [currentProfile.value, ...(group.value?.saved || []).map(row => row.name)]
  .sort((a, b) => a.localeCompare(b)))
const editor = ref({ status: 'checking', address: '' })
const editorEdited = computed(() => Boolean(settings.value && draft.value.files.editor_url !== settings.value.files.editor_url))
const editorState = computed(() => editorEdited.value ? 'save_address' : editor.value.status)
const editorLabel = computed(() => uiText('project.editorConnection_' + editorState.value))
const editorWarning = computed(() => props.casePath && ['not_configured', 'configuration_invalid', 'route_missing', 'service_unavailable'].includes(editorState.value))
const editorLink = computed(() => props.casePath && editor.value.address && !editorWarning.value
  ? editorWorkspaceUrl(editor.value.address, props.casePath) : '')
watch(editorLink, () => { blockedEditorEntry.value = '' })
const savedDirectory = computed(() => settings.value?.files.case_directory
  || ((!settings.value || settings.value.files.mode === 'workbench') ? observed.value.case_directory : ''))
const canRecommend = computed(() => Boolean(props.createRequest && props.casePath && props.evidence?.case_id
  && props.evidence.case_path === props.casePath && props.evidence.revision))
let editorCheck = 0

async function checkEditor() {
  const stamp = ++editorCheck, path = props.casePath
  editor.value = { status: path ? 'checking' : 'not_configured', address: '' }
  if (!path) return
  try {
    const info = await resolveCaseEditor(axios, path)
    const status = info.address ? await probeEditorPage(info.address).catch(() => 'service_unavailable') : info.status
    if (stamp === editorCheck) editor.value = { status, address: info.address || '', local_sign_in: info.local_sign_in }
  } catch {
    if (stamp === editorCheck) editor.value = { status: 'service_unavailable', address: '' }
  }
}
watch([() => props.casePath, () => settings.value?.files.editor_url], checkEditor, { immediate: true })
onBeforeUnmount(() => editorCheck++)
const currentAddress = computed(() => {
  try { return normalizeDeploymentBrowserUrl(window.location.origin) } catch { return '' }
})
const otherServers = computed(() => browserServers.value.filter(row => row.url !== currentAddress.value))
const currentServer = computed(() => browserServers.value.find(row => row.url === currentAddress.value))
const workbench = computed(() => {
  const service = settings.value?.workbench
  if (currentAddress.value && service?.browser_url === currentAddress.value && service.name) return service.name
  return currentServer.value?.name || defaultWorkbenchName
})
const items = computed(() => {
  const file = settings.value?.files
  const compute = settings.value?.compute
  const sameFiles = !file || file.mode === 'workbench'
  const sameCompute = !compute || compute.mode === 'workbench'
  const storage = sameFiles ? title('SameWorkbench')
    : file.mode === 'local' ? title('LocalFiles') : file.host || title(file.mode === 'shared' ? 'SharedFiles' : 'ServerFiles')
  const execution = sameCompute ? [title('SameWorkbench'), runtime.value].filter(Boolean).join(' · ')
    : [compute.host || title('TargetPending'), compute.mode === 'slurm' ? slurm.name : title('Direct')].join(' · ')
  const profiles = settings.value?.profiles
  return [
    { key: 'workbench', title: title('Workbench'), value: workbench.value, icon: Server },
    { key: 'files', title: title('Files'), value: [profiles?.files.active, storage].filter(Boolean).join(' · '), icon: FolderOpen },
    { key: 'compute', title: title('Compute'), value: [profiles?.compute.active, execution].filter(Boolean).join(' · '), icon: Cpu },
  ]
})
const tabs = computed(() => [...items.value, { key: 'runtime', title: title('OpenFoam') }, { key: 'tools', title: uiText('project.externalToolsTitle') }])
const currentLocation = computed(() => items.value.find(item => item.key === section.value)?.value || '')
const locked = computed(() => busy.value || !saved.value)
const slurmReady = computed(() => Boolean(draft.value.compute.host && draft.value.compute.ntasks && draft.value.compute.wall_time))

function refreshServers() {
  try { savedServers.value = readBrowserServers(window.localStorage) } catch { savedServers.value = [] }
}

function open(target = 'workbench') {
  firstSetup.value = target === 'runtime' && setupNeeded.value
  openSection(target)
  refreshServers()
  if (!dialog.value?.open) {
    manualOpen.value = false
    connectionRequest.value = ''
    dialog.value?.showModal()
  }
  refreshEnvironment()
}

function openSection(target) {
  if (section.value !== target) {
    namingProfile.value = false
    manualOpen.value = false
    editorSetup.value = false
    connectionRequest.value = ''
  }
  section.value = target
  if (target === 'files' && editor.value.status !== 'checking') void checkEditor()
}

function updateManual(target, event) {
  if (section.value === target) manualOpen.value = event.target.open
}

function refreshEnvironment() {
  if (!dialog.value?.open || !props.casePath) return
  void load()
  if (section.value === 'runtime') void runtimePanel.value?.refresh()
}
onMounted(() => window.addEventListener('focus', refreshEnvironment))
onBeforeUnmount(() => window.removeEventListener('focus', refreshEnvironment))

async function openEditorWindow(event, entry) {
  if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return
  event.preventDefault()
  blockedEditorEntry.value = ''
  let editorWindow
  try {
    editorWindow = window.open('about:blank', '_blank', 'popup,width=1280,height=900')
    if (editorWindow && !editorWindow.closed) {
      // Keep a handle long enough to detect blocking, then detach before navigation.
      editorWindow.opener = null
      const target = editorLink.value
      if (editor.value.local_sign_in) await prepareLocalEditor(editor.value)
      if (!target || target !== editorLink.value) return editorWindow.close()
      editorWindow.location.replace(target)
      return
    }
  } catch {
    editorWindow?.close()
  }
  blockedEditorEntry.value = entry
}

function askCodex(action, event) {
  if (!canRecommend.value) return
  const key = section.value
  const target = { kind: 'parameter', id: 'project_environment_' + key,
    label: title(action.label), source: 'project_environment',
    details: { setup_choice: action.choice } }
  const reference = interactionReference(target, { geometry: { case_path: props.casePath } }, props.evidence, dirty.value)
  const workspaceId = observed.value.workspace_id || props.evidence.workspace_id
  recommendation.value.start({
    ...reference, intent: 'recommendation', prompt: title(action.prompt),
    ...(workspaceId && currentAddress.value ? { workspace_id: workspaceId, browser_origin: currentAddress.value } : {}),
  }, event.currentTarget)
}

function inspectWorkbenchHost() {
  if (props.casePath && (dirty.value || conflict.value || draft.value.compute.mode !== 'workbench')) {
    openSection('compute')
    return
  }
  void runtimePanel.value?.reload()
}

function requestConnection(kind, event) {
  const instruction = kind === 'check'
    ? tr('Read-only. Ask which remote Workbench to check. Distinguish SSH, plugin pairing and runtime availability. Do not transfer files, change settings or run jobs.',
      '只读检查。请先确认目标远端 Workbench，区分 SSH 未连、插件待配对和安装不可用。不传输文件、不改设置、不启动任务。')
    : kind === 'runtime' ? title('SetupOtherRuntime') : title(kind === 'local' ? 'AddLocalRequest' : 'AddRemoteRequest')
  const prompt = [instruction, currentAddress.value].filter(Boolean).join(' ')
  const result = requestSuggestionAnnotation(event.currentTarget, {
    initialComment: prompt.length <= 240 ? prompt : instruction,
    metadata: { intent: kind === 'check' ? 'workbench_check' : 'workbench_setup', location: kind, browser_origin: currentAddress.value },
    mode: 'default', omitScreenshot: true,
  })
  connectionRequest.value = result.status === 'accepted' ? '' : prompt
  connectionCopied.value = false
}

async function copyConnectionRequest() {
  const request = connectionRequest.value
  try {
    await navigator.clipboard.writeText(request)
    if (connectionRequest.value === request) connectionCopied.value = true
  } catch { /* The visible request is selectable. */ }
}

async function copyDirectory() {
  const path = savedDirectory.value
  try {
    await navigator.clipboard.writeText(path)
    if (savedDirectory.value === path) directoryCopied.value = true
  } catch { /* The visible path can also be selected. */ }
}

async function switchProfile(event) {
  const name = event.target.value
  event.target.value = currentProfile.value
  await activateProfile(section.value, name)
}

async function nameProfile() {
  namingProfile.value = true
  profileName.value = ''
  await nextTick()
  nameInput.value?.focus()
}

async function submitSettings() {
  if (section.value === 'runtime') return
  if (!namingProfile.value) {
    if (section.value === 'workbench' && draft.value.workbench.name.trim() && !draft.value.workbench.browser_url)
      draft.value.workbench.browser_url = currentAddress.value
    return save()
  }
  if (await saveAs(section.value, profileName.value)) namingProfile.value = false
}

function useServer(event) {
  const selected = browserServers.value.find(row => row.url === event.target.value)
  if (selected) Object.assign(draft.value.workbench, { name: selected.name, browser_url: selected.url })
  event.target.value = ''
}

watch([savedDirectory, section], () => { directoryCopied.value = false })
watch(() => saved.value?.revision, (current,previous) => {
  if (current && previous && current !== previous) void runtimePanel.value?.reload()
})
watch(() => props.casePath, () => { browsing.value=false; runtime.value = ''; editorSetup.value = false; dialog.value?.close() }, { flush: 'sync' })
defineExpose({ open })
</script>

<template>
  <div v-if="!dialogOnly" class="deployment-strip" :aria-label="title('Title')" role="group" data-testid="deployment-summary">
    <button v-for="item in items" :key="item.key" type="button" :aria-label="item.title"
      :title="item.value" :aria-description="item.key === 'files' && editorWarning ? editorLabel : undefined"
      aria-haspopup="dialog" @click="open(item.key)">
      <component :is="item.icon" :size="16" aria-hidden="true" />
      <span class="summary-text"><span>{{ item.title }}</span><strong>{{ item.value }}</strong></span>
      <span v-if="item.key === 'files' && editorWarning" class="editor-indicator" :title="editorLabel" :aria-label="editorLabel" data-testid="editor-configuration-indicator">
        <FolderCode :size="13" aria-hidden="true" />
      </span>
      <ChevronDown :size="12" class="summary-chevron" aria-hidden="true" />
    </button>
    <a v-if="editorLink" class="editor-shortcut" data-testid="project-editor-shortcut" :href="editorLink"
      target="_blank" rel="noopener noreferrer" @click="openEditorWindow($event, 'shortcut')"
      :aria-label="uiText('project.editorConnectionOpen')" :title="uiText('project.editorConnectionOpen')">
      <FolderCode :size="17" aria-hidden="true" />
      <span>{{ uiText('project.editorConnectionShort') }}</span>
    </a>
    <button v-else type="button" class="editor-shortcut" data-testid="project-editor-shortcut" :disabled="!casePath"
      :aria-label="uiText('project.editorConnectionOpen')" :title="editorWarning ? editorLabel : uiText('project.editorConnectionOpen')"
      @click="open('files')">
      <FolderCode :size="17" aria-hidden="true" />
      <span>{{ uiText('project.editorConnectionShort') }}</span>
    </button>
  </div>
  <div v-if="!dialogOnly && setupNeeded && !browsing" class="setup-strip" data-testid="setup-first">
    <strong>{{ casePath ? tr('Preview mode','预览模式') : tr('Choose a runtime','选择运行环境') }}</strong>
    <button type="button" @click="browse">{{ tr('Browse only','仅浏览') }}</button>
    <button type="button" class="configure" @click="open('runtime')">{{ tr('Configure environment','配置计算环境') }}</button>
  </div>
  <EditorWindowNotice v-if="blockedEditorEntry === 'shortcut' && editorLink" :href="editorLink"
    @dismiss="blockedEditorEntry = ''" />

  <dialog ref="dialog" class="deployment-drawer" :aria-label="title('Title')" data-testid="deployment-drawer" @close="namingProfile = false; runtimePanel?.cancelPreview()">
    <header>
      <h2>{{ title('Title') }}</h2>
      <button type="button" autofocus :aria-label="uiText('common.close')" @click="dialog.close()"><X :size="19" /></button>
    </header>
    <nav :aria-label="title('Title')">
      <button v-for="tab in tabs" :key="tab.key" type="button" :aria-pressed="section === tab.key"
        @click="openSection(tab.key)"><component v-if="tab.icon" :is="tab.icon" :size="14" class="workspace-icon" aria-hidden="true"/><WorkspaceIcon v-else :name="tab.key"/>{{ tab.title }}</button>
    </nav>

    <form class="deployment-form" @submit.prevent="submitSettings">
      <main>
        <div v-if="section==='runtime' && (!casePath || runtimePanel?.setup)" class="setup-target">
          <strong>{{ tr('Run on','运行位置') }}</strong>
          <div class="inline-actions">
            <button type="button" @click="inspectWorkbenchHost" :aria-pressed="!casePath || draft.compute.mode==='workbench'">{{ tr('Workbench host','Workbench 同机') }}</button>
            <button type="button" @click="openSection('workbench')">{{ tr('Remote / cluster','远端或集群') }}</button>
            <button type="button" @click="canRecommend ? askCodex(actions.runtime[1],$event) : requestConnection('runtime',$event)">{{ tr('New environment','配置新环境') }}</button>
          </div>
        </div>
        <template v-if="section !== 'workbench' && casePath">
          <div v-if="section !== 'tools' && !(section==='runtime' && setupNeeded)" class="environment-current">
            <span>{{ title('CurrentConnection') }}</span>
            <strong v-if="section === 'runtime'">{{ runtimePanel?.label || uiText('project.environmentUnbound') }}</strong>
            <strong v-else>{{ currentLocation }}</strong>
          </div>
          <div v-if="section === 'files' && savedDirectory" class="directory-summary">
            <code :title="savedDirectory">{{ savedDirectory }}</code>
            <button type="button" :aria-label="title('CopyDirectory')" :title="title(directoryCopied ? 'DirectoryCopied' : 'CopyDirectory')" @click="copyDirectory">
              <component :is="directoryCopied ? Check : Copy" :size="14" aria-hidden="true" />
            </button>
            <span v-if="directoryCopied" role="status" class="sr-only">{{ title('DirectoryCopied') }}</span>
          </div>
          <label v-if="group && profileNames.length > 1" class="profile-select" :title="dirty ? title('ProfileFinishEdits') : undefined">
            <span>{{ title(section === 'files' ? 'FileProfile' : 'ComputeProfile') }}</span>
            <select :value="currentProfile" :disabled="locked || dirty || conflict" @change="switchProfile">
              <option v-for="name in profileNames" :key="name" :value="name">{{ name || title('DefaultProfile') }}</option>
            </select>
          </label>
          <div v-if="section!=='runtime' || !runtimePanel?.setup" class="inline-actions environment-actions" :aria-label="uiText('project.askCodex')" role="group">
            <button v-for="action in actions[section]" :key="action.choice" type="button"
              :disabled="!canRecommend" @click="askCodex(action, $event)">
              <Sparkles :size="15" aria-hidden="true" />{{ title(action.label) }}
            </button>
          </div>
          <SuggestionReference :key="section" ref="recommendation" inline :saved="evidence"
            :case-path="casePath" :create-request="createRequest" />
        </template>
        <section v-show="section === 'runtime'" class="environment-settings">
          <details v-if="casePath && !runtimePanel?.setup" :open="manualOpen" @toggle="updateManual('runtime', $event)">
            <summary>{{ title('MoreSettings') }}</summary>
          </details>
          <div v-show="!casePath || runtimePanel?.setup || manualOpen">
            <ProjectEnvironment v-if="casePath || section==='runtime'" ref="runtimePanel"
              embedded :case-path="casePath" :observed-revision="observedRevision"
              :location-dirty="!!casePath && (dirty || conflict)" @location="openSection"
              @runtime="runtime = $event" @saved="finishBinding" />
          </div>
          <button v-if="setupNeeded" class="browse" type="button" @click="browse">{{ tr('Browse only','仅浏览') }}</button>
        </section>
        <ExternalToolsPanel v-if="section === 'tools'" @profiles="emit('external-profiles', $event)" />
        <template v-else-if="section !== 'runtime'">
          <p v-if="!casePath && section !== 'workbench'" role="status">{{ title('SelectCase') }}</p>
          <p v-else-if="busy && !saved" role="status">{{ title('Loading') }}</p>
          <p v-if="error" class="deployment-warning" role="alert">{{ uiText('project.' + error) }}</p>
          <p v-if="conflict" class="deployment-warning" role="alert">{{ title(updated ? 'RevisionChanged' : 'DraftConflict') }}</p>

          <section v-if="section === 'workbench'" @focusin="refreshServers">
            <ul class="workbench-connections" :aria-label="uiText('project.servers')">
              <li class="workbench-current" aria-current="true">
                <component :is="currentServer?.scope === 'local' ? Monitor : Server" :size="16" aria-hidden="true" />
                <strong :title="currentAddress">{{ workbench }}</strong>
                <span>{{ title('CurrentConnection') }}</span>
              </li>
              <li v-for="server in otherServers" :key="server.url">
                <a :href="server.url" target="_blank" rel="noopener noreferrer" :title="server.url">
                  <component :is="server.scope === 'local' ? Monitor : Server" :size="16" aria-hidden="true" />
                  <span>{{ server.name }}</span>
                  <ExternalLink class="connection-open" :size="13" aria-hidden="true" />
                </a>
              </li>
            </ul>
            <div class="inline-actions workbench-actions">
              <button type="button" @click="requestConnection('local', $event)"><Monitor :size="16" aria-hidden="true" />{{ title('AddLocal') }}</button>
              <button type="button" @click="requestConnection('remote', $event)"><Server :size="16" aria-hidden="true" />{{ title('AddRemote') }}</button>
              <button v-if="setupNeeded" type="button" @click="requestConnection('check', $event)"><Sparkles :size="15" aria-hidden="true" />{{ tr('Check with Codex', '用 Codex 核验连接') }}</button>
            </div>

            <details class="advanced-settings workbench-settings" :open="manualOpen" @toggle="updateManual('workbench', $event)">
              <summary>{{ title('MoreSettings') }}</summary>
              <div>
                <dl class="connection-overview">
                  <dt>{{ title('ActiveHost') }}</dt><dd>{{ observed.host || title('HostUnknown') }}</dd>
                  <dt>{{ title('CurrentAddress') }}</dt><dd><code>{{ currentAddress || '—' }}</code></dd>
                </dl>
                <fieldset :disabled="locked">
                  <label>{{ title('ServiceName') }}<input v-model="draft.workbench.name" :placeholder="defaultWorkbenchName" maxlength="120" type="text"></label>
                  <label>{{ title('BrowserAddress') }}<input v-model="draft.workbench.browser_url" maxlength="500" type="url"></label>
                  <div v-if="currentAddress" class="inline-actions">
                    <button type="button" @click="draft.workbench.browser_url = currentAddress">{{ title('UseCurrentAddress') }}</button>
                  </div>
                  <label v-if="browserServers.length">{{ title('UseBookmark') }}
                    <select value="" @change="useServer">
                      <option value="">{{ title('SelectBookmark') }}</option>
                      <option v-for="bookmark in browserServers" :key="bookmark.url" :value="bookmark.url">{{ bookmark.name }} · {{ bookmark.url }}</option>
                    </select>
                  </label>
                </fieldset>
                <div><button type="button" @click="emit('open-servers')">{{ title('ManageServers') }}</button></div>
              </div>
            </details>
          </section>

          <section v-else-if="section === 'files' && casePath" data-testid="deployment-editor">
            <div class="inline-actions environment-actions editor-actions">
              <a v-if="editorLink && !editorEdited" class="editor-action" :href="editorLink" target="_blank"
                rel="noopener noreferrer" @click="openEditorWindow($event, 'settings')">
                <FolderCode :size="15" aria-hidden="true" />{{ uiText('project.editorConnectionOpen') }}
              </a>
              <button v-else-if="editorWarning" type="button" :disabled="!canRecommend" @click="askCodex(editorAction, $event)">
                <Sparkles :size="15" aria-hidden="true" />{{ title(editorAction.label) }}
              </button>
            </div>
            <EditorWindowNotice v-if="blockedEditorEntry === 'settings' && editorLink && !editorEdited"
              :href="editorLink" @dismiss="blockedEditorEntry = ''" />
            <details class="advanced-settings environment-settings" :open="manualOpen" @toggle="updateManual('files', $event)">
              <summary>{{ title('MoreSettings') }}</summary>
              <fieldset :disabled="locked">
                <label>{{ title('StorageMode') }}
                  <select v-model="draft.files.mode">
                    <option value="workbench">{{ title('SameWorkbench') }}</option>
                    <option value="local">{{ title('LocalFiles') }}</option>
                    <option value="shared">{{ title('SharedFiles') }}</option>
                    <option value="remote">{{ title('ServerFiles') }}</option>
                  </select>
                </label>
                <label v-if="['remote', 'shared'].includes(draft.files.mode)">{{ title('FileHost') }}<input v-model="draft.files.host" maxlength="255" type="text"></label>
                <label>{{ title('CaseDirectory') }}
                  <input v-model="draft.files.case_directory" type="text" maxlength="1024"
                    :placeholder="draft.files.mode === 'workbench' ? observed.case_directory : undefined">
                </label>
                <label>{{ title('ResultsDirectory') }}<input v-model="draft.files.results_directory" maxlength="1024" type="text"></label>
                <p class="field-note">{{ title(draft.files.mode === 'local' ? 'LocalFilesNote'
                  : draft.files.mode === 'shared' ? 'SharedNote' : draft.files.mode === 'remote' ? 'StageNote' : 'FilesNote') }}</p>
              </fieldset>
              <div class="editor-settings">
                <div class="editor-heading">
                  <button type="button" :aria-expanded="editorSetup" aria-controls="project-editor-configuration"
                    @click="editorSetup = !editorSetup">{{ uiText('project.editorConnectionConfigure') }}</button>
                  <span v-if="editorSetup || editorWarning" class="editor-state" :class="{warning: editorWarning}" role="status">{{ editorLabel }}</span>
                </div>
                <div v-if="editorSetup" id="project-editor-configuration" class="editor-settings-fields">
                  <fieldset :disabled="locked">
                    <label>{{ uiText('project.editorConnectionAddress') }}
                      <input v-model="draft.files.editor_url" type="url" maxlength="500"
                        :placeholder="editor.address || uiText('project.editorConnectionAutomatic')">
                    </label>
                  </fieldset>
                  <button type="button" :disabled="editorEdited || editorState === 'checking'" @click="checkEditor">{{ uiText('project.editorConnectionCheck') }}</button>
                </div>
              </div>
            </details>
          </section>

          <details v-else-if="casePath" class="advanced-settings environment-settings" :open="manualOpen" @toggle="updateManual('compute', $event)">
            <summary>{{ title('MoreSettings') }}</summary>
            <fieldset :disabled="locked">
              <label>{{ title('ComputeMode') }}
                <select v-model="draft.compute.mode">
                  <option value="workbench">{{ title('SameWorkbench') }}</option>
                  <option value="direct">{{ title('Direct') }}</option>
                  <option value="slurm">{{ slurm.name }}</option>
                </select>
              </label>
              <div v-if="draft.compute.mode === 'workbench'" class="directory-summary">
                {{ [workbench, runtime].filter(Boolean).join(' · ') }}
              </div>
              <template v-else>
                <label>{{ title('ComputeHost') }}<input v-model="draft.compute.host" maxlength="255" type="text"></label>
                <div v-if="draft.compute.mode === 'slurm'" class="field-grid">
                  <label>{{ title('Tasks') }}
                    <input :value="draft.compute.ntasks ?? ''" type="number" min="1" max="1000000" step="1"
                      @input="draft.compute.ntasks = $event.target.value === '' ? null : Number($event.target.value)">
                  </label>
                  <label>{{ title('WallTime') }}<input v-model="draft.compute.wall_time" maxlength="40" type="text" placeholder="01:00:00"></label>
                </div>
                <div v-if="draft.compute.mode === 'slurm'" class="field-grid">
                  <label>{{ title('Partition') }}<input v-model="draft.compute.partition" maxlength="120" type="text"></label>
                  <label>{{ title('Account') }}<input v-model="draft.compute.account" maxlength="120" type="text"></label>
                  <label>{{ title('Qos') }}<input v-model="draft.compute.qos" maxlength="120" type="text"></label>
                  <label>{{ title('Memory') }}<input v-model="draft.compute.memory" maxlength="40" type="text" placeholder="8G"></label>
                  <label class="wide">{{ title('Scratch') }}<input v-model="draft.compute.scratch_directory" maxlength="1024" type="text"></label>
                </div>
                <label>{{ title('RuntimeSetup') }}<input v-model="draft.compute.runtime_setup" maxlength="2000" type="text"></label>
                <label>{{ title('HostInstructions') }}<textarea v-model="draft.compute.instructions" maxlength="8000" rows="4" /></label>
              </template>
            </fieldset>
            <template v-if="draft.compute.mode === 'slurm'">
              <p class="configuration-status">{{ title(slurmReady ? 'SlurmUnverified' : 'SlurmPending') }}</p>
              <details class="cluster-help">
                <summary>{{ title('SlurmGuide') }}</summary>
                <ol>
                  <li>{{ title('SlurmPrepare') }}</li>
                  <li>{{ title('SlurmSubmit') }} <code>{{ slurm.submit }}</code></li>
                  <li>{{ title('SlurmMonitor') }} <code>{{ slurm.queue }}</code> · <code>{{ slurm.accounting }}</code></li>
                  <li>{{ title('SlurmCollect') }}</li>
                </ol>
              </details>
            </template>
          </details>
        </template>
        <div v-if="connectionRequest" class="connection-request">
          <p>{{ connectionRequest }}</p>
          <button type="button" @click="copyConnectionRequest">{{ uiText('project.codexRecommendationCopy') }}</button>
          <p v-if="connectionCopied" role="status">{{ uiText('project.codexRecommendationCopied') }}</p>
        </div>
      </main>
      <footer v-if="section !== 'runtime' && namingProfile" class="profile-form">
        <label>{{ title('ProfileName') }}
          <input ref="nameInput" v-model="profileName" type="text" maxlength="60" required :disabled="busy">
        </label>
        <button type="button" :disabled="busy" @click="namingProfile = false">{{ uiText('common.cancel') }}</button>
        <button type="submit" class="save" :disabled="locked || conflict || !profileName.trim()">{{ title('SaveProfile') }}</button>
      </footer>
      <footer v-else-if="section !== 'runtime' && manualOpen">
        <button v-if="casePath && (updated || !saved)" type="button" :disabled="busy" @click="load">{{ title('Reload') }}</button>
        <button v-if="dirty && !updated" type="button" :disabled="busy" @click="revertDraft">{{ title('DiscardDraft') }}</button>
        <button v-if="group" type="button" :disabled="locked || conflict" @click="nameProfile">{{ title('SaveAsProfile') }}</button>
        <button class="save" type="submit" :disabled="locked || !dirty || conflict">{{ title(busy && dirty ? 'Saving' : 'Save') }}</button>
      </footer>
    </form>
  </dialog>
</template>

<style scoped>
.setup-strip { display:flex;align-items:center;gap:8px;padding:6px 12px;background:#f6f9ff;border-bottom:1px solid #d9e5fa;font-size:13px;color:#415574;flex-wrap:wrap }
.setup-strip strong{margin-right:auto}.setup-strip button,.browse{padding:5px 10px;border-radius:5px;color:#2259af}
.setup-strip .configure{background:#225cc4;color:white}
.setup-target{display:grid;gap:8px;margin-bottom:12px}
.setup-target button[aria-pressed=true]{color:#174a9a;background:#eff6ff}
.browse{margin-top:12px}

.deployment-strip { align-items: stretch; display: grid; flex: none; grid-template-columns: repeat(3, minmax(0, 1fr)) auto; min-width: 0; background: #fff; border-bottom: 1px solid #dce4ee; }
.deployment-strip > :is(button, a) { align-items: center; background: #fff; border: 0; border-right: 1px solid #edf1f6; border-radius: 0; display: flex; gap: 8px; min-width: 0; padding: 7px 12px; text-align: start; color: #344d6b; }
.deployment-strip > :last-child { border-right: 0; }
.deployment-strip > :is(button, a):is(:hover, :focus-visible) { background: #eff5ff; }
.deployment-strip > * > svg { flex: none; }
.profile-select { margin: 12px 0; }
.profile-select select { background: #f4f7fc; font-weight: 600; }
.environment-current { display: flex; align-items: baseline; gap: 12px; padding: 9px 11px; border-radius: 6px; background: #f4f7fb; color: #344d6b; }
.environment-current span { flex: none; color: #52627a; font-size: 12px; }
.environment-current strong { min-width: 0; overflow-wrap: anywhere; }
.environment-current + .directory-summary { margin-top: 6px; }
.environment-actions { margin: 12px 0; }
.environment-actions button, .editor-action { display: inline-flex; align-items: center; gap: 6px; color: #2453a3; }
.editor-actions:empty { display: none; }
.environment-settings { margin-top: 12px; }
.environment-settings > fieldset, .environment-settings > section { margin-top: 12px; }
.deployment-strip .editor-shortcut { color: #2453a3; font-size: 12px; font-weight: 650; white-space: nowrap; justify-content: center; text-decoration: none; }
.deployment-strip .editor-shortcut:disabled { opacity: .5; }
.summary-text { flex: 1; min-width: 0; }
.summary-text > * { display: block; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.summary-text span { font-size: 11px; color: #52627a; }
.summary-text strong { font-size: 12px; font-weight: 650; }
.summary-chevron { color: #677d98; }
.editor-indicator { display: inline-flex; flex: none; color: #9a510c; background: #fff3dc; padding: 3px; border-radius: 4px; }
.deployment-drawer { position: fixed; inset: 0 0 0 auto; margin: 0; height: 100dvh; max-height: none; width: min(100vw, 520px); max-width: none; background: white; color: #202d41; border: 0; border-left: 1px solid #dce4ee; font: 14px/1.5 system-ui, sans-serif; box-shadow: 0 0 28px #2036532e; }
.deployment-drawer[open] { display: flex; flex-direction: column; }
.deployment-drawer::backdrop { background: #14233845; }
.deployment-drawer header, .deployment-drawer nav, .deployment-drawer footer { flex: none; display: flex; align-items: center; gap: 8px; padding: 12px 16px; }
.deployment-drawer header { justify-content: space-between; border-bottom: 1px solid #e5eaf1; }
h2 { font-size: 17px; font-weight: 650; }
.deployment-drawer nav { flex-wrap: wrap; border-bottom: 1px solid #e5eaf1; }
.deployment-drawer :is(button, .editor-action) { min-width: 0; border: 1px solid #cbd7e5; border-radius: 6px; padding: 5px 9px; background: white; }
.deployment-drawer .editor-action:hover { background: #f0f5fb; }
.deployment-drawer nav button { border-color: transparent; }
.deployment-drawer button:hover:not(:disabled) { background: #f0f5fb; }
.deployment-drawer button[aria-pressed=true] { background: #eaf2ff; border-color: #d1e1fa; color: #234898; font-weight: 650; }
.deployment-drawer button:disabled { opacity: .5; }
.deployment-form { display: flex; flex-direction: column; min-height: 0; flex: 1; }
.deployment-form > main { padding: 16px; flex: 1; min-height: 0; overflow: auto; }
.deployment-form > footer { justify-content: flex-end; flex-wrap: wrap; border-top: 1px solid #e5eaf1; }
.profile-form { align-items: end; }
.profile-form label { flex: 1 1 130px; }
.deployment-drawer .save, .deployment-drawer .save:hover:not(:disabled) { background: #2458c8; color: white; border-color: #2458c8; }
fieldset { display: grid; gap: 12px; border: 0; padding: 0; min-width: 0; }
label { display: grid; gap: 4px; min-width: 0; }
input, select, textarea { min-width: 0; width: 100%; border: 1px solid #cbd7e5; border-radius: 6px; padding: 6px 8px; background: white; color: #202d41; }
textarea { resize: vertical; }
.field-note, .configuration-status { color: #52627a; font-size: 13px; margin: 10px 0; }
.editor-settings { display: grid; gap: 10px; margin-top: 16px; border-top: 1px solid #e5eaf1; padding-top: 13px; }
.editor-heading { display: flex; align-items: center; gap: 7px; justify-content: space-between; flex-wrap: wrap; }
.editor-settings-fields { display: grid; justify-items: start; gap: 8px; }
.editor-settings-fields fieldset { width: 100%; }
.editor-state { color: #52627a; font-size: 12px; }
.editor-state.warning { color: #9a510c; }
.directory-summary { display: flex; align-items: center; gap: 8px; padding: 7px 9px; background: #f4f7fb; border-radius: 6px; }
.directory-summary code { flex: 1; min-width: 0; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.directory-summary button { display: inline-flex; }
.advanced-settings summary { color: #344d6b; cursor: pointer; }
.advanced-settings > div { display: grid; gap: 10px; padding: 10px 0 2px; }
fieldset .field-note { margin: 0; }
.inline-actions { display: flex; gap: 6px; flex-wrap: wrap; }
.workbench-connections { margin-bottom: 12px; border: 1px solid #dce4ee; border-radius: 6px; }
.workbench-connections li + li { border-top: 1px solid #e5eaf1; }
.workbench-current, .workbench-actions button, .workbench-connections a { display: flex; align-items: center; gap: 8px; }
.workbench-current, .workbench-connections a { min-height: 40px; padding: 7px 10px; overflow-wrap: anywhere; }
.workbench-current { color: #344d6b; background: #f5f8fc; border-radius: 5px 5px 0 0; }
.workbench-current span { margin-inline-start: auto; color: #08715d; font-size: 12px; flex-shrink: 0; }
.workbench-connections a { color: #2453a3; text-decoration: none; }
.workbench-connections a:hover { background: #f0f5fb; text-decoration: underline; }
.workbench-connections svg { flex-shrink: 0; }
.connection-open { margin-inline-start: auto; }
.workbench-actions button { min-height: 40px; padding-inline: 12px; color: #2453a3; }
.workbench-settings, .connection-request { margin-top: 14px; }
.connection-request { padding: 10px; border: 1px solid #dce4ee; border-radius: 6px; font-size: 13px; overflow-wrap: anywhere; }
.connection-request button { margin-top: 8px; }
.connection-overview { display: grid; grid-template-columns: auto minmax(0, 1fr); gap: 3px 12px; padding: 10px; margin: 0 0 12px; border-radius: 6px; background: #f4f7fb; font-size: 13px; overflow-wrap: anywhere; }
.connection-overview dt { color: #52627a; }
fieldset + .connection-overview { margin: 12px 0 0; }
.field-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; }
.field-grid .wide { grid-column: 1 / -1; }
.deployment-warning { margin: 0 0 10px; padding: 8px 10px; border-radius: 6px; background: #fff5e7; color: #925316; }
.cluster-help { margin-top: 10px; border: 1px solid #e0e7f0; border-radius: 6px; padding: 8px 10px; }
.cluster-help summary { cursor: pointer; font-weight: 600; }
.cluster-help ol { list-style: decimal; padding-left: 21px; margin-top: 8px; }
code { font-size: .9em; overflow-wrap: anywhere; }
@media(max-width: 540px) {
  .deployment-strip > :is(button, a) { padding-inline: 7px; gap: 5px; }
  .deployment-strip .editor-shortcut span { display: none; }
  .summary-chevron { display: none; }
}
</style>
