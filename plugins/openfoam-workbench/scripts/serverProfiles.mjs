import { readdir } from 'node:fs/promises'
import path from 'node:path'
import { checkBrowser } from './launcher.mjs'
import { BridgeError, WorkspaceClient, connectionTarget, loadJSON, saveJSON, validateConfig } from './connection.mjs'

export const idPattern = /^[a-z0-9][a-z0-9_-]{0,47}$/
const localId = 'default'
const loopback = config => {
  const port = config.mode === 'local' ? config.frontend_port : config.gateway_port
  return port ? `http://127.0.0.1:${port}` : null
}
const browserOrigin = config => config.browser_url || loopback(config)

export function serverProfileRegistry(initialClient) {
  const root = initialClient.home, clients = new Map([[localId, initialClient]])
  let active
  const home = id => id === localId ? root : path.join(root, 'servers', id)

  async function read(id) {
    if (!idPattern.test(id || '')) return null
    return loadJSON('server.json', home(id))
  }

  function clientFor(id) {
    if (!clients.has(id)) clients.set(id, new WorkspaceClient({
      home: home(id), fetchImpl: initialClient.fetch, spawnImpl: initialClient.spawn,
    }))
    return clients.get(id)
  }

  async function selection() {
    if (!active) {
      active = (async () => {
        if (!root) return localId
        const saved = await loadJSON('selected-server.json', root)
        const profile = saved?.id ? await read(saved.id) : null
        return profile && !profile.archived ? saved.id : localId
      })()
    }
    return active
  }

  async function current() {
    return clientFor(await selection())
  }

  async function resolve({ workspace_id: workspace, browser_origin: origin, server_id: explicit }) {
    // A pinned request should not scan unrelated profiles or read the default selection.
    let id = explicit
    if (!id && origin) {
      const normalized = origin.replace(/^http:\/\/localhost:/, 'http://127.0.0.1:')
      const { servers } = await list()
      const matching = servers.filter(row => row.browser_url === normalized || row.loopback_url === normalized)
      if (matching.length > 1)
        throw new BridgeError('workbench_profile_ambiguous', 'More than one profile uses this Workbench address. Provide the matching server ID.', 409)
      if (!matching.length && /^http:\/\/(127\.0\.0\.1|localhost)(:\d+)?$/.test(origin))
        throw new BridgeError('workbench_profile_not_connected', 'Register this local Workbench address before resolving its reference.', 409)
      id = matching[0]?.id
    }
    id ||= await selection()
    const profile = await describe(id)
    if (!profile || profile.configuration !== 'saved')
      throw new BridgeError('workbench_profile_not_connected', `Connect “${profile?.name || id}” once in Workbench before continuing this request.`, 409)
    return { client: clientFor(id).forWorkspace(workspace), id, workspace }
  }

  async function describe(id) {
    if (!idPattern.test(id)) return null
    const record = await read(id)
    if (record?.archived) return null
    const config = await clientFor(id).config(record)
    if (!record && !config) return null
    const target = config || record.target
    return { id, name: record?.name || target.host || 'Local Workbench',
      network_scope: target.network_scope || (target.mode === 'local' ? 'local' : null),
      mode: target.mode, host: target.host || null,
      browser_url: browserOrigin(target), loopback_url: loopback(target), editor_url: target.editor_url || null,
      configuration: config ? 'saved' : 'needs_setup' }
  }

  async function list() {
    const folders = await readdir(path.join(root, 'servers'), { withFileTypes: true }).catch(error => {
      if (error.code === 'ENOENT') return []
      throw error
    })
    const ids = [localId, ...folders.filter(item => item.isDirectory() && item.name !== localId && idPattern.test(item.name)).map(item => item.name)]
    const profiles = await Promise.all(ids.map(describe))
    return { selected: await selection(), servers: profiles.filter(Boolean) }
  }

  async function save(id, name, config) {
    if (!idPattern.test(id || '')) throw new BridgeError('invalid_server_id', 'Use a simple server ID with letters, numbers, hyphens or underscores.', 422)
    if (!name?.trim()) throw new BridgeError('invalid_server_name', 'Enter a name for this server.', 422)
    const previous = await read(id)
    const existing = await clientFor(id).config(previous)
    const target = validateConfig({ ...previous?.target, ...existing, ...config })
    if (existing && JSON.stringify(connectionTarget(existing)) !== JSON.stringify(connectionTarget(target)))
      throw new BridgeError('server_target_locked', 'Use a new server profile when the SSH host or Workbench ports change.', 409)
    const browser = { network_scope: target.network_scope || null, browser_url: target.browser_url || null, editor_url: target.editor_url || null }
    await saveJSON('server.json', { name: name.trim(), target, browser }, home(id))
    return list()
  }

  async function select(id) {
    const profile = await read(id)
    if (id !== localId && (!profile || profile.archived))
      throw new BridgeError('server_not_found', 'Choose a saved server profile.', 404)
    await saveJSON('selected-server.json', { id }, root)
    active = Promise.resolve(id)
    return list()
  }

  async function archive(id) {
    const record = await read(id)
    if (!record || id === localId) throw new BridgeError('server_not_found', 'Choose a named server profile.', 404)
    if (await selection() === id) throw new BridgeError('server_selected', 'Select another server before removing this profile from the list.', 409)
    await saveJSON('server.json', { ...record, archived: true }, home(id))
    return list()
  }

  async function setupDefaults(client) {
    const config = await client.config()
    if (config) return config
    const draft = await loadJSON('setup-draft.json', client.home)
    const profile = await loadJSON('server.json', client.home)
    return { ...draft, ...profile?.target }
  }

  return { current, selection, list, clientFor, save, select, archive, setupDefaults, resolve,
    async close() {
      await Promise.all([...clients.values()].map(client => client.close?.()))
    },
    async check(id) {
      const record = await read(id)
      const client = id === localId || record && !record.archived ? clientFor(id) : null
      if (!client) throw new BridgeError('server_not_found', 'Choose a saved server profile.', 404)
      const config = await client.config(record)
      const target = config || record?.target
      if (!target) return { id, compute: { state: 'setup_required' },
        browser: { state: 'not_checked', observed_from: 'codex_host' }, editor: { state: 'not_checked' } }
      const compute = config ? await client.status() : { state: 'setup_required' }
      const origin = target.browser_url || (target.mode === 'local' ? loopback(target) : null)
      const browser = origin
        ? await checkBrowser(client.fetch, origin, compute.workspace_id)
        : { state: 'loopback', url: compute.address?.web || null }
      return { id, compute, browser: { ...browser, observed_from: 'codex_host' },
        editor: { state: target?.editor_url ? 'browser_check_required' : 'not_checked' } }
    },
  }
}
