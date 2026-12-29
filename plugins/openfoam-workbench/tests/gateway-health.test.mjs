import test from 'node:test'
import assert from 'node:assert/strict'
import { EventEmitter, once } from 'node:events'
import http from 'node:http'
import net from 'node:net'
import { setImmediate as turn } from 'node:timers/promises'
import { freePort, validateConfig } from '../scripts/connection.mjs'
import { createGateway } from '../scripts/gateway.mjs'

function deferred() {
  let resolve, reject
  const promise = new Promise((yes, no) => { resolve = yes; reject = no })
  return { resolve, reject, promise }
}

// Drive production polling without sleeping or sharing a real SSH connection.
async function fixture(t) {
  let tick
  t.mock.method(globalThis, 'setInterval', (fn, ms) => {
    assert.equal(ms, 3000)
    tick = fn
    return null
  })
  const timeouts = new WeakMap()
  t.mock.method(AbortSignal, 'timeout', ms => {
    const { signal } = new AbortController()
    timeouts.set(signal, ms)
    return signal
  })
  const config = validateConfig({ mode: 'ssh', host: 'fixture', gateway_port: await freePort(),
    editor_gateway_port: await freePort(), editor_remote_port: 8680 })
  const children = [], answers = [], requests = [], replies = [], deadlines = []
  let startup = deferred()
  function spawnImpl(command, args) {
    assert.equal(command, 'ssh')
    const child = Object.assign(new EventEmitter(), { exitCode: null, killed: false })
    const servers = args.filter((_, i) => args[i-1] === '-L').map(mapping => {
      const server = http.createServer((_, res) => res.end('online'))
      server.on('upgrade', (_req, socket) => {
        socket.on('error', () => socket.destroy())
        socket.write('HTTP/1.1 101 Switching Protocols\r\nConnection: Upgrade\r\nUpgrade: websocket\r\n\r\n')
      })
      server.listen(Number(mapping.split(':')[1]), '127.0.0.1')
      return server
    })
    child.exit = () => {
      child.exitCode = 1
      for (const server of servers) { server.close(); server.closeAllConnections() }
      child.emit('exit', 1)
    }
    child.kill = () => { child.killed = true; child.exit() }
    children.push(child)
    return child
  }
  async function probe(address, { signal }) {
    const path = new URL(address).pathname
    deadlines.push(timeouts.get(signal))
    requests.push(path)
    const status = await (answers.shift() ?? 200)
    const reply = { ok: status === 200, released: 0, body: { cancel() { reply.released++ } } }
    replies.push(reply)
    if (path === '/') startup.resolve()
    return reply
  }
  const service = await createGateway({ config, secret: 'fixture', spawnImpl, probe })
  t.after(service.close)
  async function ready() {
    await startup.promise
    await turn()
    assert.equal(service.status().state, 'connected')
    startup = deferred()
  }
  await ready()
  return { ready, tick, deadlines, config, service, answers, children, requests, replies }
}

test('one slow SSH health check keeps HTTP and editor connected, success resets the two-strike rule',
  { timeout: 8000 }, async t => {
    const { tick, ready, deadlines, config, service, answers, children, requests, replies } = await fixture(t)
    const editor = net.connect(config.editor_gateway_port, 'localhost')
    t.after(() => { editor.destroy() })
    editor.write('GET / HTTP/1.1\r\nHost: localhost\r\nConnection: Upgrade\r\nUpgrade: websocket\r\n\r\n')
    assert.match(String((await once(editor, 'data'))[0]), /101 Switching Protocols/)
    const closed = once(editor, 'close')
    const web = deferred()
    answers.push(200, web.promise)
    const pending = tick()
    await turn()
    await tick()
    assert.deepEqual(requests, ['/codex-bridge/info', '/', '/codex-bridge/info', '/'])
    assert.deepEqual(deadlines, [500, 500, 1500, 1500])
    web.reject(new DOMException('web delay', 'TimeoutError'))
    await pending
    assert.equal(service.status().state, 'connected')
    assert.equal(children[0].killed, false)
    assert.equal(editor.destroyed, false)
    for (const path of ['/', '/codex-bridge/info']) {
      const res = await fetch(service.origin + path)
      assert.equal(res.status, 200)
      assert.equal(await res.text(), 'online')
    }
    await tick() // health recovered
    answers.push(503)
    await tick()
    assert.equal(children[0].killed, false)
    assert.equal(children.length, 1)
    assert.equal(editor.destroyed, false)
    answers.push(200, 503)
    await tick()
    assert.equal(children[0].killed, true)
    await closed
    await ready()
    assert.ok(replies.every(r => r.released === 1))
  })

test('fresh API data protects a slow SSH transfer but shell traffic cannot hide an outage', async t => {
  const { service, children, tick, ready, answers } = await fixture(t)
  async function slow(path) {
    const request = deferred()
    answers.push(request.promise)
    const pending = tick()
    const r = await fetch(service.origin + path)
    assert.equal(await r.text(), 'online')
    request.reject(new DOMException('busy', 'TimeoutError'))
    await pending
  }
  await slow('/api/results/static/plate.vtu')
  await slow('/api/results/static/plate.vtu')
  await slow('/')
  assert.equal(children[0].killed, false)
  await slow('/')
  assert.equal(children[0].killed, true)
  await ready()
})

for (const staleStatus of [200, 503]) test(`SSH exit immediately invalidates an in-flight probe and a late ${staleStatus} cannot affect a replacement`,
  { timeout: 8000 }, async t => {
    const { tick, service, ready, answers, children, requests, replies } = await fixture(t)
    const old = deferred()
    answers.push(old.promise)
    const pending = tick()
    children[0].exit()
    assert.equal(service.status().state, 'reconnecting')
    const interrupted = await fetch(service.origin + '/api/results/static/example.vtp')
    assert.equal(interrupted.status, 503)
    assert.equal(interrupted.headers.get('x-ofw-reconnecting'), '1')
    assert.equal((await (await fetch(service.origin + '/_ofw/status')).json()).state, 'reconnecting')
    assert.equal(children[0].killed, false)
    await tick()
    await ready()
    assert.equal(children.length, 2)
    answers.push(503)
    await tick()
    const count = requests.length
    old.resolve(staleStatus)
    await pending
    assert.equal(requests.length, count)
    assert.equal(service.status().state, 'connected')
    assert.equal(children[1].killed, false)
    answers.push(503)
    await tick()
    assert.equal(children[1].killed, true)
    assert.ok(replies.every(r => r.released === 1))
  })
