import path from 'node:path'
import { promises as fs } from 'node:fs'
import * as vscode from 'vscode'

import { BackendClient } from './backendClient'
import { CaseManager } from './caseManager'
import { isLoadableCaseRoot } from './caseDiscovery'
import { SidebarProvider } from './sidebarProvider'
import { WorkbenchPanel } from './workbenchPanel'
import { assertTutorialWorkspaceTrusted } from './caseCreation'
import { openCodexTerminal } from './codexTerminal'


export async function activate(context: vscode.ExtensionContext): Promise<void> {
  const output = vscode.window.createOutputChannel('prepFOAM', { log: true })
  output.appendLine(`Activating prepFOAM workspace extension on ${vscode.env.remoteName || 'local'} extension host`)

  const cases = new CaseManager(context)
  const backend = new BackendClient(cases, output)
  const sidebar = new SidebarProvider(cases, backend)
  const workbench = new WorkbenchPanel(
    context,
    cases,
    backend,
    output,
    (workflow) => sidebar.setWorkflow(workflow),
  )
  const command = (id: string, callback: (...args: any[]) => unknown) => register(output, id, callback)

  const refreshSidebarStatus = async () => {
    if (!cases.selectedCase) {
      sidebar.setWorkflow(undefined)
      return
    }
    try {
      const response = await backend.loadSelectedCase()
      const workflow = response.workflow_patch
      sidebar.setWorkflow(
        workflow && typeof workflow === 'object' && !Array.isArray(workflow)
          ? workflow as Record<string, unknown>
          : {},
      )
    } catch (error) {
      sidebar.setStatusError(errorMessage(error))
    }
  }
  const updateCaseContext = () => vscode.commands.executeCommand(
    'setContext',
    'prepfoam.hasCase',
    Boolean(cases.selectedCase),
  )
  const ensureCodexCaseSession = async () => {
    if (!cases.selectedCase || !vscode.workspace.isTrusted || backend.status !== 'online') return
    try {
      const status = await backend.ensureCodexSession()
      const session = status.session as Record<string, unknown> | undefined
      output.appendLine(
        '[codex] active Case thread ' + (session?.has_thread ? 'ready' : 'unavailable')
        + (status.recovered ? ' (recovered)' : ''),
      )
      await workbench.sendAgentStatus(status)
    } catch (error) {
      output.appendLine('[codex] session initialization failed: ' + errorMessage(error))
      await workbench.sendAgentStatus({
        mode: 'ephemeral',
        shared_session: false,
        error: errorMessage(error),
      })
    }
  }

  context.subscriptions.push(
    output,
    cases,
    backend,
    sidebar,
    workbench,
    vscode.window.registerTreeDataProvider('prepfoam.workspace', sidebar),
    vscode.window.registerWebviewPanelSerializer(WorkbenchPanel.viewType(), {
      deserializeWebviewPanel: async (panel) => workbench.restore(panel),
    }),
    command('prepfoam.openWorkbench', (node?: string) => workbench.open(node)),
    command('prepfoam.refreshCase', async () => {
      await cases.refresh()
      await refreshSidebarStatus()
      sidebar.refresh()
      output.appendLine('[case] discovery and Workbench state refreshed')
    }),
    command('prepfoam.selectCase', async () => {
      await cases.chooseCase()
      await refreshSidebarStatus()
      sidebar.refresh()
    }),
    command('prepfoam.createCaseHere', async () => {
      const target = await cases.chooseWorkspaceRoot('Choose the workspace root where prepFOAM should create the case')
      if (!target) return
      if (!(await createWorkspaceCase(target, cases, backend, output))) return
      await refreshSidebarStatus()
      await workbench.open()
    }),
    command('prepfoam.createCaseInNewFolder', () => createAndOpenNewCase(cases, backend, output)),
    command('prepfoam.newCase', (templateKey?: string, tutorialSource?: string) => (
      createAndOpenNewCase(cases, backend, output, templateKey, tutorialSource)
    )),
    command('prepfoam.openCaseFolder', async (requestedPath?: string) => {
      if (requestedPath) {
        const decision = await vscode.window.showInformationMessage(
          `Open registered Case folder ${path.basename(requestedPath)}?`,
          { modal: true, detail: requestedPath },
          'Open Case',
        )
        if (decision !== 'Open Case') return
      }
      const selected = requestedPath
        ? [vscode.Uri.file(requestedPath)]
        : await vscode.window.showOpenDialog({
          canSelectFiles: false,
          canSelectFolders: true,
          canSelectMany: false,
          openLabel: 'Open OpenFOAM Case',
          title: 'Choose a folder containing constant/ and system/controlDict',
        })
      const uri = selected?.[0]
      if (!uri) return
      if (!(await isLoadableCaseRoot(uri.fsPath))) {
        throw new Error('Selected folder is not an OpenFOAM case: constant/ and system/controlDict are required')
      }
      const containingRoot = (vscode.workspace.workspaceFolders || []).find((folder) => (
        uri.fsPath === folder.uri.fsPath || uri.fsPath.startsWith(`${folder.uri.fsPath}${path.sep}`)
      ))
      if (!containingRoot) {
        await vscode.commands.executeCommand('vscode.openFolder', uri, false)
        return
      }
      const alreadyRoot = (vscode.workspace.workspaceFolders || []).some((folder) => folder.uri.fsPath === uri.fsPath)
      if (!alreadyRoot) {
        const folders = vscode.workspace.workspaceFolders || []
        vscode.workspace.updateWorkspaceFolders(folders.length, 0, { uri, name: path.basename(uri.fsPath) })
      }
      await cases.selectCasePath(uri.fsPath)
      await refreshSidebarStatus()
      await workbench.open()
    }),
    command('prepfoam.checkBackend', async () => {
      const healthy = await backend.checkHealth()
      if (healthy) vscode.window.showInformationMessage(`prepFOAM backend is online at ${backend.backendUrl}`)
    }),
    command('prepfoam.startBackend', () => startBackendTerminal(output)),
    command('prepfoam.openCaseTerminal', () => {
      const terminal = vscode.window.createTerminal({ name: 'prepFOAM Case', cwd: cases.requireSelectedCase() })
      terminal.show()
    }),
    command('prepfoam.openCodexTerminal', () => (
      openCodexTerminal(cases, backend, output)
    )),
    command('prepfoam.showOutput', () => output.show()),
    command('prepfoam.revealCaseInExplorer', () => cases.revealInExplorer()),
    command('prepfoam.openControlDict', (relativePath = 'system/controlDict') => cases.openRelative(relativePath)),
    command('prepfoam.openBoundaryField', () => cases.chooseBoundaryField()),
    command('prepfoam.openCommonFile', () => cases.chooseCommonFile()),
    command('prepfoam.navigate', (node: string) => workbench.open(node)),
    cases.onDidChangeSelection(() => {
      void updateCaseContext()
      void refreshSidebarStatus()
      void ensureCodexCaseSession()
    }),
    cases.onDidChangeFiles((change) => {
      if (change.origin !== 'manual') {
        void backend.recordFileEvents(change)
          .then((result) => workbench.sendAgentContextUpdated(result))
          .catch((error) => output.appendLine(
            '[watcher] Case context refresh failed: ' + errorMessage(error),
          ))
      }
      if (change.origin !== 'api') void refreshSidebarStatus()
    }),
    backend.onDidChangeStatus((status) => {
      if (status === 'online' && cases.selectedCase) void refreshSidebarStatus()
    }),
    vscode.workspace.onDidChangeWorkspaceFolders(async () => {
      await cases.discover(true)
      await refreshSidebarStatus()
    }),
    vscode.workspace.onDidChangeConfiguration(async (event) => {
      if (event.affectsConfiguration('prepfoam.backendUrl')) await backend.checkHealth(false)
      sidebar.refresh()
    }),
  )

  try {
    await cases.discover()
    await updateCaseContext()
    await refreshSidebarStatus()
    await ensureCodexCaseSession()
    output.appendLine(
      cases.selectedCase
        ? `[case] selected ${cases.selectedCase}`
        : `[case] ${cases.candidates.length} candidate(s); explicit selection required`,
    )
    if (await cases.pendingTemplate()) await workbench.open()
  } catch (error) {
    showError(output, 'OpenFOAM case discovery failed', error)
  }
  backend.startHealthPolling()
}


export function deactivate(): void {}


interface NewCaseChoice {
  key: string
  label: string
  description: string
  templatePath?: string
  pendingTemplate?: string
  templateKind?: string
}


async function createAndOpenNewCase(
  cases: CaseManager,
  backend: BackendClient,
  output: vscode.OutputChannel,
  requestedTemplateKey?: string,
  requestedTutorialSource?: string,
): Promise<void> {
  const choices: NewCaseChoice[] = [
    {
      key: 'ai_freeform',
      label: 'AI Freeform',
      description: 'Start with text, images, PDFs or OpenSCAD',
      pendingTemplate: 'ai_freeform',
    },
    {
      key: 'initialize_from_tutorial',
      label: 'Initialize from Tutorial',
      description: 'Choose an OpenFOAM Case folder on this remote server',
      templateKind: 'server_tutorial',
    },
    {
      key: 'blank',
      label: 'Blank Case',
      description: 'Minimal editable OpenFOAM skeleton',
    },
  ]
  try {
    const templates = await backend.listCreationTemplates()
    choices.push(...templates.filter((template) => template.kind !== 'openfoam_tutorial_source').map((template) => ({
      key: template.key,
      label: template.name,
      description: [template.solver, template.category].filter(Boolean).join(' · '),
      templatePath: template.casePath,
      templateKind: template.kind,
    })))
  } catch (error) {
    output.appendLine(`[case] template catalog unavailable; AI Freeform and Blank remain available: ${errorMessage(error)}`)
  }

  const choice = requestedTemplateKey
    ? choices.find((item) => item.key === requestedTemplateKey)
    : await vscode.window.showQuickPick(choices, {
        title: 'Create a New prepFOAM Case',
        placeHolder: 'Choose AI Freeform, Blank Case or an OpenFOAM template',
        matchOnDescription: true,
      })
  if (!choice) {
    if (requestedTemplateKey) throw new Error(`Template is unavailable: ${requestedTemplateKey}`)
    return
  }
  let templatePath = choice.templatePath
  let templateKind = choice.templateKind
  if (choice.key === 'initialize_from_tutorial') {
    assertTutorialWorkspaceTrusted(templateKind, vscode.workspace.isTrusted)
    if (requestedTutorialSource && !(await isLoadableCaseRoot(requestedTutorialSource))) {
      throw new Error('Registered Tutorial source is no longer a loadable OpenFOAM Case')
    }
    const knownSource = await backend.listCreationTemplates()
      .then((templates) => templates.find((item) => item.kind === 'openfoam_tutorial_source'))
      .catch(() => undefined)
    const picked = requestedTutorialSource
      ? [vscode.Uri.file(requestedTutorialSource)]
      : await vscode.window.showOpenDialog({
        title: 'Select a server-side OpenFOAM Tutorial Case',
        defaultUri: knownSource ? vscode.Uri.file(knownSource.casePath) : undefined,
        canSelectFiles: false,
        canSelectFolders: true,
        canSelectMany: false,
        openLabel: 'Use as Tutorial source',
      })
    if (!picked?.length) return
    templatePath = picked[0].fsPath
    templateKind = 'server_tutorial'
  }
  assertTutorialWorkspaceTrusted(templateKind, vscode.workspace.isTrusted)

  const parent = cases.selectedCase
    ? path.dirname(cases.selectedCase)
    : await cases.chooseWorkspaceRoot('Choose the folder that will contain the new case')
  if (!parent) return
  const suggestedName = choice.key === 'initialize_from_tutorial' && templatePath
    ? `${path.basename(templatePath).replace(/[^A-Za-z0-9_.-]+/g, '_')}_case`
    : suggestedCaseName(choice)
  const folderName = await vscode.window.showInputBox({
    title: `Create ${choice.label}`,
    prompt: `The new case will be created beside the current case in ${parent}`,
    value: suggestedName,
    valueSelection: [0, suggestedName.length],
    validateInput: async (value) => {
      const issue = validateFolderName(value)
      if (issue) return issue
      return await fs.stat(path.join(parent, value)).catch(() => undefined)
        ? 'A file or folder with this name already exists'
        : undefined
    },
  })
  if (!folderName) return
  const target = path.join(parent, folderName)
  await cases.createForWorkspaceSwitch(target, templatePath, choice.pendingTemplate)
  output.appendLine(`[case] created ${choice.key} at ${target}; switching workspace`)
  void vscode.window.showInformationMessage(`Created ${choice.label}. Opening ${target} as the active workspace…`)
  await vscode.commands.executeCommand('vscode.openFolder', vscode.Uri.file(target), false)
}


function suggestedCaseName(choice: NewCaseChoice): string {
  if (choice.key === 'ai_freeform') return 'ai_freeform_case'
  if (choice.key === 'blank') return 'openfoam_case'
  const base = choice.key.replace(/[^A-Za-z0-9_.-]+/g, '_').slice(0, 75)
  return `${base}_case`
}


function register(
  output: vscode.OutputChannel,
  command: string,
  callback: (...args: any[]) => unknown,
): vscode.Disposable {
  return vscode.commands.registerCommand(command, async (...args: unknown[]) => {
    try {
      return await callback(...args)
    } catch (error) {
      showError(output, command, error)
      return undefined
    }
  })
}


function startBackendTerminal(output: vscode.OutputChannel): void {
  const configuration = vscode.workspace.getConfiguration('prepfoam')
  const command = configuration.get<string>('backendStartCommand', '').trim()
  if (!command) {
    void vscode.window.showErrorMessage(
      'prepfoam.backendStartCommand is not configured. Start the existing FastAPI service or configure an explicit command.',
      'Open Settings',
    ).then((action) => {
      if (action === 'Open Settings') {
        void vscode.commands.executeCommand('workbench.action.openSettings', 'prepfoam.backendStartCommand')
      }
    })
    return
  }
  const folder = vscode.workspace.workspaceFolders?.[0]?.uri.fsPath
  const terminal = vscode.window.createTerminal({
    name: 'prepFOAM Backend',
    cwd: folder,
    env: openFoamEnvironment(configuration),
  })
  terminal.show()
  terminal.sendText(command, true)
  output.appendLine(`[backend] started configured command in terminal from ${folder || process.cwd()}`)
}


function openFoamEnvironment(configuration: vscode.WorkspaceConfiguration): Record<string, string> | undefined {
  const bashrc = configuration.get<string>('openfoamBashrc', '').trim()
  return bashrc ? { PREPFOAM_OPENFOAM_BASHRC: path.resolve(bashrc) } : undefined
}


function showError(output: vscode.OutputChannel, prefix: string, error: unknown): void {
  const message = error instanceof Error ? error.message : String(error)
  output.appendLine(`[error] ${prefix}: ${message}`)
  output.show(true)
  void vscode.window.showErrorMessage(`${prefix}: ${message}`)
}


async function createWorkspaceCase(
  target: string,
  cases: CaseManager,
  backend: BackendClient,
  output: vscode.OutputChannel,
): Promise<boolean> {
  const items: Array<{
    label: string
    description: string
    detail?: string
    templatePath?: string
    templateKind?: string
  }> = [{
    label: 'Blank Case',
    description: 'Minimal editable OpenFOAM skeleton',
  }, {
    label: 'Initialize from Tutorial',
    description: 'Choose an OpenFOAM Case folder on this remote server',
    templateKind: 'server_tutorial',
  }]
  try {
    const templates = await backend.listCreationTemplates()
    items.push(...templates.filter((template) => template.kind !== 'openfoam_tutorial_source').map((template) => ({
      label: template.name,
      description: [template.solver, template.category].filter(Boolean).join(' · '),
      detail: template.key,
      templatePath: template.casePath,
      templateKind: template.kind,
    })))
  } catch (error) {
    output.appendLine(`[case] template catalog unavailable; Blank Case remains available: ${errorMessage(error)}`)
  }
  const selected = await vscode.window.showQuickPick(items, {
    title: `Create prepFOAM Case · ${target}`,
    placeHolder: 'Choose Blank Case or an existing OpenFOAM template',
    matchOnDescription: true,
    matchOnDetail: true,
  })
  if (!selected) return false
  let templatePath = selected.templatePath
  if (selected.templateKind === 'server_tutorial') {
    assertTutorialWorkspaceTrusted(selected.templateKind, vscode.workspace.isTrusted)
    const knownSource = await backend.listCreationTemplates()
      .then((templates) => templates.find((item) => item.kind === 'openfoam_tutorial_source'))
      .catch(() => undefined)
    const picked = await vscode.window.showOpenDialog({
      title: 'Select a server-side OpenFOAM Tutorial Case',
      defaultUri: knownSource ? vscode.Uri.file(knownSource.casePath) : undefined,
      canSelectFiles: false,
      canSelectFolders: true,
      canSelectMany: false,
      openLabel: 'Use as Tutorial source',
    })
    if (!picked?.length) return false
    templatePath = picked[0].fsPath
  }
  assertTutorialWorkspaceTrusted(selected.templateKind, vscode.workspace.isTrusted)
  await cases.createAt(target, templatePath)
  vscode.window.showInformationMessage(
    templatePath
      ? `Created ${selected.label} directly in ${target}`
      : `Created blank OpenFOAM case directly in ${target}`,
  )
  return true
}


function validateFolderName(value: string): string | undefined {
  if (!value.trim()) return 'Folder name is required'
  if (!/^[A-Za-z0-9][A-Za-z0-9_.-]*$/.test(value)) {
    return 'Use letters, numbers, dots, underscores or hyphens'
  }
  if (value.length > 80) return 'Use at most 80 characters'
  return undefined
}


function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : String(error)
}
