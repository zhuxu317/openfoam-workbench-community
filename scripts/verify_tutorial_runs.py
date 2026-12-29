"""Read-only checks on completed, isolated stock OpenFOAM Tutorial runs."""

import argparse
import hashlib
import json
import math
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))

from core import cht_plate, cht_verification, rans_step
from core.case_check import mesh_log_evidence
from core.case_configuration import Configuration


def sample_rows(path, width, end, interval=1):
    rows = []
    for line in path.read_text().splitlines():
        if not line.strip() or line.lstrip().startswith('#'):
            continue
        row = list(map(float, line.replace('(', ' ').replace(')', ' ').split()))
        if (len(row) != width + 1 or row[0] != (len(rows) + 1) * interval
                or not all(math.isfinite(x) for x in row)):
            raise ValueError(f'Invalid sample or iteration in {path}')
        rows.append(row[1:])
    if len(rows) * interval != end or not rows:
        raise ValueError(f'Incomplete samples in {path}')
    return rows


def verify_files(root, expected, version, solver, end, regions):
    digests = {}
    for name, content in sorted(expected.items()):
        if (root / name).read_bytes() != content:
            raise ValueError(f'{name} differs from the reference Tutorial')
        digests[name] = hashlib.sha256(content).hexdigest()
    log = (root / f'log.{solver}').read_text()
    steps = re.findall(r'(?m)^Time = (\S+)', log)
    if (not re.search(rf'\bOPENFOAM={version}\b', log) or 'FOAM FATAL' in log
            or re.findall(r'(?m)^Exec\s*:\s*(\S+)', log) != [solver]
            or not re.search(r'(?m)^End\s*$', log)
            or steps != [str(i) for i in range(1, end + 1)]):
        raise ValueError(f'Expected an uninterrupted {solver} v{version} run through {end}')
    mesh = mesh_log_evidence((root / 'log.checkMesh').read_text())
    observed = {r['region']: r['cells'] for r in mesh['regions']}
    if (not mesh['check_mesh_ok'] or len(mesh['regions']) != len(regions)
            or observed != regions):
        raise ValueError(f'Expected checked mesh {regions}, got {observed}')
    return dict(solver=solver, version=version, iteration=end, cells=mesh['cells'],
                inputs_sha256=hashlib.sha256(json.dumps(digests, sort_keys=True).encode()).hexdigest(),
                log_sha256=hashlib.sha256(log.encode()).hexdigest())


def generated(module, compiler):
    config = Configuration.model_validate(module.example_configuration())
    return config, {key: text.encode() for key, text in compiler(config).items()}


def step(root):
    _, expected = generated(rans_step, rans_step.step_files)
    evidence = verify_files(root, expected, '2206', 'simpleFoam', 50, {'': 2544})
    base = root / 'postProcessing'
    flows = []
    for patch in ('inlet', 'outlet'):
        path = base / f'{patch}Flow/0/surfaceFieldValue.dat'
        header = path.read_text().splitlines()[:5]
        if not any(f'patch {patch}' in line for line in header) or 'sum(phi)' not in header[-1]:
            raise ValueError(f'Unexpected flow monitor for {patch}')
        flows.append(sample_rows(path, 1, 50)[-1][0])
    inlet, outlet = flows
    if not inlet < 0 < outlet:
        raise ValueError('Unexpected direction at the inlet or outlet')
    probe = base / 'downstream/0'
    velocity = sample_rows(probe / 'U', 3, 50)
    pressure = sample_rows(probe / 'p', 1, 50)
    return dict(**evidence, scope='startup only', relative_flux_imbalance=abs((inlet+outlet)/inlet),
                probe_U_m_s=velocity[-1], probe_p_m2_s2=pressure[-1][0],
                inlet_m3_s=inlet, outlet_m3_s=outlet)


def plate(root):
    config, expected = generated(cht_plate, cht_plate.files)
    evidence = verify_files(root, expected, '2306', 'chtMultiRegionSimpleFoam', 1000,
                            {'air': 160, 'plate': 160})
    return {**evidence, **cht_verification.audit(root, config)}


def cooling(root):
    src = ROOT / 'examples/tutorial-projects/electronics-cooling-ventola/case'
    expected = {str(f.relative_to(src)): f.read_bytes() for part in ('0', 'constant', 'system')
                for f in (src / part).rglob('*') if f.is_file()}
    evidence = verify_files(root, expected, '2306', 'chtMultiRegionSimpleFoam', 300,
                            {'air': 1407580, 'aluminium': 33234})
    inputs = json.loads((src / 'sources/reproduction-inputs.json').read_text())['inputs']
    base = root / 'postProcessing'

    def monitor(name, region='air'):
        return [r[0] for r in sample_rows(base / region / name / '0/surfaceFieldValue.dat', 1, 300, 10)]

    inlet, outlet = (monitor(f'{p}_mass')[-1] for p in ('inlet', 'outlet'))
    if not inlet < 0 < outlet:
        raise ValueError('Unexpected mass flux sign')
    ti, to = (monitor(f'{p}_temperature')[-1] for p in ('inlet', 'outlet'))
    source = monitor('source_temperature', 'aluminium')
    power = heat_flows(base / 'aluminium/interface_flux/0/wallHeatFlux.dat', 300)
    # Reference enthalpy to inlet temperature so that mass drift is not counted as heat.
    gain = outlet * inputs['Cp'] * (to - ti)
    return dict(**evidence, scope='single-grid pilot', source_temperature_K=source,
                inlet_K=ti, outlet_K=to, inlet_kg_s=inlet, outlet_kg_s=outlet,
                relative_mass_imbalance=abs((inlet + outlet) / inlet), heat_source_W=power['heat_source'],
                solid_to_air_W=-power['aluminium_to_air'], sensible_gain_W=gain,
                relative_energy_gap=abs(gain / inputs['power_W'] - 1),
                relative_solid_imbalance=abs(1 + power['aluminium_to_air'] / power['heat_source']))


def heat_flows(path, end):
    flux = path.read_text().splitlines()
    power = {}
    for patch in ('heat_source', 'aluminium_to_air'):
        rows = [r for s in flux if (r := s.split()) and r[1:2] == [patch]]
        if (len(rows) != end or any(
                len(row) != 5 or float(row[0]) != index
                or not all(math.isfinite(float(v)) for v in row[2:])
                for index, row in enumerate(rows, 1))):
            raise ValueError(f'Incomplete {patch} heat flow')
        power[patch] = float(rows[-1][-1])
    if not power['heat_source'] > 0 > power['aluminium_to_air']:
        raise ValueError('Unexpected heat flow direction')
    return power


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    checks = {'step': step, 'plate': plate, 'cooling': cooling}
    parser.add_argument('tutorial', choices=checks)
    parser.add_argument('directory', type=Path)
    args = parser.parse_args()
    result = checks[args.tutorial](args.directory.resolve(strict=True))
    print(json.dumps(result, indent=2, allow_nan=False))
    if result.get('status') == 'failed':
        sys.exit(1)
