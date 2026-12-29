#!/usr/bin/env python3
"""Stage a bounded, geometry-only THU mesh; explicitly publish a checked demo."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import sys

from build_showcase_demos import (
    ROOT, SNAPPY_SETUP, SNAPPY_RUN, V2306_BASHRC, run, last_json,
    check_basic_mesh, export_mesh_vtk, render_case, write_json,
)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--publish', action='store_true')
    parser.add_argument('--illustrate', action='store_true')
    args = parser.parse_args()
    case = ROOT / 'data/cases/showcase_thu_compact_photo_v3'
    stage = case / '.prepfoam/mesh-trials/local-v1'
    sidecar = case / '.viscfd_metadata.json'
    if args.illustrate:
        import pyvista as pv
        pv.OFF_SCREEN = True
        output = case / 'tutorial/mesh-v1'
        output.mkdir(parents=True, exist_ok=True)
        boundary = case / 'VTK/local-v1_0/boundary'
        for filename, selected in [('campus-mesh.png', None), ('auditorium-mesh.png', 'Tsinghua_Auditorium'),
                                   ('school-mesh.png', 'Old_Tsinghua_School'), ('gate-mesh.png', 'Second_Gate')]:
            plot = pv.Plotter(off_screen=True, window_size=(1400, 950))
            plot.set_background('white')
            for path in sorted(boundary.glob('*.vtp')):
                if path.stem in ('Ceiling', 'Atmosphere_Open') or selected and path.stem != selected:
                    continue
                color = '#a4b695' if path.stem.startswith('Ground_') else '#b5c9d4'
                plot.add_mesh(pv.read(path), color=color, show_edges=True, edge_color='#46525a', line_width=.4)
            plot.view_isometric()
            plot.camera.up = (0, 0, 1)
            plot.reset_camera()
            plot.screenshot(str(output / filename))
            plot.close()
        return
    if args.publish:
        report = json.loads((stage / 'THU_PHOTO_MESH_REPORT.json').read_text())
        if not report['ordinary_check']['mesh_ok']:
            raise RuntimeError('Ordinary mesh check failed; trial retained, not published')
        if hashlib.sha256(sidecar.read_bytes()).hexdigest() != report['metadata_sha256']:
            raise RuntimeError('Case metadata changed during meshing; review before publishing')
        current = json.loads(sidecar.read_text())
        for module in current['workflow']['geometry']['params']['modules']:
            if module['name'] in report['source_hashes']:
                path = case / module['stl_path']
                if hashlib.sha256(path.read_bytes()).hexdigest() != report['source_hashes'][module['name']]:
                    raise RuntimeError('Source geometry changed during meshing')
        destinations = ['constant', 'system', 'VTK', 'preview', '.viscfd_mesh_kind', 'THU_PHOTO_MESH_REPORT.json']
        if any((case / name).exists() for name in destinations):
            raise RuntimeError('Refusing to replace existing mesh artifacts')
        for name in ['constant', 'system', 'VTK', 'preview']:
            shutil.copytree(stage / name, case / name)
        for log in stage.glob('log.*'):
            if (case / log.name).exists():
                raise RuntimeError('Existing log would be overwritten')
            shutil.copy2(log, case / log.name)
        shutil.copy2(stage / 'THU_PHOTO_MESH_REPORT.json', case / 'THU_PHOTO_MESH_REPORT.json')
        shutil.copy2(sidecar, stage / 'metadata.before-mesh.json')
        metadata = json.loads(sidecar.read_text())
        geometry = metadata['workflow']['geometry']
        setup, quality = report['setup'], report['quality']
        geometry.update(nodes=quality['n_points'], tets=quality['n_cells'], patches=quality['patches'],
                        mesh_kind='snappyHexMesh', domain=setup['domain_size'])
        geometry['params'].update(
            mesh_pending=False, mesh_backend='snappy', cell_size=12,
            surface_levels=report['requested_surface_levels'],
            domain_bounds={'min': setup['domain_min'], 'max': setup['domain_max']},
            mesh_quality={'severity': 'pass' if report['strict_mesh_ok'] else 'warn',
                          'strict_full_check_passed': report['strict_mesh_ok'],
                          'check_mode': 'full', 'metrics': quality})
        pending = stage / 'metadata.after-mesh.json'
        write_json(pending, metadata)
        shutil.copy2(pending, sidecar)
        (case / '.viscfd_mesh_kind').write_text('snappyHexMesh\n')
        print(json.dumps({'published': str(case), 'cells': quality['n_cells']}))
        return

    stage.mkdir(parents=True, exist_ok=False)
    original = sidecar.read_bytes()
    metadata = json.loads(original)
    modules = [m for m in metadata['workflow']['geometry']['params']['modules']
               if not m.get('display_only') and m.get('enabled', True)]
    landmarks = {'Old_Tsinghua_School', 'Tsinghua_Auditorium', 'Second_Gate'}
    levels = {m['name']: [2, 2] if m['name'].startswith('Ground_') else
              [5, 5] if m['name'] in landmarks else [4, 4] for m in modules}
    command = [sys.executable, str(SNAPPY_SETUP), '--dst', str(stage),
               '--pad-xy', '0', '--pad-z-bottom', '0', '--pad-z-top', '100',
               '--cell-size', '12', '--mesh-strategy', 'draft', '--surf-lo', '2', '--surf-hi', '2',
               '--surface-levels-json', json.dumps(levels), '--min-refinement-cells', '20',
               '--n-cells-between-levels', '3', '--surface-snap', 'on',
               '--location-in-mesh', '0', '0', '60']
    sources = {}
    for module in modules:
        path = (case / module['stl_path']).resolve()
        if not path.is_relative_to(case) or not path.is_file():
            raise ValueError('Surface outside Case or missing')
        sources[module['name']] = hashlib.sha256(path.read_bytes()).hexdigest()
        command.extend(['--stl', module['name'] + '=' + str(path)])
    write_json(stage / 'request.json', {'source_hashes': sources, 'levels': levels,
               'base_cell_m': 12, 'nproc': 4, 'solver_started': False})
    setup = last_json(run(command, timeout=300).stdout)
    quality = last_json(run([sys.executable, str(SNAPPY_RUN), '--case', str(stage),
                            '--nproc', '4', '--check-mode', 'full', '--bashrc', str(V2306_BASHRC)],
                           timeout=1800).stdout)
    ordinary = check_basic_mesh(stage)
    report = {'metadata_sha256': hashlib.sha256(original).hexdigest(),
              'setup': setup, 'quality': quality, 'ordinary_check': ordinary,
              'strict_mesh_ok': 'Mesh OK.' in (stage / 'log.checkMesh').read_text(),
              'requested_surface_levels': levels, 'source_hashes': sources,
              'solver_started': False, 'trees': 'display-only, excluded',
              'limitations': ['Illustrative geometry/terrain, not validated wind domain.',
                              'Shallow recesses and steps are below local mesh resolution.']}
    background = [setup['domain_size'][i] / setup[key] for i, key in enumerate(('nx', 'ny', 'nz'))]
    report['nominal_axis_spacing_m'] = {str(level): [v / 2**level for v in background] for level in (0, 2, 4, 5)}
    write_json(stage / 'THU_PHOTO_MESH_REPORT.json', report)
    export_mesh_vtk(stage)
    render_case(stage)
    print(json.dumps(report), flush=True)


if __name__ == '__main__':
    main()
