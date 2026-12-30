"""Review literal declarations, then compare their regional fields and mesh evidence."""
from __future__ import annotations

from collections import Counter, defaultdict
from itertools import product
import math
from pathlib import Path

from fastapi import HTTPException

from core.blockmesh_import import parse_blockmesh_summary, parse_blockmesh_text, _poly_mesh_patch_catalog
from core.case_fields import field_catalog, native_regions, MAX_TEXT
from core.native_geometry_preview import native_mesh_files
from core.case_paths import safe_case_file
from core.tutorial_projects import read_project

VENTOLA = 'electronics-cooling-ventola'
HEX_FACES = ((0, 1, 2, 3), (4, 5, 6, 7), (0, 4, 5, 1), (1, 5, 6, 2), (2, 6, 7, 3), (3, 7, 4, 0))


def _box(vertices, ids, region):
    points = [tuple(vertices[i]) for i in ids]
    axes = [sorted(set(axis)) for axis in zip(*points)]
    if (any(len(axis) != 2 or not all(map(math.isfinite, axis)) for axis in axes)
            or set(points) != set(product(*axes))
            or any(not any(len({points[i][axis] for i in face}) == 1 for axis in range(3))
                   for face in HEX_FACES)):
        return None
    return {'region': region, 'min': [a[0] for a in axes], 'max': [a[1] for a in axes]}


def _declarations(case, regions, relative, region, review):
    path = safe_case_file(case, relative)
    if not path.is_file():
        return []
    if path.stat().st_size > MAX_TEXT:
        raise ValueError('Block dictionary exceeds inspection limit')
    return _inspect_blocks(parse_blockmesh_summary(path), regions, relative, region, review)


def _inspect_blocks(source, regions, relative, region, review):
    if not source['literal_hex'] or source['block_count'] > 2048 or source['patch_count'] > 256:
        raise ValueError('Requires a complete, straight literal block dictionary')
    incidence = defaultdict(list)
    block_sides = review.get('block_sides') if regions else None
    side_refs = {}
    boxes = []
    for block in source['blocks']:
        owner = region or (block.get('cell_zone') if regions else '')
        if regions and owner not in regions:
            raise ValueError('Unknown cell-zone assignment')
        ids = block['vertex_ids']
        if len(set(ids)) != 8 or max(ids) >= source['vertex_count'] or min(block['cell_counts']) <= 0:
            raise ValueError('Invalid block')
        boxes.append(_box(source['vertices'], ids, owner))
        review['estimated_cells'] += math.prod(block['cell_counts'])
        for face in HEX_FACES:
            key = tuple(sorted(ids[i] for i in face))
            incidence[key].append(owner)
            if block_sides is not None and boxes[-1]:
                points = [source['vertices'][i] for i in key]
                axis = next(a for a in range(3) if len({v[a] for v in points}) == 1)
                high = int(points[0][axis] == boxes[-1]['max'][axis])
                side_refs[owner, key] = [len(review['blocks']) + len(boxes) - 1, axis, high]
    if all(boxes):
        review['blocks'].extend(boxes)
    else:
        review['issues'].append('non_orthogonal_blocks')
    external = {face: sides[0] for face, sides in incidence.items() if len(sides) == 1}
    if any(len(sides) > 2 for sides in incidence.values()):
        review['issues'].append('non_manifold')
    declared = Counter()
    names = set()
    patches = []
    for patch in source['patches']:
        if patch['name'] in names:
            review['issues'].append('duplicate_patch')
        names.add(patch['name'])
        counts = Counter()
        for face in patch['source_faces']:
            key = tuple(sorted(face))
            if key not in external:
                review['issues'].append('unmatched_face')
                continue
            declared[key] += 1
            owner = external[key]
            counts[owner] += 1
            if (owner, key) in side_refs:
                block_sides.setdefault(f"{owner}/{patch['name']}", []).append(side_refs[owner, key])
        if not counts:
            review['issues'].append('empty_patch')
        for owner, count in sorted(counts.items()):
            patches.append({k: v for k, v in patch.items() if k not in {'id', 'source_faces'}} |
                           {'region': owner, 'source_face_count': count, 'provenance': relative})
    review['external_faces'] += len(external)
    review['missing_faces'] += len(set(external) - declared.keys())
    review['duplicate_faces'] += sum(n - 1 for n in declared.values())
    contacts = Counter()
    for key, owners in incidence.items():
        if len(owners) != 2 or owners[0] == owners[1]:
            continue
        contacts[tuple(sorted(owners))] += 1
        for a, b in (owners, owners[::-1]):
            if (a, key) in side_refs:
                block_sides.setdefault(f'{a}/{a}_to_{b}', []).append(side_refs[a, key])
    for (left, right), count in contacts.items():
        review['interface_faces'] += count
        for a, b in ((left, right), (right, left)):
            patches.append({'name': f'{a}_to_{b}', 'region': a, 'mesh_patch_type': 'mappedWall',
                            'sample_region': b, 'sample_patch': f'{b}_to_{a}', 'interface': True,
                            'source_face_count': count, 'provenance': relative + ' · cellZones'})
    return patches


def _planned(case, tutorial, review):
    from core import cht_plate
    from core.case_configuration import read_config
    config = read_config(case)
    if not config or (case / 'constant/polyMesh').exists() or (case / 'mesh.msh').exists():
        return
    rows = []
    if tutorial == 'cht-two-layer-tutorial':
        if (config.solver_profile != cht_plate.PROFILE or config.boundaries or cht_plate.inputs(config)[1]
                or any((case / folder / region / entry).exists() for region in ('air', 'plate')
                       for folder, entry in (('constant', 'polyMesh'), ('system', 'blockMeshDict')))):
            return
        recipe = cht_plate.files(config)
        review['regions'] = ['air', 'plate']
        for region in review['regions']:
            summary = parse_blockmesh_text(recipe[f'system/{region}/blockMeshDict'])
            for row in _inspect_blocks(summary, review['regions'], cht_plate.ADAPTER, region, review):
                key = row['name'] + '_temperature'
                row['parameters'] = {key: config.parameters[key]} if key in config.parameters else {}
                rows.append(row)
        contacts = sum(row['source_face_count'] for row in rows if row.get('sample_region'))
        review['external_faces'] -= contacts
        review['interface_faces'] = contacts // 2
    else:
        for boundary in config.boundaries:
            rows.append({'name': boundary.name, 'region': '', 'target': boundary.target,
                         'parameters': boundary.parameters, 'provenance': '.prepfoam_configuration.json'})
    if len({(row['region'], row['name']) for row in rows}) != len(rows):
        review['issues'].append('duplicate_patch')
        return
    for row in rows:
        row.update(id=f"{row['region']}/{row['name']}" if row['region'] else row['name'],
                   planned=True, generated=False, fields={}, missing_fields=[], issues=[],
                   parameters={key: {'value': p.value, 'unit': p.unit} for key, p in row['parameters'].items()})
    review.update(planned=True, patches=rows)


def _fields(case, region, rows):
    from core.solver_field_catalog import matching_block
    names = {row['name'] for row in rows}

    def inspect(field, text, evidence):
        if not evidence:
            return {}
        entries = {tuple(item['path']): item['value'] for item in evidence['entries'] if item['literal']}
        for row in rows:
            block, kind = matching_block(evidence['blocks'], row['name'], row, names)
            if not block:
                continue
            path = tuple(block['path'])
            condition = entries.get((*path, 'type'))
            if condition:
                row['fields'][field['field']] = {'type': condition, 'selector': kind}
        return {}

    catalog = field_catalog(case, region=region, inspect=inspect)
    for row in rows:
        row['missing_fields'] = [f['field'] for f in catalog['fields'] if f['field'] not in row['fields']]
        if row['missing_fields']:
            row['issues'].append('missing_fields')


def _physical(rows, review):
    lookup = {(p['region'], p['name']): p for p in rows}
    for row in rows:
        fields = {name: value['type'] for name, value in row['fields'].items()}
        if row['mesh_patch_type'] in ('mappedWall', 'cyclic', 'cyclicAMI'):
            other = lookup.get((row.get('sample_region') or row['region'], row.get('sample_patch') or row.get('neighbour_patch')))
            if (not other or (other.get('sample_patch') or other.get('neighbour_patch')) != row['name']
                    or (other.get('sample_region') or other['region']) != row['region']
                    or other['mesh_patch_type'] != row['mesh_patch_type']
                    or (row['mesh_patch_type'] == 'mappedWall' and row.get('mesh_face_count') != other.get('mesh_face_count'))):
                row['issues'].append('interface_pair')
        if review['adapter'] != 'ventola-v1':
            continue
        if row.get('sample_region'):
            checks = {'T': 'compressible::turbulentTemperatureCoupledBaffleMixed'}
        else:
            checks = {('air', 'inlet'): {'U': 'fixedValue', 'T': 'fixedValue'},
                      ('air', 'outlet'): {'U': 'pressureInletOutletVelocity', 'p_rgh': 'fixedValue'},
                      ('air', 'walls'): {'U': 'noSlip'},
                      ('aluminium', 'heat_source'): {'T': 'externalWallHeatFluxTemperature'},
                      ('aluminium', 'insulated_base'): {'T': 'zeroGradient'},
                      ('aluminium', 'walls'): {'T': 'zeroGradient'}}.get((row['region'], row['name']))
        if not checks or any(fields.get(k) != v for k, v in checks.items()):
            row['issues'].append('review_condition')
        if row['region'] == 'aluminium' and row['name'] == 'walls':
            row['issues'].append('confirm_solid_walls')
    if review['adapter'] == 'ventola-v1':
        expected = {(a, b) for a, names in [('air', ['inlet', 'outlet', 'walls', 'air_to_aluminium']),
                                           ('aluminium', ['walls', 'heat_source', 'insulated_base', 'aluminium_to_air'])]
                    for b in names}
        if set(lookup) != expected:
            review['issues'].append('ventola_coverage')


def boundary_review(case: Path, *, fields=True, include_surfaces=False):
    result = {'adapter': None, 'regions': [], 'blocks': [], 'patches': [], 'issues': [],
              'external_faces': 0, 'interface_faces': 0, 'missing_faces': 0,
              'duplicate_faces': 0, 'estimated_cells': 0}
    if include_surfaces:
        # References into the reviewed boxes: [block index, axis, low/high].
        result['block_sides'] = {}
    try:
        project = read_project(case) or {}
        tutorial = project.get('tutorial_id')
        if tutorial == VENTOLA:
            result['adapter'] = 'ventola-v1'
        if not result['adapter'] and not (case / 'system/blockMeshDict').is_file() and not (case / 'constant/regionProperties').is_file():
            if fields and tutorial in ('cht-two-layer-tutorial', 'car-aero-tutorial', 'datacenter-cooling-tutorial'):
                _planned(case, tutorial, result)
            return result
        regions = result['regions'] = [r['name'] for r in native_regions(case)
                                       if r['source'] == 'constant/regionProperties']
        if len(regions) > 32:
            raise ValueError('Too many regions')
        files = [('system/blockMeshDict', '')]
        if tutorial == 'fm-cartons-tutorial' and 'region0' in regions:
            # The historical gas dictionary and its fields live at the case root.
            result['historical_root'] = True
            regions = []
        if regions and not (case / files[0][0]).is_file():
            files = [(f'system/{name}/blockMeshDict', name) for name in regions]
        declared = {}
        for relative, region in files:
            for row in _declarations(case, regions, relative, region, result):
                key = row['region'], row['name']
                if key in declared:
                    result['issues'].append('duplicate_patch')
                declared[key] = row
        if result['duplicate_faces'] or result['missing_faces']:
            result['issues'].append('face_coverage')
        if not declared and not result['adapter']:
            return result
        for region in regions or ['']:
            observed = _poly_mesh_patch_catalog(case, region=region)
            complete = bool(observed and native_mesh_files(case, region=region))
            actual = {p['name']: p for p in observed}
            if len(actual) != len(observed):
                result['issues'].append('duplicate_patch')
            rows = []
            names = [name for r, name in declared if r == region]
            for name in names + sorted(actual.keys() - set(names)):
                source, mesh = declared.get((region, name)), actual.get(name)
                issues = []
                if mesh and not source:
                    issues.append('undeclared')
                if mesh and not complete:
                    issues.append('incomplete_mesh')
                if not mesh and (observed or (case / 'constant' / region / 'polyMesh').exists()):
                    issues.append('missing_mesh_patch')
                if mesh and source and any(source.get(k) != mesh.get(k) for k in
                                           ('mesh_patch_type', 'sample_region', 'sample_patch', 'neighbour_patch')):
                    issues.append('mesh_mismatch')
                row = {**(source or {}), **(mesh or {}), 'region': region, 'id': f'{region}/{name}' if region else name,
                       'fields': {}, 'issues': issues, 'generated': bool(mesh and complete),
                       'declared_type': source['mesh_patch_type'] if source else None}
                rows.append(row)
            if fields and rows:
                _fields(case, region, rows)
            result['patches'].extend(rows)
        if fields:
            _physical(result['patches'], result)
        result['issues'] = sorted(set(result['issues']))
        if result['issues']:
            result['blocks'] = []
    except (HTTPException, ValueError, OSError, IndexError, OverflowError):
        result.update(blocks=[], patches=[], issues=['unsupported_dictionary'])
    finally:
        if result['issues'] or not result.get('block_sides'):
            result.pop('block_sides', None)
    return result
