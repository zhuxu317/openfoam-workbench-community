import test from 'node:test'
import assert from 'node:assert/strict'
import { once, EventEmitter } from 'node:events'
import { spawn } from 'node:child_process'
import { PassThrough } from 'node:stream'
import net from 'node:net'
import http from 'node:http'
import { validateConfig, connectionTarget } from '../scripts/connection.mjs'
import { openWsl, checkRoute, wslPython } from '../scripts/wsl.mjs'

const config = validateConfig({ mode: 'wsl', host: 'Ubuntu-22.04', backend_port: 18881, frontend_port: 18882 })
test('WSL is a named local profile and cannot reinterpret SSH or shell arguments', () => {
  for (const host of ['', '-d', 'a;b', 'a b', 'a\nb']) assert.throws(() => validateConfig({ mode: 'wsl', host }))
  for (const args of [{ network_scope: 'public' }, { port: 22 }, { browser_url: 'https://other.invalid' }])
    assert.throws(() => validateConfig({ ...config, ...args }))
  assert.equal(config.network_scope, 'local')
  assert.notDeepEqual(connectionTarget(config), connectionTarget({ ...config, host: 'another' }))
  assert.deepEqual(wslPython(config.host, 'pass', 123), ['--distribution', 'Ubuntu-22.04', '--exec', '/usr/bin/python3', '-I', '-c', 'pass', '123'])
})

const ok = () => Response.json({ protocol: 2, workspace_id: 'chosen' })
test('WSL checks both paths and refuses an unrelated local server', async () => {
  const calls = []
  const ports = await openWsl(config, async url => { calls.push(url); return ok() }, null, async () => ({ stdout: 'chosen\n' }))
  assert.equal(ports.transport, 'localhost')
  assert.ok(calls.includes('http://127.0.0.1:18882/api/codex-bridge/info'))
  await assert.rejects(checkRoute(ports, async url => url.includes('/api/') ?
    Response.json({ workspace_id: 'other', protocol: 2 }) : ok()), /mismatch/)
  await assert.rejects(checkRoute(ports, async url => url.includes('/api/') ?
    new Response('', { status: 500 }) : ok()), /unavailable/)
  ports.close()
})

// Run the very same isolated Python transport against ephemeral loopback
// fixtures. No WSL installation, gateway, solver or real workspace is used.
function localPython(calls) {
  return (program, args, options) => {
    assert.equal(program, 'wsl.exe')
    assert.deepEqual(args.slice(0, 6), ['--distribution', config.host, '--exec', '/usr/bin/python3', '-I', '-c'])
    assert.equal(options.windowsHide, true)
    const child = process.platform === 'win32'
      ? spawn('py', ['-3', ...args.slice(4)], options)
      : spawn('python3', args.slice(4), options)
    calls.push({ child, ports: args.slice(7).map(Number) })
    return child
  }
}

async function serve(t, server) {
  const clients = new Set()
  server.on('connection', socket => {
    clients.add(socket)
    socket.on('error', () => {})
    socket.on('close', () => clients.delete(socket))
  })
  server.listen(0, '127.0.0.1')
  await once(server, 'listening')
  t.after(() => {
    server.close()
    for (const client of clients) client.destroy()
  })
  return server.address().port
}

function fixture(workspace = 'chosen') {
  return http.createServer((req, res) => {
    if (req.url === '/') { res.end(); return }
    res.setHeader('content-type', 'application/json')
    res.end(JSON.stringify({ protocol: 2, workspace_id: workspace }))
  })
}

test('one WSL pipe transports concurrent API, web and editor bytes, isolates disconnects and closes all streams',
  { timeout: 15_000 }, async t => {
    const calls = []
    const web = fixture()
    web.on('upgrade', (_req, socket, head) => {
      socket.write('HTTP/1.1 101 Switching Protocols\r\nConnection: Upgrade\r\nUpgrade: websocket\r\n\r\n')
      socket.write(head)
      socket.pipe(socket)
    })
    const profile = { ...config,
      backend_port: await serve(t, fixture()),
      frontend_port: await serve(t, web),
      editor_remote_port: await serve(t, net.createServer({ allowHalfOpen: true }, socket => socket.pipe(socket))),
    }
    // The Linux side uses its loopback targets. Neither the Node probe nor
    // the API/web/editor connectors may create any extra TCP hop.
    t.mock.method(net.Server.prototype, 'listen', () => assert.fail('unexpected Windows listener'))
    t.mock.method(net.Socket.prototype, 'connect', () => assert.fail('unexpected Windows connection'))
    const route = await openWsl(profile, assert.fail, localPython(calls), assert.fail, true)
    assert.deepEqual([route.api, route.web, route.editor], [profile.backend_port, profile.frontend_port, profile.editor_remote_port])
    assert.throws(() => route.open('other'), /wsl_unavailable/)
    t.after(route.close)
    assert.equal(route.transport, 'wsl')
    assert.equal(route.workspace, 'chosen')
    assert.deepEqual(calls.map(c => c.ports), [[profile.backend_port, profile.frontend_port, profile.editor_remote_port]])
    const ws = route.open('web')
    const reply = []
    ws.on('data', data => reply.push(data))
    ws.write('GET /ws HTTP/1.1\r\nHost: localhost\r\nConnection: Upgrade\r\nUpgrade: websocket\r\n\r\n')
    await once(ws, 'data')
    assert.match(Buffer.concat(reply).toString(), /^HTTP\/1.1 101/)
    reply.length = 0
    const binary = Buffer.from([0x82, 0x03, 0x00, 0xff, 0x0a])
    ws.write(binary)
    while (Buffer.concat(reply).length < binary.length) await once(ws, 'data')
    assert.deepEqual(Buffer.concat(reply), binary)

    const echo = async id => {
      const sock = route.open('editor')
      const data = Buffer.alloc(512 * 1024 + id, Buffer.from([0, 0xff, id, 0x0a]))
      sock.end(data)
      const received = []
      for await (const chunk of sock) received.push(chunk)
      assert.ok(Buffer.concat(received).equals(data))
    }
    const slow = route.open('editor')
    slow.on('error', () => {})
    assert.equal(slow.write(Buffer.alloc(2 * 1024 * 1024)), false) // no reader; other streams must progress
    const abandoned = route.open('editor')
    abandoned.write('cancelled')
    abandoned.destroy()
    await Promise.all([checkRoute(route, fetch), ...Array.from({ length: 5 }, (_, i) => echo(i))])
    assert.ok(slow.readableLength <= 5 * 32768)
    slow.destroy()
    assert.equal(calls.length, 1)
    const closed = Promise.all([once(ws, 'close'), once(calls[0].child, 'exit')])
    route.close()
    route.close()
    await closed
    assert.ok(route.closed)
    assert.throws(() => route.open('api'), /wsl_unavailable/)
    await assert.rejects(checkRoute(route, fetch), /wsl_unavailable/)
  })

test('WSL fallback remains pinned to the original workspace and validates both forwarded paths',
  { timeout: 15_000 }, async t => {
    const calls = []
    const profile = { ...config, backend_port: await serve(t, fixture()), frontend_port: await serve(t, fixture('unexpected')) }
    const spawnImpl = localPython(calls)
    await assert.rejects(openWsl(profile, fetch, spawnImpl, assert.fail, true), /wsl_workspace_mismatch/)
    await assert.rejects(openWsl(profile, async () => { throw Error('direct unavailable') }, spawnImpl,
      async () => ({ stdout: 'different' })), /wsl_workspace_mismatch/)
    assert.equal(calls.length, 2)
    assert.ok(calls.every(({ child }) => child.killed || child.exitCode != null))
  })

test('WSL rejects malformed or misrouted handshakes and kills the helper', async () => {
  for (const size of [0, 0xffffffff]) {
    const child = Object.assign(new EventEmitter(), { stdin: new PassThrough(), stdout: new PassThrough(),
      kill() { this.killed = true } })
    const body = Buffer.from(JSON.stringify({ ports: [config.frontend_port, config.backend_port], workspace: 'chosen' }))
    const frame = Buffer.alloc(9)
    frame.write('H')
    frame.writeUInt32BE(size || body.length, 5)
    const opening = openWsl(config, assert.fail, () => child, assert.fail, true)
    for (const byte of Buffer.concat([frame, body])) child.stdout.write(Buffer.from([byte]))
    await assert.rejects(opening, size ? /wsl_unavailable/ : /wsl_workspace_mismatch/)
    assert.ok(child.killed)
  }
})

test('WSL releases all channels if the relay exits unexpectedly', { timeout: 8000 }, async t => {
  const calls = []
  const profile = { ...config, backend_port: await serve(t, fixture()), frontend_port: await serve(t, fixture()) }
  const route = await openWsl(profile, assert.fail, localPython(calls), assert.fail, true)
  t.after(route.close)
  assert.throws(() => route.open('editor'), /wsl_unavailable/)
  const client = route.open('api')
  const closed = once(client, 'close')
  const { child } = calls[0]
  child.kill()
  await closed
  assert.ok(route.closed)
  assert.ok(child.stdin.destroyed && child.stdout.destroyed)
  await assert.rejects(checkRoute(route, assert.fail), /wsl_unavailable/)
})

test('a burst of HTTP probes and cancellations never falls back to a Windows listener or socket',
  { timeout: 6000 }, async t => {
    t.mock.method(net.Server.prototype, 'listen', () => assert.fail('opened a listener'))
    t.mock.method(net.Socket.prototype, 'connect', () => assert.fail('opened an outbound connection'))
    const child = Object.assign(new EventEmitter(), { stdin: new PassThrough(), stdout: new PassThrough(),
      kill() { this.killed = true } })
    function frame(op, key, data = Buffer.alloc(0)) {
      const head = Buffer.alloc(9)
      head.write(op)
      head.writeUInt32BE(key, 1)
      head.writeUInt32BE(data.length, 5)
      return Buffer.concat([head, data])
    }
    const opening = openWsl(config, assert.fail, () => child, assert.fail, true)
    const response = JSON.stringify({ workspace_id: 'chosen', protocol: 2 })
    let probes = 0, silent = false
    child.stdin.on('data', msg => {
      if (msg[0] !== 68 || silent) return
      const key = msg.readUInt32BE(1)
      const request = msg.toString('ascii', 9)
      const body = request.startsWith('HEAD') ? '' : response
      const raw = Buffer.from(`HTTP/1.1 200 OK\r\nConnection: close\r\nContent-Length: ${body.length}\r\n\r\n${body}`)
      probes++
      setImmediate(() => child.stdout.write(Buffer.concat([frame('A', key), frame('D', key, raw), frame('F', key)])))
    })
    child.stdout.write(frame('H', 0, Buffer.from(JSON.stringify({
      ports: [config.backend_port, config.frontend_port], workspace: 'chosen',
    }))))
    const route = await opening
    t.after(route.close)
    for (let i = 0; i < 80; i++) await checkRoute(route, assert.fail)
    assert.equal(probes, 3 * 81)
    silent = true
    const connections = Array.from({ length: 32 }, () => route.open('web'))
    assert.throws(() => route.open('web'), /wsl_unavailable/)
    silent = false
    await checkRoute(route, assert.fail)
    assert.equal(probes, 3 * 82)
    silent = true
    const written = new Promise(resolve => connections[0].write(Buffer.alloc(500000), resolve))
    for (const socket of connections) socket.destroy()
    assert.match((await written).message, /wsl_closed/)
    silent = false
    await checkRoute(route, assert.fail)
    assert.equal(probes, 3 * 83)
  })
