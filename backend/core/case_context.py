from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import uuid
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from core import jobs
from core.agent_registry import AgentRegistry, CaseBinding, get_agent_registry, utc_now
from core.case_check import build_case_check
from core.case_paths import is_openfoam_case


AGENT_SCHEMA_VERSION = "prepfoam.agent/1.0"
CONTEXT_SCHEMA_VERSION = "prepfoam.case-context/1.0"
MANAGED_AGENTS_BEGIN = "<!-- prepfoam-agent:begin -->"
MANAGED_AGENTS_END = "<!-- prepfoam-agent:end -->"
MANAGED_AGENTS_BLOCK = f"""{MANAGED_AGENTS_BEGIN}
This is a PrepFOAM-managed OpenFOAM Case.

Before changing the Case:
- read .prepfoam/agent/context.md
- read .prepfoam/agent/policy.md
- inspect the actual files under 0/, constant/, and system/
- validate changes before claiming success
- do not invent scientific or experimental parameters
- prefer PrepFOAM typed operations when available
- when the user says "link PrepFOAM", re-read .prepfoam/agent/context.md and
  .prepfoam/agent/policy.md, inspect the actual Case files, and report the
  current context revision; this synchronizes Case state, while the Sidebar
  action "Open Linked Codex" is required to share the AI Co-Pilot conversation
{MANAGED_AGENTS_END}"""

DEFAULT_POLICY = """# PrepFOAM Codex policy

- Treat the actual files under 0/, constant/, and system/ as the physical Case source of truth.
- Treat .prepfoam/agent/context.json as a derived snapshot; rebuild it after external file changes.
- Do not invent material, pyrolysis, sprinkler, reaction, battery, or experimental parameters.
- Label scientific inputs and conclusions as Verified, Validated, Illustrative, or Not Assessable using available provenance.
- For new OpenFOAM dictionaries, put braces on separate lines, indent four spaces per level, and write one entry per line. Keep vectors, dimensions, scheme keys and quoted selectors intact. Preserve existing source layout and comments in targeted edits.
- Validate every material file or dictionary change before claiming it is usable.
- Mesh replacement, solver execution, scheduler submission, destructive cleanup, and external side effects require explicit user confirmation.
- A command starting is not evidence that it succeeded. Record its exit status and validation evidence.
- Prefer existing PrepFOAM typed operations for geometry, boundary conditions, materials, mesh, validation, jobs, and results.
- Never expose credentials, authorization tokens, full environment dumps, or hidden model reasoning in Case logs.
"""

TRACKED_SIDECARS = (
    ".prepfoam/surface-partitions/current.json",
    '.prepfoam/environment.json',
    ".prepfoam_configuration.json",
    ".viscfd_metadata.json",
    ".prepfoam_validation.json",
    ".prepfoam_materials.json",
    ".prepfoam_sources.json",
    ".prepfoam_monitors.json",
    ".prepfoam_physics.json",
    ".prepfoam_surface_film.json",
    ".prepfoam_sprinkler_feedback.json",
    ".prepfoam_paper_specification.json",
    ".prepfoam/harness-context.json",
    ".prepfoam/preparation.json",
    "freeform.scad",
    "geometry/active.json",
    ".prepfoam/geometry-mesh/published.json",
    ".prepfoam/design-study.json",
    ".prepfoam/project.json",
)
SECRET_KEY = re.compile(r"(?i)(authorization|api[_-]?key|access[_-]?token|secret|password)")
BEARER = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]+")
LOCAL_AGENT_KEYS = {
    "endpoint",
    "parent_thread_id",
    "previous_thread_id",
    "session_id",
    "socket_path",
    "thread_id",
    "turn_id",
}


class AgentManifest(BaseModel):
    model_config = ConfigDict(extra="allow")

    schema_version: str = AGENT_SCHEMA_VERSION
    case_id: str
    created_at: str
    updated_at: str
    context_revision: int = 0
    prepfoam_version: str = "0.3.0"
    openfoam_version: str | None = None
    migrations: dict[str, str] = Field(default_factory=dict)
    identity_events: list[dict[str, str]] = Field(default_factory=list)


class CaseContext(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: str = CONTEXT_SCHEMA_VERSION
    identity: dict[str, Any]
    solver: dict[str, Any]
    geometry: dict[str, Any]
    mesh: dict[str, Any]
    patches: list[dict[str, Any]]
    boundary_conditions: list[dict[str, Any]]
    initial_conditions: list[dict[str, Any]]
    materials: dict[str, Any]
    reactions: dict[str, Any]
    sources: list[dict[str, Any]]
    sprinklers: list[dict[str, Any]]
    validation: dict[str, Any]
    jobs: list[dict[str, Any]]
    results: dict[str, Any]
    scientific_claims: dict[str, Any]
    unknowns: list[str]
    source_hashes: dict[str, str]
    recent_file_changes: list[dict[str, Any]]
    generated_at: str
    context_revision: int


class ContextBuildResult(BaseModel):
    case_path: str
    manifest: AgentManifest
    context: CaseContext
    changed: bool
    binding_disposition: str
    migrated_messages: int = 0


def _atomic_text(path: Path, text: str, mode: int | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=path.parent
    )
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        if mode is not None:
            temporary.chmod(mode)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def _atomic_json(path: Path, value: Any) -> None:
    _atomic_text(path, json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n")


def _load_json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _redact(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            key: "[REDACTED]" if SECRET_KEY.search(str(key)) else _redact(item)
            for key, item in value.items()
            if key not in LOCAL_AGENT_KEYS
        }
    if isinstance(value, list):
        return [_redact(item) for item in value]
    if isinstance(value, str):
        return BEARER.sub("Bearer [REDACTED]", value)
    return value


def _append_jsonl(path: Path, event: dict[str, Any], max_bytes: int = 8 * 1024 * 1024) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_file() and path.stat().st_size >= max_bytes:
        rotated = path.with_suffix(path.suffix + ".1")
        rotated.unlink(missing_ok=True)
        path.replace(rotated)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(
            json.dumps(_redact(event), ensure_ascii=False, separators=(",", ":")) + "\n"
        )


def _sanitize_jsonl(path: Path) -> None:
    if not path.is_file():
        return
    rows = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(event, dict):
            rows.append(
                json.dumps(_redact(event), ensure_ascii=False, separators=(",", ":"))
            )
    _atomic_text(path, "\n".join(rows) + ("\n" if rows else ""))


def _hash_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def _source_files(case: Path) -> list[Path]:
    files: list[Path] = []
    for root_name in ("0", "0.orig", "system"):
        root = case / root_name
        if root.is_dir():
            files.extend(
                path for path in root.rglob("*") if path.is_file() and not path.is_symlink()
            )
    constant = case / "constant"
    if constant.is_dir():
        for path in constant.rglob("*"):
            if not path.is_file() or path.is_symlink():
                continue
            if "polyMesh" in path.relative_to(constant).parts:
                if path.name not in {"boundary", "points", "faces", "owner", "neighbour"}:
                    continue
                if path.stat().st_size > 2 * 1024 * 1024:
                    continue
            files.append(path)
    files.extend(case / name for name in TRACKED_SIDECARS if (case / name).is_file())
    return sorted(set(files), key=lambda path: path.relative_to(case).as_posix())


def mesh_files(case: Path) -> list[Path]:
    constant = case / 'constant'
    roots = [constant / 'polyMesh']
    if constant.is_dir():
        roots.extend(p / 'polyMesh' for p in constant.iterdir() if p.is_dir() and not p.is_symlink())
    names = ('points', 'faces', 'owner', 'neighbour', 'boundary', 'cellZones', 'faceZones', 'pointZones')
    return sorted(p for root in roots for name in names for p in (root / name, root / (name + '.gz'))
                  if p.is_file() and not p.is_symlink())


def source_hashes(case: Path) -> dict[str, str]:
    from core.tutorial_evidence import chemkin_hashes
    hashes = chemkin_hashes(case)
    for path in _source_files(case):
        relative = path.relative_to(case).as_posix()
        try:
            hashes[relative] = _hash_file(path)
        except OSError:
            continue
    for path in mesh_files(case):
        stat = path.stat()
        hashes[path.relative_to(case).as_posix() + '@stat'] = hashlib.sha256(
            f'{stat.st_dev}:{stat.st_ino}:{stat.st_size}:{stat.st_mtime_ns}:{stat.st_ctime_ns}'.encode()).hexdigest()
    return hashes


def _openfoam_version(case: Path) -> str | None:
    for path in (
        case / ".prepfoam/tutorial-source.json",
        case / ".viscfd_metadata.json",
    ):
        payload = _load_json(path)
        for key in ("openfoam_version", "source_version"):
            if payload.get(key):
                return str(payload[key])
    version = os.environ.get("WM_PROJECT_VERSION", "").strip()
    return version or None


def _read_workflow(case: Path) -> dict[str, Any]:
    workflow = _load_json(case / ".viscfd_metadata.json").get("workflow")
    return workflow if isinstance(workflow, dict) else {}


def _read_provenance_tail(path: Path, limit: int = 30) -> list[dict[str, Any]]:
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()[-limit:]
    except OSError:
        return []
    rows = []
    for line in lines:
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if row.get("type") in {"file.changed", "file.created", "file.deleted"}:
            rows.append(row)
    return rows


def _context_digest(payload: dict[str, Any]) -> str:
    stable = dict(payload)
    stable.pop("generated_at", None)
    stable.pop("context_revision", None)
    identity = dict(stable.get("identity") or {})
    identity.pop("canonical_path", None)
    stable["identity"] = identity
    return hashlib.sha256(
        json.dumps(
            stable, sort_keys=True, separators=(",", ":"), ensure_ascii=False
        ).encode()
    ).hexdigest()


def ensure_managed_agents(case: Path) -> bool:
    path = case / "AGENTS.md"
    original = (
        path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""
    )
    pattern = re.compile(
        rf"{re.escape(MANAGED_AGENTS_BEGIN)}.*?{re.escape(MANAGED_AGENTS_END)}",
        re.DOTALL,
    )
    if pattern.search(original):
        updated = pattern.sub(MANAGED_AGENTS_BLOCK, original, count=1)
    else:
        separator = "\n\n" if original.strip() else ""
        updated = original.rstrip() + separator + MANAGED_AGENTS_BLOCK + "\n"
    if updated == original:
        return False
    _atomic_text(path, updated)
    return True


def _render_context(context: CaseContext) -> str:
    solver = context.solver
    mesh = context.mesh
    validation = context.validation
    confirmed = context.scientific_claims.get("verified") or []
    illustrative = context.scientific_claims.get("illustrative") or []
    jobs_running = [row for row in context.jobs if row.get("status") == "running"]
    lines = [
        f"# PrepFOAM Case Context — {context.identity.get('name')}",
        "",
        f"Context revision: {context.context_revision}",
        f"Generated: {context.generated_at}",
        "",
        "## Current Case",
        "",
        f"- Solver: {solver.get('application') or 'unknown'} ({solver.get('family') or 'unknown'})",
        f"- Geometry: {context.geometry.get('source') or 'unknown'}",
        f"- Mesh: {'available' if mesh.get('exists') else 'absent'}; "
        f"cells={mesh.get('cells') or 'unknown'}; freshness={mesh.get('freshness') or 'unknown'}",
        f"- Patches: {len(context.patches)}",
        f"- Results: {context.results.get('time_count', 0)} computed time directories",
        f"- Validation: {validation.get('status') or 'not run'}",
        f"- Running jobs: {len(jobs_running)}",
        "",
        "## Confirmed Inputs",
        "",
    ]
    if confirmed:
        lines.extend(f"- {row}" for row in confirmed)
    else:
        lines.append("- No scientific parameters are marked Verified in the current sidecar.")
    lines.extend(["", "## Illustrative or Unverified Inputs", ""])
    if illustrative:
        lines.extend(f"- {row}" for row in illustrative)
    else:
        lines.append("- None explicitly classified.")
    lines.extend(["", "## Unknowns and Blockers", ""])
    if context.unknowns:
        lines.extend(f"- {row}" for row in context.unknowns)
    else:
        lines.append("- No blockers were derived by the current static audit.")
    lines.extend(["", "## Recommended Next Step", ""])
    if not mesh.get("exists"):
        lines.append(
            "- Review the mesh source and generate/validate the mesh through a typed PrepFOAM operation."
        )
    elif validation.get("status") != "ready":
        lines.append(
            "- Run Prepare & Validate and resolve its evidence-backed findings before a formal solver run."
        )
    else:
        lines.append(
            "- Review the latest validation evidence and request explicit confirmation before a solver or scheduler action."
        )
    lines.extend([
        "",
        "This document is derived from Case files and sidecars. "
        "It is not a substitute for inspecting the source dictionaries.",
        "",
    ])
    return "\n".join(lines)


class CaseContextService:
    def __init__(self, registry: AgentRegistry | None = None):
        self.registry = registry or get_agent_registry()

    def ensure(
        self, case_path: str | Path, *, origin: str = "prepfoam"
    ) -> ContextBuildResult:
        case = Path(case_path).expanduser().resolve()
        if not case.is_dir() or not is_openfoam_case(case):
            raise ValueError("Case must contain constant/ and system/controlDict")
        root = case / ".prepfoam/agent"
        root.mkdir(parents=True, exist_ok=True)
        manifest_path = root / "manifest.json"
        existing = _load_json(manifest_path)
        now = utc_now()
        manifest = AgentManifest.model_validate({
            "schema_version": AGENT_SCHEMA_VERSION,
            "case_id": existing.get("case_id") or str(uuid.uuid4()),
            "created_at": existing.get("created_at") or now,
            "updated_at": existing.get("updated_at") or now,
            "context_revision": existing.get("context_revision") or 0,
            "prepfoam_version": existing.get("prepfoam_version") or "0.3.0",
            "openfoam_version": existing.get("openfoam_version") or _openfoam_version(case),
            "migrations": existing.get("migrations") or {},
            "identity_events": existing.get("identity_events") or [],
        })
        if manifest.migrations.get("portable_agent_logs") != "1":
            _sanitize_jsonl(root / "activity.jsonl")
            _sanitize_jsonl(root / "provenance.jsonl")
            manifest.migrations["portable_agent_logs"] = "1"
        binding = self.registry.bind_case(manifest.case_id, case)
        if binding.case_id != manifest.case_id:
            manifest.identity_events.append({
                "at": now,
                "type": binding.disposition,
                "previous_case_id": manifest.case_id,
            })
            manifest.case_id = binding.case_id
        ensure_managed_agents(case)
        if not (root / "policy.md").is_file():
            _atomic_text(root / "policy.md", DEFAULT_POLICY)
        migrated = self._migrate_legacy_history(case, manifest, origin)
        previous = _load_json(root / "context.json")
        context_payload = self._build(case, manifest, binding)
        changed = not previous or _context_digest(previous) != _context_digest(context_payload)
        if changed:
            manifest.context_revision += 1
        context_payload["context_revision"] = manifest.context_revision
        context_payload["generated_at"] = now
        context = CaseContext.model_validate(context_payload)
        manifest.updated_at = now
        manifest.openfoam_version = manifest.openfoam_version or _openfoam_version(case)
        _atomic_json(manifest_path, manifest.model_dump(mode="json"))
        _atomic_json(root / "context.json", context.model_dump(mode="json"))
        _atomic_text(root / "context.md", _render_context(context))
        if changed:
            self.record_provenance(case, {
                "type": "case.context.updated",
                "origin": origin,
                "case_id": manifest.case_id,
                "context_revision": manifest.context_revision,
                "source_hash_count": len(context.source_hashes),
            })
        return ContextBuildResult(
            case_path=str(case),
            manifest=manifest,
            context=context,
            changed=changed,
            binding_disposition=binding.disposition,
            migrated_messages=migrated,
        )

    def inspect(self, case_path: str | Path) -> CaseContext:
        return self.ensure(case_path, origin="inspect").context

    def record_activity(self, case_path: str | Path, event: dict[str, Any]) -> None:
        case = Path(case_path).expanduser().resolve()
        _append_jsonl(
            case / ".prepfoam/agent/activity.jsonl",
            {"at": utc_now(), **event},
        )

    def record_provenance(self, case_path: str | Path, event: dict[str, Any]) -> None:
        case = Path(case_path).expanduser().resolve()
        _append_jsonl(
            case / ".prepfoam/agent/provenance.jsonl",
            {"at": utc_now(), **event},
        )

    def diff(self, case_path: str | Path) -> dict[str, Any]:
        case = Path(case_path).expanduser().resolve()
        stored = _load_json(
            case / ".prepfoam/agent/context.json"
        ).get("source_hashes") or {}
        current = source_hashes(case)
        keys = sorted(set(stored) | set(current))
        return {
            "schema_version": "prepfoam.case-diff/1.0",
            "case_path": str(case),
            "added": [key for key in keys if key not in stored],
            "removed": [key for key in keys if key not in current],
            "modified": [
                key for key in keys
                if key in stored and key in current and stored[key] != current[key]
            ],
            "unchanged": sum(stored.get(key) == current.get(key) for key in keys),
        }

    def _build(
        self, case: Path, manifest: AgentManifest, binding: CaseBinding
    ) -> dict[str, Any]:
        from core.project_environment import knowledge_context
        workflow = _read_workflow(case)
        audit = build_case_check(case, workflow)
        physics = workflow.get("physicalModel") or {}
        materials = (
            _load_json(case / ".prepfoam_materials.json")
            or (workflow.get("materials") or {})
        )
        reactions = (
            materials.get("reaction_networks")
            or materials.get("reactions")
            or (physics.get("pyrolysis") or {})
        )
        source_sidecar = _load_json(case / ".prepfoam_sources.json")
        sources = source_sidecar.get("sources") or workflow.get("sources") or []
        suppression = workflow.get("suppression") or {}
        sprinklers = suppression.get("sprinklers") or workflow.get("sprinklers") or []
        claims = workflow.get("scientificClaims") or workflow.get("scientific_claims") or {}
        verified = claims.get("verified") if isinstance(claims, dict) else []
        illustrative = claims.get("illustrative") if isinstance(claims, dict) else []
        matching_jobs = []
        for row in jobs.all_jobs():
            try:
                same = Path(row.case_path).resolve() == case
            except OSError:
                same = False
            if same:
                matching_jobs.append({
                    "id": row.id,
                    "status": row.status,
                    "started_at": row.started_at,
                    "finished_at": row.finished_at,
                    "return_code": row.return_code,
                    "mpi_ranks": row.mpi_ranks,
                    "operation": row.extra.get("kind") or row.extra.get("operation"),
                })
        fields = audit.get("fields") or []
        return {
            "schema_version": CONTEXT_SCHEMA_VERSION,
            "identity": {
                "case_id": manifest.case_id,
                "name": case.name,
                "canonical_path": str(case),
                "path_fingerprint": binding.path_fingerprint,
            },
            "solver": {
                "project_knowledge": knowledge_context(case),
                "application": audit.get("classification", {}).get("application"),
                "family": audit.get("classification", {}).get("solver_family"),
                "controls": audit.get("controls") or {},
                "numerics": audit.get("numerics") or {},
            },
            "geometry": {
                "source": audit.get("classification", {}).get("geometry_source"),
                "dimensionality": audit.get("classification", {}).get("dimensionality"),
                "source_file": (
                    "system/blockMeshDict"
                    if (case / "system/blockMeshDict").is_file()
                    else "freeform.scad" if (case / "freeform.scad").is_file()
                    else None
                ),
            },
            "mesh": audit.get("mesh") or {},
            "patches": audit.get("geometry", {}).get("patches") or [],
            "boundary_conditions": [
                {
                    "field": field.get("name"),
                    "patches": field.get("boundary_conditions") or {},
                }
                for field in fields
            ],
            "initial_conditions": [
                {
                    "field": field.get("name"),
                    "class": field.get("class"),
                    "dimensions": field.get("dimensions"),
                    "internal_field": field.get("internal_field"),
                }
                for field in fields
            ],
            "materials": materials if isinstance(materials, dict) else {},
            "reactions": reactions if isinstance(reactions, dict) else {},
            "sources": sources if isinstance(sources, list) else [],
            "sprinklers": sprinklers if isinstance(sprinklers, list) else [],
            "validation": audit.get("validation") or {},
            "jobs": matching_jobs,
            "results": audit.get("results") or {},
            "scientific_claims": {
                "verified": verified if isinstance(verified, list) else [],
                "illustrative": illustrative if isinstance(illustrative, list) else [],
            },
            "unknowns": list(dict.fromkeys(
                (audit.get("missing_user_inputs") or [])
                + (audit.get("confirmations_needed") or [])
            )),
            "source_hashes": source_hashes(case),
            "recent_file_changes": _read_provenance_tail(
                case / ".prepfoam/agent/provenance.jsonl"
            ),
            "generated_at": utc_now(),
            "context_revision": manifest.context_revision,
        }

    def _migrate_legacy_history(
        self, case: Path, manifest: AgentManifest, origin: str
    ) -> int:
        path = case / ".prepfoam_copilot.json"
        if not path.is_file():
            return 0
        digest = _hash_file(path)
        if manifest.migrations.get("legacy_copilot") == digest:
            return 0
        payload = _load_json(path)
        count = 0
        for message in payload.get("messages") or []:
            if not isinstance(message, dict):
                continue
            role = str(message.get("role") or "")
            content = str(message.get("content") or "").strip()
            if role not in {"user", "agent", "assistant"} or not content:
                continue
            self.record_activity(case, {
                "type": "chat.message.migrated",
                "origin": origin,
                "role": "assistant" if role == "agent" else role,
                "content": content,
                "legacy_source": message.get("source"),
            })
            count += 1
        manifest.migrations["legacy_copilot"] = digest
        self.record_provenance(case, {
            "type": "migration.completed",
            "origin": origin,
            "migration": "legacy_copilot",
            "message_count": count,
            "source_sha256": digest,
        })
        return count


_SERVICE: CaseContextService | None = None


def get_case_context_service() -> CaseContextService:
    global _SERVICE
    registry = get_agent_registry()
    if _SERVICE is None or _SERVICE.registry.db_path != registry.db_path:
        _SERVICE = CaseContextService(registry)
    return _SERVICE
