"""Opt-in real STL → typed labels → snappy → actual Patch/field audit.

Use --stage-only for GUI review, then --resume after explicit GUI confirmation.
Only new fixtures or this script's previously owned root may be written.
"""
from __future__ import annotations
import argparse
import base64
import json
import os
from pathlib import Path
import re
import shlex
import signal
import subprocess
import struct
import xml.etree.ElementTree as ET
import sys
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))
sys.path.insert(0, str(ROOT))


def bounded(command, log, timeout):
    with log.open('w') as output:
        process = subprocess.Popen(command, stdout=output, stderr=subprocess.STDOUT, start_new_session=True)
        try:
            return process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait()
            raise



def read_emitted_fields(case, patches):
    """Audit actual foamToVTK boundary values without a third-party VTK reader."""
    rows=[]
    for patch in patches:
        tree=ET.parse(case/'VTK'/(case.name+'_0')/'boundary'/(patch['name']+'.vtp')).getroot()
        if tree.get('byte_order')!='LittleEndian' or tree.get('header_type')!='UInt64' or tree.get('compressor'):
            raise RuntimeError('Unexpected VTK encoding in native acceptance')
        fields={}
        for array in tree.findall('./PolyData/Piece/CellData/DataArray'):
            name=array.get('Name')
            if name not in {'U','p','T'}:continue
            raw=base64.b64decode(array.text or '')
            length=struct.unpack_from('<Q',raw)[0]
            if len(raw)!=length+8:raise RuntimeError('Truncated native VTK field')
            code={'Float32':'f','Float64':'d'}[array.get('type')]
            values=struct.unpack('<'+code*(length//struct.calcsize(code)),raw[8:])
            components=int(array.get('NumberOfComponents','1'))
            if len(values)!=patch['mesh_face_count']*components:raise RuntimeError('Field/actual Patch face count mismatch')
            fields[name]={'min':[min(values[d::components]) for d in range(components)],'max':[max(values[d::components]) for d in range(components)]}
        if set(fields)!={'U','p','T'}:raise RuntimeError('Missing actual native field')
        expected={}
        if patch['name']=='inlet':expected['U']=[1,0,0]
        if patch['name']=='outlet':expected['p']=[0]
        if patch['mesh_patch_type']=='wall':expected['U']=[0,0,0]
        expected['T']=[350 if patch['name']=='heater' else 300]
        for name,value in expected.items():
            if fields[name]['min']!=value or fields[name]['max']!=value:
                raise RuntimeError('Field values reached the wrong emitted Patch')
        rows.append({'patch':patch['name'],'face_count':patch['mesh_face_count'],'fields':fields})
    return rows

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--bashrc', type=Path, required=True)
    parser.add_argument('--geometry-python', required=True)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--stage-only', action='store_true')
    modes.add_argument('--resume', action='store_true')
    args = parser.parse_args()
    args.root = args.root.resolve()
    receipt = args.root / 'acceptance.json'
    prior = json.loads(receipt.read_text()) if args.resume else None
    if args.resume:
        if len(prior) != 2 or {r['case'] for r in prior} != {str(args.root / k) for k in ('pipe', 'plate')}:
            raise RuntimeError('Not an owned STL acceptance root')
        receipt.with_name('acceptance.previous.json').write_text(receipt.read_text())
    else:
        args.root.mkdir(parents=True, exist_ok=False)
    os.environ['PREPFOAM_PLUGIN_DB'] = str(args.root / 'plugin.sqlite3')
    os.environ['PREPFOAM_JOB_DB'] = str(args.root / 'jobs.sqlite3')
    from core import case_paths, plugin_workspace as store, case_access
    from core.surface_partitions import mesh_regions, audit_mesh, sha256, state
    from core.blockmesh_import import patch_catalog
    from scripts.stl_boundary_fixture import create
    case_paths.DEFAULT_CASES_ROOT = args.root
    outputs = []
    for kind in ('pipe', 'plate'):
        case = args.root / kind
        original = case / 'geometry/Flow.stl' if args.resume else create(case, kind)
        digest = sha256(original)
        record = store.bind_case(case)
        if args.resume:
            previous = next(r for r in prior if r['case'] == str(case))
            if previous['source_hash'] != digest or previous['case_id'] != record['case_id']:
                raise RuntimeError('Fixture source or identity changed')
            saved = state(case)['bodies'].get('Flow')
            if not saved:
                raise RuntimeError('Review and confirm the staged proposal in the GUI before resuming')
            proposed = saved
        else:
            def execute(command, confirm=False):
                return store.execute('accept-stl', {
                    'case_id': record['case_id'], 'expected_revision': case_access.revision(case),
                    'request_id': uuid4().hex, 'preview': not confirm, 'confirm': confirm,
                    'action': {'kind': 'surface_regions', 'command': command},
                })
            info = execute({'mode': 'inspect', 'body_name': 'Flow'})['result']
            groups = [
                {'name': 'inlet', 'role': 'inlet', 'selector': {'mode': 'plane', 'normal': [-1, 0, 0], 'point': [0, 0, 0]}},
                {'name': 'outlet', 'role': 'outlet', 'selector': {'mode': 'plane', 'normal': [1, 0, 0], 'point': [3 if kind == 'pipe' else 2, 0, 0]}},
            ]
            if kind == 'plate':
                groups.append({'name': 'heater', 'role': 'wall', 'intent': 'Heated area on top plane', 'selector': {
                    'mode': 'plane', 'normal': [0, 0, 1], 'point': [0, 0, .5],
                    'lower': [.55, .55, .49], 'upper': [1.45, 1.45, .51],
                }})
            proposed = execute({'mode': 'preview', 'body_name': 'Flow', 'source_hash': info['source_hash'],
                'domain_kind': 'fluid_boundary', 'regions': groups,
                'remainder': {'name': 'walls' if kind == 'pipe' else 'insulated'}})['result']
            if not args.stage_only:
                confirmed = execute({'mode': 'apply', 'body_name': 'Flow', 'preview_id': proposed['preview_id']}, confirm=True)
                if confirmed['status'] != 'applied':
                    raise RuntimeError(confirmed)
        output = {'case': str(case), 'case_id': record['case_id'], 'source_hash': digest, 'proposed': proposed, 'solver_executed': False}
        if args.stage_only:
            outputs.append({**output, 'status': 'awaiting_gui_review'})
            continue
        mapping = mesh_regions(case, [('Flow', original)])
        setup = [args.geometry_python, str(ROOT / 'scripts/snappy_setup_freeform.py'), '--dst', str(case),
            '--stl', 'Flow=' + str(original), '--partition-regions-json', json.dumps(mapping), '--cell-size', '0.35',
            '--surf-lo', '2', '--surf-hi', '2', '--pad-xy', '.35', '--pad-z-bottom', '.35', '--pad-z-top', '.35',
            '--min-refinement-cells', '0', '--location-in-mesh', '1', '0.5', '0.25']
        if bounded(setup, case / 'setup.log', 40):
            raise RuntimeError('Surface setup failed')
        def native(argv, name=None, timeout=120):
            name = name or argv[0]
            command = 'source ' + shlex.quote(str(args.bashrc)) + ' && cd ' + shlex.quote(str(case)) + ' && ' + shlex.join(argv)
            return bounded(['bash', '-c', command], case / ('log.' + name), timeout)
        exits = {}
        for argv in (['blockMesh'], ['surfaceFeatureExtract'], ['snappyHexMesh', '-overwrite'], ['checkMesh', '-allGeometry', '-allTopology']):
            name = argv[0]
            exits[name] = native(argv)
            if exits[name] and name != 'checkMesh':
                raise RuntimeError((kind, name, exits[name]))
        audit = audit_mesh(case, mapping)
        patches = patch_catalog(case, {'patches': [], 'vertices': []})
        (case / '0').mkdir(exist_ok=True)
        for field, cls, dims, value in [
            ('U', 'volVectorField', '[0 1 -1 0 0 0 0]', '(0 0 0)'),
            ('p', 'volScalarField', '[0 2 -2 0 0 0 0]', '0'),
            ('T', 'volScalarField', '[0 0 0 1 0 0 0]', '300'),
        ]:
            entries = []
            for patch in patches:
                name, typ, val = patch['name'], 'zeroGradient', ''
                if field == 'U' and name == 'inlet': typ, val = 'fixedValue', 'value uniform (1 0 0);'
                elif field == 'U' and patch['mesh_patch_type'] == 'wall': typ = 'noSlip'
                elif field == 'p' and name == 'outlet': typ, val = 'fixedValue', 'value uniform 0;'
                elif field == 'T' and name == 'heater': typ, val = 'fixedValue', 'value uniform 350;'
                entries.append(name + ' { type ' + typ + '; ' + val + ' }')
            (case / '0' / field).write_text('FoamFile { version 2.0; format ascii; class ' + cls + '; object ' + field + '; }\n'
                'dimensions ' + dims + ';\ninternalField uniform ' + value + ';\nboundaryField {\n' + '\n'.join(entries) + '\n}\n')
            if native(['foamDictionary', '0/' + field, '-entry', 'boundaryField', '-value'], 'field-' + field, 10):
                raise RuntimeError('Field dictionary rejected')
            text = (case / ('log.field-' + field)).read_text()
            if any(p['name'] not in text for p in patches):
                raise RuntimeError('Field missing emitted patch')
        # Instantiates actual OpenFOAM field classes and Patch BCs; no time integration.
        exits['foamToVTK'] = native(['foamToVTK', '-fields', '(U p T)', '-time', '0', '-no-point-data'], timeout=40)
        if exits['foamToVTK']:
            raise RuntimeError('Actual mesh/field read failed; see log.foamToVTK')
        patches = patch_catalog(case, {'patches': [], 'vertices': []})
        actual_values=read_emitted_fields(case,patches)
        if sha256(original) != digest:
            raise RuntimeError('Original STL changed')
        quality = (case / 'log.checkMesh').read_text()
        failed = re.search(r'Failed\s+(\d+)\s+mesh checks', quality)
        outputs.append({**output, 'status': 'mesh_and_field_audited', 'audit': audit, 'patches': patches,
            'native_exits': exits, 'mesh_quality_passed': 'Mesh OK.' in quality and not failed,
            'failed_mesh_checks': int(failed[1]) if failed else None, 'quality_log': str(case / 'log.checkMesh'),
            'field_audits': ['U', 'p', 'T'], 'actual_field_values':actual_values, 'resume_used_saved_labels': args.resume})
    receipt.write_text(json.dumps(outputs, indent=2) + '\n')
    print(json.dumps(outputs))


if __name__ == '__main__':
    main()
