import { readFile } from 'node:fs/promises'
import { createHash } from 'node:crypto'
import { spawn } from 'node:child_process'
import path from 'node:path'
import { wslPython } from './wsl.mjs'
import { platform, arch } from 'node:os'
import { validateConfig, sshArgs, sshFailure, BridgeError, saveJSON, loadJSON } from './connection.mjs'

export async function setupWizard(client, server, answers = {}, interactive = true) {
  const status = await client.status()
  if (status.state === 'connected') return { ...status, next: 'Choose an explicit Case or use workbench_config to review optional tool paths.' }
  const profile = (await loadJSON('server.json', client.home))?.target
  const preset = profile ? { ...profile, compute_target: profile.mode === 'wsl' ? 'wsl' : profile.mode === 'local' ? 'local_linux' : 'remote_linux' } : {}
  const draft = { ...preset, ...await loadJSON('setup-draft.json', client.home), ...answers }
  if (draft.compute_target === 'wsl') draft.network_scope = 'local'
  const properties = !draft.compute_target ? {
    compute_target: { type: 'string', title: 'Where will Workbench run?', enum: ['remote_linux', platform() === 'win32' ? 'wsl' : 'local_linux', 'no_linux'],
      description: platform() === 'win32' ? 'An installed WSL distribution or a remote Linux SSH host.' : platform() === 'linux' ? 'Local Linux or a remote Linux SSH host.' : 'This client uses remote Linux; native Mac/Windows compute is not validated.' },
  } : draft.compute_target === 'wsl' && !draft.host ? {
    host: { type: 'string', title: 'Installed WSL distribution', description: 'Exact distribution name from wsl.exe --list --quiet.' },
    install_path: { type: 'string', title: 'Workbench path in Linux (optional)' },
  } : draft.compute_target === 'remote_linux' && !draft.host ? {
    host: { type: 'string', title: 'Existing SSH Host alias or user@host', description: 'No passwords, private keys or credentials.' },
    install_path: { type: 'string', title: 'Workbench installation path (optional)', description: 'Blank uses ~/openfoam-workbench on the server.' },
  } : !draft.network_scope ? {
    network_scope: { type: 'string', title: 'How will the browser reach Workbench?',
      enum: draft.compute_target === 'local_linux' ? ['local', 'lan', 'public'] : ['lan', 'public'] },
    browser_url: { type: 'string', title: 'Workbench HTTPS URL (optional)', description: 'Fill this in for a browser on a different device. Leave blank if the browser runs on the Codex device and can use its local forwarding port.' },
    editor_url: { type: 'string', title: 'VS Code Server HTTPS URL (optional)', description: 'Configure an editor endpoint when opening VS Code from another device.' },
  } : !draft.workbench ? {
    workbench: { type: 'string', title: 'Workbench on the Linux host', enum: ['existing', 'not_installed', 'unknown'] },
    openfoam: { type: 'string', title: 'OpenFOAM on the Linux host', enum: ['existing', 'not_installed', 'unknown'] },
  } : !draft.paraview_status || !draft.freecad_status || !draft.blender_status ? Object.fromEntries(
    ['paraview', 'freecad', 'blender'].map(tool => [`${tool}_status`, { type: 'string', title: `${tool} on the Linux host (optional)`,
      enum: ['configure_later', 'existing', 'not_installed'], description: 'Configure later keeps its path unknown; no software is installed by this choice.' }])
  ) : null
  if (draft.compute_target === 'no_linux' || (draft.compute_target === 'local_linux' && platform() !== 'linux')) {
    return { state: 'linux_host_required', client_os: platform(), architecture: arch(),
      message: 'Use an accessible Linux host. No deployment has been claimed. Native Mac/Windows CFD is not validated.',
      documentation: 'docs/DEPLOYMENT_LINUX.md', choices: ['Connect a remote Linux host', 'Return after provisioning Linux'] }
  }
  if (properties) {
    const required = Object.keys(properties).filter(k => !['install_path', 'browser_url', 'editor_url'].includes(k))
    const question = { type: 'object', properties, required }
    if (interactive && server.getClientCapabilities()?.elicitation?.form) {
      const result = await server.elicitInput({ mode: 'form', message: 'OpenFOAM Workbench setup: choose the next step. Tool paths may be configured later.', requestedSchema: question })
      if (result.action !== 'accept') return { state: 'setup_paused', next: 'No installation or authorization was performed.' }
      return setupWizard(client, server, { ...draft, ...result.content }, false)
    }
    await saveJSON('setup-draft.json', draft, client.home)
    return { state: 'setup_questions', client_os: platform(), architecture: arch(), node: process.versions.node,
      form_supported: Boolean(server.getClientCapabilities()?.elicitation?.form), questions: question,
      next: 'Ask these as short numbered choices in the conversation language, then call workbench_setup_wizard with answers. Do not replace them with a long deployment lecture.' }
  }
  const config = validateConfig({ ...draft, mode: draft.compute_target === 'wsl' ? 'wsl' : draft.compute_target === 'local_linux' ? 'local' : 'ssh' })
  await saveJSON('setup-draft.json', { ...draft, ...config }, client.home)
  return { state: 'ready_to_inspect', config, declared_installation: { workbench: draft.workbench, openfoam: draft.openfoam },
    declared_optional_tools: { paraview: draft.paraview_status, freecad: draft.freecad_status, blender: draft.blender_status },
    next: 'Call workbench_setup inspect with this config; trust observed status over user estimates. Install/start/connect remain explicit steps.',
    optional_tools: { openfoam_root: null, fm_firefoam_root: null, paraview: null, freecad_cmd: null, blender: null },
    configure_later: 'workbench_config: inspect or update approved paths; blank is unknown, never an invented install.' }
}

export async function deployHost(options, previous = {}, directory = path.dirname(process.argv[1])) {
  const c = validateConfig({ ...previous, ...options })
  if (c.mode === 'local' && platform() !== 'linux') return { state: 'unsupported_host', message: 'Use remote Linux. Native Mac/Windows CFD deployment is not validated.' }
  if (c.mode === 'wsl' && platform() !== 'win32') return { state: 'unsupported_host', message: 'Choose WSL from a Windows client.' }
  const script = await readFile(path.join(directory, 'setup-host.py'))
  const request = { ...c, action: options.action, confirm: options.confirm === true,
    tools: options.tools || {}, expected_revision: options.expected_revision }
  let bundle = Buffer.alloc(0)
  if (options.action === 'install' && options.confirm) {
    try { bundle = await readFile(path.join(directory, 'workbench-server.zip')) }
    catch { throw new BridgeError('bundle_missing', 'Install the Workbench plugin from its release archive, which includes the Linux server bundle.') }
    request.bundle_sha256 = createHash('sha256').update(bundle).digest('hex')
  }
  const bootstrap = `import base64;exec(base64.b64decode('${script.toString('base64')}'))`
  const quote = s => `'${s.replaceAll("'", "'\\''")}'`
  const command = c.mode === 'wsl' ? 'wsl.exe' : c.mode === 'ssh' ? 'ssh' : 'python3'
  const args = c.mode === 'wsl' ? wslPython(c.host, bootstrap) : c.mode === 'ssh' ? [...sshArgs(c), c.host, `python3 -c ${quote(bootstrap)}`] : ['-c', bootstrap]
  return new Promise((resolve, reject) => {
    const child = spawn(command, args, { stdio: ['pipe', 'pipe', 'pipe'], windowsHide: true })
    let stdout = '', stderr = ''
    const timeout = setTimeout(() => { child.kill(); reject(new BridgeError('setup_timeout', 'Deployment timed out; inspect the host before retrying.')) }, 1300000)
    child.on('error', () => { clearTimeout(timeout); reject(new BridgeError('dependency_missing', `Required ${command} is unavailable.`)) })
    child.stdout.on('data', b => { stdout = (stdout + b).slice(-64000) })
    child.stderr.on('data', b => { stderr = (stderr + b).slice(-4000) })
    child.stdin.on('error', () => {})
    child.stdin.end(Buffer.concat([Buffer.from(JSON.stringify(request) + '\n'), bundle]))
    child.on('close', code => {
      clearTimeout(timeout)
      try { resolve(JSON.parse(stdout)) }
      catch { reject(c.mode === 'ssh' && code === 255 ? sshFailure(stderr) : new BridgeError('host_probe_failed', 'Setup returned no JSON. Verify Python 3.11+ exists on the Linux host.')) }
    })
  })
}
