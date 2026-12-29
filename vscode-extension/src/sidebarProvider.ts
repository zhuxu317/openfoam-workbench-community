import path from 'node:path'
import * as vscode from 'vscode'

import type { BackendClient } from './backendClient'
import type { CaseManager } from './caseManager'
import { deriveCaseStatus, type CaseStatusItem } from './caseStatus'


type NodeKind = 'case' | 'backend' | 'action' | 'group' | 'status' | 'empty'

interface SidebarNode {
  kind: NodeKind
  label: string
  description?: string
  tooltip?: string
  icon?: string
  command?: string
  args?: unknown[]
  children?: SidebarNode[]
  expanded?: boolean
}


export class SidebarProvider implements vscode.TreeDataProvider<SidebarNode>, vscode.Disposable {
  private readonly changeEmitter = new vscode.EventEmitter<SidebarNode | undefined>()
  private statusItems: CaseStatusItem[] | undefined
  private statusError = ''
  readonly onDidChangeTreeData = this.changeEmitter.event

  private readonly disposables: vscode.Disposable[]

  constructor(
    private readonly cases: CaseManager,
    private readonly backend: BackendClient,
  ) {
    this.disposables = [
      cases.onDidChangeSelection(() => {
        this.statusItems = undefined
        this.statusError = ''
        this.refresh()
      }),
      backend.onDidChangeStatus(() => this.refresh()),
    ]
  }

  setWorkflow(workflow: Record<string, unknown> | undefined): void {
    this.statusItems = workflow ? deriveCaseStatus(workflow) : undefined
    this.statusError = ''
    this.refresh()
  }

  setStatusError(message: string): void {
    this.statusItems = undefined
    this.statusError = message
    this.refresh()
  }

  refresh(): void {
    this.changeEmitter.fire(undefined)
  }

  getTreeItem(node: SidebarNode): vscode.TreeItem {
    const collapsible = node.children
      ? node.expanded === false
        ? vscode.TreeItemCollapsibleState.Collapsed
        : vscode.TreeItemCollapsibleState.Expanded
      : vscode.TreeItemCollapsibleState.None
    const item = new vscode.TreeItem(node.label, collapsible)
    item.description = node.description
    item.tooltip = node.tooltip
    item.iconPath = new vscode.ThemeIcon(node.icon || iconFor(node.kind))
    if (node.command) {
      item.command = { command: node.command, title: node.label, arguments: node.args }
    }
    item.contextValue = `prepfoam.${node.kind}`
    return item
  }

  getChildren(node?: SidebarNode): SidebarNode[] {
    if (node?.children) return node.children
    if (node) return []

    const casePath = this.cases.selectedCase
    if (!casePath) return this.emptyState()

    return [
      {
        kind: 'case',
        label: path.basename(casePath),
        description: workspaceFolderDescription(casePath),
        tooltip: casePath,
        icon: 'folder-active',
        command: 'prepfoam.openWorkbench',
      },
      this.backendNode(),
      {
        kind: 'group',
        label: 'Case Status',
        icon: 'dashboard',
        children: this.caseStatusNodes(),
      },
      {
        kind: 'action',
        label: 'Open Linked Codex',
        description: 'Resume AI Co-Pilot',
        tooltip: 'Open a remote terminal connected to this Case\'s active prepFOAM AI Co-Pilot thread',
        icon: 'terminal-cmd',
        command: 'prepfoam.openCodexTerminal',
      },
      {
        kind: 'action',
        label: 'Case Files',
        description: 'Reveal in Explorer',
        tooltip: `Reveal ${casePath} in the VS Code Explorer`,
        icon: 'files',
        command: 'prepfoam.revealCaseInExplorer',
      },
      {
        kind: 'action',
        label: 'Load Other Case…',
        description: 'Choose remote folder',
        tooltip: 'Choose another OpenFOAM case folder and make it the active Remote-SSH workspace case',
        icon: 'folder-opened',
        command: 'prepfoam.openCaseFolder',
      },
    ]
  }

  dispose(): void {
    for (const disposable of this.disposables) disposable.dispose()
    this.changeEmitter.dispose()
  }

  private emptyState(): SidebarNode[] {
    const multiple = this.cases.candidates.length > 1
    const base = [
      {
        kind: 'empty',
        label: multiple ? `${this.cases.candidates.length} workspace cases found` : 'No OpenFOAM case in this workspace',
        description: multiple ? 'Choose one explicitly' : 'constant/ + system/controlDict required',
        tooltip: multiple
          ? 'prepFOAM does not guess between multiple workspace roots.'
          : 'Only workspace roots are checked; subdirectories and server data/cases are not scanned.',
        icon: multiple ? 'list-selection' : 'folder-opened',
        command: multiple ? 'prepfoam.selectCase' : undefined,
      },
      this.backendNode(),
    ] satisfies SidebarNode[]
    if (multiple) {
      return [...base, {
        kind: 'action',
        label: 'Select Workspace Case…',
        icon: 'list-selection',
        command: 'prepfoam.selectCase',
      }]
    }
    return [
      ...base,
      {
        kind: 'action',
        label: 'Create Case Here',
        description: 'Blank or template',
        icon: 'new-folder',
        command: 'prepfoam.createCaseHere',
      },
      {
        kind: 'action',
        label: 'Open Case Folder…',
        icon: 'folder-opened',
        command: 'prepfoam.openCaseFolder',
      },
      {
        kind: 'action',
        label: 'Create Case in New Folder…',
        icon: 'folder-library',
        command: 'prepfoam.createCaseInNewFolder',
      },
    ]
  }

  private backendNode(): SidebarNode {
    return {
      kind: 'backend',
      label: `FastAPI · ${this.backend.status}`,
      description: this.backend.status === 'offline' ? 'Open diagnostics' : undefined,
      tooltip: this.backend.backendUrl,
      icon: this.backend.status === 'online' ? 'pass-filled' : this.backend.status === 'offline' ? 'error' : 'sync~spin',
      command: 'prepfoam.checkBackend',
    }
  }

  private caseStatusNodes(): SidebarNode[] {
    if (this.statusError) {
      return [{
        kind: 'status',
        label: 'Status unavailable',
        description: this.statusError,
        tooltip: this.statusError,
        icon: 'warning',
        command: 'prepfoam.refreshCase',
      }]
    }
    if (!this.statusItems) {
      return [{
        kind: 'status',
        label: 'Loading case status…',
        icon: 'loading~spin',
      }]
    }
    return this.statusItems.map((status) => ({
      kind: 'status',
      label: status.label,
      description: status.description,
      tooltip: `${status.label}: ${status.description}`,
      icon: statusIcon(status),
      command: 'prepfoam.navigate',
      args: [status.node],
    }))
  }
}


function statusIcon(status: CaseStatusItem): string {
  if (status.tone === 'ready') return 'pass-filled'
  if (status.tone === 'warning') return 'warning'
  if (status.tone === 'missing') return 'circle-large-outline'
  return 'question'
}


function iconFor(kind: NodeKind): string {
  if (kind === 'group') return 'folder'
  if (kind === 'status') return 'pulse'
  return 'circle-outline'
}


function workspaceFolderDescription(casePath: string): string {
  const folder = (vscode.workspace.workspaceFolders || []).find((candidate) => (
    path.resolve(candidate.uri.fsPath) === path.resolve(casePath)
  ))
  return folder?.name || 'workspace case'
}
