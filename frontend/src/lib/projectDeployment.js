import axios from 'axios'
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { normalizeEditorAddress } from './editorWorkspace.js'

const endpoint = '/api/case/deployment'
const fileModes = ['workbench', 'local', 'shared', 'remote']
const computeModes = ['workbench', 'direct', 'slurm']
const copy = value => JSON.parse(JSON.stringify(value))
const equals = (a, b) => JSON.stringify(a) === JSON.stringify(b)
const draftKey = path => 'ofw:project-deployment:v1:' + encodeURIComponent(path)

export function defaultProjectDeployment() {
  return {
    schema_version: 1,
    profiles: { files: { active: '', saved: [] }, compute: { active: '', saved: [] } },
    workbench: { name: '', browser_url: '' },
    files: { mode: 'workbench', host: '', case_directory: '', results_directory: '', editor_url: '' },
    compute: {
      mode: 'workbench', host: '', partition: '', account: '', qos: '', ntasks: null,
      wall_time: '', memory: '', scratch_directory: '', runtime_setup: '', instructions: '',
    },
  }
}

export function normalizeDeploymentBrowserUrl(value) {
  const entered = value.trim()
  if (!entered) return ''
  if (!/^https?:\/\/[^/]+\/?$/i.test(entered) || /[\s\\?#@]/.test(entered)) throw new Error('invalid_browser_url')
  const url = new URL(entered)
  const loopback = ['127.0.0.1', 'localhost', '[::1]'].includes(url.hostname)
  if (!(url.protocol === 'https:' || (url.protocol === 'http:' && loopback)) || url.pathname !== '/'
      || url.port === '0') throw new Error('invalid_browser_url')
  return url.origin
}

function normalizedLocation(section, values) {
  const location = defaultProjectDeployment()[section]
  for (const key of Object.keys(location)) {
    const value = key === 'editor_url' && values?.[key] === undefined ? '' : values?.[key]
    if (key === 'ntasks' ? value !== null && (!Number.isInteger(value) || value <= 0) : typeof value !== 'string')
      throw new Error('invalid_deployment')
    location[key] = value
  }
  const modes = section === 'files' ? fileModes : section === 'compute' ? computeModes : null
  if (modes && !modes.includes(location.mode))
    throw new Error('invalid_deployment')
  return location
}

function normalizedDocument(data) {
  if (data?.schema_version !== 1) throw new Error('invalid_deployment')
  const document = defaultProjectDeployment()
  for (const section of ['workbench', 'files', 'compute']) {
    document[section] = normalizedLocation(section, data[section])
  }
  for (const section of ['files', 'compute']) {
    const group = data.profiles?.[section] || {
      active: data.profile_name ?? '',
      saved: (data.saved_profiles || []).map(row => ({ name: row.profile_name, settings: row[section] })),
    }
    if (typeof group.active !== 'string' || !Array.isArray(group.saved) ||
        group.saved.some(row => typeof row.name !== 'string')) throw new Error('invalid_deployment')
    document.profiles[section] = { active: group.active, saved: group.saved.map(row =>
      ({ name: row.name, settings: normalizedLocation(section, row.settings) })) }
  }
  return document
}

function checkedResponse(data) {
  if (typeof data?.revision !== 'string' || !data.revision) throw new Error('invalid_deployment')
  return { ...data, document: normalizedDocument(data.document) }
}

function readDraft(path) {
  try {
    const value = JSON.parse(sessionStorage.getItem(draftKey(path)) || 'null')
    return value && { revision: value.revision, document: normalizedDocument(value.document) }
  } catch { return null }
}

export function useProjectDeployment(casePath, client = axios) {
  const saved = ref(null)
  const draft = ref(defaultProjectDeployment())
  const baseRevision = ref('')
  const busy = ref(false)
  const error = ref('')
  const updated = ref(false)
  let path = '', generation = 0, retaining = true
  const dirty = computed(() => Boolean(saved.value && !equals(draft.value, saved.value.document)))
  const conflict = computed(() => updated.value || Boolean(dirty.value && baseRevision.value !== saved.value?.revision))
  const isCurrent = (ticket, target) => ticket === generation && target === casePath()

  function retain() {
    if (!retaining || !path || !saved.value) return
    try {
      if (dirty.value) {
        const recoverable = copy(draft.value)
        try { recoverable.workbench.browser_url = normalizeDeploymentBrowserUrl(recoverable.workbench.browser_url) }
        catch { recoverable.workbench.browser_url = saved.value.document.workbench.browser_url }
        try { recoverable.files.editor_url = normalizeEditorAddress(recoverable.files.editor_url) }
        catch { recoverable.files.editor_url = saved.value.document.files.editor_url }
        sessionStorage.setItem(draftKey(path), JSON.stringify({ revision: baseRevision.value, document: recoverable }))
      } else sessionStorage.removeItem(draftKey(path))
    } catch { /* Optional browser recovery. The active draft is still available. */ }
  }

  function install(response, retained) {
    retaining = false
    saved.value = response
    const recover = retained && !equals(retained.document, response.document)
    draft.value = copy(recover ? retained.document : response.document)
    baseRevision.value = recover ? retained.revision : response.revision
    retaining = true
    retain()
  }

  async function load() {
    if (!path || busy.value) return
    const target = path, ticket = ++generation
    const retained = dirty.value ? { revision: baseRevision.value, document: copy(draft.value) } : readDraft(target)
    busy.value = true
    error.value = ''
    try {
      const { data } = await client.get(endpoint, { params: { case_path: target }, timeout: 20000 })
      if (!isCurrent(ticket, target)) return
      install(checkedResponse(data), retained)
      updated.value = false
    } catch { if (isCurrent(ticket, target)) error.value = 'deploymentReadFailed' }
    finally { if (isCurrent(ticket, target)) busy.value = false }
  }

  function revertDraft() {
    if (!busy.value && saved.value && !updated.value) {
      install(saved.value, null)
      error.value = ''
    }
  }

  async function persist(document, remainingDraft = null) {
    if (!path || path !== casePath() || busy.value || conflict.value || !saved.value) return false
    const target = path, ticket = ++generation
    try { document.workbench.browser_url = normalizeDeploymentBrowserUrl(document.workbench.browser_url) }
    catch { error.value = 'deploymentInvalidUrl'; return }
    try { document.files.editor_url = normalizeEditorAddress(document.files.editor_url) }
    catch { error.value = 'deploymentInvalidEditorUrl'; return }
    busy.value = true
    error.value = ''
    try {
      const { data } = await client.put(endpoint, { case_path: target, expected_revision: baseRevision.value, document }, { timeout: 20000 })
      if (!isCurrent(ticket, target)) return false
      const response = checkedResponse(data)
      const retained = remainingDraft ? { revision: response.revision, document: { ...response.document, ...remainingDraft } } : null
      install(response, retained)
      return true
    } catch (failure) {
      if (!isCurrent(ticket, target)) return
      if (failure.response?.status === 409) updated.value = true
      else error.value = failure.response?.status === 422 ? 'deploymentInvalidConfig' : 'deploymentWriteFailed'
    } finally { if (isCurrent(ticket, target)) busy.value = false }
  }

  function save() {
    if (dirty.value) return persist(copy(draft.value))
  }

  function saveAs(section, name) {
    if (!saved.value || busy.value || conflict.value) return false
    const current = saved.value.document
    const profileName = name.trim()
    const group = current.profiles[section]
    if (!group) return false
    if (!profileName || profileName.length > 60) {
      error.value = 'deploymentProfileNameRequired'
      return false
    }
    if (group.active === profileName || group.saved.some(row => row.name === profileName)) {
      error.value = 'deploymentProfileNameExists'
      return false
    }
    if (group.saved.length >= 15) {
      error.value = 'deploymentProfileLimit'
      return false
    }
    const next = copy(current)
    next[section] = copy(draft.value[section])
    next.profiles[section] = { active: profileName, saved: [...group.saved, { name: group.active, settings: current[section] }] }
    const remaining = Object.fromEntries(['workbench', 'files', 'compute'].filter(key => key !== section)
      .map(key => [key, copy(draft.value[key])]))
    return persist(next, remaining)
  }

  function activateProfile(section, name) {
    if (dirty.value || !saved.value) return false
    const current = saved.value.document
    const group = current.profiles[section]
    const selected = group?.saved.find(profile => profile.name === name)
    if (!selected) return false
    const next = copy(current)
    next[section] = copy(selected.settings)
    next.profiles[section] = { active: name,
      saved: [...group.saved.filter(profile => profile !== selected), { name: group.active, settings: current[section] }] }
    return persist(next)
  }

  watch(draft, retain, { deep: true, flush: 'sync' })
  watch(casePath, target => {
    generation++
    retaining = false
    path = target
    saved.value = null
    draft.value = defaultProjectDeployment()
    baseRevision.value = ''
    error.value = ''
    busy.value = false
    updated.value = false
    retaining = true
    void load()
  }, { immediate: true, flush: 'sync' })
  onBeforeUnmount(() => { generation++ })

  return { saved, draft, dirty, busy, error, conflict, updated, load, save, saveAs, activateProfile, revertDraft }
}
