"""Opt-in isolated real blockMesh acceptance; never opens a user Case."""
import os
import json
import getpass
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request


def start_test_sshd(temp):
    root = Path(temp)
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0)); port = sock.getsockname()[1]
    for name in ('host', 'client'):
        subprocess.run(['ssh-keygen', '-q', '-t', 'ed25519', '-N', '', '-f', str(root / name)], check=True)
    (root / 'authorized_keys').write_bytes((root / 'client.pub').read_bytes())
    (root / 'authorized_keys').chmod(0o600)
    config = root / 'sshd_config'
    config.write_text(f'Port {port}\nListenAddress 127.0.0.1\nHostKey {root}/host\nPidFile {root}/sshd.pid\nAuthorizedKeysFile {root}/authorized_keys\nStrictModes no\nPasswordAuthentication no\nKbdInteractiveAuthentication no\nUsePAM no\nAllowUsers {getpass.getuser()}\nAllowTcpForwarding yes\n')
    known = root / 'known_hosts'
    known.write_text(f'[127.0.0.1]:{port} ' + (root / 'host.pub').read_text())
    client_config = root / 'ssh_config'
    client_config.write_text(f'Host acceptance\n HostName 127.0.0.1\n User {getpass.getuser()}\n Port {port}\n IdentityFile {root}/client\n IdentitiesOnly yes\n UserKnownHostsFile {known}\n StrictHostKeyChecking yes\n')
    with (root / 'sshd.log').open('w') as stream:
        server = subprocess.Popen(['/usr/sbin/sshd', '-D', '-e', '-f', str(config)], stdout=stream, stderr=stream)
    time.sleep(.5)
    if server.poll() is not None:
        raise RuntimeError('Isolated SSH daemon unavailable: ' + (root / 'sshd.log').read_text())
    return server, {'OFW_SSH_CONFIG': str(client_config), 'OFW_SSH_PORT': str(port)}


def main():
    root = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory(prefix='ofw-v2-acceptance-') as temp:
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0)); port = sock.getsockname()[1]
        env = {**os.environ, 'PYTHONDONTWRITEBYTECODE': '1', 'PREPFOAM_CASES_ROOT': temp + '/cases',
               'PREPFOAM_JOB_DB': temp + '/jobs.sqlite3', 'PREPFOAM_PLUGIN_DB': temp + '/grants.sqlite3',
               'PREPFOAM_BLOCKMESH_CACHE': temp + '/cache', 'OFW_BACKEND_URL': f'http://127.0.0.1:{port}', 'OFW_ISOLATED_TEST': '1'}
        preparation = '--preparation' in sys.argv
        if preparation:
            sys.path.insert(0, str(root))
            from tests.test_case_preparation import flow_configuration, thermal_configuration
            fixture = Path(temp) / 'configuration.json'
            fixture.write_text(json.dumps(thermal_configuration() if '--buoyant' in sys.argv else flow_configuration()))
            env['OFW_CONFIGURATION'] = str(fixture)
        sshd = None
        if '--ssh' in sys.argv:
            sshd, transport = start_test_sshd(temp)
            env.update(transport)
        log = Path(temp) / 'backend.log'
        with log.open('w') as stream:
            backend = subprocess.Popen([sys.executable, '-m', 'uvicorn', 'main:app', '--host', '127.0.0.1', '--port', str(port)], cwd=root / 'backend', env=env, stdout=stream, stderr=stream)
        try:
            for _ in range(60):
                try:
                    with urllib.request.urlopen(env['OFW_BACKEND_URL'] + '/health', timeout=1):
                        break
                except Exception:
                    time.sleep(.5)
            else:
                raise RuntimeError(log.read_text())
            script = 'tests/preparation-live.mjs' if preparation else 'tests/live-smoke.mjs'
            result = subprocess.run(['node', script], cwd=root / 'plugins/openfoam-workbench', env=env, timeout=240)
            if result.returncode:
                print(log.read_text()[-8000:])
                raise SystemExit(result.returncode)
        finally:
            backend.terminate(); backend.wait(timeout=10)
            if sshd:
                sshd.terminate(); sshd.wait(timeout=10)


if __name__ == '__main__':
    main()
