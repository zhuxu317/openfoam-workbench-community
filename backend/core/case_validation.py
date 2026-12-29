from __future__ import annotations

import hashlib
import json
from datetime import datetime
from pathlib import Path


VALIDATION_FILE = ".prepfoam_validation.json"
SETUP_DIRS = {"0", "0.orig", "constant", "system"}


def setup_fingerprint(case: Path) -> str:
    from core.tutorial_evidence import chemkin_hashes
    digest = hashlib.sha256()
    for directory in sorted(SETUP_DIRS):
        root = case / directory
        if not root.exists():
            continue
        for path in sorted(root.rglob("*")):
            if not path.is_file():
                continue
            relative = path.relative_to(case)
            stat = path.stat()
            digest.update(relative.as_posix().encode())
            digest.update(str(stat.st_size).encode())
            digest.update(str(stat.st_mtime_ns).encode())
    for name, value in sorted(chemkin_hashes(case).items()):
        digest.update(name.encode() + b"\0" + value.encode())
    return digest.hexdigest()


def record_validation(
    case: Path,
    application: str,
    check_mesh_mode: str,
    validation_mode: str = "solver_dry_run_one_step",
) -> dict:
    payload = {
        "schema_version": 1,
        "status": "ready",
        "application": application,
        "validated_at": datetime.now().isoformat(timespec="seconds"),
        "validation_mode": validation_mode,
        "check_mesh_mode": check_mesh_mode,
        "setup_fingerprint": setup_fingerprint(case),
    }
    (case / VALIDATION_FILE).write_text(json.dumps(payload, indent=2) + "\n")
    return payload


def validation_status(case: Path) -> dict:
    path = case / VALIDATION_FILE
    if not path.is_file():
        return {
            "status": "not_validated",
            "export_ready": False,
            "reason": "Run Prepare & Validate before exporting.",
        }
    try:
        payload = json.loads(path.read_text())
    except json.JSONDecodeError:
        return {
            "status": "invalid_record",
            "export_ready": False,
            "reason": "The validation record is unreadable.",
        }
    current = setup_fingerprint(case)
    ready = (
        payload.get("status") == "ready"
        and payload.get("setup_fingerprint") == current
    )
    return {
        **payload,
        "status": "ready" if ready else "stale",
        "export_ready": ready,
        "reason": "" if ready else "Case setup changed after its last validation.",
        "current_fingerprint": current,
    }
