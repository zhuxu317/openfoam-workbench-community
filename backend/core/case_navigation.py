"""Registry and read-only file mapping for the Simulation Tree."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping

from core.physics_models import MODEL_DEFINITIONS
from core.case_fields import native_regions, field_time
from core.case_paths import safe_case_file
from core.openfoam_compatibility import case_compatibility
from core.region_model import mesh_patches

STATUS = ("present", "missing", "generated", "unsupported")

_SECTIONS = (
    ("geometry", "Geometry", "geometry"),
    ("mesh", "Mesh", "mesh"),
    ("physics", "Physics", "physics"),
    ("regions_interfaces", "Regions & Interfaces", "regions"),
    ("boundary_conditions", "Boundary Conditions", "boundary_conditions"),
    ("initial_conditions", "Initial Conditions", "initial_conditions"),
    ("numerics", "Numerics", "numerics"),
    ("run_execution", "Run / Execution", "run_execution"),
    ("stopping_criteria", "Stopping Criteria", "stopping_criteria"),
    ("monitors", "Monitors", "monitors"),
    ("solution_history", "Solution History", "solution_history"),
    ("scenes", "Scenes", "scenes"),
    ("plots_reports", "Plots / Reports", "plots_reports"),
    ("automation", "Automation", "automation"),
    ("validation", "Validation", "validation"),
    ("tools_provenance", "Tools / Provenance", "tools_provenance"),
)

_FILES: dict[str, tuple[tuple[str, str, str, bool], ...]] = {
    "geometry": (("system/blockMeshDict", "geometry", "registry", True), ("system/snappyHexMeshDict", "mesh", "registry", True)),
    "mesh": (("constant/polyMesh/boundary", "mesh-boundary", "native", False), ("system/decomposeParDict", "decomposition", "native", True), ("log.checkMesh", "mesh-check", "generated", False)),
    "regions_interfaces": (("constant/regionProperties", "regions", "native", True), ("constant/polyMesh/boundary", "interfaces", "native", False)),
    "boundary_conditions": (("constant/polyMesh/boundary", "mesh-boundary", "native", False), ("0", "field-boundary", "native", True)),
    "initial_conditions": (("0", "initial-field", "native", True), ("system/setFieldsDict", "initialisation", "native", True)),
    "numerics": (("system/controlDict", "control", "native", True), ("system/fvSchemes", "schemes", "native", True), ("system/fvSolution", "solution", "native", True)),
    "run_execution": (("system/controlDict", "control", "native", True), ("log.solver.txt", "solver-log", "generated", False)),
    "stopping_criteria": (("system/controlDict", "stopping", "native", True), ("system/fvSolution", "residual-control", "native", True)),
    "monitors": ((".prepfoam_monitors.json", "monitor-config", "generated", False), ("system/controlDict", "function-objects", "native", True)),
    "solution_history": (("log.solver.txt", "solver-history", "generated", False), ("postProcessing", "post-processing", "generated", False)),
    "scenes": (("VTK", "scene", "generated", False),),
    "plots_reports": (("postProcessing", "report", "generated", False), (".prepfoam/report-draft.json", "report-document", "generated", False), (".prepfoam/reports", "frozen-reports", "generated", False), (".prepfoam/knowledge.json", "knowledge", "generated", False)),
    "automation": ((".prepfoam_sources.json", "automation", "generated", False),),
    "validation": ((".prepfoam_validation.json", "validation", "generated", False), ("log.checkMesh", "mesh-check", "generated", False)),
    "tools_provenance": ((".viscfd_metadata.json", "provenance", "generated", False), (".prepfoam", "prepfoam-artifacts", "generated", False)),
}

_SECTION_CHILDREN = {
    "geometry": (
        ("geometry_source", "Geometry source", "geometry-source", (("system/blockMeshDict", "geometry-source", "native", True),)),
        ("geometry_regions", "Regions / topology", "regions-topology", (("constant/regionProperties", "region-topology", "native", True), ("constant/polyMesh/boundary", "boundary-topology", "native", False))),
        ("geometry_files", "Geometry-related files", "geometry-files", (("freeform.scad", "geometry-source", "native", True), (".viscfd_metadata.json", "geometry-provenance", "generated", False))),
    ),
    "mesh": (
        ("mesh_method", "Mesh method", "mesh-method", (("system/blockMeshDict", "block-mesh-method", "native", True), ("system/snappyHexMeshDict", "snappy-hex-mesh-method", "native", True))),
        ("mesh_controls", "Mesh controls", "mesh-controls", (("system/decomposeParDict", "decomposition", "native", True), ("system/fvMeshQuality", "mesh-quality-controls", "native", True))),
        ("boundary_topology", "Boundary topology", "boundary-topology", (("constant/polyMesh/boundary", "boundary-topology", "native", False),)),
        ("mesh_quality", "Mesh quality", "mesh-quality", (("log.checkMesh", "mesh-quality-report", "generated", False),)),
        ("mesh_validation", "Mesh-related validation", "mesh-validation", ((".prepfoam_validation.json", "mesh-validation", "generated", False), ("log.checkMesh", "mesh-quality-report", "generated", False))),
    ),
}


def _status(case: Path, relative: str, generated_by: str, supported: bool = True) -> str:
    if not supported:
        return "unsupported"
    path = safe_case_file(case, relative)
    if path.is_file() or path.is_dir():
        return "generated" if generated_by == "generated" else "present"
    return "missing"


def _ref(case: Path, relative: str, role: str, source: str, editable: bool, *, model_id: str | None = None) -> dict[str, Any]:
    generated_by = source if source == "generated" else None
    return {
        "path": relative,
        "relative_path": relative,
        "role": role,
        "source": source,
        "status": _status(case, relative, source),
        "editable": editable and (case / relative).is_file(),
        "generatedBy": generated_by,
        "relatedModelId": model_id,
    }


def _region_section(case: Path, application: str, regions: list) -> dict:
    from core.case_configuration import read_config

    try:
        config = read_config(case)
    except (OSError, ValueError):
        config = None
    assigned = config.region_model if config else None
    names = {region['name'] for region in regions}
    if assigned:
        names.update(region.name for region in assigned.regions)
    patches = mesh_patches(case, '') if len(names) < 2 else []
    coupled = [
        dict(name=patch['name'], type=patch['mesh_patch_type'], peer=patch['neighbour_patch'] or patch['sample_patch'])
        for patch in patches if patch['mesh_patch_type'].lower().startswith(('cyclic', 'mapped', 'nonconformal', 'overset'))
    ]
    required = (
        'multiple_regions' if len(names) > 1 else
        'assigned_interfaces' if assigned and assigned.interfaces else
        'coupled_patches' if coupled else
        'multi_region_solver' if application.lower().startswith(('chtmultiregion', 'multiregion')) else
        None
    )
    return {
        'required': required, 'patches': coupled[:30],
        'facts': {
            'application': application[:80], 'region_count': len(names),
            'has_mesh': bool(patches), 'dynamic_mesh': safe_case_file(case, 'constant/dynamicMeshDict').is_file(),
        },
    }


def build_case_navigation(case: Path, context: Mapping[str, Any] | None = None) -> dict[str, Any]:
    context = context or {}
    resolved = context.get("resolvedPhysicsContext") or {}
    model_ids = list(resolved.get("effectiveModels") or resolved.get("modelIds") or [])
    regions = native_regions(case)
    def scoped_files(files, *, model_id=''):
        rows = []
        for relative, role, source, editable in files:
            if relative == 'constant/regionProperties' and not regions:
                continue
            parts = relative.split('/')
            regional = (parts[0] == '0' or relative in ('system/fvSchemes', 'system/fvSolution')
                        or parts[0] == 'constant' and parts[1] not in ('regionProperties',))
            scopes = regions if regions and regional else [None]
            for region in scopes:
                path = relative
                if region:
                    if region['kind'] == 'solid' and (model_id.startswith('transport.') or model_id.startswith('turbulence.')):
                        continue
                    path = '/'.join([parts[0], region['name'], *parts[1:]])
                    if parts[0] == 'constant' and not safe_case_file(case, path).exists() and safe_case_file(case, relative).is_file():
                        path = relative
                if parts[0] == '0':
                    initial = field_time(case, None, region['name'] if region else '')
                    if not safe_case_file(case, initial).is_dir(): initial = '0'
                    path = initial + path[1:]
                if model_id == 'transport.newtonian':
                    if path.endswith('/transportProperties') and not safe_case_file(case, path).is_file():
                        thermo = path.removesuffix('transportProperties') + 'thermophysicalProperties'
                        if safe_case_file(case, thermo).is_file(): path = thermo
                    if path.endswith('/p') and not safe_case_file(case, path).is_file() and safe_case_file(case, path + '_rgh').is_file():
                        path += '_rgh'
                rows.append((path, role, source, editable))
            if regions and relative in ('system/fvSchemes', 'system/fvSolution') and safe_case_file(case, relative).is_file():
                rows.append((relative, role, source, editable))
        return list(dict.fromkeys(rows))
    nodes: list[dict[str, Any]] = []
    refs: list[dict[str, Any]] = []
    for node_id, label, semantic in _SECTIONS:
        node = {"id": node_id, "parentId": None, "label": label, "semanticKey": semantic, "context": node_context(node_id), "status": "present", "refs": []}
        for relative, role, source, editable in scoped_files(_FILES.get(node_id, ())):
            ref = _ref(case, relative, role, source, editable)
            node["refs"].append(ref)
            refs.append(ref)
        statuses = {ref["status"] for ref in node["refs"]}
        if "present" not in statuses and "generated" not in statuses and statuses:
            node["status"] = "unsupported" if statuses == {"unsupported"} else "missing"
        node["children"] = []
        for child_id, child_label, child_semantic, child_files in _SECTION_CHILDREN.get(node_id, ()):
            child = {
                "id": f"{node_id}:{child_id}",
                "parentId": node_id,
                "label": child_label,
                "semanticKey": child_semantic,
                "context": node_context(node_id),
                "status": "present",
                "refs": [],
            }
            for relative, role, source, editable in scoped_files(child_files):
                ref = _ref(case, relative, role, source, editable)
                child["refs"].append(ref)
                refs.append(ref)
            child_statuses = {ref["status"] for ref in child["refs"]}
            if "present" not in child_statuses and "generated" not in child_statuses:
                child["status"] = "missing"
            node["children"].append(child)
        nodes.append(node)
    physics = next(node for node in nodes if node["id"] == "physics")
    region_node = next(node for node in nodes if node['id'] == 'regions_interfaces')
    application = (context.get('solver') or {}).get('application') or ''
    region_node['sectionEvidence'] = _region_section(case, application, regions)
    physics["children"] = []
    for model_id in model_ids:
        definition = MODEL_DEFINITIONS.get(model_id)
        model_files = definition.file_refs if definition else ()
        supported = bool(model_files)
        model_label = definition.model_label if definition else model_id
        child = {"id": f"physics:{model_id}", "parentId": "physics", "label": model_label, "modelLabel": model_label, "semanticKey": model_id, "context": definition.context if definition else "solver_physics", "relatedModelId": model_id, "description": definition.description if definition else "", "status": "unsupported" if not supported else "present", "refs": []}
        if supported:
            for path, role, source, editable in scoped_files(model_files, model_id=model_id):
                ref = _ref(case, path, role, source, editable, model_id=model_id)
                child["refs"].append(ref)
                refs.append(ref)
            statuses = {ref["status"] for ref in child["refs"]}
            if "present" not in statuses and "generated" not in statuses:
                child["status"] = "missing"
        physics["children"].append(child)
        nodes.append(child)
    return {"schemaVersion": 1, "registryVersion": 2, "casePath": str(case), "nodes": nodes, "fileRefs": refs,
            "compatibility": case_compatibility(case, dict(context.get('solver') or {}))}


def node_context(node_id: str) -> str:
    return {"boundary_conditions": "bcs", "initial_conditions": "ics", "run_execution": "solver_run", "numerics": "solver"}.get(node_id, node_id)
