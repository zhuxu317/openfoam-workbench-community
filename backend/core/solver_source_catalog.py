from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

RELATED_SOURCE_BINARY_SUFFIXES = frozenset({
    '.stl', '.vtu', '.vtp', '.vtk', '.png', '.jpg', '.jpeg', '.pdf',
    '.zip', '.gz', '.mp4', '.bin', '.fcstd', '.step', '.stp', '.iges',
    '.igs', '.brep', '.brp',
})


def related_source_editable(relative: Path) -> bool:
    if not relative.parts or relative.parts[0] not in {'0', '0.orig', 'constant', 'system'}:
        return False
    if relative.suffix.lower() == '.json':
        return False
    if 'polyMesh' in relative.parts or 'triSurface' in relative.parts:
        return False
    return relative.name != 'cellToRegion'


def related_source_language(relative: Path) -> str:
    if relative.suffix.lower() == '.json' or relative.name.endswith('.series'):
        return 'JSON'
    if relative.suffix.lower() in {'.csv', '.dat'}:
        return 'data'
    if relative.suffix.lower() == '.scad':
        return 'OpenSCAD'
    if relative.name.startswith('log.') or relative.suffix.lower() in {'.txt', '.log'}:
        return 'log'
    return 'OpenFOAM'


def catalog_for_context(
    case: Path,
    context: str,
    item_factory: Callable[..., Any],
) -> list[Any]:
    rows: dict[str, Any] = {}

    def add(relative_path: str | Path, group: str, description: str = '') -> None:
        relative = Path(relative_path)
        path = case / relative
        if not path.is_file() or path.suffix.lower() in RELATED_SOURCE_BINARY_SUFFIXES:
            return
        try:
            if path.stat().st_size > 2_000_000:
                return
        except OSError:
            return
        key = relative.as_posix()
        rows[key] = item_factory(
            relative_path=key,
            label=key,
            group=group,
            editable=related_source_editable(relative),
            description=description,
            path=key,
            role=group.lower().replace(' ', '-'),
            source='native',
            status='present',
        )

    def add_initial_fields() -> None:
        for name in ('0','0.orig'):
            zero = case / name
            if zero.is_dir():
                for path in sorted(zero.rglob('*')):
                    if path.is_file():
                        add(path.relative_to(case), 'Initial and boundary fields')

    def add_material_files() -> None:
        add('.prepfoam_materials.json', 'prepFoam configuration', 'Persisted material assignments and provenance (read-only).')
        for relative in (
            'constant/pyrolysisZones', 'constant/thermophysicalProperties',
            'constant/radiationProperties', 'constant/chemistryProperties',
            'constant/reactions', 'constant/thermo.compressibleGas',
        ):
            add(relative, 'Gas and region models')
        constant = case / 'constant'
        if constant.is_dir():
            for pattern in (
                '*/thermophysicalProperties', '*/thermo.solid', '*/reactions',
                '*/chemistryProperties', '*/radiationProperties',
            ):
                for path in sorted(constant.glob(pattern)):
                    add(path.relative_to(case), 'Solid-region materials')

    def add_monitor_outputs() -> None:
        root = case / 'postProcessing'
        if not root.is_dir():
            return
        for path in sorted(root.rglob('*')):
            if path.is_file() and (
                path.suffix.lower() in {'.csv', '.dat'}
                or path.name == 'summary.json'
                or path.parent.name == '0' and not path.suffix
            ):
                add(path.relative_to(case), 'Monitor output', 'Solver-produced monitor data (read-only).')

    geometry_contexts = {'geometry', 'geom_freeform', 'geom_params'}
    if context in geometry_contexts:
        add('freeform.scad', 'Geometry source', 'AI Freeform OpenSCAD source; use Geometry › Parameters for lifecycle-safe edits.')
        add('source_reference_context.txt', 'Reference context', 'Text extracted from uploaded documents (read-only).')
        add('source_references.json', 'Reference context', 'Ordered mixed-reference manifest (read-only).')
        for relative in (
            '.prepfoam/room_capture/manifest.json',
            '.prepfoam/room_capture/captured-room.json',
            '.prepfoam/room_capture/usdz-metadata.json',
            '.prepfoam/room_capture/normalized-room.json',
            '.prepfoam/room_capture/consistency-report.json',
        ):
            add(relative, 'Room Capture evidence', 'Read-only RoomPlan source or normalized evidence.')
        add(
            '.prepfoam/freecad/manifest.json',
            'FreeCAD geometry',
            'Read-only imported-body, unit, tessellation and provenance manifest.',
        )
        add(
            '.prepfoam/freecad/transforms.json',
            'FreeCAD geometry',
            'Read-only body transformations; use Geometry Properties to make changes.',
        )
        add('system/blockMeshDict', 'Geometry and domain')
        add('system/snappyHexMeshDict', 'Geometry and domain')
    elif context == 'geom_sprinklers':
        add('constant/reactingCloud1Properties', 'Spray model', 'Generated Lagrangian injector dictionary; Geometry settings may overwrite direct edits.')
        add('constant/thermophysicalProperties', 'Spray model')
        add('constant/surfaceFilmProperties', 'Spray model')
        add('.viscfd_metadata.json', 'prepFoam configuration', 'Case workflow containing sprinkler heads (read-only).')
    elif context == 'geom_materials':
        add_material_files()
    elif context == 'geom_paper_spec':
        add('.prepfoam_paper_specification.json', 'Paper specification', 'Structured extracted values and fidelity audit (read-only).')
        add('source_reference_context.txt', 'Reference context')
        add('source_references.json', 'Reference context')
    elif context in {'regions_interfaces','regions','regions-topology'}:
        add('constant/regionProperties','Physical region declarations')
        add_initial_fields()
        add_material_files()
        for pattern in ('*/polyMesh/boundary','*/turbulenceProperties','*/momentumTransport'):
            for path in sorted((case/'constant').glob(pattern)):
                add(path.relative_to(case),'Region mesh and physics')
        for pattern in ('*/blockMeshDict','*/fvSchemes','*/fvSolution'):
            for path in sorted((case/'system').glob(pattern)):
                add(path.relative_to(case),'Region numerics and mesh inputs')
    elif context.startswith('bc') or context == 'bcs':
        add_initial_fields()
        add('constant/polyMesh/boundary', 'Mesh boundary', 'Actual OpenFOAM patch types and face ranges (read-only).')
        for path in sorted((case/'constant').glob('*/polyMesh/boundary')):
            add(path.relative_to(case),'Region mesh boundary','Actual native region patches (read-only).')
        add('constant/boundaryRadiationProperties', 'Boundary models')
    elif context in {'mesh', 'mesh_overview'}:
        for relative in (
            'system/blockMeshDict', 'system/snappyHexMeshDict',
            'system/surfaceFeatureExtractDict', 'system/decomposeParDict',
            'constant/polyMesh/boundary', 'log.blockMesh', 'log.snappyHexMesh',
            'log.checkMesh', 'log.prepfoamMesh',
        ):
            add(relative, 'Mesh setup and audit')
    elif context in {'ics', 'ic_overview', 'ic_defaults', 'ic_regions'}:
        add_initial_fields()
        for path in sorted((case / 'system').glob('setFieldsDict*')) if (case / 'system').is_dir() else []:
            add(path.relative_to(case), 'Localized initial conditions')
    elif context == 'ic_sources':
        add('.prepfoam_sources.json', 'prepFoam configuration', 'Persisted localized source definitions (read-only).')
        add('system/topoSetDict', 'Source cell selection')
        add('constant/fvOptions', 'Source terms')
    elif context in {'solver', 'solver_select', 'solver_run'}:
        for relative in ('system/controlDict', 'constant/combustionProperties', 'constant/turbulenceProperties'):
            add(relative, 'Solver configuration')
    elif context == 'solver_physics':
        add_material_files()
        for relative in (
            'constant/combustionProperties', 'constant/turbulenceProperties',
            'constant/additionalControls', 'constant/surfaceFilmProperties',
        ):
            add(relative, 'Physical models')
    elif context == 'solver_controlDict':
        add('system/controlDict', 'Solver dictionary')
    elif context == 'solver_schemes':
        add('system/fvSchemes', 'Solver dictionary')
        for path in sorted((case / 'system').glob('*/fvSchemes')) if (case / 'system').is_dir() else []:
            add(path.relative_to(case), 'Region solver dictionaries')
    elif context == 'solver_solution':
        add('system/fvSolution', 'Solver dictionary')
        for path in sorted((case / 'system').glob('*/fvSolution')) if (case / 'system').is_dir() else []:
            add(path.relative_to(case), 'Region solver dictionaries')
    elif context == 'solver_log':
        for relative in ('log.solver.txt', 'log.prepareValidate.txt'):
            add(relative, 'Solver logs')
    elif context == 'monitor_annotate':
        add('.prepfoam_monitors.json', 'Monitor configuration', 'Applied monitor definitions (read-only).')
        add('.prepfoam_copilot.json', 'Annotation history', 'Case-scoped Co-Pilot and annotation history (read-only).')
    elif context.startswith('monitor') or context == 'monitor':
        add('.prepfoam_monitors.json', 'Monitor configuration', 'Applied monitor definitions (read-only).')
        add('system/controlDict', 'Monitor function objects', 'The generated functions block executed by OpenFOAM.')
        add_monitor_outputs()
    elif context.startswith('results') or context == 'results':
        add_monitor_outputs()
        for path in sorted(case.glob('VTK*/**/*.series')):
            add(path.relative_to(case), 'VTK time series', 'VTK series index (read-only).')
        for relative in ('log.foamToVTK', 'log.solver.txt'):
            add(relative, 'Result logs')
    else:
        add('.viscfd_metadata.json', 'Case metadata', 'Case workflow snapshot (read-only).')

    if context in {'solver', 'solver_select', 'solver_run', 'solver_physics'}:
        from core.case_fields import native_regions
        regions = native_regions(case)
        for region in ['', *(item['name'] for item in regions)]:
            suffix = region + '/' if region else ''
            for name in ('transportProperties', 'turbulenceProperties', 'thermophysicalProperties', 'radiationProperties', 'combustionProperties'):
                add(f'constant/{suffix}{name}', 'Native physical models')
            for name in ('fvSchemes', 'fvSolution'):
                add(f'system/{suffix}{name}', 'Native numerical controls')
        if context == 'solver_physics': add_initial_fields()
    return sorted(rows.values(), key=lambda row: (row.group, row.label))
