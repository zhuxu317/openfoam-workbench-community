import assert from 'node:assert/strict'
import test from 'node:test'

import { SidebarProvider } from '../src/sidebarProvider'


const disposable = { dispose: () => undefined }


test('linked Codex action appears between Case Status and Case Files', () => {
  const cases = {
    selectedCase: '/remote/workspace/case',
    candidates: ['/remote/workspace/case'],
    onDidChangeSelection: () => disposable,
  }
  const backend = {
    status: 'online',
    backendUrl: 'http://127.0.0.1:8000',
    onDidChangeStatus: () => disposable,
  }
  const provider = new SidebarProvider(cases as never, backend as never)
  const labels = provider.getChildren().map((node) => node.label)

  assert.ok(labels.indexOf('Case Status') >= 0)
  assert.equal(labels.indexOf('Open Linked Codex'), labels.indexOf('Case Status') + 1)
  assert.equal(labels.indexOf('Case Files'), labels.indexOf('Open Linked Codex') + 1)
  provider.dispose()
})
