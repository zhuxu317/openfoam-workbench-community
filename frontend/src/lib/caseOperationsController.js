import { ref } from 'vue'
import { editorWorkspaceUrl, prepareLocalEditor, resolveCaseEditor } from './editorWorkspace.js'

function defaultDownloadBlob(blob, filename) {
  const url = URL.createObjectURL(blob)
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = filename
  document.body.appendChild(anchor)
  anchor.click()
  anchor.remove()
  URL.revokeObjectURL(url)
}

/**
 * Case-level external operations used by the App shell.
 * Workflow mutation and Case loading stay outside this controller; every
 * operation consumes the current saved snapshot or a read-only Case path.
 */
export function useCaseOperationsController({
  workflow,
  workflowSnapshot,
  unsavedSources,
  axios,
  caseApi,
  workbenchApi,
  caseMessage,
  pickError = error => error?.message || String(error),
  isVsCodeMode = false,
  postHostMessage = () => {},
  downloadBlob = defaultDownloadBlob,
  openWindow = (url, name) => globalThis.window?.open?.(url, name),
  clipboardWriteText = value => globalThis.navigator?.clipboard?.writeText?.(value),
}) {
  const caseHttp = caseApi || {
    saveServer: (payload, config = {}) => axios.post('/api/case/save_server', payload, { timeout: 600_000, ...config }),
    exportArchive: (payload, config = {}) => axios.post('/api/case/export', payload, { timeout: 600_000, ...config }),
    openFolder: (payload, config = {}) => axios.post('/api/case/open_folder', payload, { timeout: 30_000, ...config }),
  }
  const workbenchHttp = workbenchApi || {
    binding: (casePath, config = {}) => axios.get('/api/codex-bridge/binding', {
      ...config,
      params: { ...(config.params || {}), case_path: casePath },
    }),
    editor: (casePath, config = {}) => axios.get('/api/codex-bridge/editor', {
      ...config,
      params: { ...(config.params || {}), case_path: casePath },
    }),
  }
  const exportBusy = ref(false)
  const openFolderBusy = ref(false)
  const exportIncludeResults = ref(true)

  function unsavedSourceCount() {
    return typeof unsavedSources === 'function'
      ? unsavedSources().length
      : (unsavedSources?.value || unsavedSources || []).length
  }

  async function exportCase(destination = 'local') {
    if (!workflow.geometry || exportBusy.value) return
    exportBusy.value = true
    caseMessage.value = ''
    try {
      const casePath = workflow.geometry.case_path
      const { data: saved } = await workbenchHttp.binding(casePath)
      if (saved.case_path !== casePath || !saved.revision || !saved.workflow) {
        throw new Error('Saved server workflow could not be verified. Export was not created.')
      }
      const payload = {
        case_path: casePath,
        workflow: saved.workflow,
        include_vtk: exportIncludeResults.value,
        include_time_dirs: exportIncludeResults.value,
      }
      if (destination === 'server') {
        const response = await caseHttp.saveServer(payload)
        const mb = Number(response.data.archive_bytes || 0) / 1e6
        caseMessage.value = `Archive created; Case revision unchanged · ${response.data.archive_name} · ${mb.toFixed(1)} MB${unsavedSourceCount() ? ' · browser edits remain unsaved' : ''}`
        return
      }
      const response = await caseHttp.exportArchive(payload, { responseType: 'blob' })
      const suffix = exportIncludeResults.value ? '' : '_setup'
      downloadBlob(response.data, `${workflow.caseName || 'case'}${suffix}.viscfd.zip`)
      const files = response.headers['x-prepfoam-files']
      const bytes = response.headers['x-prepfoam-rawbytes']
      caseMessage.value = `Archive exported; Case revision unchanged · ${files || '?'} files · ${bytes ? (bytes / 1e6).toFixed(1) + ' MB raw' : ''}${unsavedSourceCount() ? ' · browser edits remain unsaved' : ''}`
    } catch (error) {
      caseMessage.value = `export failed: ${error?.message || error}`
    } finally {
      exportBusy.value = false
    }
  }

  async function openCaseFolder() {
    if (!workflow.geometry || openFolderBusy.value) return
    openFolderBusy.value = true
    caseMessage.value = ''
    try {
      const response = await caseHttp.openFolder({
        case_path: workflow.geometry.case_path,
        workflow: workflowSnapshot(),
      })
      if (response.data.opened) {
        const target = response.data.mode === 'vscode_remote_ssh'
          ? 'VS Code Remote-SSH'
          : 'local VS Code'
        caseMessage.value = `opening requested in ${target} · ${response.data.case_path}`
      } else {
        try { await clipboardWriteText(response.data.case_path) } catch (_) {}
        caseMessage.value = `${response.data.message || 'open failed'} · server path copied: ${response.data.case_path}`
      }
    } catch (error) {
      caseMessage.value = `open folder failed: ${pickError(error)}`
    } finally {
      openFolderBusy.value = false
    }
  }

  const editorTargets = new WeakMap()
  let editorSequence = 0
  async function openCodeEditor(request = null) {
    const sequence = ++editorSequence
    const casePath = workflow.geometry?.case_path
    const file = request?.initialPath
    const source = { case_path: casePath, context: request?.context, relative_path: file }
    if (!casePath) {
      caseMessage.value = 'Select a Case before opening the code editor.'
      return
    }
    const tab = openWindow('', `ofw-editor-${casePath}`)
    if (!tab) {
      caseMessage.value = 'Allow browser pop-ups to open the code editor.'
      return
    }
    let newTab = false
    try { newTab = tab.location.href === 'about:blank' } catch (_) {}
    if (!newTab && !file) {
      tab.focus?.()
      caseMessage.value = 'Reusing the open code editor tab for this Case.'
      return
    }
    caseMessage.value = 'Checking browser IDE…'
    try {
      const editor = await resolveCaseEditor(axios, casePath, workbenchHttp.editor)
      if (sequence !== editorSequence) return
      if (!editor.address) {
        if (newTab) tab.close?.()
        caseMessage.value = editor.status === 'route_missing'
          ? 'Set the browser editor address under Project environment → Case files.'
          : `Code editor ${editor.status}: ${editor.reason}`
        return
      }
      const fileEvidence = file ? await request.readSource(source) : null
      if (file && (!fileEvidence?.editable || fileEvidence.relative_path !== file || !fileEvidence.revision))
        throw new Error('This file is available for inspection only.')
      if (sequence !== editorSequence) return
      if (workflow.geometry?.case_path !== casePath || editor.case_path !== casePath || request?.accept?.() === false) {
        if (newTab) tab.close?.()
        return
      }
      const target = editorWorkspaceUrl(editor.address, casePath, file)
      // VS Code consumes the launch payload and replaces the URL. Replaying it
      // would reload the same cross-origin tab and disturb its unsaved buffer.
      let alreadyOpen = !newTab && editorTargets.get(tab) === target
      try { alreadyOpen ||= tab.location.href === target } catch (_) {}
      if (!alreadyOpen) {
        if (editor.local_sign_in) await prepareLocalEditor(editor)
        if (sequence !== editorSequence || workflow.geometry?.case_path !== casePath || request?.accept?.() === false) {
          if (newTab && sequence === editorSequence) tab.close?.()
          return
        }
        tab.location.href = target
      }
      editorTargets.set(tab, target)
      tab.focus?.()
      if (fileEvidence) request.onOpened?.({ ...source, revision: fileEvidence.revision, content: fileEvidence.content })
      caseMessage.value = file ? '' : `Opening code editor for ${editor.case_name}; IDE login may be required.`
      return true
    } catch (error) {
      if (sequence !== editorSequence) return
      if (newTab) tab.close?.()
      caseMessage.value = `Code editor unavailable: ${pickError(error)}`
    }
  }

  function revealCaseFolder() {
    if (isVsCodeMode) {
      postHostMessage({ type: 'prepfoam:reveal-case' })
      caseMessage.value = `revealed workspace case · ${workflow.geometry?.case_path || ''}`
    } else {
      void openCaseFolder()
    }
  }

  return {
    exportBusy,
    openFolderBusy,
    exportIncludeResults,
    exportCase,
    openCaseFolder,
    openCodeEditor,
    revealCaseFolder,
  }
}
