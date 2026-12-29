from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.run_completion_video_plan import command_for, select_plan_rows, video_key


class CompletionVideoPlanTests(unittest.TestCase):
    def test_solid_field_has_region_qualified_output_key(self) -> None:
        self.assertEqual(
            video_key({"region": "pmmaRegion", "field": "T"}),
            "pmmaRegion--T",
        )

    def test_command_refuses_pre_g4_source_and_accepts_promoted_source(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            runs = root / "benchmark_runs"
            case_root = runs / "run" / "case"
            case = case_root / "medium"
            (case / "system").mkdir(parents=True)
            (case / "system" / "controlDict").write_text("test")
            manifest = case_root / "manifest.json"
            manifest.write_text(json.dumps({"highest_level": "G3"}))
            plan = {
                "media_run_id": "media",
                "common": {"fps": 15, "snapshot_hold_seconds": 0.25, "width": 1920, "height": 1080},
            }
            row = {
                "run_id": "run", "case_id": "case", "variant": "medium",
                "region": "region0", "field": "T", "color_min": 290, "color_max": 900,
            }
            with patch("scripts.run_completion_video_plan.RUNS_ROOT", runs):
                with self.assertRaisesRegex(RuntimeError, "highest=G3"):
                    command_for(plan, row)
                manifest.write_text(json.dumps({"highest_level": "G4"}))
                command, output = command_for(plan, row)
            self.assertIn("--snapshot-hold-seconds", command)
            self.assertEqual(output, runs / "media" / "case" / "medium" / "T")

    def test_case_filter_selects_only_the_requested_predeclared_rows(self) -> None:
        plan = {
            "videos": [
                {"case_id": "pmma", "field": "T"},
                {"case_id": "panel", "field": "T"},
                {"case_id": "panel", "field": "U"},
            ]
        }

        selected = select_plan_rows(plan, "panel")

        self.assertEqual([row["field"] for row in selected], ["T", "U"])
        with self.assertRaisesRegex(ValueError, "no rows"):
            select_plan_rows(plan, "missing")


if __name__ == "__main__":
    unittest.main()
