import { z } from 'zod'
import { deployHost, setupWizard } from './setup.mjs'
import { registerLauncher } from './launcher.mjs'
import pluginManifest from '../plugin.json' with { type: 'json' }
import { serverId } from './toolProtocol.mjs'

const browserFields = {
  network_scope: z.enum(['local', 'lan', 'public']).optional(),
  browser_url: z.string().max(500).nullable().optional(), editor_url: z.string().max(500).nullable().optional(),
}
const connectionFields = {
  ...browserFields,
  mode: z.enum(['local', 'ssh', 'wsl']).optional(), host: z.string().optional(), port: z.number().int().optional(),
  ssh_config: z.string().optional(), install_path: z.string().optional(),
  backend_port: z.number().int().optional(), frontend_port: z.number().int().optional(),
}

export function registerSetupTools(tool, profiles, host) {
  const selected = handler => async args => {
    const id = await profiles.selection()
    return handler(args, profiles.clientFor(id), id)
  }
  tool('workbench_status', 'First entry point, available without configuration. Diagnose setup, service, authorization and compute separately; renew sessions and reconnect owned SSH tunnel.', {}, selected(async (_, client, id) => ({ ...await client.status(), plugin_version: pluginManifest.version, server_id: id })))
  registerLauncher(tool, profiles)
  tool('workbench_servers', 'List the server profiles saved on this Codex device and the selected profile. Read-only; no network probes.', {}, () => profiles.list())
  tool('workbench_check_server', 'Check one explicit saved server. Report Codex connectivity, browser endpoint reachability and workspace identity separately. Never performs the browser login or claims a verified editor WebSocket.', {
    server_id: serverId,
  }, ({ server_id }) => profiles.check(server_id))
  tool('workbench_manage_server', 'Save, select or archive a named server profile. Selection is for subsequent Workbench tools on this client. Save does not connect. Preserve existing profiles and credentials; create a new ID for a different SSH target. Select only when the user identifies the server. Use setup connect to pair a new profile.', {
    action: z.enum(['save', 'select', 'archive']), server_id: serverId,
    name: z.string().trim().min(1).max(80).optional(),
    config: z.object(connectionFields).strict().optional(),
  }, ({ action, server_id, name, config }) => action === 'save'
    ? profiles.save(server_id, name, config)
    : action === 'archive' ? profiles.archive(server_id) : profiles.select(server_id), false)
  tool('workbench_setup_wizard', 'First use: inspect client OS and ask short selectable questions. Uses MCP forms when supported, otherwise returns explicit choices. Does not install or authorize. Blank optional paths stay unknown.', {
    answers: z.object({ compute_target: z.enum(['local_linux', 'remote_linux', 'wsl', 'no_linux']).optional(),
      host: z.string().optional(), install_path: z.string().optional(),
      ...browserFields,
      workbench: z.enum(['existing', 'not_installed', 'unknown']).optional(),
      openfoam: z.enum(['existing', 'not_installed', 'unknown']).optional(),
      paraview_status: z.enum(['configure_later', 'existing', 'not_installed']).optional(),
      freecad_status: z.enum(['configure_later', 'existing', 'not_installed']).optional(),
      blender_status: z.enum(['configure_later', 'existing', 'not_installed']).optional() }).strict().default({}), interactive: z.boolean().default(true),
  }, selected((args, client) => setupWizard(client, host, args.answers, args.interactive)), false)
  tool('workbench_setup', 'Inspect first. connect reuses a running server and requests one workspace approval. install uses the packaged version in a NEW directory; start reuses services. No passwords/private keys.', {
    ...connectionFields, action: z.enum(['inspect', 'install', 'start', 'connect']),
    confirm: z.boolean().default(false), reauthorize: z.boolean().default(false),
  }, selected(async (args, client) => {
    const previous = await profiles.setupDefaults(client)
    return args.action === 'connect' ? client.setup({ ...previous, ...args }) : deployHost(args, previous)
  }), false)
  tool('workbench_config', 'Inspect or update optional Linux host tool paths using the maintained machine configuration. Null clears a path; no automatic installs or server restarts. Read first, then confirm with config revision. Not a native slash command.', {
    tools: z.object(Object.fromEntries(['backend_python', 'viz_python', 'build123d_python', 'openfoam_root', 'fm_firefoam_root', 'openscad', 'freecad_cmd', 'paraview', 'blender', 'codex'].map(k => [k, z.string().nullable().optional()]))).strict().default({}),
    expected_revision: z.string().optional(), confirm: z.boolean().default(false),
  }, selected(async (args, client) => deployHost({ ...args, action: 'configuration' }, await profiles.setupDefaults(client))), false)
  tool('workbench_disconnect', 'Close only this plugin tunnel; do not cancel jobs. revoke invalidates the workspace grant. reset explicitly forgets local configuration.', {
    revoke: z.boolean().default(false), reset: z.boolean().default(false),
  }, selected((args, client) => client.disconnect(args)), false)
}
