from __future__ import annotations

import json
import sys
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from core import harness_context as harness
from api.openscad import HarnessSelectionRequest, list_harnesses, select_harness


class HarnessVersionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.case = self.root / "case"
        self.case.mkdir()
        self.catalog = self.root / "harness"
        self.definition = json.loads((ROOT / "harness/rack_cases/workflow_harness.json").read_text())
        self.path = self.catalog / "rack/workflow_harness.json"
        self.path.parent.mkdir(parents=True)
        self.save(self.definition)
        self.patch = patch.object(harness, "HARNESS_ROOT", self.catalog)
        self.patch.start()
        self.addCleanup(self.patch.stop)

    def save(self, value):
        self.path.write_text(json.dumps(value))

    def activate(self):
        return harness.activate_harness(self.case, stage="geometry", explicit_id="rack-fire-engineering")

    def test_selection_keeps_full_definition_after_catalog_changes_or_removal(self):
        selected = self.activate()
        snapshot = (self.case / harness.SELECTION_PATH).read_bytes()
        self.definition["version"] = "1.1.0"
        self.definition["device_profiles"]["sprinkler"]["defaults"]["activation_time"] = 99
        self.save(self.definition)
        reloaded = harness.load_selection(self.case)
        self.assertEqual(selected["definition_hash"], reloaded["definition_hash"])
        self.assertEqual(30, reloaded["device_profiles"]["sprinkler"]["defaults"]["activation_time"])
        self.assertEqual(snapshot, (self.case / harness.SELECTION_PATH).read_bytes())
        self.path.unlink()
        self.assertEqual("1.0.0", harness.compile_harness_stage(
            selected["harness_id"], "mesh", case=self.case)["version"])
        self.assertEqual("1.0.0", harness.activate_harness(self.case, stage="mesh")["version"])

    def test_same_id_from_mesh_request_does_not_upgrade(self):
        self.activate()
        self.definition["version"] = "1.1.0"
        self.save(self.definition)
        selected = harness.activate_harness(self.case, stage="mesh", explicit_id="rack-fire-engineering")
        self.assertEqual("1.0.0", selected["version"])

    def test_refinement_target_is_read_from_the_named_parameter(self):
        self.definition["stages"]["mesh"]["engineering_review_defaults"]["near_field_target_m"] = .1
        self.save(self.definition)
        params, _ = harness.apply_mesh_harness(self.case, {"cell_size": .2}, [{
            "name": "Fuel_Cardboard_Test", "bbox_min": [0, 0, 0], "bbox_max": [1, 1, 1],
        }], explicit_id="rack-fire-engineering")
        self.assertEqual(1, params["refinement_boxes"][0]["level"])

    def test_invalid_refinement_target_reference_is_rejected(self):
        for mutation in ({"target_parameter": "missing_m"}, {"padding_min_m": ["0.3", 0, 0]}):
            value = deepcopy(self.definition)
            value["stages"]["mesh"]["engineering_review_defaults"]["refinement_regions"][0].update(mutation)
            self.save(value)
            self.assertTrue(harness.harness_inventory()[1])
        value = deepcopy(self.definition)
        value["stages"]["mesh"]["engineering_review_defaults"]["surface_snap"] = "false"
        self.save(value)
        self.assertTrue(harness.harness_inventory()[1])

    def test_stale_deselection_preserves_snapshot(self):
        selected = self.activate()
        with self.assertRaises(harness.HarnessError):
            harness.clear_selection(self.case, expected_hash="old")
        self.assertEqual(selected["definition_hash"], harness.load_selection(self.case)["definition_hash"])

    def test_compiled_metadata_cannot_mutate_the_definition(self):
        compiled = harness._compile_definition(self.definition, "geometry")
        compiled["device_profiles"]["sprinkler"]["defaults"]["activation_time"] = 999
        self.assertEqual(30, self.definition["device_profiles"]["sprinkler"]["defaults"]["activation_time"])

    def test_explicit_selection_endpoint_upgrades_and_checks_stale_writers(self):
        selected = self.activate()
        self.definition["version"] = "1.1.0"
        self.save(self.definition)
        with patch("api.openscad._case_dir", return_value=self.case):
            request = HarnessSelectionRequest(case_name="case", harness_id=selected["harness_id"],
                                              expected_hash=selected["definition_hash"])
            self.assertEqual("1.1.0", select_harness(request)["selection"]["version"])
            with self.assertRaises(harness.HarnessError) as error:
                select_harness(request)
            self.assertEqual("stale_harness_selection", error.exception.detail["code"])

    def test_catalog_errors_are_visible_and_do_not_fall_back(self):
        self.path.write_text("{invalid")
        response = list_harnesses()
        self.assertEqual([], response["harnesses"])
        self.assertEqual("invalid_harness", response["diagnostics"][0]["code"])
        with self.assertRaises(harness.HarnessError) as error:
            harness.detect_harness("rack storage corrugated cardboard")
        self.assertEqual(422, error.exception.status_code)
        self.assertFalse((self.case / harness.SELECTION_PATH).exists())

    def test_unknown_duplicate_and_ambiguous_ids_are_rejected(self):
        with self.assertRaises(harness.HarnessError) as error:
            harness.detect_harness("", "missing")
        self.assertEqual("unknown_harness", error.exception.detail["code"])
        duplicate = self.catalog / "duplicate/workflow_harness.json"
        duplicate.parent.mkdir()
        duplicate.write_text(json.dumps(self.definition))
        self.assertTrue(harness.harness_inventory()[1])
        value = deepcopy(self.definition)
        value["harness_id"] = "another-rack"
        duplicate.write_text(json.dumps(value))
        with self.assertRaises(harness.HarnessError) as error:
            harness.detect_harness("rack storage corrugated cardboard")
        self.assertEqual("ambiguous_harness", error.exception.detail["code"])

    def test_invalid_schema_and_nonfinite_numbers(self):
        for mutation in [{"schema_version": 99}, {"version": "latest"}, {"stages": {}},
                         {"device_profiles": {"sprinkler": {"defaults": {"duration": float('nan')}}}}]:
            self.save({**self.definition, **mutation})
            self.assertTrue(harness.harness_inventory()[1])

    def test_legacy_selection_is_not_silently_replaced(self):
        file = self.case / harness.SELECTION_PATH
        file.parent.mkdir()
        file.write_text(json.dumps({"schema_version": 1, "harness_id": "rack-fire-engineering",
                                    "device_profiles": {"sprinkler": {"defaults": {"activation_time": 12}}}}))
        before = file.read_bytes()
        selected = harness.load_selection(self.case)
        self.assertTrue(selected["requires_confirmation"])
        self.assertEqual(12, selected["device_profiles"]["sprinkler"]["defaults"]["activation_time"])
        with self.assertRaises(harness.HarnessError):
            harness.activate_harness(self.case, stage="mesh")
        self.assertEqual(before, file.read_bytes())

    def test_corrupt_and_tampered_selections_fail(self):
        self.activate()
        file = self.case / harness.SELECTION_PATH
        value = json.loads(file.read_text())
        value["definition"]["title"] = "tampered"
        file.write_text(json.dumps(value))
        with self.assertRaises(harness.HarnessError):
            harness.load_selection(self.case)
        file.write_text("{")
        with self.assertRaises(harness.HarnessError):
            harness.load_selection(self.case)

    def test_atomic_failure_preserves_previous_selection(self):
        self.activate()
        file = self.case / harness.SELECTION_PATH
        before = file.read_bytes()
        with patch.object(harness.os, "replace", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                harness.activate_harness(self.case, stage="mesh")
        self.assertEqual(before, file.read_bytes())
        self.assertEqual([], list(file.parent.glob(".harness-*.tmp")))

    def test_symlinked_pack_is_not_loaded(self):
        original = self.path.read_bytes()
        self.path.unlink()
        outside = self.root / "outside.json"
        outside.write_bytes(original)
        self.path.symlink_to(outside)
        self.assertTrue(harness.harness_inventory()[1])


if __name__ == "__main__":
    unittest.main()
