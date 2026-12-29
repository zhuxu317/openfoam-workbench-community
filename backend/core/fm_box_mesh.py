"""Deterministic coarse snappy mesh inputs for explicit box-envelope trials.

This is geometry preparation only. A visual envelope is never promoted to a
physical boundary without the caller's explicit trial authorization.
"""
from __future__ import annotations

import math
import re


_WORD = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")


def _vector(value, label):
    if not isinstance(value, (list, tuple)) or len(value) != 3:
        raise ValueError(f"{label} must contain three coordinates")
    result = tuple(float(item) for item in value)
    if not all(math.isfinite(item) for item in result):
        raise ValueError(f"{label} must be finite")
    return result


def _point(values):
    return "(" + " ".join(f"{item:.9g}" for item in values) + ")"


def _header(name):
    return ("FoamFile\n{\n    version 2.0;\n    format ascii;\n"
            f"    class dictionary;\n    object {name};\n}}\n")


def _readable_header(name):
    return ("/*--------------------------------*- C++ -*----------------------------------*\\\n"
            "| =========                 |                                                 |\n"
            "| \\      /  F ield         | OpenFOAM: The Open Source CFD Toolbox           |\n"
            "|  \\    /   O peration     | Version:  2306                                  |\n"
            "|   \\  /    A nd           | Website:  www.openfoam.com                      |\n"
            "|    \\/     M anipulation  |                                                 |\n"
            "\\*---------------------------------------------------------------------------*/\n"
            "FoamFile\n{\n"
            "    version     2.0;\n    format      ascii;\n    class       dictionary;\n"
            f"    object      {name};\n}}\n"
            "// * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * //\n")


def plan(config, *, cell_size_m=0.2, surface_level=1, max_cells=750_000,
         promote_visual=False, snap=False, local_refinement_box=None,
         local_refinement_level=0, central_flue_y=None, central_flue_cells=3):
    geometry = config.geometry
    if geometry is None or geometry.units != "m":
        raise ValueError("A metric box geometry is required")
    if not promote_visual:
        raise ValueError("Visual envelopes require explicit trial promotion")
    if not math.isfinite(cell_size_m) or not 0.05 <= cell_size_m <= 1:
        raise ValueError("cell_size_m must be finite and between 0.05 and 1 m")
    if type(surface_level) is not int or not 0 <= surface_level <= 3:
        raise ValueError("surface_level must be an integer from 0 to 3")
    if type(max_cells) is not int or not 10_000 <= max_cells <= 5_000_000:
        raise ValueError("max_cells outside bounded trial range")
    if type(snap) is not bool:
        raise ValueError("snap must be boolean")
    minimum = _vector(geometry.domain_min_m, "domain_min_m")
    maximum = _vector(geometry.domain_max_m, "domain_max_m")
    if any(high <= low for low, high in zip(minimum, maximum)):
        raise ValueError("Invalid domain bounds")
    refinement_geometry = ""
    refinement_region = "{}"
    if local_refinement_box is not None:
        if type(local_refinement_level) is not int or not 1 <= local_refinement_level <= 3:
            raise ValueError("local_refinement_level must be 1..3")
        if len(local_refinement_box) != 2:
            raise ValueError("local_refinement_box requires lower and upper corners")
        refine_low = _vector(local_refinement_box[0], "local_refinement_box.lower")
        refine_high = _vector(local_refinement_box[1], "local_refinement_box.upper")
        if any(lo < domain_low or hi > domain_high or lo >= hi for lo, hi, domain_low, domain_high
               in zip(refine_low, refine_high, minimum, maximum)):
            raise ValueError("local_refinement_box outside domain or empty")
        refinement_geometry = (f"\n    localRefinement {{ type searchableBox; min {_point(refine_low)};"
                               f" max {_point(refine_high)}; }}")
        refinement_region = ("{ localRefinement { mode inside; "
                             f"levels ((1e15 {local_refinement_level})); }} }}")
    boxes = []
    names = set()
    for box in geometry.boxes:
        if not _WORD.fullmatch(box.name) or box.name in names:
            raise ValueError("Box names must be unique OpenFOAM words")
        names.add(box.name)
        low = _vector(box.position_m, box.name + ".position_m")
        size = _vector(box.size_m, box.name + ".size_m")
        high = tuple(a + b for a, b in zip(low, size))
        if any(s <= 0 for s in size) or any(a < lo - 1e-8 or b > hi + 1e-8
                                               for a, b, lo, hi in zip(low, high, minimum, maximum)):
            raise ValueError(f"Box {box.name} is nonpositive or outside the domain")
        boxes.append((box.name, low, high))
    if not boxes:
        raise ValueError("No boxes to mesh")
    for i, (_, low, high) in enumerate(boxes):
        for name2, low2, high2 in boxes[i + 1:]:
            if all(min(a, b) - max(c, d) > 1e-7
                   for a, b, c, d in zip(high, high2, low, low2)):
                raise ValueError(f"Overlapping boxes: {boxes[i][0]} and {name2}")
    count = tuple(math.ceil((hi - lo) / cell_size_m) for lo, hi in zip(minimum, maximum))
    y_planes = (minimum[1], maximum[1])
    y_cells = (count[1],)
    if central_flue_y is not None:
        flue_low, flue_high = _vector((central_flue_y[0], central_flue_y[1], 0),
                                       'central_flue_y')[:2]
        if not minimum[1] < flue_low < flue_high < maximum[1]:
            raise ValueError('central_flue_y must lie strictly inside the domain')
        if type(central_flue_cells) is not int or not 2 <= central_flue_cells <= 20:
            raise ValueError('central_flue_cells must be between 2 and 20')
        y_planes = (minimum[1], flue_low, flue_high, maximum[1])
        y_cells = (math.ceil((flue_low - minimum[1]) / cell_size_m),
                   central_flue_cells,
                   math.ceil((maximum[1] - flue_high) / cell_size_m))
    estimate = count[0] * sum(y_cells) * count[2]
    if estimate >= max_cells:
        raise ValueError(f"Background estimate {estimate} exceeds max_cells {max_cells}")
    x0, y0, z0 = minimum
    x1, y1, z1 = maximum
    vertices = [(x, y, z) for z in (z0, z1) for y in y_planes for x in (x0, x1)]
    vertex_lines = "\n".join("    " + _point(point) for point in vertices)
    stride = 2 * len(y_planes)
    def v(x, y, z):
        return z * stride + y * 2 + x
    def face(*indices):
        return '(' + ' '.join(str(index) for index in indices) + ')'
    blocks = []
    floor_faces = []
    ceiling_faces = []
    side_faces = []
    for j, ny in enumerate(y_cells):
        lower = (v(0,j,0), v(1,j,0), v(1,j+1,0), v(0,j+1,0))
        upper = (v(0,j,1), v(1,j,1), v(1,j+1,1), v(0,j+1,1))
        blocks.append('    hex ' + face(*(lower + upper)) + ' ' +
                      _point((count[0], ny, count[2])) + ' simpleGrading (1 1 1)')
        floor_faces.append(face(lower[0], lower[3], lower[2], lower[1]))
        ceiling_faces.append(face(*upper))
        side_faces.extend((face(lower[0], lower[1], upper[1], upper[0]),
                           face(lower[1], lower[2], upper[2], upper[1]),
                           face(lower[2], lower[3], upper[3], upper[2]),
                           face(lower[3], lower[0], upper[0], upper[3])))
    if len(y_cells) > 1:
        side_faces = [side_faces[0], side_faces[-2]] + [
            side_faces[4*j+1] for j in range(len(y_cells))] + [
            side_faces[4*j+3] for j in range(len(y_cells))]
    def patch(name, kind, faces):
        return (f'    {name}\n    {{\n        type {kind};\n        faces\n        (\n' +
                '\n'.join('            ' + item for item in faces) +
                '\n        );\n    }\n')
    block = (_header('blockMeshDict') + '\nconvertToMeters 1;\n\nvertices\n(\n' +
             vertex_lines + '\n);\n\nblocks\n(\n' + '\n'.join(blocks) +
             '\n);\n\nedges ();\n\nboundary\n(\n' +
             patch('floor', 'wall', floor_faces) +
             patch('ceiling', 'patch', ceiling_faces) +
             patch('sides', 'patch', side_faces) +
             ');\n\nmergePatchPairs ();\n')
    geometry_rows = "\n".join(f"    {name} {{ type searchableBox; min {_point(low)}; max {_point(high)}; }}"
                              for name, low, high in boxes)
    names_rows = "\n".join(f"        {name} {{ level ({surface_level} {surface_level}); }}"
                           for name, _, _ in boxes)
    groups = []
    for group in config.geometry_groups:
        if not _WORD.fullmatch(group.group_id):
            raise ValueError("Geometry group IDs must be OpenFOAM words")
        if not group.member_ids or any(member not in names for member in group.member_ids):
            raise ValueError(f"Invalid geometry group {group.group_id}")
        members = "\n".join(f"            {member}" for member in group.member_ids)
        groups.append(
            '    {\n'
            f'        name {group.group_id};\n'
            '        patchInfo\n'
            '        {\n'
            '            type patch;\n'
            '        }\n'
            '        constructFrom patches;\n'
            f'        patches\n        (\n{members}\n        );\n'
            '    }'
        )
    snappy = (_header("snappyHexMeshDict") + f"castellatedMesh true;\nsnap {str(snap).lower()};\naddLayers false;\n"
              "geometry\n{\n" + geometry_rows + refinement_geometry + "\n}\n"
              "castellatedMeshControls\n{\n"
              f"    maxLocalCells {max_cells};\n    maxGlobalCells {max_cells};\n"
              "    minRefinementCells 0;\n    maxLoadUnbalance 0.10;\n    nCellsBetweenLevels 2;\n"
              f"    features ();\n    refinementRegions {refinement_region};\n    refinementSurfaces\n    {{\n" + names_rows +
              "\n    }\n    resolveFeatureAngle 180;\n"
              f"    locationInMesh {_point((x0 + 0.5 * cell_size_m, y0 + 0.5 * cell_size_m, z0 + 0.5 * cell_size_m))};\n"
              "    allowFreeStandingZoneFaces true;\n}\n"
              "snapControls { nSmoothPatch 3; tolerance 2; nSolveIter 30; nRelaxIter 5; "
              "nFeatureSnapIter 10; implicitFeatureSnap true; explicitFeatureSnap true; "
              "multiRegionFeatureSnap false; }\n"
              "addLayersControls { relativeSizes true; layers {}; }\n"
              "meshQualityControls { maxNonOrtho 65; maxBoundarySkewness 20; "
              "maxInternalSkewness 4; maxConcave 80; minVol 1e-13; minTetQuality 1e-9; "
              "minArea -1; minTwist 0.05; minDeterminant 0.001; minFaceWeight 0.05; "
              "minVolRatio 0.01; minTriangleTwist -1; nSmoothScale 4; errorReduction 0.75; "
              "relaxed { maxNonOrtho 75; } }\n"
              "debug 0;\nmergeTolerance 1e-6;\n")
    control = (_header('controlDict') +
               '\n// Trial startup horizon; physics dictionaries are not yet generated.\n'
               'application     fireFoam;\n'
               'startFrom       startTime;\n'
               'startTime       0;\n'
               'stopAt          endTime;\n'
               'endTime         0.001;\n'
               'deltaT          0.001;\n'
               'writeControl    timeStep;\n'
               'writeInterval   1;\n')
    schemes = (_header("fvSchemes") + "ddtSchemes { default Euler; }\n"
               "gradSchemes { default Gauss linear; }\n"
               "divSchemes { default none; }\n"
               "laplacianSchemes { default Gauss linear uncorrected; }\n"
               "interpolationSchemes { default linear; }\n"
               "snGradSchemes { default uncorrected; }\n")
    solution = (_header("fvSolution") + "solvers {};\nPIMPLE { nOuterCorrectors 1; }\n")
    create_patch = (_readable_header('createPatchDict') + '\npointSync false;\n\npatches\n(\n' +
                    '\n\n'.join(groups) + '\n);\n')
    return {'system/blockMeshDict': block, 'system/snappyHexMeshDict': snappy,
            'system/controlDict': control, 'system/fvSchemes': schemes,
            'system/fvSolution': solution, 'system/createPatchDict': create_patch}, {
                'mode': 'coarse_geometry_trial', 'physics_prepared': False,
                'visual_envelopes_promoted': True, 'box_count': len(boxes),
                'background_cells_estimate': estimate, 'surface_level': surface_level,
                'cell_size_m': cell_size_m, 'max_cells': max_cells, 'snap': snap,
                'local_refinement_box': local_refinement_box,
                'local_refinement_level': local_refinement_level if local_refinement_box is not None else 0,
                'central_flue_y_m': central_flue_y,
                'central_flue_cells': central_flue_cells if central_flue_y is not None else None,
                'geometry_group_patches': [group.group_id for group in config.geometry_groups],
                'limitations': ['No gas/solid coupling, ignition, sprinkler or monitor dictionaries generated.',
                                'Surface quality and mapped interfaces require independent checks.',
                                'Contacting pallet/carton surfaces require interface audit before solid extrusion.']}


def plan_interface_trial(config, *, layers=10):
    """Return unexecuted 1D interface decks for explicitly mapped materials.

    A successful extrusion is not evidence that the solid chemistry or the
    gas/solid boundary fields have been generated or validated.
    """
    if type(layers) is not int or not 1 <= layers <= 30:
        raise ValueError("layers must be between 1 and 30")
    groups = {group.group_id: group for group in config.geometry_groups}
    materials = {}
    regions = set()
    for material in config.materials:
        group_id = value_of(material.parameters, 'geometry_group', 'geometry group')
        region = value_of(material.parameters, 'solid_region', 'solid region')
        thickness = value_of(material.parameters, 'thickness', 'solid thickness', unit='m')
        if group_id not in groups or not _WORD.fullmatch(region) or not isinstance(thickness, (int, float)):
            raise ValueError(f"Invalid solid mapping for {material.name}")
        if group_id in materials or region in regions or not math.isfinite(thickness) or thickness <= 0:
            raise ValueError("Duplicate or invalid solid group, region or thickness")
        materials[group_id] = (region, thickness)
        regions.add(region)
    if set(materials) != set(groups):
        raise ValueError("Every geometry group needs exactly one material mapping")
    actions = []
    files = {}
    for group_id, (region, thickness) in materials.items():
        actions.append(f"    {{ name {group_id}; type faceSet; action new; "
                       f"source patchToFace; sourceInfo {{ patch {group_id}; }} }}")
        actions.append(f"    {{ name {group_id}; type faceZoneSet; action new; "
                       f"source setToFaceZone; sourceInfo {{ faceSet {group_id}; }} }}")
        files[f'system/extrudeToRegionMeshDict.{region}'] = (
            _header('extrudeToRegionMeshDict') +
            f'region {region};\nfaceZones ({group_id});\noneD true;\n'
            'sampleMode nearestPatchFace;\nextrudeModel linearNormal;\n'
            f'oneDPolyPatchType empty;\nnLayers {layers};\nexpansionRatio 1;\n'
            f'adaptMesh true;\nlinearNormalCoeffs {{ thickness {thickness:.9g}; }}\n')
    files['system/topoSetDict.fuelInterfaces'] = (
        _header('topoSetDict') + 'actions\n(\n' + '\n'.join(actions) + '\n);\n')
    files['constant/regionProperties'] = (
        _header('regionProperties') + 'regions (fluid (region0) solid (' +
        ' '.join(region for region, _ in materials.values()) + '));\n')
    return files, {'region_interfaces': [
        {'group_id': group_id, 'region': region, 'thickness_m': thickness, 'layers': layers}
        for group_id, (region, thickness) in materials.items()],
        'physics_prepared': False, 'mapping_validation': 'not_run'}


def value_of(parameters, name, label, *, unit=None):
    parameter = parameters.get(name)
    if parameter is None or parameter.status == 'unknown' or parameter.value is None:
        raise ValueError(f"Missing {label}")
    if unit and parameter.unit != unit:
        raise ValueError(f"Wrong unit for {label}: expected {unit}")
    return parameter.value
