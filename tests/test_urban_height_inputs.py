import importlib.util
from pathlib import Path
import unittest
import tempfile
import json
import hashlib

spec = importlib.util.spec_from_file_location("urban_height_inputs", Path(__file__).resolve().parents[1] / "scripts/build_urban_height_inputs.py")
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def feature(identifier, height=None, levels=None, kind="university", x=0):
    return {"properties": {"osm_id": identifier, "height_m": height, "building_levels": levels,
                           "building": kind, "name": identifier},
            "geometry": {"type": "Polygon", "coordinates": [[[x, 0], [x + 0.1, 0], [x, 0.1], [x, 0]]]}}


class UrbanHeightTests(unittest.TestCase):
    def test_dimension_evidence_preserves_unknowns_and_provenance(self):
        result = module.height_inventory({"features": [feature('observed', levels=4), feature('estimated'), feature('roof', kind='roof')]}, self.policy())
        records = module.dimension_evidence(result)
        indexed = {record['id']: record for record in records}
        self.assertEqual(indexed['OSM_observed:height']['value'], 12)
        self.assertEqual(indexed['OSM_estimated:height']['status'], 'illustrative_estimate')
        self.assertIsNone(indexed['OSM_roof:height']['value'])
        self.assertEqual(indexed['OSM_roof:height']['status'], 'excluded')
        self.assertTrue(indexed['OSM_observed:height']['source'])
        self.assertEqual(indexed['OSM_observed:height']['details']['conversion']['storey_height_m'], 3)
        self.assertEqual([r['id'] for r in records], sorted(r['id'] for r in records))

    def policy(self):
        return {"storey_height_m": 3, "storey_height_status": "illustrative_conversion_not_measured",
                "missing_height_policy": "same_type_nearest_observed_levels_median", "neighbor_count": 5,
                "estimated_height_status": "illustrative_user_approved_not_measured"}

    def test_reported_height_is_not_capped_and_levels_are_labelled(self):
        result = module.height_inventory({"features": [feature("a", 55), feature("b", levels=4)]}, self.policy())
        self.assertEqual(result["buildings"][0]["height_m"], 55)
        self.assertEqual(result["buildings"][1]["height_m"], 12)
        self.assertEqual(result["buildings"][1]["height_status"], "osm_levels_derived")

    def test_estimate_has_observed_donors_only_and_is_order_independent(self):
        features = [feature("a", 9), feature("b", 15), feature("c"), feature("d")]
        first = module.height_inventory({"features": features}, self.policy())
        second = module.height_inventory({"features": list(reversed(features))}, self.policy())
        self.assertEqual(first, second)
        for row in first["buildings"][2:]:
            self.assertEqual(row["height_m"], 12)
            self.assertEqual(row["height_status"], "illustrative_estimate")
            self.assertEqual(set(row["conversion_assumption"]["donor_osm_ids"]), {"a", "b"})

    def test_canopy_is_not_filled_as_a_building(self):
        result = module.height_inventory({"features": [feature("a", 9), feature("roof", kind="roof")]}, self.policy())
        self.assertFalse(result["buildings"][1]["included"])

    def test_explicit_unknown_policy_never_backfills(self):
        policy = {**self.policy(), "missing_height_policy": "unresolved"}
        result = module.height_inventory({"features": [feature("a", 9), feature("b")]}, policy)
        self.assertIsNone(result["buildings"][1]["height_m"])

    def test_official_observation_requires_exact_source_identity(self):
        policy = {**self.policy(), "floor_count_observations": {"a": {"levels": 4, "expected_source_name": "wrong"}}}
        with self.assertRaisesRegex(ValueError, "identity mismatch"):
            module.height_inventory({"features": [feature("a")]}, policy)

    def test_inventory_is_bound_to_source_hash_and_footprints(self):
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "source.json"
            output = Path(temporary) / "inventory.json"
            collection = {"features": [feature("a", 9)]}
            source.write_text(json.dumps(collection))
            data = module.height_inventory(collection, self.policy())
            data["source_sha256"] = hashlib.sha256(source.read_bytes()).hexdigest()
            output.write_text(json.dumps(data))
            self.assertEqual(module.load_height_inventory(source, output), data)
            data["buildings"][0]["geometry"]["coordinates"][0][0][0] = 99
            output.write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError, "footprint"):
                module.load_height_inventory(source, output)
            source.write_text("{}")
            with self.assertRaisesRegex(ValueError, "pinned GIS"):
                module.load_height_inventory(source, output)
