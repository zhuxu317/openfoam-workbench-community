#!/usr/bin/env python3
"""Compile disposable Properties review fixtures; optionally run bounded v2206 smoke."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import signal
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = {
    'laminar-channel': ('pimple-laminar-box-v1', 'pimpleFoam'),
    'sst-backward-step': ('simple-sst-backward-step-v1', 'simpleFoam'),
    'heated-air-box': ('buoyant-perfect-gas-box-v1', 'buoyantPimpleFoam'),
}


def sha(content):
    return hashlib.sha256(content).hexdigest()


def compile_examples(output):
    sys.path.insert(0, str(ROOT / 'backend'))
    from core.case_configuration import Configuration
    from core.case_preparation import ADAPTERS

    output.mkdir(parents=True, exist_ok=False)
    manifest = {'kind': 'properties-disposable-v1', 'cases': {}, 'source_hashes': {}}
    for name in ('backend/core/case_preparation.py', 'backend/core/rans_step.py',
                 'backend/core/case_configuration.py'):
        manifest['source_hashes'][name] = sha((ROOT / name).read_bytes())
    for name, (adapter_id, application) in EXAMPLES.items():
        source = ROOT / 'examples/properties-review' / name / 'configuration.json'
        configuration = Configuration.model_validate_json(source.read_text())
        adapter = ADAPTERS[adapter_id]
        _, findings = adapter.inputs(configuration)
        if findings:
            raise ValueError(f'{name}: {findings}')
        files = adapter.files(configuration)
        folder = output / name
        for relative, text in files.items():
            path = folder / relative
            if not path.resolve().is_relative_to(folder.resolve()):
                raise ValueError('Input path escapes disposable fixture')
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding='utf-8')
        (folder / 'configuration.json').write_bytes(source.read_bytes())
        manifest['cases'][name] = {'application': application, 'adapter': adapter_id,
            'configuration_sha256': sha(source.read_bytes()),
            'inputs': {relative: sha((folder / relative).read_bytes()) for relative in files}}
    (output / 'acceptance-manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
    return manifest


def run_command(folder, bashrc, command, log):
    script = f'source {shlex.quote(str(bashrc))} >/dev/null 2>&1 && cd {shlex.quote(str(folder))} && exec {shlex.join(command)}'
    started = time.monotonic()
    with log.open('w') as stream:
        process = subprocess.Popen(['bash', '-c', script], stdout=stream,
            stderr=subprocess.STDOUT, start_new_session=True)
        try:
            code = process.wait(timeout=120)
            return {'exit_code': code, 'seconds': round(time.monotonic() - started, 3), 'log': log.name}
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGTERM)
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait()
            return {'exit_code': None, 'timeout': True, 'seconds': round(time.monotonic() - started, 3), 'log': log.name}


def verify_native(output, bashrc):
    manifest = json.loads((output / 'acceptance-manifest.json').read_text())
    if manifest.get('kind') != 'properties-disposable-v1' or set(manifest['cases']) != set(EXAMPLES):
        raise ValueError('Not a Properties disposable fixture set')
    report = {'scope': 'mesh, strict checkMesh and bounded solver startup; no convergence or quantitative CFD validation',
              'runtime_bashrc': str(bashrc), 'cases': {}, 'source_hashes': manifest['source_hashes']}
    for name, (_, application) in EXAMPLES.items():
        folder = output / name
        entry = manifest['cases'][name]
        if folder.is_symlink() or (folder / 'constant/polyMesh').exists():
            raise ValueError(f'{name}: fixture is not fresh')
        if entry['application'] != application:
            raise ValueError('Unexpected solver application')
        for relative, expected in entry['inputs'].items():
            path = folder / relative
            if path.is_symlink() or not path.resolve().is_relative_to(folder.resolve()) or sha(path.read_bytes()) != expected:
                raise ValueError(f'{name}: changed compiled input {relative}')
        steps = []
        for stage, command in [('mesh', ['blockMesh']), ('checkMesh', ['checkMesh', '-allGeometry', '-allTopology']), ('startup', [application])]:
            result = run_command(folder, bashrc, command, folder / f'acceptance-{stage}.log')
            steps.append({'stage': stage, **result})
            if result['exit_code'] != 0:
                break
        changed = [relative for relative, expected in entry['inputs'].items() if sha((folder / relative).read_bytes()) != expected]
        log = (folder / 'acceptance-mesh.log').read_text(errors='replace')
        match = re.search(r'\bnCells:\s*(\d+)', log)
        quality = folder / 'acceptance-checkMesh.log'
        mesh_ok = quality.exists() and 'Mesh OK.' in quality.read_text(errors='replace')
        report['cases'][name] = {'application': application, 'stages': steps, 'cells': int(match[1]) if match else None,
            'strict_mesh_ok': mesh_ok, 'input_files_unchanged': not changed, 'changed_inputs': changed,
            'passed': len(steps) == 3 and all(step['exit_code'] == 0 for step in steps) and mesh_ok and not changed}
        (output / 'acceptance-results.json').write_text(json.dumps(report, indent=2) + '\n')
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--verify-compiled', action='store_true')
    parser.add_argument('--bashrc', type=Path)
    args = parser.parse_args()
    if args.verify_compiled:
        if os.name != 'posix' or not args.bashrc or not args.bashrc.is_file():
            parser.error('Native verification requires Linux and an explicit installed v2206 bashrc')
        report = verify_native(args.output.resolve(), args.bashrc.resolve())
        print(json.dumps(report, indent=2))
        return 0 if all(case['passed'] for case in report['cases'].values()) else 1
    if args.bashrc:
        parser.error('Use --verify-compiled for native execution')
    manifest = compile_examples(args.output.resolve())
    print(json.dumps({'compiled': list(manifest['cases']), 'output': str(args.output.resolve())}))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
