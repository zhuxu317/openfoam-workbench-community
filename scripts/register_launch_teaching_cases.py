"""Idempotently register the seven reviewed launch lessons in the local gallery."""

from __future__ import annotations

from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from api.case import _case_gallery_entry  # noqa: E402
from core.case_access import revision  # noqa: E402
from core.example_cases import (  # noqa: E402
    example_case_key, load_example_case_state, remove_example_case, upsert_example_case,
)


CASES = ROOT / "data/cases"
LESSONS = (
    ("teaching_lid_driven_cavity_v2206", "Lid-driven cavity", "icoFoam", "Native blockMesh dictionary", "blockMesh",
     "See how a moving lid drives a laminar recirculation cell.",
     "Copy this cavity. Show me the lid velocity and wall conditions before changing the speed.",
     "Native v2206 inputs; no simplified GUI editor for icoFoam.",
     "400 cells; strict checkMesh passed; two icoFoam steps to 0.02 s. Not a converged vortex validation."),
    ("channel_qa_ramp_parabolic_20260930", "Function inlet · time-ramped parabolic channel", "pimpleFoam",
     "Workbench structured rectangular domain", "blockMesh",
     "Compare mean and peak inlet velocity as a parabolic profile ramps in time.",
     "Copy this channel. Compare the inlet U profile at 0, 0.01, 0.02 and 0.04 s with the saved table.",
     "Structured inlet function and native files are editable; retain external-file conflict review.",
     "Bounded channel startup to 0.04 s; not a general flow validation."),
    ("teaching_cylinder_crossflow_v2206", "Cylinder crossflow", "pimpleFoam", "Official curved blockMesh arcs", "blockMesh",
     "Inspect a low-Re cylinder wake setup and a force monitor without claiming mature shedding.",
     "Copy this cylinder Case. Explain the curved mesh, inlet Reynolds number and cylinder force log.",
     "Native v2206 inputs; pimpleFoam is supported, but this curved mesh is not editable in the simplified box form.",
     "1,800 cells; strict checkMesh passed; two pimpleFoam steps to 0.02 s; force monitor starts. No shedding claim."),
    ("teaching_backward_facing_step_v2206", "Backward-facing step", "simpleFoam", "Official native blockMesh dictionary", "blockMesh",
     "Locate the step, separated region and turbulence boundary inputs.",
     "Copy this step Case. Identify inlet, outlet, walls and turbulence fields; inspect mesh warnings before continuing.",
     "Native simpleFoam v2206 inputs; simplified box editor cannot represent this step topology.",
     "20,540 cells; checkMesh passes and three SIMPLE iterations complete. Strict checkMesh still reports one determinant check; not converged."),
    ("teaching_heated_cavity_v2206", "Differentially heated cavity", "buoyantSimpleFoam",
     "Official native blockMesh dictionary", "blockMesh",
     "Compare hot and cold wall temperatures and the buoyancy setup.",
     "Copy this cavity. Locate the heated and cooled walls, then explain the gravity and thermal inputs.",
     "Native buoyantSimpleFoam v2206 inputs; no simplified GUI adapter for this solver.",
     "2,304 cells; checkMesh passes and three buoyantSimpleFoam iterations complete. Strict checkMesh reports one determinant check; not steady-state validation."),
    ("pool_fire_roof_practice", "Pool fire 2D practice", "fireFoam", "Native blockMesh dictionary",
     "blockMesh + topoSet + createPatch",
     "Use a 2D pool-fire tutorial to inspect boundaries, a roof edit and temperature probes.",
     "Copy this pool-fire practice. Show the 2D boundary recipe and propose a roof plus temperature probes.",
     "Tutorial practice; inspect the native files and current workflow before editing.",
     "Existing practice mesh; no new solver run or fire validation for this gallery release."),
    ("Ren2017_2x6x3_FMFire_20260926", "FM Fire · Ren2017 rack fire (2×6×3)", "fireFoam",
     "Saved OpenSCAD box envelopes and native region inputs", "blockMesh + snappyHexMesh + region extrusion",
     "Trace rack geometry, gas/solid regions, ignition and sprinkler intentions to native inputs.",
     "Copy this FM rack Case. Distinguish the saved engineering draft from its native files and short startup evidence.",
     "FM FireFOAM v2306 Case-specific inputs; not a general FM GUI generator or validated suppression run.",
     "Existing bounded 10-step startup only; not full fire or suppression validation."),
)


def main() -> None:
    state = load_example_case_state()
    for name, title, solver, geometry, mesh, goal, prompt, editable, validation in LESSONS:
        case = CASES / name
        if not case.is_dir():
            raise FileNotFoundError(case)
        key = example_case_key("case", str(case))
        previous = state["entries"].get(key, {})
        entry = {**previous, **_case_gallery_entry(case, title), "key": key,
                 "learning_goal": goal, "ai_prompt": prompt, "geometry_source": geometry,
                 "mesh_method": mesh, "editability_scope": editable, "validation_scope": validation}
        # Existing reference Cases must not be rewritten by gallery registration.
        before = revision(case)
        upsert_example_case(entry)
        if revision(case) != before:
            raise RuntimeError(f"Gallery registration changed source Case {name}")
        print(f"registered {name} {key} {before[:12]} {solver}")
    for name, builtin in (("pool_fire_roof_practice_dev", False),
                          ("openfoam-v2206-incompressible-simplefoam-pitzdaily", True)):
        key = name if builtin else example_case_key("case", str(CASES / name))
        result = remove_example_case(key, builtin=builtin)
        print(f"hidden {name}: {result['found']} (source files untouched)")


if __name__ == "__main__":
    main()
