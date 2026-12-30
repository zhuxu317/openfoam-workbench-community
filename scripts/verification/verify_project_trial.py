"""Read a selected v0.12.8 Project run without launching a guest or loading a Case."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[2]
if __name__ == '__main__':
    sys.path[:0] = [str(ROOT / 'backend'), str(ROOT)]

from fastapi import HTTPException
from core.case_configuration import safe_path
from scripts import project_channel_trial, project_ventola_trial

ADAPTERS = {'channel': project_channel_trial, 'ventola': project_ventola_trial}
REFERENCE = ROOT / 'frontend/src/lib/verified-trials.json'


def _read(root, name, limit):
    path = safe_path(root, name)
    if not path.is_file() or not 0 < path.stat().st_size <= limit:
        raise ValueError(f'Missing or oversized evidence in {name}.')
    return path.read_bytes()


def _hashes(root, kind):
    hashes = {}
    for stage in ('mesh', 'solve'):
        for command in ADAPTERS[kind].commands(stage):
            name = 'log.' + command[0]
            data = _read(root, stage + '/' + name, 4_000_000)
            log = data.decode('utf-8')
            args = re.findall(r'(?m)^Exec\s*:\s*(?:\S*/)?(.+)$', log)
            if (len(args) != 1 or tuple(args[0].split()) != command or not log.rstrip().endswith('\nEnd')
                    or 'FOAM FATAL' in log or not re.search(r'(?m)^Build\s*:.*\bOPENFOAM=2306\b', log)):
                raise ValueError(f'Incomplete or mismatched v2306 log in {name}.')
            hashes[name] = hashlib.sha256(data).hexdigest()
    if kind == 'channel':
        monitors = [f'{k}/0/surfaceFieldValue.dat' for k in project_channel_trial.MONITORS]
    else:
        monitors = [f'air/{side}_mass/0/surfaceFieldValue.dat' for side in ('inlet', 'outlet')]
        prefix = 'aluminium/ofw_plan_max_T/0/'
        monitors += [prefix + name for name in ('volFieldValue.dat', 'surfaceFieldValue.dat')
                     if safe_path(root, 'solve/postProcessing/' + prefix + name).exists()]
    for name in monitors:
        data = _read(root, 'solve/postProcessing/' + name, 64_000)
        key = Path(name).parents[1].name + '_' + Path(name).stem
        hashes[key] = hashlib.sha256(data).hexdigest()
    return hashes


def _compare(result, label):
    reference = json.loads(REFERENCE.read_text(encoding='utf-8'))[result['kind']]
    if result['kind'] == 'channel':
        expected = next((p for p in reference['points'] if p['id'] == label), None)
        if expected is None:
            raise ValueError('Select DP1, DP2 or DP3 for a channel run.')
        expected = {**expected, 'steps': reference['steps'], 'time_s': reference['time_s']}
    elif label == 'ventola':
        expected = reference
    else:
        raise ValueError('Select ventola for a Ventola run.')
    diffs = []
    for k, value in result['solve'].items():
        if isinstance(value, float):
            matches = math.isclose(value, expected[k], rel_tol=1e-7, abs_tol=1e-12)
        else:
            matches = value == expected[k]
        if not matches:
            diffs.append(k)
    if any(reference['mesh'][k] != v for k, v in result['mesh'].items()):
        diffs.append('mesh')
    hashes = {key: value for key, value in expected['sha256'].items() if key != 'inputs'}
    return dict(reference=label, readings_match=not diffs, different_readings=diffs,
                identical_evidence=hashes == result['sha256'])


def verify(root: Path, kind: str, compare: str | None = None) -> dict:
    if root.is_symlink() or not root.is_dir() or kind not in ADAPTERS:
        raise ValueError('Select an ordinary run directory and a supported trial.')
    root = root.resolve(strict=True)
    hashes = _hashes(root, kind)
    mesh = ADAPTERS[kind].summarize(root / 'mesh', 'mesh')
    solve = ADAPTERS[kind].summarize(root / 'solve', 'solve')
    if hashes != _hashes(root, kind):
        raise ValueError('Evidence changed while reading. Select a finished run.')
    mesh.pop('stage')
    solve.pop('stage')
    solve.pop('series', None)
    if kind == 'channel':
        a, b = solve['inlet_flow_m3_s'], solve['outlet_flow_m3_s']
    else:
        a, b = -solve['inlet_mass_kg_s'], solve['outlet_mass_kg_s']
        if a <= 0 or b <= 0:
            raise ValueError('Check signed inlet and outlet mass flow.')
    data = dict(kind=kind, runtime='OpenCFD v2306', mesh=mesh, solve=solve,
                imbalance_pct=100 * abs(a - b) / a, sha256=hashes,
                scope='Startup evidence only. Inputs, convergence and design targets are unverified.')
    if compare:
        data['comparison'] = _compare(data, compare)
    return data


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run', type=Path, help='A specific completed run containing mesh/ and solve/.')
    parser.add_argument('--kind', required=True, choices=ADAPTERS)
    parser.add_argument('--compare', choices=['DP1', 'DP2', 'DP3', 'ventola'])
    args = parser.parse_args(argv)
    try:
        result = verify(args.run, args.kind, args.compare)
        print(json.dumps(result, indent=2, allow_nan=False))
    except (HTTPException, OSError, ValueError):
        parser.error('Check the selected run, file sizes, links, log completeness and comparison point.')
    return int(bool(args.compare and not result['comparison']['readings_match']))


if __name__ == '__main__':
    sys.exit(main())
