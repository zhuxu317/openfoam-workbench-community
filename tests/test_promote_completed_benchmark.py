from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from scripts.promote_completed_benchmark import promote


class PromoteCompletedBenchmarkTests(unittest.TestCase):
    def fixture(self, root: Path, g4: bool = True) -> tuple[Path, Path, Path, Path]:
        case = root / "run" / "case_id"
        variant = case / "medium"
        variant.mkdir(parents=True)
        parent = case / "manifest.json"
        audit = variant / "audit.json"
        comparison = variant / "comparison.json"
        run_manifest = variant / "run-manifest.json"
        parent.write_text(json.dumps({
            "schema": "test",
            "run_id": "run",
            "case_id": "case_id",
            "highest_level": "G3",
            "mesh_variants": {"medium": {"status": "startup"}},
        }))
        audit.write_text(json.dumps({
            "case_path": str(variant),
            "g4_runtime_gate": g4,
            "target_time_s": 10.0,
            "latest_decomposed_time_s": 10.0,
            "solver": {"latest_time_s": 10.0},
        }))
        comparison.write_text(json.dumps({
            "case_id": "case_id",
            "highest_comparison_gate": "G5",
            "validation": "Not Assessable",
        }))
        run_manifest.write_text(json.dumps({"case_id": "case_id"}))
        return parent, audit, comparison, run_manifest

    def test_promotes_only_proven_g4_and_g5(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            parent, audit, comparison, run_manifest = self.fixture(Path(temporary))
            payload = promote(parent, "medium", audit, comparison, run_manifest)
            self.assertEqual(payload["highest_level"], "G5")
            saved = json.loads(parent.read_text())
            self.assertEqual(saved["gates"]["G4"]["status"], "passed_bounded_target")
            self.assertEqual(saved["gates"]["G5"]["status"], "passed_quantitative_mapping")
            self.assertEqual(saved["gates"]["G6"]["status"], "not_assessable")
            variant_saved = json.loads(run_manifest.read_text())
            self.assertEqual(variant_saved["gate"]["highest_level"], "G5")
            self.assertEqual(saved["run_id"], "run")
            self.assertEqual(variant_saved["run_id"], "run")
            self.assertEqual(variant_saved["variant"], "medium")

    def test_refuses_promotion_when_runtime_audit_fails(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            parent, audit, comparison, run_manifest = self.fixture(Path(temporary), g4=False)
            with self.assertRaisesRegex(ValueError, "does not prove G4"):
                promote(parent, "medium", audit, comparison, run_manifest)
            self.assertEqual(json.loads(parent.read_text())["highest_level"], "G3")


if __name__ == "__main__":
    unittest.main()
