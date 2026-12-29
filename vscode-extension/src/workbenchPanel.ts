import { promises as fs } from 'node:fs'
import path from 'node:path'
import * as vscode from 'vscode'

import type { BackendClient } from './backendClient'
import type { CaseManager } from './caseManager'
import type { ApiRequestMessage, CaseFileChange, WorkspaceContextMessage } from './types'


const VIEW_TYPE = 'prepfoam.workbench'


export class WorkbenchPanel implements vscode.Disposable {
  private panel: vscode.WebviewPanel | undefined
  private pendingNode: string | undefined
  private readonly disposables: vscode.Disposable[]

  constructor(
    private readonly context: vscode.ExtensionContext,
    private readonly cases: CaseManager,
    private readonly backend: BackendClient,
    private readonly output: vscode.OutputChannel,
    private readonly onWorkflowState: (workflow: Record<string, unknown>) => void,
  ) {
    this.disposables = [
      cases.onDidChangeSelection(() => this.sendWorkspaceContext()),
      cases.onDidChangeFiles((change) => this.sendFileChange(change)),
      backend.onDidChangeStatus(() => this.sendWorkspaceContext()),
    ]
  }

  static viewType(): string {
    return VIEW_TYPE
  }

  async open(node?: string): Promise<void> {
    if (node) this.pendingNode = node
    if (!this.cases.selectedCase) {
      if (this.cases.candidates.length > 1) await this.cases.chooseCase()
      if (!this.cases.selectedCase) {
        vscode.window.showErrorMessage(
          this.cases.candidates.length === 0
            ? 'No workspace root contains constant/ and system/controlDict.'
            : 'Select an OpenFOAM case before opening the prepFOAM Workbench.',
        )
        return
      }
    }

    if (this.panel) {
      this.panel.reveal(vscode.ViewColumn.Active, false)
      await this.sendWorkspaceContext()
      await this.sendPendingNavigation()
      return
    }

    const localRoot = vscode.Uri.joinPath(this.context.extensionUri, 'media', 'workbench')
    const panel = vscode.window.createWebviewPanel(
      VIEW_TYPE,
      `prepFOAM · ${path.basename(this.cases.selectedCase)}`,
      vscode.ViewColumn.Active,
      {
        enableScripts: true,
        retainContextWhenHidden: true,
        localResourceRoots: [localRoot],
      },
    )
    await this.attach(panel)
  }

  async restore(panel: vscode.WebviewPanel): Promise<void> {
    await this.attach(panel)
  }

  dispose(): void {
    this.panel?.dispose()
    this.panel = undefined
    for (const disposable of this.disposables) disposable.dispose()
  }

  async sendAgentStatus(status: Record<string, unknown>): Promise<void> {
    await this.panel?.webview.postMessage({
      type: 'prepfoam:agent-status',
      status,
    })
  }

  async sendAgentContextUpdated(context: Record<string, unknown>): Promise<void> {
    await this.panel?.webview.postMessage({
      type: 'prepfoam:agent-context-updated',
      context,
    })
  }

  private async attach(panel: vscode.WebviewPanel): Promise<void> {
    this.panel?.dispose()
    this.panel = panel
    panel.title = this.cases.selectedCase
      ? `prepFOAM · ${path.basename(this.cases.selectedCase)}`
      : 'prepFOAM Workbench'
    panel.webview.html = await this.webviewHtml(panel.webview)

    const messageDisposable = panel.webview.onDidReceiveMessage((message: unknown) => {
      void this.onMessage(message)
    })
    const disposeDisposable = panel.onDidDispose(() => {
      messageDisposable.dispose()
      disposeDisposable.dispose()
      if (this.panel === panel) this.panel = undefined
    })
  }

  private async onMessage(raw: unknown): Promise<void> {
    if (!raw || typeof raw !== 'object' || !this.panel) return
    const message = raw as Record<string, unknown>
    if (message.type === 'prepfoam:ready') {
      await this.sendWorkspaceContext()
      await this.sendPendingNavigation()
      return
    }
    if (message.type === 'prepfoam:api-request') {
      await this.backend.proxy(message as unknown as ApiRequestMessage, (payload) => (
        this.panel?.webview.postMessage(payload) || Promise.resolve(false)
      ))
      return
    }
    if (message.type === 'prepfoam:api-cancel' && typeof message.id === 'string') {
      this.backend.cancel(message.id)
      return
    }
    if (message.type === 'prepfoam:workflow-saved') {
      this.output.appendLine(`[workflow] saved ${String(message.casePath || '')}`)
      return
    }
    if (message.type === 'prepfoam:workflow-state') {
      if (
        message.casePath === this.cases.selectedCase
        && message.workflow
        && typeof message.workflow === 'object'
        && !Array.isArray(message.workflow)
      ) {
        this.onWorkflowState(message.workflow as Record<string, unknown>)
      }
      return
    }
    if (message.type === 'prepfoam:new-case') {
      await vscode.commands.executeCommand(
        'prepfoam.newCase',
        typeof message.templateKey === 'string' ? message.templateKey : undefined,
        typeof message.tutorialSource === 'string' ? message.tutorialSource : undefined,
      )
      return
    }
    if (message.type === 'prepfoam:open-case') {
      await vscode.commands.executeCommand(
        'prepfoam.openCaseFolder',
        typeof message.casePath === 'string' ? message.casePath : undefined,
      )
      return
    }
    if (message.type === 'prepfoam:open-file' && typeof message.relativePath === 'string') {
      await this.cases.openRelative(message.relativePath)
      return
    }
    if (message.type === 'prepfoam:reveal-case') {
      await vscode.commands.executeCommand('prepfoam.revealCaseInExplorer')
      return
    }
    if (message.type === 'prepfoam:open-codex-terminal') {
      await vscode.commands.executeCommand('prepfoam.openCodexTerminal')
      return
    }
    if (message.type === 'prepfoam:conflict-deferred') {
      this.output.appendLine('[watcher] external file refresh deferred because the Workbench is dirty')
      void vscode.window.showWarningMessage(
        'prepFOAM did not overwrite unsaved Workbench changes. Save or discard them, then run Refresh Case.',
      )
      return
    }
    if (
      message.type === 'prepfoam:external-conflict'
      && typeof message.conflictId === 'string'
      && message.casePath === this.cases.selectedCase
    ) {
      await this.resolveExternalConflict(message)
    }
  }

  private async resolveExternalConflict(message: Record<string, unknown>): Promise<void> {
    const action = await vscode.window.showWarningMessage(
      'OpenFOAM files changed outside prepFOAM while the Workbench has unsaved GUI edits.',
      { modal: true },
      'Reload',
      'Compare',
      'Keep Local',
      'Cancel',
    )
    let decision = 'cancel'
    if (action === 'Reload') {
      decision = 'reload'
    } else if (action === 'Keep Local') {
      decision = 'keep'
    } else if (action === 'Compare') {
      await this.openConflictDiff(message)
      decision = 'cancel'
    }
    await this.panel?.webview.postMessage({
      type: 'prepfoam:external-conflict-resolution',
      conflictId: message.conflictId,
      decision,
    })
  }

  private async openConflictDiff(message: Record<string, unknown>): Promise<void> {
    const casePath = this.cases.requireSelectedCase()
    const diskPath = path.join(casePath, '.viscfd_metadata.json')
    const diskExists = await fs.stat(diskPath).catch(() => undefined)
    if (!diskExists?.isFile()) {
      vscode.window.showInformationMessage(
        'The Case has no .viscfd_metadata.json yet; open the changed source file from the notification instead.',
      )
      const first = Array.isArray(message.paths)
        ? message.paths.find((item) => typeof item === 'string')
        : undefined
      if (typeof first === 'string') await this.cases.openRelative(first)
      return
    }
    const directory = vscode.Uri.joinPath(this.context.globalStorageUri, 'conflicts')
    const storage = vscode.Uri.joinPath(directory, 'workbench-local.json')
    await vscode.workspace.fs.createDirectory(directory)
    await vscode.workspace.fs.writeFile(
      storage,
      Buffer.from(JSON.stringify({ workflow: message.workflow || {} }, null, 2) + '\n'),
    )
    await vscode.commands.executeCommand(
      'vscode.diff',
      vscode.Uri.file(diskPath),
      storage,
      'PrepFOAM external file vs unsaved Workbench state',
    )
  }

  private async sendWorkspaceContext(): Promise<void> {
    if (!this.panel) return
    const selected = this.cases.selectedCase || ''
    const startTemplate = await this.cases.pendingTemplate()
    this.panel.title = selected ? `prepFOAM · ${path.basename(selected)}` : 'prepFOAM Workbench'
    const message: WorkspaceContextMessage = {
      type: 'prepfoam:workspace-context',
      casePath: selected,
      candidates: this.cases.candidates,
      backendStatus: this.backend.status,
      workspaceTrusted: vscode.workspace.isTrusted,
      startTemplate,
      caseName: selected ? path.basename(selected) : undefined,
      message: selected
        ? `Workspace case: ${selected}`
        : this.cases.candidates.length > 1
          ? 'Multiple OpenFOAM cases were found. Select one from the prepFOAM sidebar.'
          : 'No valid OpenFOAM case is selected.',
    }
    const delivered = await this.panel.webview.postMessage(message)
    if (delivered && startTemplate) await this.cases.clearPendingTemplate()
  }

  private async sendFileChange(change: CaseFileChange): Promise<void> {
    if (!this.panel || change.casePath !== this.cases.selectedCase) return
    await this.panel.webview.postMessage({
      type: 'prepfoam:case-files-changed',
      ...change,
    })
  }

  private async sendPendingNavigation(): Promise<void> {
    if (!this.panel || !this.pendingNode) return
    const node = this.pendingNode
    this.pendingNode = undefined
    await this.panel.webview.postMessage({ type: 'prepfoam:navigate', node })
  }

  private async webviewHtml(webview: vscode.Webview): Promise<string> {
    const root = vscode.Uri.joinPath(this.context.extensionUri, 'media', 'workbench')
    const indexPath = vscode.Uri.joinPath(root, 'index.html').fsPath
    let html: string
    try {
      html = await fs.readFile(indexPath, 'utf8')
    } catch {
      return missingAssetsHtml()
    }

    const nonce = createNonce()
    html = html.replace(
      /\b(src|href)=(['"])(\.\/|\/)?([^'"<>]+)\2/g,
      (match, attribute: string, quote: string, _prefix: string, resource: string) => {
        if (/^(?:[a-z]+:|#|data:)/i.test(resource)) return match
        const uri = webview.asWebviewUri(vscode.Uri.joinPath(root, ...resource.split('/')))
        return `${attribute}=${quote}${uri.toString()}${quote}`
      },
    )

    const csp = [
      "default-src 'none'",
      `img-src ${webview.cspSource} data: blob:`,
      `font-src ${webview.cspSource}`,
      `style-src ${webview.cspSource} 'unsafe-inline'`,
      `script-src ${webview.cspSource} 'nonce-${nonce}'`,
      "connect-src 'none'",
      "worker-src blob:",
    ].join('; ')
    html = html.replace(
      /<head>/i,
      `<head>\n<meta http-equiv="Content-Security-Policy" content="${csp}">`,
    )
    html = html.replace(/<script\b(?![^>]*\bnonce=)/gi, `<script nonce="${nonce}"`)
    return html
  }
}


function createNonce(): string {
  const alphabet = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789'
  let value = ''
  for (let index = 0; index < 32; index += 1) {
    value += alphabet.charAt(Math.floor(Math.random() * alphabet.length))
  }
  return value
}


function missingAssetsHtml(): string {
  const nonce = createNonce()
  const csp = `default-src 'none'; style-src 'nonce-${nonce}'`
  return `<!doctype html>
<html><head><meta http-equiv="Content-Security-Policy" content="${csp}">
<style nonce="${nonce}">body{font:14px var(--vscode-font-family);color:var(--vscode-foreground);padding:2rem}code{color:var(--vscode-textLink-foreground)}</style></head>
<body><h2>prepFOAM Workbench assets are missing</h2>
<p>Run <code>npm run build:webview</code> in <code>vscode-extension/</code>, then reload the window.</p></body></html>`
}
