"""Seed the gallery thumbnails shown in the empty-state Viewport.

Reads templates from `backend.core.templates` (single source of truth),
builds geometry for each into `data/cases/_tpl_<key>/`, and renders a 3/4
PNG thumbnail via `preview_render`. Re-runnable; existing thumbnails are
overwritten.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "scripts"))
# Load `templates.py` directly (not via the `core` package) so we don't pull
# in `core/__init__.py` → `pydantic_settings`, which isn't in the viz311 env.
sys.path.insert(0, str(PROJECT_ROOT / "backend" / "core"))

from templates import TEMPLATES  # noqa: E402
from geometry_builder import RackParams, build  # noqa: E402

CASES_ROOT = PROJECT_ROOT / "data" / "cases"


def main() -> int:
    preview = PROJECT_ROOT / "scripts" / "preview_render.py"
    for tpl in TEMPLATES:
        case = CASES_ROOT / f"_tpl_{tpl.key}"
        print(f"\n=== {tpl.key} ({tpl.name}) ===")
        build(RackParams(**tpl.params), case)
        env = {**os.environ, "PYVISTA_OFF_SCREEN": "true", "DISPLAY": ":99"}
        rc = subprocess.run(
            [sys.executable, str(preview),
             "--case", str(case), "--views", "three_quarter"],
            env=env,
        ).returncode
        if rc != 0:
            print(f"[warn] preview failed for {tpl.key} (rc={rc})")
            continue
        thumb = case / "preview" / "preview_three_quarter.png"
        print(f"  thumb -> {thumb}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
