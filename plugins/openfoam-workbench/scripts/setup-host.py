"""Fixed Linux deployment helper; JSON request followed by a checked release ZIP."""
import hashlib
import io
import importlib.util
import json
import os
from pathlib import Path
import platform
import shutil
import socket
import subprocess
import sys
import time
import tempfile
import urllib.request
import zipfile


def health(port):
    try:
        with urllib.request.urlopen(f'http://127.0.0.1:{port}/codex-bridge/info', timeout=2) as response:
            return json.load(response)
    except Exception:
        return None


def routes_match(backend, frontend):
    if not backend or not backend.get('workspace_id') or not frontend_health(frontend):
        return False
    try:
        url = f'http://127.0.0.1:{frontend}/api/codex-bridge/info'
        with urllib.request.urlopen(url, timeout=2) as response:
            peer = json.load(response)
            return response.url == url and peer.get('protocol') == 2 and peer.get('workspace_id') == backend['workspace_id']
    except Exception:
        return False


def frontend_health(port):
    try:
        with urllib.request.urlopen(f'http://127.0.0.1:{port}/', timeout=2) as response:
            html = response.read(32000).decode(errors='replace')
            return 'OpenFOAM Workbench' in html or '<title>prepFoam' in html
    except Exception:
        return False


def configure_tools(root, req):
    launcher = root / 'scripts/workbench.py'
    if not (root / 'backend/main.py').is_file() or not launcher.is_file():
        return {'state': 'installation_required'}
    spec = importlib.util.spec_from_file_location('workbench_machine_setup', launcher)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    path = root / '.workbench-machine.json'
    if path.is_symlink():
        raise ValueError('Refusing a symlinked machine configuration')
    original = path.read_bytes() if path.exists() else b''
    config = module.validate_config(json.loads(original)) if original else {'schema_version': module.CONFIG_SCHEMA, 'tools': dict.fromkeys(module.TOOLS)}
    revision = hashlib.sha256(original).hexdigest()
    requested = req.get('tools') or {}
    if not isinstance(requested, dict) or set(requested) - set(module.TOOLS):
        raise ValueError('Unknown tool paths')
    proposed = module.validate_config({'schema_version': module.CONFIG_SCHEMA, 'tools': {**config['tools'], **requested}})
    if not requested:
        return {'state': 'configuration', 'config_revision': revision, 'tools': config['tools'], 'diagnostics': module.doctor(config)}
    if not req.get('confirm'):
        return {'state': 'confirmation_required', 'config_revision': revision, 'proposed_tools': proposed['tools']}
    if req.get('expected_revision') != revision:
        return {'state': 'configuration_conflict', 'config_revision': revision}
    # Only this helper's writers are serialized. External editors are detected just before replace.
    import fcntl
    with (root / '.workbench-config.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if path.is_symlink() or (path.read_bytes() if path.exists() else b'') != original:
            return {'state': 'configuration_conflict'}
        fd, temporary = tempfile.mkstemp(prefix='.workbench-machine-', dir=root)
        try:
            with os.fdopen(fd, 'w') as stream:
                json.dump(proposed, stream, indent=2)
                stream.write('\n')
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, path)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
    return {'state': 'configured', 'config_revision': hashlib.sha256(path.read_bytes()).hexdigest(),
            'tools': proposed['tools'], 'diagnostics': module.doctor(proposed),
            'restart_required': True, 'message': 'Paths saved; existing processes were not restarted. Review active jobs before a managed restart.'}


def main():
    req = json.loads(sys.stdin.buffer.readline(16384))
    action = req['action']
    if action not in ('inspect', 'install', 'start', 'configuration'):
        raise ValueError('Unsupported deployment action')
    root = Path(req.get('install_path') or (Path.home() / 'openfoam-workbench'))
    if not root.is_absolute() or '..' in root.parts:
        raise ValueError('Expected an absolute installation directory')
    if platform.system() != 'Linux':
        return {'state': 'unsupported_host', 'message': 'Use remote Linux. Native Mac/Windows CFD installation is not validated.'}
    marker = root / '.prepfoam-plugin-install.json'
    installation = json.loads(marker.read_text()) if marker.is_file() else None
    report = {'host_os': platform.system(), 'architecture': platform.machine(), 'install_path': str(root),
              'python': platform.python_version(), 'node': shutil.which('node'), 'npm': shutil.which('npm'),
              'installed': (root / 'backend/main.py').is_file(), 'server': health(req['backend_port']),
              'installation_status': installation['status'] if installation else 'existing-or-absent-unverified',
              'compute_setup': 'Run scripts/workbench.py doctor separately; web installation does not install OpenFOAM.'}
    report['frontend_ready'] = routes_match(report['server'], req['frontend_port'])
    if action == 'inspect':
        if report['installed']:
            report['tool_configuration'] = configure_tools(root, {'tools': {}})
        return report
    if action == 'configuration':
        return configure_tools(root, req)
    if action == 'start' and report['server'] and report['frontend_ready']:
        return {**report, 'state': 'reused', 'message': 'Backend is already running. Keep its existing launch environment; no duplicate backend was started.'}
    if not req.get('confirm'):
        return {**report, 'state': 'confirmation_required', 'plan': ['reuse existing install or extract the packaged release into a NEW directory', 'create .venv and install backend requirements', 'npm ci and build the frontend', 'start loopback services only on explicit start; systemd user units are a separate admin step']}
    if (action == 'install' and sys.version_info < (3, 11)) or not shutil.which('node') or not shutil.which('npm'):
        return {**report, 'state': 'missing_dependencies', 'required': ['Python >=3.11 with venv', 'Node >=20 with npm'], 'next': 'Install these using your OS package manager and the official Node installer; no system dependencies are silently installed.'}
    if int(subprocess.check_output(['node', '-p', 'process.versions.node.split(".")[0]'], text=True)) < 20:
        return {**report, 'state': 'missing_dependencies', 'required': ['Node >=20']}
    if action == 'install':
        if installation and installation['status'] != 'complete':
            return {**report, 'state': 'installation_incomplete', 'message': 'Inspect setup.log; the partial installation is retained. No blind retry or overwrite.'}
        if report['installed']:
            return {**report, 'state': 'reused', 'message': 'Existing installation is never overwritten. Update explicitly or choose a new directory.'}
        if root.exists():
            return {**report, 'state': 'directory_exists'}
        payload = sys.stdin.buffer.read(60_000_001)
        if len(payload) > 60_000_000 or hashlib.sha256(payload).hexdigest() != req['bundle_sha256']:
            raise ValueError('Bundle checksum/size mismatch')
        with zipfile.ZipFile(io.BytesIO(payload)) as archive:
            if sum(i.file_size for i in archive.infolist()) > 200_000_000:
                raise ValueError('Expanded bundle too large')
            for entry in archive.infolist():
                target = root / entry.filename
                if not target.resolve().is_relative_to(root.resolve()) or ((entry.external_attr >> 16) & 0o170000) == 0o120000:
                    raise ValueError('Unsafe bundle entry')
            root.mkdir(mode=0o700, parents=True)
            archive.extractall(root)
        release = (root / 'WORKBENCH_PLUGIN_RELEASE').read_text().strip()
        marker.write_text(json.dumps({'status': 'installing_dependencies', 'version': release, 'source_sha256': req['bundle_sha256']}))
        log = root / 'setup.log'
        with log.open('w') as stream:
            for command, cwd in [([sys.executable, '-m', 'venv', str(root / '.venv')], root),
                                 ([str(root / '.venv/bin/python'), '-m', 'pip', 'install', '-r', 'backend/requirements.txt'], root),
                                 (['npm', 'ci', '--no-audit', '--no-fund'], root / 'frontend'),
                                 (['npm', 'run', 'build'], root / 'frontend')]:
                result = subprocess.run(command, cwd=cwd, stdout=stream, stderr=stream, timeout=600)
                if result.returncode:
                    return {**report, 'state': 'installation_failed', 'step': command[:3], 'log_path': str(log), 'message': 'Partial installation retained for diagnosis; no service started.'}
        marker.write_text(json.dumps({'status': 'complete', 'version': release, 'source_sha256': req['bundle_sha256']}))
        return {**report, 'state': 'installed', 'installed': True, 'installation_status': 'complete', 'version': release, 'next': 'Run setup start, then connect. Compute tools require separate setup.'}
    if not report['installed']:
        return {**report, 'state': 'installation_required'}
    python = root / '.venv/bin/python'
    if not python.is_file() and not report['server']:
        return {**report, 'state': 'existing_environment_required', 'message': 'Existing install has no .venv. Start its documented environment; it will not be replaced.'}
    launcher = root / 'scripts/workbench.py'
    machine = root / '.workbench-machine.json'
    if not machine.exists() and not report['server']:
        subprocess.run([str(python), str(launcher), 'init', '--backend-python', str(python)], cwd=root, check=True, capture_output=True, timeout=20)
    managed = root / '.prepfoam-plugin-services'
    managed.mkdir(exist_ok=True)
    processes = []
    for kind, port, command, cwd in [
        ('backend', req['backend_port'], [str(python), str(launcher), 'run', 'backend', '--port', str(req['backend_port'])], root),
        ('frontend', req['frontend_port'], [str(python), str(launcher), 'run', 'web', '--port', str(req['frontend_port'])], root)]:
        with socket.socket() as sock:
            occupied = sock.connect_ex(('127.0.0.1', port)) == 0
        if occupied:
            if (kind == 'backend' and not health(port)) or (kind == 'frontend' and not frontend_health(port)):
                return {**report, 'state': 'port_in_use', 'port': port, 'message': 'No existing process was stopped.'}
            processes.append({'service': kind, 'state': 'reused', 'port': port})
            continue
        with (managed / f'{kind}.log').open('a') as stream:
            child = subprocess.Popen(command, cwd=cwd, stdin=subprocess.DEVNULL, stdout=stream, stderr=stream, start_new_session=True,
                env={**os.environ, 'PREPFOAM_BACKEND_URL': f'http://127.0.0.1:{req["backend_port"]}'})
        (managed / f'{kind}.json').write_text(json.dumps({'pid': child.pid, 'command': command, 'port': port}))
        processes.append({'service': kind, 'state': 'starting', 'pid': child.pid, 'port': port})
    for _ in range(25):
        if routes_match(health(req['backend_port']), req['frontend_port']):
            state = 'reused' if all(p['state'] == 'reused' for p in processes) else 'services_ready'
            return {**report, 'state': state, 'services': processes, 'server': health(req['backend_port']), 'frontend_ready': True,
                    'boot_persistent': False, 'next': 'For start-at-boot, review and install systemd user units per docs/DEPLOYMENT_LINUX.md.'}
        time.sleep(.4)
    if frontend_health(req['frontend_port']) and health(req['backend_port']):
        return {**report, 'state': 'proxy_mismatch', 'services': processes,
                'message': 'The web page is not using the selected backend. Check the web service backend port.'}
    return {**report, 'state': 'health_check_failed', 'services': processes, 'log_directory': str(managed)}


if __name__ == '__main__':
    try:
        print(json.dumps(main()))
    except Exception as exc:
        print(json.dumps({'state': 'setup_failed', 'error_type': type(exc).__name__, 'message': str(exc)[:500]}))
        sys.exit(1)
