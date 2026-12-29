#!/usr/bin/env python3
"""Write two localhost-only systemd user units without enabling or replacing services."""
from __future__ import annotations

import argparse
from pathlib import Path
import shutil

from workbench import ROOT, load_config


def units(python: str, npm: str, backend_port: int, web_port: int) -> dict[str, str]:
    if not all(1 <= port <= 65535 for port in (backend_port, web_port)) or backend_port == web_port:
        raise ValueError('Choose two distinct valid localhost ports')
    for value in (python, npm, str(ROOT)):
        if '\n' in value or '"' in value:
            raise ValueError('Service paths cannot contain quotes or newlines')
    common = f'WorkingDirectory="{ROOT}"\n'
    backend = ('[Unit]\nDescription=OpenFOAM Workbench API\nAfter=network.target\n\n[Service]\n'
               f'{common}Environment="PREPFOAM_FRONTEND_PORT={web_port}"\n'
               'Environment="PREPFOAM_FRONTEND_MODE=preview"\n'
               f'ExecStart="{python}" "{ROOT}/scripts/workbench.py" run backend --port {backend_port}\n'
               'Restart=on-failure\nRestartSec=5\n\n[Install]\nWantedBy=default.target\n')
    web = ('[Unit]\nDescription=OpenFOAM Workbench Web\nAfter=openfoam-workbench-api.service\n'
           'Wants=openfoam-workbench-api.service\n\n[Service]\n'
           f'{common}Environment="PREPFOAM_NPM_PATH={npm}"\n'
           f'Environment="PREPFOAM_BACKEND_URL=http://127.0.0.1:{backend_port}"\n'
           f'ExecStart="{python}" "{ROOT}/scripts/workbench.py" run web --port {web_port}\n'
           'Restart=on-failure\nRestartSec=5\n\n[Install]\nWantedBy=default.target\n')
    return {'openfoam-workbench-api.service': backend, 'openfoam-workbench-web.service': web}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--backend-port', type=int, default=8000)
    parser.add_argument('--web-port', type=int, default=5173)
    parser.add_argument('--config', type=Path, default=ROOT / '.workbench-machine.json')
    parser.add_argument('--install', action='store_true', help='Write units; never overwrite existing units')
    args = parser.parse_args()
    config = load_config(args.config)
    python = config['tools']['backend_python']
    npm = shutil.which('npm')
    if not python or not npm:
        parser.error('Configure backend_python and install Node/npm first')
    files = units(python, npm, args.backend_port, args.web_port)
    target = Path.home() / '.config/systemd/user'
    for name, contents in files.items():
        if (target / name).exists():
            parser.error(f'{target / name} already exists; inspect it manually, no file was replaced')
        if not args.install:
            print(f'--- {name} ---\n{contents}')
    if args.install:
        target.mkdir(parents=True, exist_ok=True)
        created = []
        try:
            for name, contents in files.items():
                file = target / name
                with file.open('x', encoding='utf-8') as stream:
                    stream.write(contents)
                created.append(file)
        except OSError:
            for file in created:
                file.unlink()
            raise
        print('Created user units. Run systemctl --user daemon-reload and enable --now each service.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
