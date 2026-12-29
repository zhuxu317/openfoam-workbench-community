#!/usr/bin/env python3
"""Reproducible geometry-only landscape study; never copies a computational mesh."""
import argparse
import json
from pathlib import Path
import shutil

import numpy as np
import pyvista as pv
import trimesh

from build_showcase_demos import compile_scad, module_record, points_in_ring, write_binary_stl, write_json
from build_thu_demo import building_code, footprint_code


def raw_elevation(x, y):
    return 0.6 * np.sin(x / 110) + 0.7 * y / 420 + 1.3 * np.exp(-((x + 150) ** 2 + (y - 230) ** 2) / 9000)


def terrain(xy, pads):
    xy = np.asarray(xy)
    z = raw_elevation(xy[:, 0], xy[:, 1])
    nearest = np.full(len(xy), np.inf)
    for lo, hi, level in pads:
        d = np.linalg.norm(np.maximum(np.maximum(lo - xy, xy - hi), 0), axis=1)
        active = d < nearest
        w = np.clip((d - 4) / 12, 0, 1)
        w = w * w * (3 - 2 * w)
        z[active] = (level * (1 - w) + raw_elevation(xy[:, 0], xy[:, 1]) * w)[active]
        nearest[active] = d[active]
    return z


def detailed_building(item, photo_detail=False):
    points = np.asarray(item['rings_m'][0])
    lo, hi = points.min(axis=0), points.max(axis=0)
    name = item['name']
    code = building_code(item).removesuffix(name + '();\n')
    if name == 'Old_Tsinghua_School':
        width, depth = hi - lo
        rise = 4 if photo_detail else 2
        # The ridge is a stated demonstration assumption, not a recovered roof survey.
        wedge = f'translate([{lo[0]},{lo[1]},{item["height_m"]-rise}]) rotate([90,0,90]) linear_extrude(height={width}) polygon([[0,0],[{depth},0],[{depth/2},{rise}]]);'
        code = f'module {name}(){{linear_extrude(height={item["height_m"]-rise}){footprint_code(item["rings_m"])} intersection(){{linear_extrude(height={item["height_m"]+1}){footprint_code(item["rings_m"])} ' + wedge + '}}\n'
    additions = []
    if name in ('Tsinghua_Auditorium', 'Old_Tsinghua_School'):
        cx = (lo[0] + hi[0]) / 2
        width = min(16, (hi[0] - lo[0]) * 0.65)
        for i in range(6):
            additions.append(f'translate([{cx-width/2},{lo[1]-3+i*0.45},-0.08]) cube([{width},{3.15-i*0.45},{0.08+(i+1)*0.15}]);')
        if name == 'Tsinghua_Auditorium':
            for x in np.linspace(cx - width/2 + 1, cx + width/2 - 1, 4):
                additions.append(f'translate([{x},{lo[1]-1.1},0.7]) cylinder(h=6.5,r=0.45,$fn=16);')
            additions.append(f'translate([{cx-width/2},{lo[1]-1.8},7.0]) cube([{width},2.3,0.65]);')
    cuts = []
    if photo_detail and name in ('Old_Tsinghua_School', 'Tsinghua_Auditorium'):
        for a, b in zip(points, np.roll(points, -1, axis=0)):
            length = np.linalg.norm(b-a)
            angle = np.degrees(np.arctan2(*(b-a)[::-1]))
            for distance in np.arange(2.5, length-2, 4.5):
                xy = a+(b-a)*distance/length
                for z in (2.0, 5.3):
                    cuts.append(f'translate([{xy[0]},{xy[1]},{z}]) rotate([0,0,{angle}]) translate([-0.6,-0.25,0]) cube([1.2,0.5,1.8]);')
        if name == 'Tsinghua_Auditorium':
            cx = (lo[0]+hi[0])/2
            additions.append(f'translate([{cx-7},{lo[1]+5},15.9]) rotate([90,0,0]) linear_extrude(height=6) polygon([[0,0],[14,0],[7,3.5]]);')
    return code + 'union(){difference(){union(){' + name + '();' + ''.join(additions) + '}' + ''.join(cuts) + '}}\n'


def validate(mesh):
    if not mesh.is_watertight or not mesh.is_winding_consistent or mesh.volume <= 0 or not np.isfinite(mesh.vertices).all():
        raise ValueError('Landscape geometry failed closedness/orientation/volume validation')
    return {'closed': True, 'volume_m3': float(mesh.volume), 'triangles': len(mesh.faces), 'bounds_m': mesh.bounds.tolist()}


def body_groups(modules):
    categories = {}
    for module in modules:
        name = module['name']
        group = 'Trees (visual only)' if module['display_only'] else name.replace('_', ' ') if name.startswith('Ground_') else 'Surrounding buildings' if name.startswith('Building_') else 'Historic landmarks'
        categories.setdefault(group, []).append(module['entity_id'])
    return [{'group_id': 'landscape:' + name.replace(' ', '_'), 'name': name,
             'entity_kind': 'body', 'member_ids': members} for name, members in sorted(categories.items())]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--base', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--report-dir', type=Path, required=True)
    parser.add_argument('--photo-detail', action='store_true')
    args = parser.parse_args()
    if args.output.exists() or args.report_dir.exists():
        raise FileExistsError('Use new output and report directories; existing data is never overwritten')
    args.output.mkdir(parents=True)
    args.report_dir.mkdir(parents=True)
    geometry_dir = args.output / '.prepfoam' / 'geometry'
    geometry_dir.mkdir(parents=True)
    source = args.output / 'source'
    source.mkdir()
    scene = json.loads((args.base / 'source' / 'scene.json').read_text())
    write_json(source / 'scene.json', scene)
    pads = []
    for item in scene['buildings']:
        p = np.asarray(item['rings_m'][0])
        lo, hi = p.min(axis=0), p.max(axis=0)
        c = (lo + hi) / 2
        pads.append((lo, hi, float(raw_elevation(*c))))
    settings = {'schema_version': 1, 'status': 'illustrative_not_surveyed', 'units': 'm',
                'terrain_expression': '0.6*sin(x/110)+0.7*y/420+1.3*exp(-((x+150)^2+(y-230)^2)/9000)',
                'foundation_flat_margin': 4, 'foundation_blend_distance': 12,
                'tree_grid': 17, 'tree_limit': 120, 'tree_height_range': [7, 10], 'crown_radius': 3,
                'stairs': {'count': 6, 'riser': 0.15, 'tread': 0.45},
                'boundary': 'No DEM, measured tree inventory, canopy drag, material model or computational mesh.'}
    settings['photo_detail'] = args.photo_detail
    settings['appearance_reference'] = 'https://www.tsinghua.edu.cn/zjqh/xyfg.htm'
    write_json(source / 'landscape-parameters.json', settings)
    modules, rendered, validation = [], [], {}

    def add(name, label, mesh, color, visual=False):
        validation[name] = validate(mesh)
        path = geometry_dir / (name + '.stl')
        write_binary_stl(mesh, path)
        record = module_record(args.output.name, name, label, path, display_only=visual,
                               source_kind='imported_cad', source_id='thu_landscape',
                               source_label='THU landscape study', source_provider='imported_cad')
        record['provenance_status'] = 'illustrative_landscape'
        record['display_color'] = [int(color[i:i+2], 16)/255 for i in (1, 3, 5)]
        record['appearance_provenance'] = 'photo-inspired illustrative RGB; not measured reflectance or CFD material'
        modules.append(record)
        rendered.append((name, mesh, color))
        if args.photo_detail and name in ('Old_Tsinghua_School', 'Tsinghua_Auditorium', 'Second_Gate'):
            centers = mesh.triangles_center
            z = centers[:, 2] - mesh.bounds[0, 2]
            triangle_z = mesh.triangles[:, :, 2] - mesh.bounds[0, 2]
            zmin, zmax = triangle_z.min(axis=1), triangle_z.max(axis=1)
            palette = np.full(len(mesh.faces), color, dtype='<U7')
            if name == 'Old_Tsinghua_School':
                palette[:] = '#747979'
                palette[zmin >= 8.0 - 1e-4] = '#9b5545'
                palette[(zmin > 7.5) & (zmax <= 8)] = '#e1ded2'
            elif name == 'Tsinghua_Auditorium':
                palette[zmin >= 23.0 - 1e-4] = '#7e9387'
                palette[(z > 15.8) & (z < 20) & (mesh.face_normals[:, 2] > 0.25)] = '#975645'
                front = mesh.triangles[:, :, 1].max(axis=1) < mesh.bounds[0, 1]+3.7
                columns = (mesh.triangles[:, :, 1].max(axis=1) < mesh.bounds[0, 1]+2.45) & (zmax < 7.5)
                trim = front & ((zmax < 1.2) | ((zmin > 7) & (zmax < 7.9)))
                palette[columns | trim] = '#dedbcf'
            else:
                palette[:] = '#deded5'
                palette[(mesh.face_normals[:, 2] < 0.2) & (zmax < 2)] = '#91948c'
            rendered.pop()
            for index, shade in enumerate(sorted(set(palette))):
                part = mesh.submesh([np.flatnonzero(palette == shade)], append=True)
                face_id = name + '_appearance_' + str(index)
                target = geometry_dir / (face_id + '.stl')
                write_binary_stl(part, target)
                record['faces'].append({'face_id': face_id, 'display_name': 'Appearance region '+str(index+1),
                    'stl_url': f'/results/static/{args.output.name}/.prepfoam/geometry/{face_id}.stl',
                    'stl_path': str(target.relative_to(args.output)), 'area_m2': float(part.area),
                    'display_color': [int(shade[i:i+2], 16)/255 for i in (1, 3, 5)],
                    'identity_status': 'display-only triangle classification, not persistent CAD topology'})
                rendered.append((name, part, shade))

    for item, (_, _, z) in zip(scene['buildings'], pads):
        definitions, call = detailed_building(item, args.photo_detail).rsplit('\nunion(){', 1)
        scad = definitions + f'\ntranslate([0,0,{z}]) union(){{' + call
        path, _ = compile_scad(scad, source / item['name'])
        mesh = trimesh.load_mesh(path)
        add(item['name'], item['label'], mesh, '#986a5b' if item['details'] else '#b0aea5')
        print('Validated', item['name'], flush=True)
    old = json.loads((args.base / 'THU_ASSETS.json').read_text())
    colors = {'Ground_General': '#c9c7bf', 'Ground_Green': '#7eaa62', 'Ground_Water': '#76b7c5', 'Ground_Recreation': '#b1ac8b'}
    for asset in old['surfaces']:
        if not asset['name'].startswith('Ground_'):
            continue
        mesh = trimesh.load_mesh(asset['path'])
        mesh.vertices[:, 2] += terrain(mesh.vertices[:, :2], pads)
        add(asset['name'], asset['label'], mesh, colors[asset['name']])
    candidates = np.array([[x, y] for x in np.arange(-211, 171, 17) for y in np.arange(-26, 371, 17)])
    accepted = np.zeros(len(candidates), dtype=bool)
    for item in scene['landcover']:
        if item['tags'].get('landuse') != 'forest':
            continue
        mask = points_in_ring(candidates, np.asarray(item['rings_m'][0]))
        for ring in item['rings_m'][1:]:
            mask &= ~points_in_ring(candidates, np.asarray(ring))
        accepted |= mask
    for lo, hi, _ in pads:
        accepted &= ~np.all((candidates >= lo - 7) & (candidates <= hi + 7), axis=1)
    positions = candidates[accepted][:settings['tree_limit']]
    crowns, trunks, trees = [], [], []
    for i, (xy, z) in enumerate(zip(positions, terrain(positions, pads))):
        height = 7 + (i % 4)
        crown = trimesh.creation.icosphere(subdivisions=2)
        crown.apply_scale([3, 3, height * 0.32])
        crown.apply_translation([*xy, z + height * 0.68])
        trunk = trimesh.creation.cylinder(radius=0.23, height=height * 0.6, sections=10)
        trunk.apply_translation([*xy, z + height * 0.3])
        crowns.append(crown); trunks.append(trunk)
        trees.append({'id': f'Tree_{i+1:03}', 'position_m': [*xy.tolist(), float(z)], 'height_m': height, 'status': 'illustrative_grid_in_osm_forest'})
    if crowns:
        add('Visual_Tree_Crowns', 'Tree canopies (illustrative)', trimesh.util.concatenate(crowns), '#44744c', True)
        add('Visual_Tree_Trunks', 'Tree trunks (illustrative)', trimesh.util.concatenate(trunks), '#796759', True)
    write_json(source / 'trees.json', trees)
    write_json(source / 'validation.json', validation)
    grid = np.array([[x, y] for x in np.linspace(-225, 180, 100) for y in np.linspace(-40, 380, 100)])
    levels = terrain(grid, pads)
    meta = {'schema_version': 1, 'case_name': args.output.name,
            'demo': {'title': 'Tsinghua Compact Landscape Study (illustrative)', 'solver_started': False},
            'workflow': {'caseName': args.output.name, 'solverConfig': {}, 'jobId': None,
                         'geometryGroups': body_groups(modules),
                         'geometry': {'case_path': str(args.output.resolve()), 'mesh_path': '', 'mesh_kind': '', 'nodes': 0, 'tets': 0,
                                      'domain': [405, 420, 110], 'patches': [], 'param_annotations': [],
                                      'params': {'source': 'hybrid_imported_cad_openscad', 'provider_status': 'geometry_preview',
                                                 'modules': modules, 'module_count': len(modules), 'mesh_pending': True,
                                                 'appearance_mode': 'source',
                                                 'mesh_backend': 'snappy', 'cell_size': 16,
                                                 'dimension_evidence': scene['dimension_evidence'],
                                                 'display_only_modules': [m['name'] for m in modules if m['display_only']],
                                                 'mesh_modules': [m['name'] for m in modules if not m['display_only']]}}}}
    write_json(args.output / '.viscfd_metadata.json', meta)
    write_json(args.report_dir / 'validation.json', {'objects': validation, 'trees': len(trees), 'terrain_range_m': [float(levels.min()), float(levels.max())], 'mesh_generated': False})
    pv.OFF_SCREEN = True
    def render(filename, names=None, front=False):
        plot = pv.Plotter(off_screen=True, window_size=(1400, 1000))
        plot.set_background('#f4f6f8')
        for name, mesh, color in rendered:
            if names and name not in names:
                continue
            plot.add_mesh(pv.wrap(mesh), color=color, smooth_shading=False)
        if front:
            plot.view_xz()
        else:
            plot.view_isometric()
        plot.reset_camera()
        plot.show(screenshot=str(args.report_dir / filename), auto_close=True)
    render('landscape.png')
    render('auditorium.png', {'Tsinghua_Auditorium'}, True)
    render('school.png', {'Old_Tsinghua_School'})
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(8, 7))
    field = ax.tricontourf(grid[:, 0], grid[:, 1], levels, levels=16, cmap='terrain')
    fig.colorbar(field, ax=ax, label='Illustrative relative elevation [m], NOT DEM')
    for item in scene['buildings']:
        p = np.asarray(item['rings_m'][0]); ax.fill(p[:, 0], p[:, 1], color='#333333')
    ax.set(xlabel='East [m]', ylabel='North [m]', title='Demonstration terrain with locally level foundations', aspect='equal')
    fig.savefig(args.report_dir / 'terrain.png', dpi=150); plt.close(fig)
    shutil.copy2(args.report_dir / 'landscape.png', args.output / 'cover.png')
    print(json.dumps({'case': str(args.output), 'objects': len(modules), 'trees': len(trees), 'elevation_m': [float(levels.min()), float(levels.max())]}))


if __name__ == '__main__':
    main()
