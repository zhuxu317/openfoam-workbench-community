import { spawn } from 'node:child_process'
import { readFile, writeFile, mkdir, rename, chmod, access, lstat } from 'node:fs/promises'
import { homedir, platform, arch } from 'node:os'
import path from 'node:path'
import net from 'node:net'
import { randomUUID, randomBytes, createHmac, timingSafeEqual, generateKeyPairSync, createPrivateKey, sign } from 'node:crypto'

export const clientHome = () => process.env.OFW_CLIENT_HOME || path.join(homedir(), '.openfoam-workbench')
export class BridgeError extends Error {
  constructor(code, message, status) { super(message); this.code = code; this.status = status }
}
export function validateBrowserUrl(value, editor = false) {
  if (value == null || !String(value).trim()) return null
  let url
  try { url = new URL(value) } catch {
    throw new BridgeError('invalid_browser_url', 'Use a complete HTTPS URL.', 422)
  }
  if (url.protocol !== 'https:' || url.username || url.password || url.search || url.hash
      || (!editor && url.pathname !== '/'))
    throw new BridgeError('invalid_browser_url', 'Use an HTTPS Workbench origin or editor URL without credentials, a query or a fragment.', 422)
  return editor ? url.href : url.origin
}

export function connectionTarget(config) {
  if (!config) return null
  const { mode, host, port, ssh_config, backend_port, frontend_port, install_path } = validateConfig(config)
  return { mode, host, port, ssh_config, backend_port, frontend_port, install_path }
}

export function validateConfig(value) {
  if (!['local', 'ssh', 'wsl'].includes(value.mode)) throw new BridgeError('invalid_setup', 'Choose local, wsl or ssh.')
  const c = { version: 4, mode: value.mode, backend_port: value.backend_port ?? 8000, frontend_port: value.frontend_port ?? 5173 }
  if (value.network_scope != null) {
    if (!['local', 'lan', 'public'].includes(value.network_scope)
        || value.mode === 'ssh' && value.network_scope === 'local')
      throw new BridgeError('invalid_network_scope', 'Choose the network used by the browser.', 422)
    c.network_scope = value.network_scope
  }
  if (Object.hasOwn(value, 'browser_url')) c.browser_url = validateBrowserUrl(value.browser_url)
  if (Object.hasOwn(value, 'editor_url')) c.editor_url = validateBrowserUrl(value.editor_url, true)
  if (value.gateway_port != null) c.gateway_port = value.gateway_port
  if (value.editor_remote_port != null) c.editor_remote_port = value.editor_remote_port
  if (value.editor_gateway_port != null) c.editor_gateway_port = value.editor_gateway_port
  if (value.open_editor != null) c.open_editor = Boolean(value.open_editor)
  for (const p of [c.backend_port, c.frontend_port, value.port ?? 22, ...(c.gateway_port ? [c.gateway_port] : []),
    ...(c.editor_remote_port ? [c.editor_remote_port] : []), ...(c.editor_gateway_port ? [c.editor_gateway_port] : [])]) {
    if (!Number.isInteger(p) || p < 1 || p > 65535) throw new BridgeError('invalid_port', 'Port must be between 1 and 65535.')
  }
  if (value.mode === 'wsl') {
    if (typeof value.host !== 'string' || !/^[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}$/.test(value.host))
      throw new BridgeError('invalid_distribution', 'Choose the exact installed WSL distribution name.')
    if (value.network_scope && value.network_scope !== 'local' || c.browser_url || c.editor_url || value.port || value.ssh_config)
      throw new BridgeError('invalid_network_scope', 'WSL uses only the local gateway.', 422)
    Object.assign(c, { host: value.host, network_scope: 'local' })
  }
  if (value.mode === 'ssh') {
    if (typeof value.host !== 'string' || !/^[A-Za-z0-9_][A-Za-z0-9_.@-]{0,250}$/.test(value.host)) throw new BridgeError('invalid_host', 'Use an SSH Host alias or user@hostname; no shell syntax.')
    Object.assign(c, { host: value.host, port: value.port ?? null })
    if (value.ssh_config) {
      if (!path.isAbsolute(value.ssh_config) || value.ssh_config.includes('\n')) throw new BridgeError('invalid_ssh_config', 'Use an absolute path to a local OpenSSH config file.')
      c.ssh_config = value.ssh_config
    }
  }
  if (value.install_path) {
    if (!/^\/[A-Za-z0-9_./ -]+$/.test(value.install_path) || value.install_path.split('/').includes('..')) throw new BridgeError('invalid_path', 'Use an absolute installation directory without traversal.')
    c.install_path = value.install_path
  }
  return c
}
export async function saveJSON(name, value, home = clientHome()) {
  await mkdir(home, { recursive: true, mode: 0o700 })
  await chmod(home, 0o700)
  const file = path.join(home, name), temporary = `${file}.${randomUUID()}.tmp`
  await writeFile(temporary, JSON.stringify(value, null, 2) + '\n', { mode: 0o600, flag: 'wx' })
  await rename(temporary, file)
}
export async function loadJSON(name, home = clientHome()) {
  try {
    const file = path.join(home, name)
    if (['credentials.json', 'device-key.json', 'gateway.json'].includes(name)) {
      const entry = await lstat(file)
      if (!entry.isFile() || (platform() !== 'win32' && (entry.mode & 0o077)))
        throw new BridgeError('insecure_credentials', `Use a regular ${name} file with mode 0600 before connecting.`)
    }
    return JSON.parse(await readFile(file, 'utf8'))
  }
  catch (e) {
    if (e.code === 'ENOENT') return null
    if (e instanceof BridgeError) throw e
    throw new BridgeError('config_invalid', `Cannot read ${name}; inspect the local configuration without sharing credentials.`)
  }
}
function newDeviceKey() {
  const { privateKey, publicKey } = generateKeyPairSync('ed25519')
  return { private_key: privateKey.export({ format: 'der', type: 'pkcs8' }).toString('base64'),
    public_key: publicKey.export({ format: 'der', type: 'spki' }).subarray(-32).toString('base64') }
}
export function sshFailure(stderr) {
  if (/Permission denied|authentication failed/i.test(stderr)) return new BridgeError('ssh_authentication', 'SSH authentication failed. Configure your key/agent outside chat, then retry; passwords are never collected.')
  if (/host key verification failed|REMOTE HOST IDENTIFICATION/i.test(stderr)) return new BridgeError('ssh_host_identity', 'Verify this host using normal SSH before retrying. Host identity checking is never disabled.')
  if (/resolve hostname/i.test(stderr)) return new BridgeError('ssh_host_unknown', 'SSH alias or hostname could not be resolved. Check ~/.ssh/config.')
  if (/Address already in use|cannot listen/i.test(stderr)) return new BridgeError('port_in_use', 'Local tunnel port is occupied; the connector will retry without changing the browser URL.')
  return new BridgeError('ssh_unavailable', 'SSH could not connect. Check the host, port, VPN and SSH service using your terminal.')
}
export function sshArgs(config) {
  return [...(config.ssh_config ? ['-F', config.ssh_config] : []), '-o', 'BatchMode=yes', '-o', 'StrictHostKeyChecking=yes', '-o', 'ConnectTimeout=8', '-o', 'ServerAliveInterval=15', '-o', 'ServerAliveCountMax=3', ...(config.port ? ['-p', String(config.port)] : [])]
}
export async function freePort() {
  const server = net.createServer()
  await new Promise((resolve, reject) => { server.once('error', reject); server.listen(0, '127.0.0.1', resolve) })
  const port = server.address().port
  await new Promise(resolve => server.close(resolve))
  return port
}
export class WorkspaceClient {
  constructor({ home = clientHome(), fetchImpl = fetch, spawnImpl = spawn } = {}) {
    this.home = home; this.fetch = fetchImpl; this.spawn = spawnImpl; this.session = null; this.address = null
  }
  async config(profile) {
    const config = await loadJSON('client.json', this.home)
    if (!config) return null
    if (profile === undefined) profile = await loadJSON('server.json', this.home)
    return profile ? { ...config, ...profile.browser } : config
  }
  async close() {
    if (this.connecting) await this.connecting.catch(() => {})
    this.session = null; this.address = null
  }
  async connect() {
    if (!this.connecting) this.connecting = this.connectOnce().finally(() => { this.connecting = null })
    return this.connecting
  }
  async connectOnce() {
    const c = await this.config()
    if (!c) throw new BridgeError('setup_required', 'Run workbench_setup. No connection is configured.')
    if (c.mode === 'local') return this.address = { api: `http://127.0.0.1:${c.backend_port}`, web: c.browser_url || `http://127.0.0.1:${c.frontend_port}` }
    if (!c.gateway_port) throw new BridgeError('config_invalid', 'Run setup connect once to reserve a stable local URL.')
    const control = await loadJSON('gateway.json', this.home)
    if (!control || control.gateway_port !== c.gateway_port || !control.secret) throw new BridgeError('config_invalid', 'Local gateway ownership record is missing; do not connect to an unknown service.')
    const origin = `http://127.0.0.1:${c.gateway_port}`
    const owner = async () => {
      const nonce = randomBytes(16).toString('hex')
      const response = await this.fetch(`${origin}/_ofw/owner?nonce=${nonce}`, { signal: AbortSignal.timeout(1000) })
      const proof = await response.text()
      const expected = createHmac('sha256', control.secret).update(nonce).digest('hex')
      if (!response.ok || proof.length !== expected.length || !timingSafeEqual(Buffer.from(proof), Buffer.from(expected)))
        throw new BridgeError('gateway_port_conflict', 'The saved local port belongs to another process. Workbench will not connect to it.')
    }
    try { await owner() }
    catch (error) {
      if (error instanceof BridgeError) throw error
      const launcher = process.argv[1]
      if (!launcher || !/(?:^|[/\\])(?:server\.cjs|entry\.mjs)$/.test(launcher))
        throw new BridgeError('gateway_unavailable', 'Run the connector from its installed MCP entry point.')
      const entry = path.join(path.dirname(launcher), launcher.endsWith('.cjs') ? 'gateway.cjs' : 'gateway.mjs')
      const child = this.spawn(process.execPath, [entry, this.home], { detached: true, stdio: 'ignore', windowsHide: true })
      child.unref?.()
      for (let attempt = 0; attempt < 50; attempt++) {
        await new Promise(resolve => setTimeout(resolve, 100))
        try { await owner(); break }
        catch (failure) { if (failure instanceof BridgeError) throw failure; if (attempt === 49) throw new BridgeError('gateway_unavailable', 'Local Workbench gateway could not start.') }
      }
    }
    this.address = { api: origin, web: c.browser_url || origin }
    let result
    for (let attempt = 0; attempt < 50; attempt++) {
      result = await this.fetch(`${origin}/_ofw/status`, { signal: AbortSignal.timeout(2000) }).then(r => r.json())
      if (result.state === 'connected' || result.state === 'authorization_required') break
      await new Promise(resolve => setTimeout(resolve, 200))
    }
    if (result.state !== 'connected') throw new BridgeError(result.state, `Workbench is ${result.state}; the stable local URL remains ${origin}.`)
    return this.address
  }
  async raw(endpoint, body, token) {
    const address = await this.connect()
    let response
    try {
      response = await this.fetch(`${address.api}/codex-bridge/${endpoint}`, { method: body === undefined ? 'GET' : 'POST',
        redirect: 'error', signal: AbortSignal.timeout(30000), headers: { 'Content-Type': 'application/json', ...(token ? { Authorization: `Bearer ${token}` } : {}) },
        body: body === undefined ? undefined : JSON.stringify(body) })
    } catch { throw new BridgeError('service_unavailable', 'Workbench backend is unreachable. Use setup inspect/start; keep the existing authorization.') }
    if ([502, 503, 504].includes(response.status) && !response.headers.get('content-type')?.includes('json')) {
      await response.body?.cancel()
      throw new BridgeError('service_unavailable', 'Workbench connection interrupted. Check operation status before retrying.', response.status)
    }
    const reader = response.body.getReader(), chunks = []; let size = 0
    try { while (true) { const { value, done } = await reader.read(); if (done) break; size += value.length; if (size > 6_000_000) throw new BridgeError('response_limit', 'Response is too large.'); chunks.push(Buffer.from(value)) } }
    finally { await reader.cancel() }
    let data
    try { data = JSON.parse(Buffer.concat(chunks).toString('utf8')) }
    catch { throw new BridgeError('wrong_service', 'Endpoint is not a Workbench JSON API; check ports and service version.') }
    if (response.status === 404 && endpoint === 'info') throw new BridgeError('upgrade_required', 'This endpoint has no v2 bridge. Check the port; update Workbench if this is the v0.1 server.', 404)
    if (!response.ok) throw new BridgeError(data.detail?.code || data.detail?.stage || 'request_rejected', data.detail?.message || data.detail?.msg || (typeof data.detail === 'string' ? data.detail : 'Workbench rejected the request.'), response.status)
    return data
  }
  async authorize() {
    if (!this.authorizing) this.authorizing = this.authorizeOnce().finally(() => { this.authorizing = null })
    return this.authorizing
  }
  async authorizeOnce() {
    let credentials = await loadJSON('credentials.json', this.home)
    let device = await loadJSON('device-key.json', this.home)
    if (credentials?.pending) {
      if (!device) { device = newDeviceKey(); await saveJSON('device-key.json', device, this.home) }
      const data = await this.raw('redeem', { ...credentials.pending, device_public_key: device.public_key })
      credentials = { identity_id: data.identity_id, refresh_credential: data.refresh_credential }
      await saveJSON('credentials.json', credentials, this.home)
    }
    if (!credentials?.identity_id) throw new BridgeError('setup_required', 'Run setup connect and confirm the connection once in Workbench.')
    if (!device) {
      device = newDeviceKey()
      await saveJSON('device-key.json', device, this.home)
    }
    if (device.identity_id !== credentials.identity_id) {
      await this.raw('device/attach', { ...credentials, device_public_key: device.public_key })
      device.identity_id = credentials.identity_id
      await saveJSON('device-key.json', device, this.home)
    }
    if (!this.session || this.session.until < Date.now()) {
      let session
      try { session = await this.raw('session', credentials) }
      catch (error) {
        if (error.code !== 'authorization_revoked') throw error
        credentials = await this.renewDevice(credentials, device)
        session = await this.raw('session', credentials)
      }
      this.session = { token: session.access_token, until: Date.now() + 540000, workspace_id: session.workspace_id,
        grant_expires_at: session.grant_expires_at }
      if (session.grant_expires_at && session.grant_expires_at * 1000 - Date.now() < 86400000) {
        credentials = await this.renewDevice(credentials, device)
        this.session = null
        return this.authorizeOnce()
      }
    }
    return this.session
  }
  async renewDevice(credentials, device) {
    const challenge = await this.raw('device/challenge', { identity_id: credentials.identity_id })
    const message = Buffer.from(`OFW-device-renew-v1:${challenge.workspace_id}:${credentials.identity_id}:${challenge.nonce}`)
    const privateKey = createPrivateKey({ key: Buffer.from(device.private_key, 'base64'), format: 'der', type: 'pkcs8' })
    const signature = sign(null, message, privateKey).toString('base64')
    const result = await this.raw('device/renew', { identity_id: credentials.identity_id, nonce: challenge.nonce, signature })
    const rotated = { identity_id: credentials.identity_id, refresh_credential: result.refresh_credential }
    await saveJSON('credentials.json', rotated, this.home)
    return rotated
  }
  forWorkspace(workspace) {
    const client = this
    return {
      get address() { return client.address },
      request: (endpoint, body) => client.request(endpoint, body, workspace),
      editorForCase: caseId => client.editorForCase(caseId, workspace),
    }
  }
  async request(endpoint, body, workspace) {
    const session = await this.authorize()
    const expected = workspace || session.workspace_id
    const send = authorized => {
      if (expected && authorized.workspace_id !== expected)
        throw new BridgeError('workbench_workspace_mismatch', 'The session belongs to another Workbench workspace. Check the authorized server and workspace ID.', 409)
      return this.raw(endpoint, body, authorized.token)
    }
    try { return await send(session) }
    catch (e) {
      if (e.status !== 401) throw e
      this.session = null
      return send(await this.authorize())
    }
  }
  async status() {
    const c = await this.config()
    const base = { client_os: platform(), architecture: arch(), node: process.versions.node, local_host_supported: platform() === 'linux', compute_status: 'not_checked' }
    if (!c) return { ...base, state: 'setup_required', choices: [...(platform() === 'win32' ? ['WSL'] : ['local Linux']), 'remote Linux over SSH'], legacy_connection_present: await access(path.join(this.home, 'connection.json')).then(() => true, () => false) }
    try {
      const info = await this.raw('info')
      if (info.protocol !== 2 || info.device_renewal !== 1) throw new BridgeError('upgrade_required', 'Update the Workbench server to v0.6 before using this connector; saved credentials are unchanged.')
      const session = await this.authorize()
      return { ...base, state: 'connected', workspace_id: session.workspace_id, address: this.address, server: info }
    } catch (e) { return { ...base, state: e.code, message: e.message, address: this.address } }
  }
  async editorForCase(caseId, workspace) {
    const info = await this.raw('info')
    if (!info.optional_browser_ide) return { status: 'unsupported', reason: 'Update the Workbench server for browser IDE support.' }
    const editor = await this.request(`cases/${encodeURIComponent(caseId)}/editor`, undefined, workspace)
    if (editor.status !== 'service_reachable') return editor
    const config = await this.config()
    if (config.browser_url) return config.editor_url
      ? { ...editor, origin: config.editor_url, browser_status: 'not_verified' }
      : { status: 'browser_route_required', reason: 'Configure an HTTPS browser editor URL for this server.' }
    if (config.mode === 'local') return { ...editor, origin: `http://127.0.0.1:${editor.remote_port}` }
    if (config.editor_remote_port !== editor.remote_port || !config.editor_gateway_port) {
      const next = validateConfig({ ...config, editor_remote_port: editor.remote_port,
        editor_gateway_port: config.editor_gateway_port || await freePort(), open_editor: true })
      await this.disconnect()
      for (let attempt = 0; attempt < 30; attempt++) {
        const alive = await this.fetch(`http://127.0.0.1:${config.gateway_port}/_ofw/status`,
          { signal: AbortSignal.timeout(200) }).then(() => true, () => false)
        if (!alive) break
        if (attempt === 29) throw new BridgeError('gateway_stop_timeout', 'The owned gateway did not stop; editor configuration was not changed.')
        await new Promise(resolve => setTimeout(resolve, 100))
      }
      await saveJSON('client.json', next, this.home)
    }
    await this.connect()
    const current = await this.config()
    const origin = `http://localhost:${current.editor_gateway_port}`
    const control = await loadJSON('gateway.json', this.home)
    const nonce = randomBytes(16).toString('hex')
    let proof
    try { proof = await this.fetch(`${origin}/_ofw/owner?nonce=${nonce}`, { signal: AbortSignal.timeout(1000) }).then(r => r.text()) }
    catch { throw new BridgeError('editor_gateway_unavailable', 'The editor loopback gateway is unavailable; Workbench remains usable.') }
    const expected = createHmac('sha256', control.secret).update(nonce).digest('hex')
    if (proof.length !== expected.length || !timingSafeEqual(Buffer.from(proof), Buffer.from(expected)))
      throw new BridgeError('editor_gateway_conflict', 'The saved editor port belongs to another process; it will not be used.')
    return { ...editor, origin }
  }
  async setup(value) {
    const profile = await loadJSON('server.json', this.home)
    const previous = await this.config(profile), c = validateConfig({ ...previous, ...value })
    if (profile && JSON.stringify(connectionTarget(profile.target)) !== JSON.stringify(connectionTarget(c)))
      throw new BridgeError('server_target_locked', 'Update the saved profile or choose a new profile before pairing this SSH target.', 409)
    if (c.mode !== 'local' && !c.gateway_port) c.gateway_port = await freePort()
    if (previous && JSON.stringify(connectionTarget(previous)) !== JSON.stringify(connectionTarget(c)) && await loadJSON('credentials.json', this.home)) {
      throw new BridgeError('connection_exists', 'Disconnect and explicitly reset this client before changing servers. Credentials are bound to one workspace.')
    }
    await this.close()
    await saveJSON('client.json', c, this.home)
    if (c.mode !== 'local' && !await loadJSON('gateway.json', this.home))
      await saveJSON('gateway.json', { gateway_port: c.gateway_port, secret: randomBytes(32).toString('hex') }, this.home)
    const info = await this.raw('info')
    if (info.protocol !== 2 || info.device_renewal !== 1) throw new BridgeError('upgrade_required', 'Update this Workbench server to v0.6 before authorizing.')
    const credentials = await loadJSON('credentials.json', this.home)
    if (credentials && !value.reauthorize) return this.status()
    const pair = await this.raw('pair', { client_name: `Codex on ${platform()}` })
    await saveJSON('credentials.json', { pending: { code: pair.code, device_secret: pair.device_secret } }, this.home)
    return { state: 'authorization_pending', code: pair.code, browser_url: this.address.api === this.address.web ? this.address.web : (c.mode === 'local' ? `http://127.0.0.1:${c.frontend_port}` : this.address.api), alternate_browser_url: c.browser_url || null,
      next: 'Open Workbench Connections, verify this code and authorize the workspace once. Then call workbench_status. No connection file is needed.' }
  }
  async disconnect({ revoke = false, reset = false } = {}) {
    if (revoke) {
      const credentials = await loadJSON('credentials.json', this.home)
      if (credentials?.identity_id) await this.request(`revoke/${encodeURIComponent(credentials.identity_id)}`, {})
    }
    const c = await this.config(), control = await loadJSON('gateway.json', this.home)
    if (c && c.mode !== 'local' && c.gateway_port && control?.secret) {
      const nonce = randomBytes(16).toString('hex')
      const proof = createHmac('sha256', control.secret).update(`stop:${nonce}`).digest('hex')
      await this.fetch(`http://127.0.0.1:${c.gateway_port}/_ofw/stop?nonce=${nonce}`, { method: 'POST', headers: { 'X-OFW-Proof': proof }, signal: AbortSignal.timeout(1000) }).catch(() => {})
    }
    await this.close()
    if (reset) { await saveJSON('client.json', null, this.home); await saveJSON('credentials.json', null, this.home); await saveJSON('gateway.json', null, this.home); await saveJSON('device-key.json', null, this.home) }
    return { disconnected: true, revoked: revoke, configuration_reset: reset, jobs_cancelled: false }
  }
}
