import { z } from 'zod'
import { BridgeError } from './connection.mjs'

export async function checkBrowser(fetch, origin, workspaceId) {
  const requestOptions = () => ({
    redirect: 'manual', signal: AbortSignal.timeout(5000),
  })
  const [page, bridge] = await Promise.allSettled([
    fetch(origin + '/', { ...requestOptions(), method: 'HEAD' }),
    fetch(origin + '/api/codex-bridge/info', {
      ...requestOptions(), headers: { Accept: 'application/json' },
    }),
  ])
  const pageHttpStatus = page.status === 'fulfilled' ? page.value.status : null
  const route = { url: origin, page_http_status: pageHttpStatus }
  if (bridge.status === 'rejected') return { ...route, state: 'browser_unreachable' }
  const response = bridge.value
  try {
    if ([401, 403].includes(response.status)) return { ...route, state: 'browser_authentication_required' }
    if ([301, 302, 303, 307, 308].includes(response.status)) return { ...route, state: 'browser_redirect' }
    if (!response.ok) return { ...route, state: 'browser_unreachable', http_status: response.status }
    const info = await response.json()
    if (!pageHttpStatus || pageHttpStatus >= 300) return { ...route, state: 'homepage_unavailable' }
    if (info?.protocol !== 2) return { ...route, state: 'wrong_service' }
    const observed = info.workspace_id
    const state = observed && workspaceId
      ? observed === workspaceId ? 'same_workspace' : 'different_workspace'
      : 'workspace_unverified'
    return { ...route, state, workspace_id: observed || null, version: info.version || null }
  } catch {
    return { ...route, state: 'wrong_service' }
  }
}

const isLocal = row => ['local', 'wsl'].includes(row.mode) && (!row.network_scope || row.network_scope === 'local')

function chooseServer({ selected, servers }, requested) {
  if (!servers.length) throw new BridgeError('setup_required', 'Set up Workbench on this device first.', 409)
  let matches = servers.filter(row => row.id === (requested || selected))
  if (requested === 'local') {
    matches = servers.filter(isLocal)
  } else if (requested && !matches.length) {
    matches = servers.filter(row => row.name === requested)
    if (!matches.length) matches = servers.filter(row => row.host === requested)
  }
  if (matches.length !== 1)
    throw new BridgeError(matches.length ? 'ambiguous_server' : 'server_not_found',
      'Choose one saved server ID from ' + (matches.length ? matches : servers).map(row => row.id).join(', '), 409)
  return matches[0]
}

export function registerLauncher(tool, profiles) {
  tool('workbench_launch', 'For a standalone /openfoam or /openfoam-workbench message call this tool with {}. Focus the exact browser_url in this chat’s right panel via open_in_codex. Reuse providerTabId when available. No pairing questions for home. Optional server accepts local, profile ID, name or SSH alias. Does not modify Cases or change the selected profile.', {
    server: z.string().trim().min(1).max(250).optional(),
    case_name: z.string().min(1).max(255).optional(),
    view: z.enum(['project', 'plan']).default('project'),
  }, async ({ server, case_name, view }) => {
    if (view === 'plan' && !case_name) throw new BridgeError('case_required', 'Which Case should open in Simulation Plan?', 422)
    const directory = await profiles.list()
    const profile = chooseServer(directory, server)
    const client = profiles.clientFor(profile.id)
    const status = profile.configuration === 'saved' ? await client.status() : { state: 'setup_required' }
    const connected = status.state === 'connected'
    if (!server && !case_name && profile.mode === 'ssh' && ['authorization_required', 'offline', 'reconnecting'].includes(status.state)) {
      const local = directory.servers.filter(isLocal)
      const origin = local.length === 1 && local[0].browser_url
      if (/^http:\/\/127\.0\.0\.1:\d+$/.test(origin)) {
        const page = await checkBrowser(client.fetch, origin)
        if (page.state === 'workspace_unverified' && page.workspace_id)
          return { state: 'browser_only', view: 'home', server_id: local[0].id, browser_url: origin + '/',
            fallback_from: profile.id, fallback_reason: status.state }
      }
    }
    if (profile.mode === 'ssh' && status.state === 'authorization_required')
      throw new BridgeError(status.state, 'Check SSH authentication and the host identity for ' + profile.id + ' before retrying.', 409)
    if (!connected && status.state !== 'setup_required')
      throw new BridgeError(status.state, status.message || 'Check the selected Workbench connection.', 409)
    const origin = status.address?.web || (profile.mode === 'local' ? profile.browser_url : null)
    if (!origin) throw new BridgeError('setup_required', 'Connect the selected Workbench before opening it.', 409)
    const url = new URL(origin)
    if (url.origin !== origin || !(url.protocol === 'https:' || url.protocol === 'http:' && url.hostname === '127.0.0.1'))
      throw new BridgeError('invalid_browser_url', 'Check the saved Workbench address.', 422)
    const page = await checkBrowser(client.fetch, origin, status.workspace_id)
    if (!page.workspace_id || page.state !== (connected ? 'same_workspace' : 'workspace_unverified'))
      throw new BridgeError(page.state, 'Check the Workbench page and workspace for ' + profile.id + ' (' + page.state + ').', 409)
    const target = { server_id: profile.id, browser_url: url.href, view: 'home' }
    if (!connected) return { ...target, state: 'browser_only', pairing_required: true }
    const ready = { ...target, state: 'ready', workspace_id: status.workspace_id }
    if (!case_name) return ready

    const targetClient = client.forWorkspace(status.workspace_id)
    const listing = await targetClient.request('cases')
    if (listing.workspace_id !== status.workspace_id)
      throw new BridgeError('workbench_workspace_mismatch', 'The Case list belongs to a different workspace.', 409)
    const matches = listing.cases.filter(row => row.name === case_name)
    if (matches.length !== 1 || !matches[0].path)
      throw new BridgeError('case_not_found', 'Choose one exact Case name on the requested server.', 404)
    const item = matches[0]
    if (view === 'plan') {
      const plan = await targetClient.request('cases/' + encodeURIComponent(item.case_id) + '/plan')
      if (plan.case_id !== item.case_id || plan.case_path !== item.path)
        throw new BridgeError('plan_target_missing', 'The Plan does not match the selected Case.', 409)
    }
    url.searchParams.set(view === 'plan' ? 'flow_plan' : 'project_case', item.path)
    return { ...ready, view, case_id: item.case_id, browser_url: url.href }
  })
}
