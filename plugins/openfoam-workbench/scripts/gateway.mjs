import { checkRoute, openWsl } from './wsl.mjs'
import http from 'node:http'
import net from 'node:net'
import { spawn } from 'node:child_process'
import { createHmac, timingSafeEqual } from 'node:crypto'
import { freePort, loadJSON, sshArgs, sshFailure } from './connection.mjs'

const pause = ms => new Promise(resolve => setTimeout(resolve, ms))

export function ownerProof(secret, nonce) {
  return createHmac('sha256', secret).update(nonce).digest('hex')
}

export async function createGateway({ home, config, secret, spawnImpl = spawn, probe = fetch, interval = 3000 }) {
  const wsl = config.mode === 'wsl'
  if ((!wsl && config.mode !== 'ssh') || !config.gateway_port) throw new Error('Gateway configuration is incomplete')
  // Keep the Windows-facing listener stable. WSL streams need no inner TCP ports.
  const upgrades = new Set()
  const trackUpgrade = (socket, target) => {
    const close = () => { upgrades.delete(close); socket.destroy(); target.destroy() }
    upgrades.add(close)
    for (const stream of [socket, target]) {
      stream.once('error', close)
      stream.once('close', close)
    }
  }
  let tunnel = null, ports = null, timer = null, stopped = false, connecting = false
  let state = 'reconnecting', reason = null, failures = 0
  const origin = `http://127.0.0.1:${config.gateway_port}`
  const clearTunnel = () => {
    for (const close of upgrades) close()
    const child = tunnel
    ports?.close?.()
    tunnel = null; ports = null
    if (child && child.exitCode === null && !child.killed) child.kill('SIGTERM')
  }
  // Probe both forwards on the same SSH generation. Only response headers
  // matter here; release each body even on a non-2xx response or a stale reply.
  const sshHealthy = async (child, route, timeout) => {
    for (const [port, path] of [[route.api, '/codex-bridge/info'], [route.web, '/']]) {
      if (stopped || tunnel !== child) return false
      const response = await probe(`http://127.0.0.1:${port}${path}`, { signal: AbortSignal.timeout(timeout) })
      await response.body?.cancel()
      if (!response.ok) return false
    }
    return !stopped && tunnel === child
  }
  const reconnect = async () => {
    if (stopped || connecting || ports) return
    connecting = true; state = 'reconnecting'
    try {
      if (wsl) {
        const candidate = await openWsl(config, probe, spawnImpl, undefined, true)
        if (stopped) { candidate.close(); return }
        ports = candidate; failures = 0; reason = null; state = 'connected'
        return
      }
      const api = await freePort(), web = await freePort(), editor = config.editor_remote_port ? await freePort() : null
      const child = spawnImpl('ssh', [...sshArgs(config), '-o', 'ExitOnForwardFailure=yes', '-N',
        '-L', `127.0.0.1:${api}:127.0.0.1:${config.backend_port}`,
        '-L', `127.0.0.1:${web}:127.0.0.1:${config.frontend_port}`,
        ...(editor ? ['-L', `127.0.0.1:${editor}:127.0.0.1:${config.editor_remote_port}`] : []), config.host],
      { stdio: ['ignore', 'ignore', 'pipe'], windowsHide: true })
      tunnel = child
      let stderr = '', launchError = null
      child.stderr?.on('data', value => { stderr = (stderr + value).slice(-4000) })
      child.on('error', () => { launchError = 'ssh_missing' })
      child.on('exit', () => {
        if (tunnel !== child) return
        tunnel = null; clearTunnel()
        state = 'reconnecting'; reason = launchError || sshFailure(stderr).code
      })
      const candidate = { api, web, editor, checking: false, misses: 0 }
      let healthy = false
      for (let i = 0; i < 40 && !stopped; i++) {
        if (launchError || tunnel !== child || child.exitCode !== null) break
        try {
          if (await sshHealthy(child, candidate, 500)) { healthy = true; break }
        } catch {}
        await pause(200)
      }
      if (stopped) { clearTunnel(); return }
      if (!healthy || tunnel !== child) throw new Error(launchError || (tunnel !== child || child.exitCode !== null ? sshFailure(stderr).code : 'service_unavailable'))
      ports = candidate; failures = 0; reason = null; state = 'connected'
    } catch (error) {
      reason = error.message; state = reason === 'ssh_authentication' || reason === 'ssh_host_identity' ? 'authorization_required' : 'offline'
      clearTunnel(); failures++
    } finally { connecting = false }
  }
  function forward(route, role, req, res) {
    const port = route[role]
    // A custom createConnection pins each request to the captured route. An
    // Agent (even agent:false) would instead connect to the numeric port.
    const headers = { ...req.headers }
    if (role !== 'editor') headers.host = '127.0.0.1:' + port
    if (route.open) {
      headers.connection = 'close'
      delete headers['proxy-connection']
      delete headers['keep-alive']
    }
    const upstream = http.request({
      host: '127.0.0.1', port, path: req.url, method: req.method,
      headers,
      ...(route.open ? { createConnection: (_, done) => {
        try { return route.open(role) } catch (error) { done(error) }
      } } : {}),
    }, response => {
      response.on('error', () => res.destroy())
      const responseHeaders = { ...response.headers }
      delete responseHeaders.connection
      delete responseHeaders['keep-alive']
      res.writeHead(response.statusCode, responseHeaders)
      // A slow SSH link can still be transferring native results. Only fresh
      // API progress on this generation counts, never the static shell.
      if (!wsl && response.statusCode >= 200 && response.statusCode < 300 &&
          (role === 'api' || (role === 'web' && req.url.startsWith('/api/')))) {
        response.on('data', () => { route.progress = true })
      }
      response.pipe(res)
    })
    upstream.on('error', () => {
      if (res.headersSent) { res.destroy(); return }
      res.writeHead(503, { 'retry-after': '3', 'x-ofw-reconnecting': '1' }).end()
    })
    res.on('close', () => { if (!res.writableFinished) upstream.destroy() })
    req.pipe(upstream)
  }
  function upgrade(role, req, socket, head) {
    if (!ports?.[role] || ports.closed) { socket.destroy(); return }
    let target
    try { target = ports.open ? ports.open(role) : net.connect(ports[role], '127.0.0.1') }
    catch { socket.destroy(); return }
    trackUpgrade(socket, target)
    const headers = req.rawHeaders.filter((_, i) => i % 2 === 0).map((key, i) => key + ': ' + req.rawHeaders[2 * i + 1])
    target.write(req.method + ' ' + req.url + ' HTTP/1.1\r\n' + headers.join('\r\n') + '\r\n\r\n')
    if (head.length) target.write(head)
    socket.pipe(target).pipe(socket)
  }
  const server = http.createServer((req, res) => {
    const url = new URL(req.url, origin)
    if (url.pathname === '/_ofw/owner') {
      const nonce = url.searchParams.get('nonce') || ''
      if (!/^[a-f0-9]{32}$/.test(nonce)) { res.writeHead(400).end(); return }
      res.writeHead(200, { 'content-type': 'text/plain', 'cache-control': 'no-store' }).end(ownerProof(secret, nonce)); return
    }
    if (url.pathname === '/_ofw/stop' && req.method === 'POST') {
      const nonce = url.searchParams.get('nonce') || ''
      const expected = ownerProof(secret, `stop:${nonce}`)
      const proof = req.headers['x-ofw-proof'] || ''
      if (!/^[a-f0-9]{32}$/.test(nonce) || typeof proof !== 'string' || proof.length !== expected.length ||
          !timingSafeEqual(Buffer.from(proof), Buffer.from(expected))) { res.writeHead(403).end(); return }
      res.writeHead(200).end(); setImmediate(() => { void gateway.close() }); return
    }
    if (url.pathname === '/_ofw/status') {
      res.writeHead(200, { 'content-type': 'application/json', 'cache-control': 'no-store' })
        .end(JSON.stringify({ state, reason, origin, transport: ports?.transport })); return
    }
    if (url.pathname === '/_ofw/editor') {
      res.writeHead(200, { 'content-type': 'application/json', 'cache-control': 'no-store' })
        .end(JSON.stringify({ status: config.editor_gateway_port ? 'configured' : 'not_configured',
          origin: config.editor_gateway_port ? `http://localhost:${config.editor_gateway_port}` : null })); return
    }
    if (!ports || ports.closed) {
      res.writeHead(503, { 'content-type': 'text/html; charset=utf-8', 'cache-control': 'no-store', 'retry-after': '3', 'x-ofw-reconnecting': '1' })
        .end('<!doctype html><title>Workbench reconnecting</title><p>Workbench connection is unavailable. This page will retry.</p><script>setTimeout(()=>location.reload(),3000)</script>')
      return
    }
    forward(ports, url.pathname.startsWith('/codex-bridge/') ? 'api' : 'web', req, res)
  })
  server.on('upgrade', (req, socket, head) => upgrade('web', req, socket, head))
  await new Promise((resolve, reject) => { server.once('error', reject); server.listen(config.gateway_port, '127.0.0.1', resolve) })
  let editorServer = null
  if (config.editor_gateway_port && config.editor_remote_port) {
    const editorOrigin = `http://localhost:${config.editor_gateway_port}`
    editorServer = http.createServer((req, res) => {
      const url = new URL(req.url, editorOrigin)
      if (url.pathname === '/_ofw/owner') {
        const nonce = url.searchParams.get('nonce') || ''
        if (!/^[a-f0-9]{32}$/.test(nonce)) { res.writeHead(400).end(); return }
        res.writeHead(200, { 'content-type': 'text/plain', 'cache-control': 'no-store' }).end(ownerProof(secret, nonce)); return
      }
      if (!ports?.editor || ports.closed) { res.writeHead(503, { 'retry-after': '3' }).end('Editor tunnel is reconnecting'); return }
      forward(ports, 'editor', req, res)
    })
    editorServer.on('upgrade', (req, socket, head) => upgrade('editor', req, socket, head))
    try {
      await new Promise((resolve, reject) => { editorServer.once('error', reject); editorServer.listen(config.editor_gateway_port, 'localhost', resolve) })
    } catch (error) {
      await new Promise(resolve => server.close(resolve))
      throw error
    }
  }
  void reconnect()
  timer = setInterval(async () => {
    if (stopped) return
    if (ports && wsl) {
      const current = ports
      if (current.checking) return
      current.checking = true
      try {
        await checkRoute(current, probe)
        current.misses = 0
      } catch (error) {
        if (stopped || current !== ports) return
        const identityFailure = ['wsl_wrong_service', 'wsl_workspace_mismatch'].includes(error.message)
        if (!current.closed && !identityFailure && !current.misses) { current.misses = 1; return }
        reason = error.message?.startsWith('wsl_') ? error.message : 'wsl_unavailable'
        state = 'offline'; clearTunnel(); failures++
      } finally { current.checking = false }
    } else if (ports) {
      const current = ports
      if (current.checking) return
      current.checking = true
      let healthy = false
      try { healthy = await sshHealthy(tunnel, current, 1500) }
      catch (error) {
        // A timeout with live API bytes is congestion. A refused connection,
        // explicit failure or two silent checks still trigger recovery.
        healthy = error?.name === 'TimeoutError' && current.progress
      } finally { current.checking = false; current.progress = false }
      if (stopped || current !== ports) return
      if (healthy) current.misses = 0
      else if (++current.misses >= 2) {
        reason = 'service_unavailable'; state = 'offline'; clearTunnel(); failures++
      }
    }
    if (!ports && failures && Date.now() - lastRetry < Math.min(30000, 1000 * 2 ** Math.min(failures, 5))) return
    if (!ports || ports.closed) { lastRetry = Date.now(); void reconnect() }
  }, interval)
  let lastRetry = 0
  const gateway = { origin, status: () => ({ state, reason }), close: async () => {
    stopped = true; clearInterval(timer); clearTunnel()
    await Promise.all([server, editorServer].filter(Boolean).map(s => new Promise(resolve => {
      s.close(resolve)
      s.closeAllConnections()
    })))
  } }
  return gateway
}

if (process.argv[1] && /(?:^|[/\\])gateway\.(?:mjs|cjs)$/.test(process.argv[1])) {
  const home = process.argv[2]
  Promise.all([loadJSON('client.json', home), loadJSON('gateway.json', home)]).then(async ([config, control]) => {
    if (!config || !control || control.gateway_port !== config.gateway_port) throw Error('Gateway configuration mismatch')
    await createGateway({ home, config, secret: control.secret })
  }).catch(() => { process.exitCode = 1 })
}
