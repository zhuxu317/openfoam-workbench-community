from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
VIZ_PYTHON = os.environ.get("PREPFOAM_VIZ_PYTHON") or sys.executable
SCRIPT = ROOT / "scripts" / "generate_patch_temperature_report.py"

from api import results  # noqa: E402


class PatchTemperatureReportTests(unittest.TestCase):
    def _write_samples(self, case: Path, monitor: str, patch: str) -> None:
        data = case / "postProcessing" / monitor / "0"
        data.mkdir(parents=True)
        (data / "surfaceFieldValue.dat").write_text(
            f"# Region type : patch {patch}\n"
            "# Faces       : 4\n"
            "# Time max(T)\n"
            "0 300\n"
            "0.5 420\n"
            "1.0 390\n"
        )

    def test_report_uses_peak_and_final_patch_samples(self) -> None:
        with tempfile.TemporaryDirectory(prefix="prepfoam-temperature-report-") as raw:
            case = Path(raw) / "case"
            self._write_samples(case, "ceilingBlock_Tmax", "ceilingBlock")

            process = subprocess.run(
                [
                    VIZ_PYTHON, str(SCRIPT),
                    "--case", str(case),
                    "--monitor", "ceilingBlock_Tmax",
                    "--patch", "ceilingBlock",
                ],
                capture_output=True,
                text=True,
                check=True,
            )
            report = json.loads(process.stdout)

            self.assertEqual(420.0, report["peak_temperature_K"])
            self.assertEqual(0.5, report["peak_time_s"])
            self.assertEqual(390.0, report["final_temperature_K"])
            self.assertTrue(Path(report["png_path"]).is_file())
            markdown = Path(report["markdown_path"])
            markdown_text = markdown.read_text()
            self.assertIn("420.000 K", markdown_text)
            self.assertIn("Thermocouple Selection Envelope", markdown_text)
            self.assertEqual(250.0, report["selection_minimum_upper_range_C"])

    def test_report_resolves_the_unique_recorded_monitor_for_the_patch(self) -> None:
        with tempfile.TemporaryDirectory(prefix="prepfoam-temperature-report-alias-") as raw:
            case = Path(raw) / "case"
            self._write_samples(case, "ceiling_block_max_T", "CeilingBlock_Wall")

            process = subprocess.run(
                [
                    VIZ_PYTHON, str(SCRIPT),
                    "--case", str(case),
                    "--monitor", "ceilingBlock_Tmax",
                    "--patch", "CeilingBlock_Wall",
                ],
                capture_output=True,
                text=True,
                check=True,
            )
            report = json.loads(process.stdout)

            self.assertEqual("ceiling_block_max_T", report["monitor_name"])
            self.assertEqual("ceilingBlock_Tmax", report["requested_monitor_name"])
            self.assertTrue(Path(report["markdown_path"]).is_file())

    def test_backfill_uses_a_separate_control_dictionary(self) -> None:
        with tempfile.TemporaryDirectory(prefix="prepfoam-temperature-backfill-") as raw:
            case = Path(raw) / "case"
            (case / "system").mkdir(parents=True)
            (case / "constant/polyMesh").mkdir(parents=True)
            (case / "0").mkdir()
            (case / "0.1").mkdir()
            original = "application fireFoam;\nendTime 0.1;\n"
            (case / "system/controlDict").write_text(original)
            (case / "constant/polyMesh/boundary").write_text(
                "1\n(\n    CeilingBlock_Wall\n    {\n        type wall;\n"
                "        nFaces 1;\n        startFace 0;\n    }\n)\n"
            )

            with (
                patch.object(results.jobs, "latest_for_case", return_value=None),
                patch.object(
                    results.subprocess,
                    "run",
                    return_value=subprocess.CompletedProcess([], 0),
                ) as run,
            ):
                results._backfill_patch_temperature_monitor(
                    case, "ceiling_block_max_T", "CeilingBlock_Wall"
                )

            generated = case / ".prepfoam/reportBackfill/ceiling_block_max_T/controlDict"
            self.assertIn("surfaceFieldValue", generated.read_text())
            self.assertIn("CeilingBlock_Wall", generated.read_text())
            self.assertEqual(original, (case / "system/controlDict").read_text())
            self.assertIn("postProcess", run.call_args.args[0][2])


if __name__ == "__main__":
    unittest.main()
