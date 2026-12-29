"""Conflict-aware writes for the FM trial's generated OpenFOAM inputs."""

from __future__ import annotations

import difflib
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import tempfile
import uuid

from . import case_access


LEDGER = ".prepfoam/fm-native-inputs.json"


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _target(case: Path, name: str) -> Path:
    path = PurePosixPath(name)
    if (
        path.is_absolute() or len(path.parts) < 2 or path.parts[0] not in {"0", "constant", "system"}
        or any(part in {".", ".."} for part in path.parts)
    ):
        raise ValueError(f"not a managed native input path: {name}")
    target = case.joinpath(*path.parts)
    current = case
    for part in path.parts:
        current = current / part
        if current.is_symlink():
            raise ValueError(f"symlink in managed input path: {name}")
    return target


def _ledger(case: Path) -> dict:
    path = case / LEDGER
    if path.is_symlink():
        raise ValueError("native input ledger is a symlink")
    return json.loads(path.read_text()) if path.is_file() else {"schema_version": 1, "files": {}}


def _diff(current: bytes | None, proposed: bytes) -> str:
    before = (current or b"").decode("utf-8", errors="replace").splitlines(keepends=True)
    after = proposed.decode("utf-8", errors="replace").splitlines(keepends=True)
    return "".join(difflib.unified_diff(before, after, fromfile="saved input", tofile="generated input"))[:12000]


def apply_native_inputs(
    case: Path,
    files: dict[str, str],
    *,
    approvals: dict[str, dict[str, str]] | None = None,
    expected_revision: str | None = None,
) -> dict:
    """Apply independent files; conflicts stay untouched and are returned with diffs.

    An approval is bound to both current and proposed SHA-256. Callers must
    present the conflict to the user before supplying it.
    """
    case = case.resolve(strict=True)
    if not case.is_dir() or not files:
        raise ValueError("existing Case and at least one input required")
    if len(files) > 100:
        raise ValueError("too many native inputs")
    approvals = approvals or {}
    targets = {name: _target(case, name) for name in files}
    for name, content in files.items():
        if not isinstance(content, str) or len(content.encode("utf-8")) > 10_000_000:
            raise ValueError(f"invalid native input size/content: {name}")
    with case_access.case_lock(case):
        if expected_revision is not None:
            case_access.check_revision(case, expected_revision)
        ledger = _ledger(case)
        operation_id = str(uuid.uuid4())
        results: list[dict] = []
        changed = False
        for name, content in sorted(files.items()):
            target = targets[name]
            proposed = content.encode("utf-8")
            proposed_hash = _sha(proposed)
            current = target.read_bytes() if target.is_file() else None
            current_hash = _sha(current) if current is not None else None
            prior = ledger["files"].get(name)
            if current == proposed:
                results.append({"path": name, "status": "unchanged", "sha256": proposed_hash})
                continue
            approval = approvals.get(name)
            managed_unchanged = prior is not None and current_hash == prior.get("sha256")
            approved = approval == {"current_sha256": current_hash, "proposed_sha256": proposed_hash}
            if current is not None and not (managed_unchanged or approved):
                results.append({
                    "path": name, "status": "conflict", "reason": "external_edit" if prior else "unowned_input",
                    "current_sha256": current_hash, "proposed_sha256": proposed_hash,
                    "diff": _diff(current, proposed),
                })
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            if current is not None:
                backup = case / ".prepfoam" / "fm-native-backups" / operation_id / name
                backup.parent.mkdir(parents=True, exist_ok=True)
                backup.write_bytes(current)
            # Recheck after backup; external editors do not participate in case_lock.
            latest = target.read_bytes() if target.is_file() else None
            if latest != current:
                results.append({
                    "path": name, "status": "conflict", "reason": "changed_during_write",
                    "current_sha256": _sha(latest) if latest is not None else None,
                    "proposed_sha256": proposed_hash,
                    "diff": _diff(latest, proposed),
                })
                continue
            fd, staged_name = tempfile.mkstemp(prefix=".fm-native-", dir=target.parent)
            try:
                with os.fdopen(fd, "wb") as stream:
                    stream.write(proposed)
                    stream.flush()
                    os.fsync(stream.fileno())
                if current is None:
                    try:
                        os.link(staged_name, target)
                    except FileExistsError:
                        results.append({"path": name, "status": "conflict", "reason": "created_during_write"})
                        continue
                else:
                    if target.read_bytes() != current:
                        results.append({"path": name, "status": "conflict", "reason": "changed_during_write"})
                        continue
                    os.replace(staged_name, target)
                ledger["files"][name] = {"sha256": proposed_hash, "base_revision": expected_revision}
                changed = True
                results.append({"path": name, "status": "created" if current is None else "updated", "sha256": proposed_hash})
            finally:
                if os.path.exists(staged_name):
                    os.unlink(staged_name)
        if changed:
            ledger_path = case / LEDGER
            ledger_path.parent.mkdir(parents=True, exist_ok=True)
            fd, staged_name = tempfile.mkstemp(prefix=".fm-native-ledger-", dir=ledger_path.parent)
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as stream:
                    json.dump(ledger, stream, indent=2, sort_keys=True)
                    stream.write("\n")
                os.replace(staged_name, ledger_path)
            finally:
                if os.path.exists(staged_name):
                    os.unlink(staged_name)
        conflicts = sum(item["status"] == "conflict" for item in results)
        applied = sum(item["status"] in {"created", "updated"} for item in results)
        return {
            "operation_id": operation_id,
            "status": "partial_failure" if conflicts and applied else "conflict" if conflicts else "applied",
            "results": results,
        }


def native_trial_status(case: Path, configuration: dict | None) -> dict | None:
    """Report generated FM inputs separately from saved intents and qualification."""
    if not configuration or configuration.get("solver_profile") != "fm-firefoam-v2306":
        return None
    try:
        ledger = _ledger(case)
        if not ledger.get("files"):
            return None
        def current(name: str) -> bool:
            path = _target(case, name)
            recorded = ledger["files"].get(name)
            return bool(recorded and path.is_file() and not path.is_symlink()
                        and _sha(path.read_bytes()) == recorded.get("sha256"))

        from .fm_mesh_publish import publication_status
        from .fm_trial_monitors import render_fm_v2306_monitors

        cloud = case / "constant/suppressionCloudProperties"
        pilot = case / "system/fvOptions"
        sprinkler_ready = (current("constant/suppressionCloudProperties")
                           and cloud.read_text().count("type RTIModel;") == len(configuration.get("sprinklers", [])) == 15)
        ignitor_ready = current("system/fvOptions") and len(configuration.get("ignitors", [])) == 4
        if ignitor_ready:
            content = pilot.read_text()
            ignitor_ready = all(
                content.count(f"{item['name']}\n{{") == 1
                and f"points (({' '.join(f'{float(p) + .005 * float(n):.12g}' for p, n in zip(item['parameters']['position']['value'], item['parameters']['normal']['value']))}));" in content
                for item in configuration["ignitors"]
            )
        material_ready = all(current(f"constant/{region}/thermo.solid") for region in ("cardboardRegion", "woodRegion"))
        material_ready = material_ready and current("constant/pyrolysisZones") and len(configuration.get("materials", [])) == 2
        monitor_render = render_fm_v2306_monitors(configuration)
        monitor_file = case / "system/fmTrialFunctions"
        monitor_current = current("system/fmTrialFunctions") and monitor_file.read_text() == monitor_render.text
        publication = publication_status(case)
        smoke = publication.get("smoke_status") == "current"
        return {
            "sprinklers": {"generated": bool(sprinkler_ready), "short_smoke_tested": bool(smoke and sprinkler_ready)},
            "ignitors": {"generated": bool(ignitor_ready), "short_smoke_tested": bool(smoke and ignitor_ready)},
            "materials": {"generated": bool(material_ready), "short_smoke_tested": bool(smoke and material_ready)},
            "monitors": {
                "generated": list(monitor_render.generated) if monitor_current else [],
                "pending": [item.name for item in monitor_render.blockers],
                "short_smoke_tested": bool(smoke and monitor_current),
            },
            "qualification": "not_qualified",
            "smoke_status": publication.get("smoke_status", "not_recorded"),
        }
    except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError):
        return None
