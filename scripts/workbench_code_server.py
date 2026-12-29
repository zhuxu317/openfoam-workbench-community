#!/usr/bin/env python3
"""Manage an optional, password-protected, loopback-only code-server user service."""
from __future__ import annotations

import argparse
import json
import os
import re
import secrets
import shutil
import subprocess
from pathlib import Path
from urllib.request import urlopen


SERVICE = 'openfoam-workbench-code-server.service'
CONFIG = Path.home() / '.config/openfoam-workbench/code-server.yaml'
UNIT = Path.home() / '.config/systemd/user' / SERVICE


def run(*args):
    return subprocess.run(args, check=True, text=True, capture_output=True)


def binary_path(raw):
    resolved = shutil.which(raw)
    if not resolved:
        raise SystemExit('code-server binary not found; install a versioned upstream release first')
    path = Path(resolved).resolve()
    version = run(str(path), '--version').stdout.splitlines()[0]
    if not version.startswith('4.'):
        raise SystemExit(f'unsupported code-server version: {version}')
    return path, version


def write_new(path, content, mode):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
    with os.fdopen(fd, 'w') as stream:
        stream.write(content)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['install', 'upgrade', 'start', 'status', 'remove'])
    parser.add_argument('--binary', default='code-server')
    parser.add_argument('--port', type=int, default=8680)
    parser.add_argument('--workspace-root', type=Path, default=Path(__file__).resolve().parents[1] / 'data/cases')
    args = parser.parse_args()
    if args.action in ('install', 'upgrade'):
        if not 1024 <= args.port <= 65535:
            raise SystemExit('choose a non-privileged loopback port')
        binary, version = binary_path(args.binary)
        workspace_root = args.workspace_root.resolve()
        if not workspace_root.is_dir():
            raise SystemExit('workspace root must be an existing directory')
        if args.action == 'install' and (CONFIG.exists() or UNIT.exists()):
            raise SystemExit('Workbench IDE service/config already exists; nothing was overwritten')
        if args.action == 'upgrade' and (not CONFIG.exists() or not UNIT.exists()):
            raise SystemExit('install the Workbench IDE service before upgrading')
        if args.action == 'install':
            password = secrets.token_urlsafe(32)
            write_new(CONFIG, f'bind-addr: 127.0.0.1:{args.port}\nauth: password\npassword: {json.dumps(password)}\ncert: false\n', 0o600)
        else:
            config = CONFIG.read_text()
            if f'bind-addr: 127.0.0.1:{args.port}\n' not in config or 'auth: password\n' not in config:
                raise SystemExit('existing config differs; inspect it manually instead of overwriting credentials')
        unit_text = ('[Unit]\nDescription=OpenFOAM Workbench optional code-server\nAfter=network.target\n'
                     '[Service]\nType=simple\n'
                     f'ExecStart={json.dumps(str(binary))} --config {json.dumps(str(CONFIG))} '
                     f'--ignore-last-opened {json.dumps(str(workspace_root))}\nRestart=on-failure\n'
                     '[Install]\nWantedBy=default.target\n')
        if args.action == 'install':
            write_new(UNIT, unit_text, 0o644)
        else:
            temp = UNIT.with_suffix('.new')
            write_new(temp, unit_text, 0o644)
            os.replace(temp, UNIT)
        run('systemctl', '--user', 'daemon-reload')
        run('systemctl', '--user', 'enable', '--now', SERVICE) if args.action == 'install' else run('systemctl', '--user', 'restart', SERVICE)
        print(f'{args.action}ed {version}; loopback port {args.port}; password remains in {CONFIG} (0600)')
        print(f'Configure PREPFOAM_CODE_SERVER_PORT={args.port} for the matching Workbench backend.')
    elif args.action == 'start':
        run('systemctl', '--user', 'start', SERVICE)
        print('Started managed code-server service')
    elif args.action == 'remove':
        if UNIT.exists():
            run('systemctl', '--user', 'disable', '--now', SERVICE)
            UNIT.unlink()
            run('systemctl', '--user', 'daemon-reload')
        print(f'Service removed; credential/config retained at {CONFIG}; Case files and code-server binary untouched')
    else:
        if not UNIT.exists() or not CONFIG.exists():
            print('not_installed')
            return
        active = subprocess.run(['systemctl', '--user', 'is-active', SERVICE], text=True, capture_output=True).stdout.strip()
        match = re.search(r'^bind-addr: 127\.0\.0\.1:(\d+)$', CONFIG.read_text(), re.MULTILINE)
        if not match:
            raise SystemExit('managed code-server config is no longer loopback-only; inspect it manually')
        try:
            with urlopen(f'http://127.0.0.1:{match.group(1)}/healthz', timeout=1) as response:
                health = response.status
        except OSError:
            health = 'unreachable'
        print(f'service={active} loopback_health={health} login_and_websocket=not_checked')


if __name__ == '__main__':
    main()
