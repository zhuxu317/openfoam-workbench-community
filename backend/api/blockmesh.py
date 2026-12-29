from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

from fastapi import APIRouter, Header, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from core.blockmesh_import import (
    CACHE_ROOT,
    build_staged_mesh,
    create_pitzdaily_case,
    geometry_preview,
    inspect_case,
    install_staged_mesh,
    record_valid_mesh_preview,
    record_valid_preview,
    update_blockmesh_dimensions,
    update_blockmesh_source,
)
from core.case_paths import (
    DEFAULT_CASES_ROOT,
    case_path_from_name,
    current_workspace_trusted,
    safe_case_file,
    validate_case_path,
)
from core.config import PROJECT_ROOT, settings
from core.learning_tutorial import learning_prompt
from core.llm_providers import ChatMessage, get_provider


router = APIRouter(prefix="/blockmesh", tags=["blockmesh"])
FOAM_BASHRC = str(Path(settings.prepfoam_openfoam_root) / "etc/bashrc")
VIZ_PYTHON = settings.prepfoam_viz_python
MESH_PREVIEW_SCRIPT = PROJECT_ROOT / "scripts" / "cache_mesh_preview.py"
_CACHE_KEY = re.compile(r"^[a-f0-9]{64}$")


class CaseRequest(BaseModel):
    case_path: str


class PreviewRequest(CaseRequest):
    force: bool = False


class GenerateRequest(PreviewRequest):
    confirm: bool = False


class TutorialCreateRequest(BaseModel):
    case_name: str = Field(min_length=1, max_length=80)


class DimensionUpdateRequest(CaseRequest):
    source_fingerprint: str = Field(min_length=64, max_length=64)
    values: dict[str, float]


class AiEditRequest(CaseRequest):
    source_fingerprint: str = Field(min_length=64, max_length=64)
    instruction: str = Field(min_length=1, max_length=12000)


def _case(path: str) -> Path:
    return validate_case_path(path, require_openfoam_case=True)


@router.post("/tutorial/create")
def create_tutorial(req: TutorialCreateRequest) -> dict:
    target = case_path_from_name(req.case_name)
    if target.parent != DEFAULT_CASES_ROOT:
        raise HTTPException(
            400,
            "In VS Code, create the case with the native Create from Tutorial command so the target folder is explicitly trusted.",
        )
    provenance = create_pitzdaily_case(target)
    return {
        "case_name": target.name,
        "case_path": str(target),
        "provenance": provenance,
        "inspection": inspect_case(target),
    }


@router.post("/inspect")
def inspect(req: CaseRequest) -> dict:
    return inspect_case(_case(req.case_path), current_workspace_trusted())


@router.post("/geometry-preview")
def preview_geometry(req: PreviewRequest) -> dict:
    case = _case(req.case_path)
    preview = geometry_preview(case, current_workspace_trusted(), req.force)
    record_valid_preview(case, preview)
    return preview


@router.post("/validate")
def validate_source(req: PreviewRequest) -> dict:
    case = _case(req.case_path)
    preview = geometry_preview(case, current_workspace_trusted(), req.force)
    record_valid_preview(case, preview)
    return {
        "valid": True,
        "source_fingerprint": preview["source_fingerprint"],
        "inspection": inspect_case(case, current_workspace_trusted()),
        "log": preview["manifest"].get("log_tail", ""),
    }


@router.post("/dimensions")
def update_dimensions(req: DimensionUpdateRequest) -> dict:
    return update_blockmesh_dimensions(
        _case(req.case_path),
        req.values,
        req.source_fingerprint,
        current_workspace_trusted(),
    )


def _dictionary_from_model_output(raw: str) -> str:
    cleaned = str(raw or "").strip()
    fenced = re.fullmatch(r"```(?:foam|openfoam|text)?\s*\n([\s\S]*?)\n```", cleaned)
    if fenced:
        cleaned = fenced.group(1).strip()
    start = cleaned.find("FoamFile")
    if start > 0:
        cleaned = cleaned[start:]
    if not cleaned.startswith("FoamFile"):
        raise HTTPException(502, {
            "stage": "ai_blockmesh_parse",
            "msg": "Codex did not return a complete blockMeshDict beginning with FoamFile.",
        })
    return cleaned.rstrip() + "\n"


@router.post("/ai-edit")
def ai_edit_source(
    req: AiEditRequest,
    x_llm_provider: str | None = Header(default=None),
    x_llm_model: str | None = Header(default=None),
    x_llm_reasoning: str | None = Header(default=None),
    x_llm_fast: bool = Header(default=False),
) -> dict:
    case = _case(req.case_path)
    inspection = inspect_case(case, current_workspace_trusted())
    if inspection["source_fingerprint"] != req.source_fingerprint:
        raise HTTPException(409, "blockMeshDict changed on disk; reload before applying the AI edit")
    provider = get_provider(x_llm_provider or "codex")
    if provider.name != "codex":
        raise HTTPException(422, "Annotated blockMesh editing requires the Codex provider selected in AI Co-Pilot.")
    source = (case / "system" / "blockMeshDict").read_text(errors="replace")
    patch_contract = [
        {"name": row["name"], "type": row["mesh_patch_type"]}
        for row in inspection.get("summary", {}).get("patches", [])
    ]
    system = (
        "You are editing an OpenFOAM v2206 blockMeshDict from a visual annotation. "
        "Return the complete updated dictionary only, beginning with FoamFile. "
        "Do not use Markdown fences or explanations. Preserve comments, variables, scale, "
        "2D empty-axis semantics, existing Patch names/order/types and unrelated settings. "
        "When the instruction adds an omitted internal solid obstacle, you may append one or "
        "more non-empty wall Patches after every existing Patch; do not insert them between "
        "existing entries and never add an inlet, outlet, generic patch, cyclic or empty Patch. "
        "You may change vertices, block topology, curved edges, cell counts and grading only "
        "as required by the instruction. Never add directives, includes, codeStream, calc, "
        "dynamic libraries or shell execution. The result will be rejected unless the complete "
        "registered blockMesh recipe and checkMesh succeed in an isolated staging directory."
    )
    system += learning_prompt(case, "geometry")
    prompt = (
        f"Visual edit instruction:\n{req.instruction.strip()}\n\n"
        f"Required existing Patch prefix:\n{json.dumps(patch_contract, ensure_ascii=False)}\n"
        "Allowed additions: at most 16 named wall Patches appended after that prefix, only "
        "when required for newly exposed solid-obstacle faces.\n\n"
        f"Current blockMeshDict:\n{source}"
    )
    try:
        raw = provider.complete(
            system,
            [ChatMessage(role="user", content=prompt)],
            timeout=240,
            cancel_key=f"blockmesh:ai-edit:{case.name}",
            model=x_llm_model,
            reasoning_effort=x_llm_reasoning,
            fast_mode=x_llm_fast,
        )
    except Exception as exc:
        raise HTTPException(502, f"Codex blockMesh edit failed: {exc}") from exc
    candidate = _dictionary_from_model_output(raw)
    applied = update_blockmesh_source(
        case,
        candidate,
        req.source_fingerprint,
        current_workspace_trusted(),
    )
    return {
        **applied,
        "model": x_llm_model or getattr(provider, "default_model", ""),
        "instruction": req.instruction.strip(),
    }


def _prepare_preview_assets(staged: dict, force: bool) -> dict:
    worker = Path(staged["cache"]) / "worker"
    vtk_root = worker / "meshVTK"
    command = (
        f"source '{FOAM_BASHRC}' >/dev/null 2>&1 && cd '{worker}' && "
        "foamToVTK -case . -constant -time constant -no-fields -name meshVTK -overwrite"
    )
    if force or not any(vtk_root.glob("*/internal.vtu")):
        proc = subprocess.run(
            ["bash", "-c", command], capture_output=True, text=True, timeout=120,
        )
        (worker / "log.foamToVTK.mesh").write_text((proc.stdout or "") + (proc.stderr or ""))
        if proc.returncode:
            raise HTTPException(422, {
                "stage": "foamToVTK",
                "msg": "Temporary mesh was valid, but its VTK preview could not be generated.",
                "log_tail": ((proc.stdout or "") + (proc.stderr or ""))[-3000:],
            })
    cmd = [
        VIZ_PYTHON,
        str(MESH_PREVIEW_SCRIPT),
        "--case", str(worker),
        "--vtk-root", str(vtk_root),
        "--max-points-per-patch", "500000",
    ]
    if force:
        cmd.append("--force")
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    if proc.returncode:
        raise HTTPException(422, {
            "stage": "mesh_preview",
            "msg": "Temporary mesh preview cache failed.",
            "log_tail": ((proc.stdout or "") + (proc.stderr or ""))[-3000:],
        })
    return json.loads(proc.stdout)


@router.post("/mesh-preview")
def preview_mesh(req: PreviewRequest) -> dict:
    case = _case(req.case_path)
    staged = build_staged_mesh(case, current_workspace_trusted(), req.force)
    record_valid_mesh_preview(case, staged["manifest"]["source_fingerprint"])
    payload = _prepare_preview_assets(staged, req.force)
    cache_key = staged["manifest"]["cache_key"]
    snapshot = payload["snapshot"]
    base = f"/blockmesh/cache-static/{cache_key}/mesh/worker/postProcessing/meshPreview/{snapshot}"
    for patch in payload.get("patches", []):
        patch["static_url"] = f"{base}/boundary/{patch['file']}?v={payload['cache_version']}"
    rendered_names = {patch["name"] for patch in payload.get("patches", [])}
    catalog = inspect_case(case, current_workspace_trusted())["patches"]
    for patch in catalog:
        if patch["name"] in rendered_names:
            continue
        payload.setdefault("patches", []).append({
            "name": patch["name"],
            "file": "",
            "source_points": 0,
            "preview_points": 0,
            "reduced": False,
            "source": "patch-catalog-only",
            "static_url": "",
            "mesh_patch_type": patch["mesh_patch_type"],
        })
    payload["n_patches"] = len(payload.get("patches", []))
    internal = payload.get("internal_grid")
    if isinstance(internal, dict):
        if internal.get("file"):
            internal["static_url"] = f"{base}/{internal['file']}?v={payload['cache_version']}"
        for section in internal.get("sections", []):
            section["static_url"] = f"{base}/{section['file']}?v={payload['cache_version']}"
    return {
        **payload,
        "case_path": str(case),
        "temporary": True,
        "source_fingerprint": staged["manifest"]["source_fingerprint"],
        "check_mesh": staged["manifest"]["check_mesh"],
        "patch_catalog": catalog,
    }


@router.post("/generate")
def generate_mesh(req: GenerateRequest) -> dict:
    if not req.confirm:
        raise HTTPException(409, "Generate Mesh in Case requires explicit confirmation.")
    case = _case(req.case_path)
    staged = build_staged_mesh(case, current_workspace_trusted(), req.force)
    installed = install_staged_mesh(case, staged)
    for derived in (case / "meshVTK", case / "postProcessing" / "meshPreview"):
        if derived.exists():
            import shutil
            shutil.rmtree(derived)
    from core.native_preview_jobs import request_native_preview
    request_native_preview(case)
    return {
        "case_path": str(case),
        "generated": True,
        "inspection": inspect_case(case, current_workspace_trusted()),
        **installed,
    }


@router.get("/cache-static/{cache_key}/{relative_path:path}")
def cache_asset(cache_key: str, relative_path: str):
    if not _CACHE_KEY.fullmatch(cache_key):
        raise HTTPException(400, "invalid cache key")
    root = (CACHE_ROOT / cache_key).resolve()
    if not root.is_relative_to(CACHE_ROOT.resolve()):
        raise HTTPException(400, "invalid cache root")
    path = safe_case_file(root, relative_path)
    if not path.is_file():
        raise HTTPException(404, "preview asset not found")
    return FileResponse(path)
