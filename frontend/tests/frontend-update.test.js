import test from 'node:test'
import assert from 'node:assert/strict'
import { frontendBuildIdentity, updatedFrontendUrl, monitorFrontendBuild } from '../src/lib/frontendUpdate.js'

test('frontend build identity uses the loaded module and rejects dev or external sources', () => {
  assert.equal(frontendBuildIdentity('./assets/index-A_1.js', 'http://localhost:8771/workbench/'), '/workbench/assets/index-A_1.js')
  assert.equal(frontendBuildIdentity('/src/main.js', 'http://localhost:8771/'), '')
  assert.equal(frontendBuildIdentity('https://other.invalid/assets/index-A.js', 'http://localhost:8771/'), '')
})

test('opening an updated Project retains its Case and removes old interaction ownership', () => {
  const url = new URL(updatedFrontendUrl('http://localhost:8771/?workspace=firefoam#workbench-session=old', { project: true, casePath: '/cases/heat block' }))
  assert.equal(url.searchParams.get('project_case'), '/cases/heat block')
  assert.equal(url.searchParams.has('workspace'), false)
  assert.equal(url.hash, '')
  const workspace = new URL(updatedFrontendUrl('http://localhost:8771/?workspace=firefoam&case_path=%2Fcases%2Fa#cell=Mesh&nav=old&from=owner'))
  assert.equal(workspace.searchParams.get('case_path'), '/cases/a')
  assert.equal(workspace.hash, '#cell=Mesh')
})

test('update monitoring detects a changed asset without reloading or mutating drafts', async () => {
  const listeners = new Map(), changes = [], calls = []
  const host = { location: { href: 'http://localhost:8771/?project_case=a#old' },
    document: { visibilityState: 'visible', querySelector: () => ({ getAttribute: () => '/assets/index-old.js' }),
      addEventListener: (key, fn) => listeners.set(key, fn), removeEventListener: key => listeners.delete(key) },
    addEventListener: (key, fn) => listeners.set(key, fn), removeEventListener: key => listeners.delete(key),
    setInterval: () => 7, clearInterval: id => assert.equal(id, 7) }
  let source = '/assets/index-new.js'
  const monitor = monitorFrontendBuild({ host, fetchIndex: async (...args) => {
    calls.push(args); return { ok: true, text: async () => source }
  }, readModule: html => html, onChange: value => changes.push(value) })
  await new Promise(resolve => setImmediate(resolve))
  assert.deepEqual(changes, ['/assets/index-new.js'])
  assert.equal(calls[0][0], 'http://localhost:8771/')
  assert.equal(calls[0][1].cache, 'no-store')
  source = '/assets/index-old.js'; await monitor.check()
  assert.equal(changes.at(-1), '')
  monitor.dispose(); assert.equal(listeners.size, 0)
})

test('an unavailable or cancelled update check keeps the current tab usable', async () => {
  let resolveFetch
  const host = { location:{href:'http://localhost/'}, document:{visibilityState:'visible',
    querySelector:()=>({getAttribute:()=>'/assets/index-old.js'}),addEventListener(){},removeEventListener(){}},
    addEventListener(){},removeEventListener(){},setInterval(){return 1},clearInterval(){} }
  const changes=[]
  const monitor=monitorFrontendBuild({host,fetchIndex:()=>new Promise(resolve=>{resolveFetch=resolve}),readModule:()=>'/assets/index-new.js',onChange:value=>changes.push(value)})
  monitor.dispose();resolveFetch({ok:true,text:async()=>''})
  await new Promise(resolve=>setImmediate(resolve))
  assert.deepEqual(changes,[])
})
