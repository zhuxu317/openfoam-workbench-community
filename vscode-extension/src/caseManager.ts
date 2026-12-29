import { promises as fs } from 'node:fs'
import path from 'node:path'
import * as vscode from 'vscode'

import {
  clearPendingTemplate,
  createBlankCase,
  createCaseFromTemplate,
  readPendingTemplate,
  writePendingTemplate,
} from './caseCreation'
import {
  discoverWorkspaceRootCases,
  isLoadableCaseRoot,
  resolveCaseSelection,
} from './caseDiscovery'
import { isPathWithin } from './security'
import type { CaseFileChange } from './types'


const CASE_STATE_KEY = 'prepfoam.selectedCasePath'


export class CaseManager implements vscode.Disposable {
  private readonly changeEmitter = new vscode.EventEmitter<CaseFileChange>()
  private readonly selectionEmitter = new vscode.EventEmitter<void>()
  private watchers: vscode.FileSystemWatcher[] = []
  private pendingPaths = new Map<string, 'created' | 'changed' | 'deleted'>()
  private watcherTimer: NodeJS.Timeout | undefined
  private activeMutations = 0
  private lastMutationEnd = 0

  candidates: string[] = []
  selectedCase: string | undefined

  readonly onDidChangeFiles = this.changeEmitter.event
  readonly onDidChangeSelection = this.selectionEmitter.event

  constructor(private readonly context: vscode.ExtensionContext) {}

  async discover(promptForMultiple = true): Promise<void> {
    const roots = (vscode.workspace.workspaceFolders || []).map((folder) => folder.uri.fsPath)
    this.candidates = await discoverWorkspaceRootCases(roots)
    const remembered = this.context.workspaceState.get<string>(CASE_STATE_KEY)
    const resolution = resolveCaseSelection(this.candidates, remembered)
    await this.setSelected(resolution.selected)
    if (resolution.needsQuickPick && promptForMultiple) await this.chooseCase()
  }

  async chooseCase(): Promise<string | undefined> {
    if (this.candidates.length === 0) {
      vscode.window.showInformationMessage(
        'No workspace root is a loadable OpenFOAM case. Use Create Case Here or Open Case Folder.',
      )
      return undefined
    }
    const selected = await vscode.window.showQuickPick(
      this.candidates.map((casePath) => ({
        label: path.basename(casePath),
        description: workspaceFolderLabel(casePath),
        casePath,
      })),
      { placeHolder: 'Select the workspace-root OpenFOAM case prepFOAM should load' },
    )
    if (!selected) return undefined
    await this.selectCasePath(selected.casePath)
    return selected.casePath
  }

  async selectCasePath(casePath: string): Promise<string> {
    const canonical = await fs.realpath(casePath)
    if (!workspaceContains(canonical)) {
      throw new Error('The selected case must be inside an open VS Code workspace folder')
    }
    if (!(await isLoadableCaseRoot(canonical))) {
      throw new Error('OpenFOAM case requires system/controlDict and constant/')
    }
    if (!this.candidates.includes(canonical)) this.candidates = [...this.candidates, canonical].sort()
    await this.setSelected(canonical)
    return canonical
  }

  async refresh(): Promise<void> {
    await this.discover(false)
    if (this.selectedCase) {
      this.changeEmitter.fire({ casePath: this.selectedCase, paths: [], origin: 'manual' })
    }
  }

  async chooseWorkspaceRoot(placeHolder: string): Promise<string | undefined> {
    const folders = vscode.workspace.workspaceFolders || []
    if (folders.length === 0) {
      vscode.window.showErrorMessage('Open a VS Code workspace folder before creating a case.')
      return undefined
    }
    if (folders.length === 1) return folders[0].uri.fsPath
    const selected = await vscode.window.showQuickPick(
      folders.map((folder) => ({
        label: folder.name,
        description: folder.uri.fsPath,
        folder,
      })),
      { placeHolder },
    )
    return selected?.folder.uri.fsPath
  }

  async createAt(target: string, templatePath?: string): Promise<string> {
    if (!workspaceContains(target)) {
      throw new Error('New cases must be created inside an open VS Code workspace')
    }
    if (templatePath) await createCaseFromTemplate(target, templatePath)
    else await createBlankCase(target)
    return this.selectCasePath(target)
  }

  async createForWorkspaceSwitch(
    target: string,
    templatePath?: string,
    pendingTemplate?: string,
  ): Promise<string> {
    if (templatePath) await createCaseFromTemplate(target, templatePath)
    else await createBlankCase(target)
    if (pendingTemplate) await writePendingTemplate(target, pendingTemplate)
    return target
  }

  async pendingTemplate(): Promise<string | undefined> {
    return this.selectedCase ? readPendingTemplate(this.selectedCase) : undefined
  }

  async clearPendingTemplate(): Promise<void> {
    if (this.selectedCase) await clearPendingTemplate(this.selectedCase)
  }

  beginApiMutation(): void {
    this.activeMutations += 1
  }

  endApiMutation(): void {
    this.activeMutations = Math.max(0, this.activeMutations - 1)
    this.lastMutationEnd = Date.now()
  }

  async openRelative(relativePath: string): Promise<void> {
    const casePath = this.requireSelectedCase()
    const target = path.resolve(casePath, relativePath)
    if (!isPathWithin(casePath, target)) throw new Error('Requested file escapes the active case')
    const stat = await fs.stat(target).catch(() => undefined)
    if (!stat?.isFile()) throw new Error(`${relativePath} does not exist in the active case`)
    const document = await vscode.workspace.openTextDocument(vscode.Uri.file(target))
    await vscode.window.showTextDocument(document, { preview: false })
  }

  async revealInExplorer(): Promise<void> {
    const uri = vscode.Uri.file(this.requireSelectedCase())
    await vscode.commands.executeCommand('workbench.view.explorer')
    await vscode.commands.executeCommand('revealInExplorer', uri)
  }

  async chooseBoundaryField(): Promise<void> {
    const casePath = this.requireSelectedCase()
    const zeroDir = path.join(casePath, '0')
    const zeroStat = await fs.stat(zeroDir).catch(() => undefined)
    if (!zeroStat?.isDirectory()) {
      vscode.window.showInformationMessage('This case has no 0/ initial-field directory yet.')
      return
    }
    const names = (await fs.readdir(zeroDir, { withFileTypes: true }))
      .filter((entry) => entry.isFile())
      .map((entry) => entry.name)
      .sort()
    const selected = await vscode.window.showQuickPick(names, {
      placeHolder: 'Open a boundary/initial field from 0/',
    })
    if (selected) await this.openRelative(path.join('0', selected))
  }

  async chooseCommonFile(): Promise<void> {
    const options = [
      'system/controlDict',
      'system/fvSchemes',
      'system/fvSolution',
      'system/snappyHexMeshDict',
      'system/blockMeshDict',
      'constant/thermophysicalProperties',
      'constant/combustionProperties',
      'constant/radiationProperties',
      '.viscfd_metadata.json',
      '.prepfoam_materials.json',
    ]
    const casePath = this.requireSelectedCase()
    const existing = []
    for (const item of options) {
      if ((await fs.stat(path.join(casePath, item)).catch(() => undefined))?.isFile()) existing.push(item)
    }
    const selected = await vscode.window.showQuickPick(existing, {
      placeHolder: 'Open a common OpenFOAM or prepFOAM file',
    })
    if (selected) await this.openRelative(selected)
  }

  requireSelectedCase(): string {
    if (!this.selectedCase) throw new Error('Select or create an OpenFOAM workspace case first')
    return this.selectedCase
  }

  dispose(): void {
    this.disposeWatchers()
    if (this.watcherTimer) clearTimeout(this.watcherTimer)
    this.changeEmitter.dispose()
    this.selectionEmitter.dispose()
  }

  private async setSelected(casePath: string | undefined): Promise<void> {
    if (this.selectedCase === casePath && casePath !== undefined && this.watchers.length > 0) return
    this.selectedCase = casePath
    await this.context.workspaceState.update(CASE_STATE_KEY, casePath)
    this.configureWatchers()
    this.selectionEmitter.fire()
  }

  private configureWatchers(): void {
    this.disposeWatchers()
    if (!this.selectedCase) return
    const patterns = [
      '0/**',
      'constant/**',
      'system/**',
      '.viscfd_metadata.json',
      '.prepfoam_validation.json',
      '.prepfoam_materials.json',
      '.prepfoam_sources.json',
      '.prepfoam_monitors.json',
      '.prepfoam_physics.json',
      '.prepfoam/agent/policy.md',
      'AGENTS.md',
      'freeform.scad',
    ]
    for (const pattern of patterns) {
      const watcher = vscode.workspace.createFileSystemWatcher(
        new vscode.RelativePattern(this.selectedCase, pattern),
      )
      watcher.onDidCreate((uri) => this.queueFileChange(uri, 'created'))
      watcher.onDidChange((uri) => this.queueFileChange(uri, 'changed'))
      watcher.onDidDelete((uri) => this.queueFileChange(uri, 'deleted'))
      this.watchers.push(watcher)
    }
  }

  private queueFileChange(
    uri: vscode.Uri,
    kind: 'created' | 'changed' | 'deleted',
  ): void {
    if (!this.selectedCase) return
    const relative = path.relative(this.selectedCase, uri.fsPath).split(path.sep).join('/')
    if (relative.startsWith('../')) return
    this.pendingPaths.set(relative, kind)
    if (this.watcherTimer) clearTimeout(this.watcherTimer)
    this.watcherTimer = setTimeout(() => {
      this.watcherTimer = undefined
      if (!this.selectedCase || this.pendingPaths.size === 0) return
      const origin = this.activeMutations > 0 || Date.now() - this.lastMutationEnd < 1200
        ? 'api'
        : 'external'
      const changes = [...this.pendingPaths.entries()]
        .map(([filePath, changeKind]) => ({ path: filePath, kind: changeKind }))
        .sort((left, right) => left.path.localeCompare(right.path))
      const paths = changes.map((change) => change.path)
      this.pendingPaths.clear()
      this.changeEmitter.fire({
        casePath: this.selectedCase,
        paths,
        changes,
        origin,
      })
    }, 350)
  }

  private disposeWatchers(): void {
    for (const watcher of this.watchers) watcher.dispose()
    this.watchers = []
  }
}


function workspaceContains(candidate: string): boolean {
  return (vscode.workspace.workspaceFolders || []).some((folder) => (
    isPathWithin(folder.uri.fsPath, candidate)
  ))
}


function workspaceFolderLabel(casePath: string): string {
  const folder = (vscode.workspace.workspaceFolders || []).find((candidate) => (
    path.resolve(candidate.uri.fsPath) === path.resolve(casePath)
  ))
  return folder?.name || casePath
}
