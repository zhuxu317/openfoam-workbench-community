import { z } from 'zod'
import { BridgeError } from './connection.mjs'
import { idPattern } from './serverProfiles.mjs'

export const requestId = () => z.string().regex(/^[A-Za-z0-9_-]{1,80}$/)
export const revision = () => z.string().regex(/^[a-f0-9]{64}$/)
export const caseId = z.string().min(1).max(128).regex(/^[A-Za-z0-9_-]+$/)
export const serverId = z.string().regex(idPattern)
export const workspaceRoute = { workspace_id: z.string().uuid().optional(), server_id: serverId.optional() }
export const interactionFields = { client_session_id: z.string().optional(), binding_version: z.number().int().nonnegative().optional(), headless: z.boolean().default(false) }
export const displayUrl = (client, sessionId) => `${client.address?.web || ''}/#workbench-session=${encodeURIComponent(sessionId)}`

export async function uiStatus(client, sessionId, waitMs = 0, initial) {
  const until = Date.now() + waitMs
  const read = () => client.request(`interactions/${encodeURIComponent(sessionId)}`)
  let state = initial?.ui_status ? initial : await read()
  while (state.ui_status === 'pending' && Date.now() < until) {
    await new Promise(resolve => setTimeout(resolve, Math.min(200, until - Date.now())))
    state = await read()
  }
  return { ...state, browser_url: displayUrl(client, sessionId) }
}

export async function presentCase(client, { wait_ms = 1500, ...args }) {
  const initial = await client.request('present', args)
  const state = await uiStatus(client, args.client_session_id, wait_ms, initial)
  if (state.ui_status !== 'synced') return state
  // A repeated command can return the newer selection made by the user.
  const shown = state.follow?.shown
  if (state.case_id !== args.case_id || state.displayed_case_id !== args.case_id
      || state.binding_version !== args.binding_version + 1
      || (args.step && (shown?.command_id !== args.command_id || shown.revision !== args.step.revision
        || state.displayed_revision !== args.step.revision))) {
    return { ...state, ui_status: 'conflict', ui_detail: 'The displayed selection changed. Review the current page before continuing.' }
  }
  return state
}

export async function mutate(client, endpoint, args) {
  const { client_session_id, binding_version, headless, ...payload } = args
  if (['apply_settings_proposal', 'accept_solver_review'].includes(payload.action?.kind) && headless) {
    throw new BridgeError('interaction_required', 'Chat-confirmed settings application requires its fresh linked page; headless is forbidden.', 409)
  }
  if (!headless && !payload.preview && (!client_session_id || binding_version === undefined)) {
    throw new BridgeError('interaction_required', 'Begin this task interaction and present its Case first. Only an explicitly requested background workflow may use headless:true.', 409)
  }
  if (!headless && client_session_id && binding_version !== undefined) payload.interaction = { client_session_id, binding_version }
  const saved = await client.request(endpoint, payload)
  if (!payload.interaction) return saved
  try {
    const shown = await uiStatus(client, client_session_id, 1500)
    const ui = shown.case_id !== saved.case_id ? 'conflict'
      : shown.ui_status === 'synced' && shown.displayed_revision !== saved.revision ? 'pending' : shown.ui_status
    return { ...saved, operation_status: saved.status || 'applied', ui_status: ui,
      displayed_case_id: shown.displayed_case_id,
      displayed_revision: shown.displayed_revision, ui_session_id: shown.ui_session_id,
      binding_version: shown.binding_version, browser_url: shown.browser_url }
  } catch (error) {
    return { ...saved, operation_status: saved.status || 'applied', ui_status: 'offline',
      display_error: error.message, recovery: 'The saved operation is not resubmitted. Reconnect and query workbench_ui_status.' }
  }
}
