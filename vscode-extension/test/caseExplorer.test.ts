import assert from 'node:assert/strict'
import { promises as fs } from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import test from 'node:test'
import * as vscode from 'vscode'

import { CaseManager } from '../src/caseManager'
import type { CaseFileChange } from '../src/types'


interface CommandMock {
  executedCommands: unknown[][]
}

interface WorkspaceMock {
  workspaceFolders: Array<{ name: string; uri: { fsPath: string } }>
}

interface VscodeMock {
  openedDocuments: Array<{ fsPath: string }>
  shownDocuments: Array<{ document: { uri: { fsPath: string } }; options: { preview: boolean } }>
  fileSystemWatchers: Array<{
    pattern: { pattern: string }
    fire: (kind: 'change', uri: { fsPath: string }) => void
  }>
}


test('Case Files switches to Explorer and reveals the exact selected case URI', async () => {
  const commands = vscode.commands as unknown as CommandMock
  commands.executedCommands.length = 0
  const context = {
    workspaceState: { update: async () => undefined },
  } as unknown as vscode.ExtensionContext
  const cases = new CaseManager(context)
  cases.selectedCase = '/remote/workspace/my-case'

  await cases.revealInExplorer()

  assert.equal(commands.executedCommands[0][0], 'workbench.view.explorer')
  assert.equal(commands.executedCommands[1][0], 'revealInExplorer')
  assert.deepEqual(commands.executedCommands[1][1], { fsPath: '/remote/workspace/my-case' })
  cases.dispose()
})


test('Open blockMeshDict uses the native editor and rejects paths outside the active case', async () => {
  const root = await fs.mkdtemp(path.join(os.tmpdir(), 'prepfoam-open-source-'))
  const mock = vscode as unknown as VscodeMock
  mock.openedDocuments.length = 0
  mock.shownDocuments.length = 0
  try {
    await fs.mkdir(path.join(root, 'system'))
    await fs.writeFile(path.join(root, 'system', 'blockMeshDict'), 'FoamFile {}\n')
    const context = { workspaceState: { update: async () => undefined } } as unknown as vscode.ExtensionContext
    const cases = new CaseManager(context)
    cases.selectedCase = root
    await cases.openRelative('system/blockMeshDict')
    assert.equal(mock.openedDocuments[0].fsPath, path.join(root, 'system', 'blockMeshDict'))
    assert.equal(mock.shownDocuments[0].options.preview, false)
    await assert.rejects(() => cases.openRelative('../outside'), /escapes the active case/)
    cases.dispose()
  } finally {
    await fs.rm(root, { recursive: true, force: true })
  }
})


test('saving blockMeshDict is reported by the case-scoped watcher for preview invalidation', async () => {
  const root = await fs.mkdtemp(path.join(os.tmpdir(), 'prepfoam-watch-source-'))
  const workspace = vscode.workspace as unknown as WorkspaceMock
  const mock = vscode as unknown as VscodeMock
  const previousFolders = workspace.workspaceFolders
  mock.fileSystemWatchers.length = 0
  try {
    await fs.mkdir(path.join(root, 'constant'))
    await fs.mkdir(path.join(root, 'system'))
    await fs.writeFile(path.join(root, 'system', 'controlDict'), 'FoamFile {}\n')
    await fs.writeFile(path.join(root, 'system', 'blockMeshDict'), 'FoamFile {}\n')
    workspace.workspaceFolders = [{ name: 'pitzDaily', uri: { fsPath: root } }]
    const context = {
      workspaceState: { update: async () => undefined },
    } as unknown as vscode.ExtensionContext
    const cases = new CaseManager(context)
    const changes: CaseFileChange[] = []
    cases.onDidChangeFiles((change) => changes.push(change))
    await cases.selectCasePath(root)
    const watcher = mock.fileSystemWatchers.find((item) => item.pattern.pattern === 'system/**')
    assert.ok(watcher)
    watcher.fire('change', vscode.Uri.file(path.join(root, 'system', 'blockMeshDict')))
    await new Promise((resolve) => setTimeout(resolve, 450))
    assert.deepEqual(changes, [{
      casePath: root,
      paths: ['system/blockMeshDict'],
      changes: [{ path: 'system/blockMeshDict', kind: 'changed' }],
      origin: 'external',
    }])
    cases.dispose()
  } finally {
    workspace.workspaceFolders = previousFolders
    await fs.rm(root, { recursive: true, force: true })
  }
})
