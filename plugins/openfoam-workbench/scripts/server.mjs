import { McpServer } from '@modelcontextprotocol/sdk/server/mcp.js'
import { StdioServerTransport } from '@modelcontextprotocol/sdk/server/stdio.js'
import { WorkspaceClient, BridgeError } from './connection.mjs'
import { serverProfileRegistry } from './serverProfiles.mjs'
import pluginManifest from '../plugin.json' with { type: 'json' }
import { registerSetupTools } from './setupTools.mjs'
import { registerCaseTools } from './caseTools.mjs'
import { registerDisplayTools, registerSamplingQuestions } from './displayTools.mjs'
import { workspaceRoute } from './toolProtocol.mjs'

const result = value => {
  const { _images = [], ...payload } = value
  return { isError: ['failed', 'partial_failure', 'unknown'].includes(value.status),
    content: [{ type: 'text', text: JSON.stringify(payload) }, ..._images.map(data => ({ type: 'image', mimeType: 'image/png', data }))] }
}

export function createServer(initialClient = new WorkspaceClient()) {
  return buildServer(serverProfileRegistry(initialClient))
}

function buildServer(profiles) {
  const server = new McpServer({ name: 'openfoam-workbench', version: pluginManifest.version })
  const tool = (name, description, inputSchema, fn, readOnly = true) => server.registerTool(name, {
    description, inputSchema, annotations: { readOnlyHint: readOnly, destructiveHint: !readOnly, idempotentHint: true, openWorldHint: false },
  }, async (args, extra) => {
    try {
      return result(await fn(args, extra))
    } catch (e) {
      const rejected = [400, 401, 403, 404, 409, 410, 413, 422, 429].includes(e.status)
      const unknown = !readOnly && !rejected
      return { isError: true, content: [{ type: 'text', text: JSON.stringify({ code: e.code || 'client_error', message: e.message,
        http_status: e.status, status: name === 'workbench_check_case' ? 'not_checked' : unknown ? 'unknown' : 'not_executed',
        ...(unknown ? { recovery: 'The response does not prove whether the server applied the request. Query operations; retry execution only with the identical request_id and payload.' } : {}),
      }) }] }
    }
  })

  // Workspace tools share one routing boundary. Never forward routing hints as Case input.
  function workspaceTool(name, description, fields, handler, readOnly) {
    return tool(name, description, { ...workspaceRoute, ...fields }, async args => {
      const { workspace_id, server_id, browser_origin, ...payload } = args
      if (!workspace_id) {
        if (server_id || browser_origin)
          throw new BridgeError('workspace_id_required', 'Provide the workspace ID from the reference with its server or browser origin.', 422)
        return handler(payload, await profiles.current())
      }
      if (['workbench_read_project_draft', 'workbench_stage_project_draft', 'workbench_report_project_progress'].includes(name)) {
        const servers = (await profiles.list()).servers
        const target = browser_origin.replace(/^http:\/\/localhost:/, 'http://127.0.0.1:')
        const matches = servers.filter(s => (s.browser_url === target || s.loopback_url === target) && (!server_id || s.id === server_id))
        if (matches.length !== 1) throw new BridgeError('draft_target_missing', 'Use the exact connected Workbench tab or exchange JSON manually.', 409)
        const route = await profiles.resolve({ workspace_id, server_id: matches[0].id })
        const response = await handler({ ...payload, workspace_id }, route.client)
        return { ...response, workspace_id, server_id: route.id }
      }
      const route = await profiles.resolve({ workspace_id, server_id, browser_origin })
      const response = await handler(payload, route.client)
      return { ...response, workspace_id: route.workspace, server_id: route.id }
    }, readOnly)
  }

  registerSetupTools(tool, profiles, server.server)
  registerSamplingQuestions(tool, server.server)
  registerDisplayTools(workspaceTool)
  registerCaseTools(workspaceTool)
  return server
}

export async function main() {
  const profiles = serverProfileRegistry(new WorkspaceClient())
  const server = buildServer(profiles)
  let closing = false
  const close = async () => { if (closing) return; closing = true; await server.close(); await profiles.close(); process.exit(0) }
  process.once('SIGTERM', close); process.once('SIGINT', close); process.stdin.once('end', close)
  await server.connect(new StdioServerTransport())
}
