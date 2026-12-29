import { test } from 'node:test'
import assert from 'node:assert/strict'
import { browserServer, mergeBrowserServers, parseBrowserServers, readBrowserServers, updateBrowserServer } from '../src/lib/serverDirectory.js'

test('server bookmarks use HTTPS or a browser-owned loopback address', () => {
  assert.deepEqual(browserServer({ name: ' pserver ', scope: 'public', url: 'https://workbench.example/' }),
    { name: 'pserver', scope: 'public', url: 'https://workbench.example' })
  assert.equal(browserServer({ name: 'LAN SSH', scope: 'lan', url: 'http://127.0.0.1:6543' }).url, 'http://127.0.0.1:6543')
  for (const url of [
    'javascript:alert(0)', 'http://workbench.example', 'https://user@workbench.example',
    'https://workbench.example/?token=test', 'https://workbench.example/editor', 'https://localhost',
  ]) assert.throws(() => browserServer({ name: 'pserver', scope: 'public', url }), /address/)
})

test('an edited bookmark preserves other servers and invalid stored data is skipped', () => {
  const main = { name: 'main', scope: 'public', url: 'https://workbench.example' }
  const other = { name: 'other', scope: 'lan', url: 'https://other.example' }
  let rows = readBrowserServers({ getItem: () => JSON.stringify([main, other, null]) })
  assert.deepEqual(rows, [main, other])
  assert.throws(() => updateBrowserServer(rows, other), /duplicate/)
  rows = updateBrowserServer(rows, { ...main, name: 'New name' }, main.url)
  assert.equal(rows[0].name, 'New name')
  assert.deepEqual(rows[1], other)
})

test('deployed connections use bookmark validation and appear once per origin', () => {
  const local = { name: 'Mac', scope: 'local', url: 'http://127.0.0.1:18080' }
  const remote = { name: 'pserver', scope: 'public', url: 'https://workbench.example' }
  const configured = parseBrowserServers(JSON.stringify([local, remote, { ...remote, url: 'https://workbench.example/?secret=1' }]))
  const renamed = { ...remote, name: 'My remote Workbench' }
  assert.deepEqual(configured, [local, remote])
  assert.deepEqual(mergeBrowserServers(configured, [renamed]), [local, renamed])
  assert.deepEqual(parseBrowserServers('invalid'), [])
})
