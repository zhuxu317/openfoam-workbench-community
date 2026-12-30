import test from 'node:test'
import assert from 'node:assert/strict'
import { editorWorkspaceUrl, prepareLocalEditor } from '../src/lib/editorWorkspace.js'

test('editor folder URL preserves spaces and Unicode without exposing credentials', () => {
  const url = editorWorkspaceUrl('http://127.0.0.1:53100', '/srv/cases/测试 Case')
  assert.equal(new URL(url).searchParams.get('folder'), '/srv/cases/测试 Case')
  assert.equal(new URL(url).origin, 'http://127.0.0.1:53100')
})

test('editor URL refuses public or cross-origin targets', () => {
  for (const origin of ['http://example.com:8080', 'file:///tmp', 'https://example.com/a', 'https://user:secret@example.com'])
    assert.throws(() => editorWorkspaceUrl(origin, '/srv/cases/a'))
  assert.equal(new URL(editorWorkspaceUrl('https://ide.example.com', '/srv/cases/a')).origin, 'https://ide.example.com')
  const embedded = new URL(editorWorkspaceUrl('https://ide.example.com/editor/', '/srv/cases/a'))
  assert.equal(embedded.pathname, '/editor/')
  assert.equal(embedded.searchParams.get('folder'), '/srv/cases/a')
  assert.throws(() => editorWorkspaceUrl('https://ide.example.com/editor/../../other', '/srv/cases/a'))
})

test('file opens in the named remote workspace with its native path encoded once', () => {
  const url = new URL(editorWorkspaceUrl('https://ide.example.com/editor/', '/srv/案例 A', 'system/blockMeshDict'))
  assert.equal(url.searchParams.get('folder'), '/srv/案例 A')
  assert.deepEqual(JSON.parse(url.searchParams.get('payload')), [
    ['openFile', 'vscode-remote://ide.example.com/srv/%E6%A1%88%E4%BE%8B%20A/system/blockMeshDict'],
  ])
  for (const invalid of ['../system/controlDict', '/system/controlDict', 'system/../controlDict', 'system\\blockMeshDict'])
    assert.throws(() => editorWorkspaceUrl('https://ide.example.com/editor/', '/cases/A', invalid))
})

test('only a managed local editor gets a same-origin launch request', async () => {
  const calls = []
  const browser = { location: new URL('http://127.0.0.1:18101'), fetch: (...args) => calls.push(args) }
  const address = 'http://127.0.0.1:18103'
  await prepareLocalEditor({ address }, browser)
  await prepareLocalEditor({ address: 'https://example.org', local_sign_in: true }, browser)
  await prepareLocalEditor({ address, local_sign_in: true }, { ...browser, location: new URL('https://example.org') })
  assert.equal(calls.length, 0)
  await prepareLocalEditor({ address, local_sign_in: true }, browser)
  assert.equal(calls.length, 1)
  assert.equal(calls[0][0], '/editor-18103/ofw-login')
  assert.equal(calls[0][1].method, 'POST')
  assert.equal(calls[0][1].credentials, 'same-origin')
  assert.equal(calls[0][1].body, undefined)
})
