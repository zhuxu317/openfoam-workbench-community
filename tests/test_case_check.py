from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
import sys
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from core.case_check import build_case_check, format_case_check
from api import chat as chat_api


def _field(name: str, patch_types: dict[str, str]) -> str:
    patches = "\n".join(
        f"    {patch}\n    {{\n        type {bc_type};\n    }}"
        for patch, bc_type in patch_types.items()
    )
    return f"""FoamFile
{{
    class volScalarField;
    object {name};
}}
dimensions [0 0 0 0 0 0 0];
internalField uniform 0;
boundaryField
{{
{patches}
}}
"""


class CaseCheckTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="prepfoam-case-check-")
        self.case = Path(self.temp.name) / "case"
        for relative in ("0", "constant/polyMesh", "system"):
            (self.case / relative).mkdir(parents=True, exist_ok=True)
        (self.case / "system/controlDict").write_text(
            "application simpleFoam;\nendTime 100;\ndeltaT 1;\nwriteInterval 10;\n"
        )
        (self.case / "system/fvSchemes").write_text("FoamFile {}\n")
        (self.case / "system/fvSolution").write_text("FoamFile {}\n")
        (self.case / "constant/transportProperties").write_text("nu 1e-5;\n")
        (self.case / "constant/turbulenceProperties").write_text("simulationType RAS;\n")
        (self.case / "constant/polyMesh/points").write_text("0\n()\n")
        (self.case / "constant/polyMesh/boundary").write_text("""FoamFile
{
    class polyBoundaryMesh;
}
2
(
    inlet
    {
        type patch;
        nFaces 1;
        startFace 0;
    }
    outlet
    {
        type patch;
        nFaces 1;
        startFace 1;
    }
)
""")
        for name in ("U", "p"):
            (self.case / "0" / name).write_text(_field(name, {
                "inlet": "fixedValue" if name == "U" else "zeroGradient",
                "outlet": "zeroGradient" if name == "U" else "fixedValue",
            }))
        (self.case / "log.checkMesh").write_text(
            "cells: 100\nMesh non-orthogonality Max: 12 average: 2\n"
            "Max skewness = 0.4 OK.\nMesh OK.\n"
        )

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_generic_simplefoam_audit_reads_real_files_without_fabricated_patches(self) -> None:
        audit = build_case_check(self.case, {"caseStatus": {"cells": 999}})
        self.assertEqual("steady-incompressible", audit["classification"]["solver_family"])
        self.assertEqual(["inlet", "outlet"], [row["name"] for row in audit["geometry"]["patches"]])
        self.assertEqual(100, audit["mesh"]["cells"])
        self.assertEqual(12, audit["mesh"]["max_non_orthogonality"])
        self.assertTrue(audit["mesh"]["check_mesh_ok"])
        self.assertEqual([], audit["issues"])
        self.assertEqual("ready-for-validation", audit["overall"]["readiness"])
        self.assertIn("Prepare & Validate", format_case_check(audit))

    def test_compact_boundary_uses_explicit_patch_before_shared_selector(self) -> None:
        (self.case / '0/U').write_text(
            'boundaryField { inlet {type fixedValue; value uniform (3 0 0);} '
            '"(inlet|out.*)" {type zeroGradient;} }')
        audit = build_case_check(self.case)
        velocity = next(f for f in audit['fields'] if f['name'] == 'U')
        self.assertEqual({'inlet': 'fixedValue', 'outlet': 'zeroGradient'}, velocity['boundary_types'])
        self.assertFalse(any(i['code'] == 'field-patch-missing' for i in audit['issues']))

    def test_patch_group_wins_over_wildcard_but_an_unmatched_patch_stays_missing(self) -> None:
        mesh = self.case / 'constant/polyMesh/boundary'
        mesh.write_text(mesh.read_text().replace('type patch;', 'type patch;\n inGroups 1(feeds);', 1))
        velocity = self.case / '0/U'
        velocity.write_text('boundaryField { feeds {type fixedValue;} ".*" {type zeroGradient;} }')
        audit = build_case_check(self.case)
        field = next(f for f in audit['fields'] if f['name'] == 'U')
        self.assertEqual('fixedValue', field['boundary_types']['inlet'])
        self.assertEqual('zeroGradient', field['boundary_types']['outlet'])
        velocity.write_text('boundaryField { "in.*" {type fixedValue;} }')
        issues = build_case_check(self.case)['issues']
        self.assertEqual(['outlet'], [i['patch'] for i in issues if i['code'] == 'field-patch-missing'])

    def test_empty_mesh_patch_requires_empty_field_boundary(self) -> None:
        boundary = (self.case / "constant/polyMesh/boundary").read_text()
        boundary = boundary.replace("2\n(", "3\n(").replace(
            "\n)",
            "\n    frontAndBack\n    {\n        type empty;\n        nFaces 2;\n        startFace 2;\n    }\n)",
        )
        (self.case / "constant/polyMesh/boundary").write_text(boundary)
        for name in ("U", "p"):
            (self.case / "0" / name).write_text(_field(name, {
                "inlet": "fixedValue" if name == "U" else "zeroGradient",
                "outlet": "zeroGradient" if name == "U" else "fixedValue",
                "frontAndBack": "fixedValue",
            }))
        audit = build_case_check(self.case)
        codes = [row["code"] for row in audit["issues"]]
        self.assertIn("empty-patch-mismatch", codes)
        self.assertEqual("blocked", audit["overall"]["readiness"])

    def test_fire_case_requests_source_intent_without_inventing_it(self) -> None:
        control = self.case / "system/controlDict"
        control.write_text(control.read_text().replace("simpleFoam", "fireFoam"))
        audit = build_case_check(self.case)
        self.assertEqual("fire", audit["classification"]["solver_family"])
        self.assertTrue(any("cold-flow" in row for row in audit["confirmations_needed"]))
        self.assertTrue(any(row["code"] == "missing-fields" for row in audit["issues"]))
        self.assertTrue(any(row["code"] == "missing-physics" for row in audit["issues"]))
        self.assertEqual("setup", audit["setup_guide"]["stage"])

    def test_copilot_check_passes_deterministic_evidence_to_selected_provider(self) -> None:
        class Provider:
            label_with_model = "Codex · test"

            def complete(self, system, messages, **kwargs):
                self.system = system
                self.prompt = messages[0].content
                return "Evidence-backed review"

        provider = Provider()
        request = chat_api.CaseCheckRequest(
            case_path=str(self.case),
            workflow={"caseStatus": {"cells": 999}},
            messages=[
                chat_api.Message(role="user", content="请用中文介绍这个算例"),
                chat_api.Message(role="user", content="/check"),
            ],
        )
        with (
            patch.object(chat_api, "validate_case_path", return_value=self.case) as validate,
            patch.object(chat_api, "get_provider", return_value=provider),
        ):
            response = chat_api.check_case(request, "codex", "test", "high", True)
        self.assertEqual("Codex · test", response.provider)
        self.assertEqual("Evidence-backed review", response.answer)
        self.assertIn('"check_mesh_ok": true', provider.prompt)
        self.assertIn("do not call a fluid-only case incomplete", provider.system)
        self.assertIn("respond entirely in English", provider.system)
        self.assertIn('"content": "/check"', provider.prompt)
        self.assertTrue(any(
            call.kwargs.get("require_openfoam_case") is False
            for call in validate.call_args_list
        ))

    def test_geometry_draft_guides_mesh_setup_without_dictionary_noise(self) -> None:
        draft = Path(self.temp.name) / "geometry-draft"
        draft.mkdir()
        (draft / "freeform.scad").write_text("cube([1, 1, 1]);\n")
        workflow = {
            "geometry": {
                "domain": [10, 6, 4],
                "stack": [
                    {"name": "Fuel_BoxArray"},
                    {"name": "Visual_SprinklerDirection"},
                ],
                "params": {
                    "source": "ai-freeform-openscad",
                    "cell_size": 0.2,
                    "mesh_strategy": "balanced",
                },
            },
        }

        audit = build_case_check(draft, workflow)

        self.assertEqual("needs-setup", audit["overall"]["readiness"])
        self.assertEqual("mesh", audit["setup_guide"]["stage"])
        self.assertEqual("1 physical module(s)", audit["setup_guide"]["questions"][0]["current"])
        self.assertEqual("Open Mesh setup", audit["setup_guide"]["primary_action"]["label"])
        self.assertNotIn("missing-system", [row["code"] for row in audit["issues"]])
        formatted = format_case_check(audit)
        self.assertIn("Mesh preparation", formatted)
        self.assertNotIn("system/controlDict", formatted)


if __name__ == "__main__":
    unittest.main()
