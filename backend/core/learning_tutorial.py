"""Case-local, evidence-gated teaching progress; never runs tools or edits physics."""

from __future__ import annotations

import json
import math
import re
import threading
from pathlib import Path

from fastapi import HTTPException
from pydantic import BaseModel, Field

from core.blockmesh_import import parse_blockmesh_summary, state_for_case
from core.case_context import _atomic_json
from core.case_paths import safe_case_file
from core.config import PROJECT_ROOT

LESSON = json.loads((PROJECT_ROOT / "harness/tutorials/pool_fire_2d.json").read_text())
PROGRESS_FILE = ".prepfoam/learning.json"
_LOCK = threading.RLock()


class LearningProgress(BaseModel):
    lesson_id: str
    version: str
    completed: list[str] = Field(default_factory=list)


def read_progress(case: Path) -> LearningProgress | None:
    path = safe_case_file(case, PROGRESS_FILE)
    if not path.exists():
        return None
    try:
        progress = LearningProgress.model_validate_json(path.read_text())
        ids = [step["id"] for step in LESSON["walkthrough"]]
        if (progress.lesson_id != LESSON["id"] or progress.version != LESSON["version"]
                or progress.completed != ids[:len(progress.completed)]):
            raise ValueError("lesson identity/version or progress sequence differs")
        return progress
    except ValueError as error:
        raise HTTPException(409, {"stage": "learning-progress", "message": str(error)}) from error


def initialize_progress(case: Path) -> None:
    with _LOCK:
        path = safe_case_file(case, PROGRESS_FILE)
        if path.exists():
            raise HTTPException(409, "practice progress already exists; refusing to overwrite")
        _atomic_json(path, LearningProgress(lesson_id=LESSON["id"], version=LESSON["version"]).model_dump())


def learning_prompt(case: Path, mode: str = "chat") -> str:
    if read_progress(case) is None:
        return ""
    modes = {"annotation": {"inspect", "roof", "probes"}, "geometry": {"roof", "mesh"},
             "chat": {step["id"] for step in LESSON["steps"]}}
    def parameter(match):
        key = match[1]
        if key == "probe_table":
            return json.dumps(LESSON["probes"], ensure_ascii=False)
        value = LESSON
        for part in key.split("."):
            value = value[part]
        return json.dumps(value) if isinstance(value, list) else str(value)
    instructions = {step["id"]: re.sub(r"\{\{([a-z_.]+)\}\}", parameter, step["agent_instruction"])
                    for step in LESSON["steps"] if step["id"] in modes[mode]}
    context = {"lesson_id": LESSON["id"], "version": LESSON["version"],
               "instruction_revision": LESSON["instruction_revision"], "source": LESSON["source"],
               "scope": LESSON["agent_scope"], "task_constraints": instructions}
    return "\n<SAVED_CASE_LEARNING_HARNESS>\n" + json.dumps(context, ensure_ascii=False) + "\n</SAVED_CASE_LEARNING_HARNESS>\n"


def _json(case: Path, relative: str) -> dict:
    path = safe_case_file(case, relative)
    if not path.is_file():
        return {}
    data = json.loads(path.read_text())
    if not isinstance(data, dict):
        raise ValueError(f"{relative} must be a JSON object")
    return data


def _roof_present(case: Path) -> bool:
    summary = parse_blockmesh_summary(safe_case_file(case, "system/blockMeshDict"))
    if not summary["blocks"]:
        return False
    roof = LESSON["roof"]
    patches = [row for row in summary["patches"] if row["name"] == roof["patch"]]
    if len(patches) != 1 or patches[0]["mesh_patch_type"] != "wall":
        return False
    faces = patches[0]["source_faces"]
    vertices = summary["vertices"]
    if len(faces) != 4:
        return False
    points = [vertices[index] for face in faces for index in face]
    if any(abs(fn(point[axis] for point in points) - roof[key][axis]) > 1e-6
           for key, fn in (("min", min), ("max", max)) for axis in range(3)):
        return False
    # A named patch alone is insufficient: no fluid block may occupy the roof.
    for block in summary["blocks"]:
        points = [vertices[index] for index in block["vertex_ids"]]
        if all(min(max(p[a] for p in points), roof["max"][a])
               - max(min(p[a] for p in points), roof["min"][a]) > 1e-6 for a in range(3)):
            return False
    return True


def _probes_present(case: Path) -> bool:
    monitors = (_json(case, ".viscfd_metadata.json").get("workflow") or {}).get("monitors") or {}
    return _contains_probes(monitors)


def _contains_probes(monitors: dict) -> bool:
    probes = monitors.get("probes") or []
    for expected in LESSON["probes"]:
        matching = [row for row in probes if row.get("name") == expected["name"]]
        if len(matching) != 1 or matching[0].get("position") != expected["position"] or "T" not in matching[0].get("fields", []):
            return False
    return True


def _samples_reach_end(case: Path) -> bool:
    """Require finite wall/probe histories and T output, not just a report file."""
    root = safe_case_file(case, f"postProcessing/{LESSON['patch_monitor']['name']}")
    mesh_paths = [safe_case_file(case, f"constant/polyMesh/{name}") for name in ("points", "faces", "boundary")]
    if not all(path.is_file() for path in mesh_paths):
        return False
    mesh_time = max(path.stat().st_mtime_ns for path in mesh_paths)
    installed = safe_case_file(case, ".viscfd_mesh_kind")
    if installed.is_file():
        mesh_time = max(mesh_time, installed.stat().st_mtime_ns)
    applied = _json(case, ".prepfoam_monitors.json").get("monitors") or {}
    if not _contains_probes(applied):
        return False
    times = set()
    for path in root.glob("*/surfaceFieldValue.dat"):
        safe = safe_case_file(case, path.relative_to(case))
        if safe.stat().st_mtime_ns < mesh_time:
            continue
        if safe.stat().st_size > 10_000_000:
            raise ValueError("lesson monitor data exceeds the inspection limit")
        for line in safe.read_text().splitlines():
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            values = line.split()
            time, temperature = float(values[0]), float(values[1])
            if not math.isfinite(time) or not math.isfinite(temperature):
                return False
            times.add(time)
    horizon = LESSON["run"]["end_time_s"]
    saved_temperature = False
    for path in case.iterdir():
        try:
            time = float(path.name)
        except ValueError:
            continue
        if math.isfinite(time) and time >= horizon - 1e-6:
            for field in ("T", "T.gz"):
                temperature = safe_case_file(case, path.name + "/" + field)
                if temperature.is_file() and temperature.stat().st_mtime_ns >= mesh_time:
                    saved_temperature = True
    probe_times = set()
    for path in safe_case_file(case, "postProcessing/probes").glob("*/T"):
        safe = safe_case_file(case, path.relative_to(case))
        if safe.stat().st_mtime_ns < mesh_time:
            continue
        if safe.stat().st_size > 10_000_000:
            raise ValueError("lesson probe data exceeds the inspection limit")
        for line in safe.read_text().splitlines():
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            values = [float(value) for value in line.split()]
            if len(values) != len(applied["probes"]) + 1 or not all(math.isfinite(value) for value in values):
                return False
            probe_times.add(values[0])
    return saved_temperature and all(len(rows) > 1 and min(rows) < horizon / 2 and max(rows) >= horizon - 1e-6 for rows in (times, probe_times))


def _report_present(case: Path) -> bool:
    root = safe_case_file(case, f"postProcessing/{LESSON['patch_monitor']['name']}")
    samples = [safe_case_file(case, path.relative_to(case)) for path in root.glob("*/surfaceFieldValue.dat")]
    if not samples:
        return False
    latest = max(path.stat().st_mtime_ns for path in samples)
    report = f"postProcessing/prepfoam-reports/{LESSON['patch_monitor']['name']}"
    files = [safe_case_file(case, f"{report}/{name}") for name in ("REPORT.md", "temperature.png")]
    return all(path.is_file() and path.stat().st_size > 0 and path.stat().st_mtime_ns >= latest for path in files)


def evidence(case: Path) -> dict:
    checks = {}
    def check(key, function, message):
        try:
            passed = bool(function())
            checks[key] = {"passed": passed, "message": message if not passed else "Observed in saved Case data."}
        except (ValueError, KeyError, TypeError, IndexError, OSError) as error:
            checks[key] = {"passed": False, "message": f"Cannot inspect {key}: {error}"}

    check("roof", lambda: _roof_present(case), "Submit the roof annotation and wait for the accepted blockMesh edit (ceilingBlockWall, 0.50 x 0.10 m).")
    def mesh_ready():
        state = state_for_case(case)
        return checks["roof"]["passed"] and state.get("mesh_freshness") == "fresh" and (state.get("last_check_mesh") or {}).get("mesh_ok") is True
    check("mesh", mesh_ready, "Regenerate the formal roof mesh and pass checkMesh; a preview or stale mesh is insufficient.")
    check("probes", lambda: _probes_present(case), "Save all three named temperature probes at the lesson coordinates. Wait for the Case checkpoint after AI applies them.")
    check("samples", lambda: checks["mesh"]["passed"] and checks["probes"]["passed"] and _samples_reach_end(case), "No finite roof_Tmax/probe samples and saved T field spanning 3 s yet. Apply monitors, run, and inspect failures in Co-Pilot. Parallel results need reconstruction for this lesson check.")
    check("report", lambda: checks["samples"]["passed"] and _report_present(case), "Generate fresh REPORT.md and temperature.png from the actual roof_Tmax samples.")
    return checks


def lesson_status(case: Path) -> dict:
    progress = read_progress(case)
    if progress is None:
        raise HTTPException(404, "this Case is not a standalone practice Case")
    checks = evidence(case)
    steps = LESSON["walkthrough"]
    index = len(progress.completed)
    # Edits/undo can invalidate earlier evidence; saved reading progress cannot bypass it.
    for i, step in enumerate(steps[:index]):
        if step["gate"] != "review" and not checks[step["gate"]]["passed"]:
            index = i
            break
    return {"lesson_id": progress.lesson_id, "version": progress.version,
            "case_path": str(case), "completed": progress.completed,
            "index": index, "finished": index == len(steps), "checks": checks}


def advance(case: Path, expected_step: str) -> dict:
    with _LOCK:
        status = lesson_status(case)
        if status["finished"] or LESSON["walkthrough"][status["index"]]["id"] != expected_step:
            raise HTTPException(409, {"stage": "learning-progress", "message": "Step changed. Refresh the practice Case."})
        step = LESSON["walkthrough"][status["index"]]
        if step["gate"] != "review" and not status["checks"][step["gate"]]["passed"]:
            raise HTTPException(422, {"stage": "learning-evidence", **status["checks"][step["gate"]]})
        progress = read_progress(case)
        progress.completed = [step["id"] for step in LESSON["walkthrough"][:status["index"] + 1]]
        _atomic_json(safe_case_file(case, PROGRESS_FILE), progress.model_dump())
        return lesson_status(case)
