"""Rebuild the pinned YACV viewer in a separate directory, never in the app tree."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import subprocess
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
REVISION = '5d2c0cd5fec8c94f0f5c245bfe18863cde4746c6'
SOURCE_SHA256 = '6a9daf96a4b47857f3370947f4d12c127889ffb0262dc37ed7d684df50e8005f'
GIZMO_SHA256 = '477fa37684a1225c8ee69f747ee0b9e016fdac2b1bfaaf3deb3804b3cb960363'


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_state(workdir, state):
    (workdir / 'build.json').write_text(json.dumps(state, indent=2) + '\n', encoding='utf-8')


def prepare(args):
    if digest(args.source_archive) != SOURCE_SHA256 or digest(args.gizmo_archive) != GIZMO_SHA256:
        raise ValueError('Source archive checksum mismatch')
    args.workdir.mkdir(parents=True, exist_ok=False)
    source = args.workdir / 'source'
    source.mkdir()
    with ZipFile(args.source_archive) as archive:
        if archive.comment.decode() != REVISION or sum(item.file_size for item in archive.infolist()) > 20_000_000:
            raise ValueError('Unexpected upstream source archive')
        for item in archive.infolist():
            parts = PurePosixPath(item.filename).parts[1:]
            if not parts:
                continue
            path = source.joinpath(*parts).resolve()
            if not path.is_relative_to(source.resolve()) or (item.external_attr >> 16) & 0o170000 == 0o120000:
                raise ValueError('Unsafe upstream archive entry')
            if item.is_dir():
                path.mkdir(parents=True, exist_ok=True)
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(item) as incoming, path.open('wb') as outgoing:
                    shutil.copyfileobj(incoming, outgoing)
    patch = HERE / 'workbench.patch'
    subprocess.run(['git', 'apply', '--check', str(patch)], cwd=source, check=True)
    subprocess.run(['git', 'apply', str(patch)], cwd=source, check=True)
    (source / '.vendor').mkdir()
    shutil.copy2(args.gizmo_archive, source / '.vendor/gizmo.tar.gz')
    tracked = ['package.json', 'yarn.lock', 'vite.config.ts', 'frontend/misc/settings.ts',
               'frontend/tools/Selection.vue', 'frontend/tools/Tools.vue', 'frontend/App.vue',
               'frontend/models/Model.vue', 'frontend/misc/scene.ts', '.vendor/gizmo.tar.gz']
    state = {'upstream': 'https://github.com/yeicor-3d/yet-another-cad-viewer', 'version': '0.12.1',
             'revision': REVISION, 'source_sha256': SOURCE_SHA256, 'gizmo_sha256': GIZMO_SHA256,
             'patch_sha256': digest(patch), 'source_files': {name: digest(source / name) for name in tracked},
             'small_build': True, 'status': 'prepared'}
    write_state(args.workdir, state)
    print(json.dumps({'status': 'prepared', 'workdir': str(args.workdir)}))


def checked_state(workdir):
    state = json.loads((workdir / 'build.json').read_text())
    if state['revision'] != REVISION or state['patch_sha256'] != digest(HERE / 'workbench.patch'):
        raise ValueError('Build provenance differs from the current source patch')
    for name, expected in state['source_files'].items():
        if digest(workdir / 'source' / name) != expected:
            raise ValueError(f'Prepared source changed: {name}')
    return state


def build(args):
    state = checked_state(args.workdir)
    env = {**os.environ, 'YACV_SMALL_BUILD': 'true', 'YACV_SOURCE_REVISION': REVISION,
           'npm_config_cache': str(args.workdir / 'npm-cache')}
    prefix = [args.npm, 'exec', '--yes', '--package=yarn@1.22.22', '--', 'yarn']
    with (args.workdir / 'build.log').open('a', encoding='utf-8') as log:
        for command in [['install', '--frozen-lockfile', '--non-interactive', '--network-timeout', '20000',
                         '--registry', 'https://registry.npmjs.org'], ['build']]:
            state['status'] = 'running'; state['command'] = command
            write_state(args.workdir, state)
            print(json.dumps({'stage': command[0], 'log': str(args.workdir / 'build.log')}), flush=True)
            result = subprocess.run(prefix + command, cwd=args.workdir / 'source', env=env, stdout=log, stderr=subprocess.STDOUT)
            if result.returncode:
                state['status'] = 'failed'; write_state(args.workdir, state)
                raise RuntimeError(f'YACV {command[0]} failed; inspect build.log')
    checked_state(args.workdir)
    state['status'] = 'built'
    state['node'] = subprocess.check_output(['node', '--version'], text=True).strip()
    state['artifacts'] = {p.relative_to(args.workdir / 'source/dist').as_posix(): digest(p)
                          for p in (args.workdir / 'source/dist').rglob('*') if p.is_file() and p.suffix != '.map'}
    write_state(args.workdir, state)
    print(json.dumps({'status': 'built', 'files': len(state['artifacts'])}))


def export(args):
    state = checked_state(args.workdir)
    if state['status'] != 'built' or not state.get('artifacts'):
        raise ValueError('A successful build is required')
    args.output.mkdir(parents=True, exist_ok=False)
    for name, expected in state['artifacts'].items():
        source = args.workdir / 'source/dist' / name
        if digest(source) != expected:
            raise ValueError('Built artifact changed: ' + name)
        target = args.output / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
    bridge = ROOT / 'frontend/public/yacv/workbench-bridge.js'
    shutil.copy2(bridge, args.output / bridge.name)
    shutil.copy2(args.workdir / 'source/LICENSE', args.output / 'YACV-LICENSE')
    html = args.output / 'index.html'
    html.write_text(html.read_text(encoding='utf-8').replace('</head>', '  <script type="module" src="./workbench-bridge.js"></script>\n</head>'), encoding='utf-8')
    state['artifacts'] = {p.relative_to(args.output).as_posix(): digest(p) for p in args.output.rglob('*') if p.is_file()}
    state['status'] = 'exported'
    write_state(args.output, state)
    print(json.dumps({'status': 'exported', 'output': str(args.output), 'files': len(state['artifacts'])}))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['prepare', 'build', 'export'])
    parser.add_argument('--workdir', required=True, type=Path)
    parser.add_argument('--source-archive', type=Path)
    parser.add_argument('--gizmo-archive', type=Path)
    parser.add_argument('--output', type=Path)
    parser.add_argument('--npm', default='npm')
    args = parser.parse_args()
    args.workdir = args.workdir.resolve()
    if args.action == 'prepare' and (not args.source_archive or not args.gizmo_archive):
        parser.error('prepare requires both checked archives')
    if args.action == 'export' and not args.output:
        parser.error('export requires a new output directory')
    {'prepare': prepare, 'build': build, 'export': export}[args.action](args)


if __name__ == '__main__':
    main()
