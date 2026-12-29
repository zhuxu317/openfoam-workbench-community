#!/usr/bin/env python3
"""Local machine setup, diagnostics and launch; never install tools or run CFD."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CONFIG = ROOT / '.workbench-machine.json'
CONFIG_SCHEMA = 2
TOOLS = ('backend_python', 'viz_python', 'build123d_python', 'openfoam_root', 'fm_firefoam_root',
         'openscad', 'freecad_cmd', 'paraview', 'blender', 'codex')
ENV_KEYS = {'viz_python': 'PREPFOAM_VIZ_PYTHON', 'openfoam_root': 'PREPFOAM_OPENFOAM_ROOT',
            'build123d_python': 'PREPFOAM_BUILD123D_PYTHON',
            'fm_firefoam_root': 'PREPFOAM_FM_FIREFOAM_ROOT', 'openscad': 'PREPFOAM_OPENSCAD_CMD',
            'freecad_cmd': 'PREPFOAM_FREECAD_CMD'}


def normalized_path(value):
    if value is None:
        return None
    if not isinstance(value, str) or not value:
        raise ValueError('Tool paths must be nonempty strings or null')
    path = str(Path(value).expanduser().absolute())
    # Some existing OpenFOAM shell adapters do not quote all path expansions.
    if not re.fullmatch(r'/[A-Za-z0-9_./+@-]+', path):
        raise ValueError('Use tool paths without whitespace, shell metacharacters or non-ASCII characters')
    return path


def validate_config(data):
    if not isinstance(data, dict) or data.get('schema_version') not in (1, CONFIG_SCHEMA) or set(data) != {'schema_version', 'tools'}:
        raise ValueError('Expected a versioned machine tool configuration')
    keys = set(TOOLS) - {'build123d_python'} if data['schema_version'] == 1 else set(TOOLS)
    if not isinstance(data['tools'], dict) or set(data['tools']) != keys:
        raise ValueError('Unknown or missing tool keys; use init to create the template')
    return {'schema_version': CONFIG_SCHEMA, 'tools': {key: normalized_path(data['tools'].get(key)) for key in TOOLS}}


def load_config(path):
    return validate_config(json.loads(path.read_text()))


def environment(config):
    env = os.environ.copy()
    for key, variable in ENV_KEYS.items():
        env[variable] = config['tools'][key] or str(ROOT / '.workbench-unconfigured' / key)
    stock = Path(env['PREPFOAM_OPENFOAM_ROOT'])
    fm = Path(env['PREPFOAM_FM_FIREFOAM_ROOT'])
    env['PREPFOAM_OPENFOAM_BASHRC'] = str(stock / 'etc/bashrc')
    env['PREPFOAM_TUTORIAL_ROOTS'] = os.pathsep.join((str(stock / 'tutorials'), str(fm / 'runs')))
    if config['tools']['codex']:
        env['PATH'] = str(Path(config['tools']['codex']).parent) + os.pathsep + env.get('PATH', '')
    return env


def checked_command(command, env):
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=30, env=env)
        return {'ok': result.returncode == 0, 'returncode': result.returncode,
                'output': (result.stdout + result.stderr)[-4000:]}
    except (OSError, subprocess.TimeoutExpired) as error:
        return {'ok': False, 'error': str(error)}


def doctor(config, probe=False):
    checks = []
    tools = config['tools']
    env = environment(config)
    for key, value in tools.items():
        if value is None:
            checks.append({'tool': key, 'status': 'not_configured', 'required_for':
                           'backend' if key == 'backend_python' else 'geometry_studio' if key == 'build123d_python' else 'geometry' if key in ('viz_python', 'openscad') else 'optional'})
            continue
        path = Path(value)
        valid = (path / 'etc/bashrc').is_file() if key == 'openfoam_root' else (
            (path / 'OpenFOAM-v2306/etc/bashrc').is_file() and
            (path / 'FireFOAM-v2306/build/bin/fireFoam').is_file()
        ) if key == 'fm_firefoam_root' else path.is_file() and os.access(path, os.X_OK)
        row = {'tool': key, 'path': value, 'status': 'found' if valid else 'missing',
               'scope': 'external-only; not a native importer' if key in ('paraview', 'blender') else 'runtime'}
        if valid and probe and key in ('backend_python', 'viz_python', 'build123d_python'):
            modules = {'backend_python': ['fastapi', 'uvicorn', 'multipart', 'pydantic_settings', 'httpx', 'websockets'],
                       'viz_python': ['numpy', 'pyvista', 'vtk', 'gmsh', 'meshio', 'trimesh', 'PIL', 'pydantic'],
                       'build123d_python': ['build123d', 'OCP', 'numpy', 'trimesh']}[key]
            code = 'import importlib,json,sys; names=' + repr(modules) + '; print(sys.version); print(json.dumps({n:getattr(importlib.import_module(n),"__version__","imported") for n in names}))'
            row['probe'] = checked_command([value, '-c', code], env)
        elif valid and probe and key in ('openfoam_root', 'fm_firefoam_root'):
            bashrc = path / ('etc/bashrc' if key == 'openfoam_root' else 'OpenFOAM-v2306/etc/bashrc')
            expected = 'v2206' if key == 'openfoam_root' else 'v2306'
            code = 'profile=$1; expected=$2; set --; source "$profile" >/dev/null 2>&1 || exit 1; printf "version=%s\\n" "$WM_PROJECT_VERSION"; test "$WM_PROJECT_VERSION" = "$expected" || exit 2; for tool in blockMesh snappyHexMesh checkMesh foamToVTK; do command -v "$tool" || exit 3; done'
            row['probe'] = checked_command(['bash', '--noprofile', '--norc', '-c', code, 'workbench-doctor', str(bashrc), expected], env)
        if 'probe' in row and not row['probe']['ok']:
            row['status'] = 'probe_failed'
        checks.append(row)
    for tool in ('node', 'npm'):
        found = shutil.which(tool)
        checks.append({'tool': tool, 'path': found, 'status': 'found' if found else 'missing',
                       **({'probe': checked_command([found, '--version'], env)} if probe and found else {})})
    checks.append({'tool': 'frontend_dependencies', 'status': 'found' if (ROOT / 'frontend/node_modules').is_dir() else 'missing'})
    errors = [row['tool'] for row in checks if row['status'] in ('missing', 'probe_failed') or
              (row['tool'] == 'backend_python' and row['status'] == 'not_configured') or
              ('probe' in row and not row['probe']['ok'])]
    found = {row['tool']: row['status'] == 'found' and row.get('probe', {}).get('ok', True) for row in checks}
    readiness = {name: all(found.get(key, False) for key in required) for name, required in {
        'web_dependencies': ('backend_python', 'node', 'npm', 'frontend_dependencies'),
        'geometry_studio_dependencies': ('build123d_python',),
        'openscad_geometry_dependencies': ('viz_python', 'openscad'),
        'stock_mesh_dependencies': ('viz_python', 'openfoam_root'),
        'fm_fire_dependencies': ('viz_python', 'fm_firefoam_root'),
    }.items()}
    return {'checks': checks, 'errors': errors, 'probe_enabled': probe, 'dependency_readiness': readiness,
            'limitations': ['File presence is not ABI or solver validation.',
                            'No native Blender import, ParaView GUI launch, CFD or mesh generation.',
                            'The legacy stock tool probe targets v2206. Check other releases in Project Environment.',
                            'A detected historical FM installation does not enable execution.']}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', type=Path, default=DEFAULT_CONFIG)
    sub = parser.add_subparsers(dest='action', required=True)
    init = sub.add_parser('init', help='Create a local tool-path template; refuse overwrite')
    for key in TOOLS:
        init.add_argument('--' + key.replace('_', '-'))
    check = sub.add_parser('doctor', help='Check configured paths, not credentials')
    check.add_argument('--probe', action='store_true', help='Import Python modules and source trusted OpenFOAM bashrc files; no solver')
    launch = sub.add_parser('run', help='Launch a local development process using this configuration')
    launch.add_argument('target', choices=('backend', 'frontend', 'web', 'codex'))
    launch.add_argument('--port', type=int)
    launch.add_argument('--backend-port', type=int, help='API port for frontend or web')
    args = parser.parse_args()
    try:
        if args.action == 'init':
            values = {key: getattr(args, key) for key in TOOLS}
            values['backend_python'] = values['backend_python'] or sys.executable
            for key, command in [('openscad', 'openscad'), ('codex', 'codex')]:
                values[key] = values[key] or shutil.which(command)
            data = validate_config({'schema_version': CONFIG_SCHEMA, 'tools': values})
            with args.config.open('x', encoding='utf-8') as handle:
                json.dump(data, handle, indent=2, sort_keys=True)
                handle.write('\n')
            print(f'Created {args.config}. Review paths, then run doctor --probe. No software installed.')
            return 0
        config = load_config(args.config)
        if args.action == 'doctor':
            report = doctor(config, args.probe)
            print(json.dumps(report, indent=2))
            return 1 if report['errors'] else 0
        env = environment(config)
        if args.port is not None and not 1 <= args.port <= 65535:
            raise ValueError('Port must be between 1 and 65535')
        if args.target == 'backend':
            python = config['tools']['backend_python']
            if not python:
                raise ValueError('Configure backend_python first')
            command = [python, '-m', 'uvicorn', 'main:app', '--app-dir', str(ROOT / 'backend'), '--host', '127.0.0.1', '--port', str(args.port or 8000)]
            env['PREPFOAM_INSTANCE_LOCK'] = '1'
            env['PREPFOAM_BACKEND_PORT'] = str(args.port or 8000)
            os.chdir(ROOT)
        elif args.target in ('frontend', 'web'):
            if args.backend_port is not None:
                if not 1 <= args.backend_port <= 65535:
                    raise ValueError('Invalid backend port')
                env['PREPFOAM_BACKEND_URL'] = f'http://127.0.0.1:{args.backend_port}'
            if args.target == 'web' and not (ROOT / 'frontend/dist/index.html').is_file():
                raise ValueError('Build the frontend first: npm --prefix frontend run build')
            command = [env.get('PREPFOAM_NPM_PATH', 'npm'), 'run', 'preview' if args.target == 'web' else 'dev',
                       '--', '--host', '127.0.0.1', '--port', str(args.port or 5173), '--strictPort']
            os.chdir(ROOT / 'frontend')
        else:
            if not config['tools']['codex']:
                raise ValueError('Configure codex executable first')
            command = [config['tools']['codex']]
            os.chdir(ROOT)
        os.execvpe(command[0], command, env)
    except (ValueError, OSError) as error:
        print(f'workbench: {error}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
