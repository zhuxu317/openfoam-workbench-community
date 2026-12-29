import hashlib
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from core.fm_native_inputs import apply_native_inputs, native_trial_status
from core.fm_trial_monitors import render_fm_v2306_monitors


class FMNativeInputTests(unittest.TestCase):
    def test_native_trial_status_separates_generated_and_pending(self):
        with tempfile.TemporaryDirectory() as tmp:
            case = Path(tmp)
            config = {
                "solver_profile": "fm-firefoam-v2306",
                "sprinklers": [{} for _ in range(15)],
                "ignitors": [
                    {"name": f"Ignitor_{n}", "parameters": {
                        "position": {"value": [n, 0, 0]}, "normal": {"value": [0, 0, 1]}}}
                    for n in range(1, 5)
                ],
                "materials": [{"name": "Cardboard"}, {"name": "Hardwood"}],
                "monitors": [
                    {"name": "Residuals", "parameters": {
                        "operation": {"value": "solverInfo"}, "fields": {"value": ["p"]},
                        "write_every_timestep": {"value": True}}},
                    {"name": "SprayInventory", "parameters": {}},
                ],
            }
            self.assertIsNone(native_trial_status(case, config))
            files = {
                "constant/suppressionCloudProperties": "type RTIModel;\n" * 15,
                "system/fvOptions": "".join(
                    f"Ignitor_{n}\n{{\npoints (({n} 0 0.005));\n}}\n" for n in range(1, 5)
                ),
                "constant/cardboardRegion/thermo.solid": "solid\n",
                "constant/woodRegion/thermo.solid": "solid\n",
                "constant/pyrolysisZones": "zones\n",
                "system/fmTrialFunctions": render_fm_v2306_monitors(config).text,
            }
            apply_native_inputs(case, files)
            with patch("core.fm_mesh_publish.publication_status", return_value={"smoke_status": "current"}):
                status = native_trial_status(case, config)
                self.assertTrue(status["sprinklers"]["short_smoke_tested"])
                self.assertTrue(status["ignitors"]["generated"])
                self.assertTrue(status["materials"]["generated"])
                self.assertEqual(status["monitors"]["generated"], ["Residuals"])
                self.assertEqual(status["monitors"]["pending"], ["SprayInventory"])
                (case / "system/fvOptions").write_text("external edit\n")
                self.assertFalse(native_trial_status(case, config)["ignitors"]["generated"])

    def test_create_repeat_external_edit_and_approval(self):
        with tempfile.TemporaryDirectory() as tmp:
            case = Path(tmp)
            path = case / "system" / "controlDict"
            first = apply_native_inputs(case, {"system/controlDict": "A\n"})
            self.assertEqual(first["results"][0]["status"], "created")
            self.assertEqual(apply_native_inputs(case, {"system/controlDict": "A\n"})["results"][0]["status"], "unchanged")
            path.write_text("external\n")
            conflict = apply_native_inputs(case, {"system/controlDict": "B\n"})
            self.assertEqual(conflict["results"][0]["reason"], "external_edit")
            self.assertEqual(path.read_text(), "external\n")
            approval = {
                "current_sha256": hashlib.sha256(b"external\n").hexdigest(),
                "proposed_sha256": hashlib.sha256(b"B\n").hexdigest(),
            }
            path.write_text("new user edit\n")
            raced = apply_native_inputs(case, {"system/controlDict": "B\n"}, approvals={"system/controlDict": approval})
            self.assertEqual(raced["results"][0]["status"], "conflict")
            self.assertEqual(path.read_text(), "new user edit\n")
            approval["current_sha256"] = hashlib.sha256(b"new user edit\n").hexdigest()
            accepted = apply_native_inputs(case, {"system/controlDict": "B\n"}, approvals={"system/controlDict": approval})
            self.assertEqual(accepted["results"][0]["status"], "updated")
            self.assertEqual(path.read_text(), "B\n")

    def test_unowned_input_and_partial_application(self):
        with tempfile.TemporaryDirectory() as tmp:
            case = Path(tmp)
            (case / "system").mkdir()
            (case / "system" / "controlDict").write_text("user\n")
            result = apply_native_inputs(case, {"system/controlDict": "generated\n", "constant/g": "gravity\n"})
            self.assertEqual(result["status"], "partial_failure")
            self.assertEqual((case / "system" / "controlDict").read_text(), "user\n")
            self.assertEqual((case / "constant" / "g").read_text(), "gravity\n")

    def test_symlink_path_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            case = Path(tmp) / "case"
            outside = Path(tmp) / "outside"
            case.mkdir()
            outside.mkdir()
            (case / "system").symlink_to(outside, target_is_directory=True)
            with self.assertRaisesRegex(ValueError, "symlink"):
                apply_native_inputs(case, {"system/controlDict": "x"})


if __name__ == "__main__":
    unittest.main()
