import hashlib
import unittest

from scripts.fetch_thu_demo_inputs import summarize_osm
from scripts.prepare_thu_demo import local_xy, osm_polygons, prepare


OSM = b'''<osm>
<node id="1" lon="0" lat="0"/><node id="2" lon="0.001" lat="0"/>
<node id="3" lon="0.001" lat="0.001"/><node id="4" lon="0" lat="0.001"/>
<node id="5" lon="0.0002" lat="0.0002"/><node id="6" lon="0.0008" lat="0.0002"/>
<node id="7" lon="0.0008" lat="0.0008"/><node id="8" lon="0.0002" lat="0.0008"/>
<way id="10"><nd ref="1"/><nd ref="2"/><nd ref="3"/><nd ref="4"/><nd ref="1"/>
<tag k="building" v="university"/></way>
<way id="11"><nd ref="5"/><nd ref="6"/><nd ref="7"/><nd ref="8"/><nd ref="5"/></way>
<relation id="20"><member type="way" ref="10" role="outer"/>
<member type="way" ref="11" role="inner"/><tag k="type" v="multipolygon"/>
<tag k="building" v="university"/></relation></osm>'''


class THUDemoTests(unittest.TestCase):
    def parameters(self):
        return {"source_osm_sha256": hashlib.sha256(OSM).hexdigest(),
                "origin_wgs84": [0, 0], "context_bounds_wgs84": [-1, -1, 1, 1],
                "height_policy": {"storey_height_m": 3.6, "default_height_by_building_type_m": {"university": 12}},
                "landmarks": {}}

    def test_way_inventory_is_explicit_about_relation_boundary(self):
        inventory = summarize_osm(OSM)
        self.assertEqual(len(inventory["buildings"]), 1)
        self.assertEqual(inventory["relation_count"], 1)

    def test_relation_preserves_courtyard_without_duplicate_outer(self):
        records, errors = osm_polygons(OSM)
        self.assertEqual(errors, [])
        self.assertEqual([item["id"] for item in records], ["relation/20"])
        self.assertEqual(len(records[0]["rings_wgs84"]), 2)

    def test_missing_member_is_reported_not_filled_as_solid(self):
        records, errors = osm_polygons(OSM.replace(b'ref="11" role="inner"', b'ref="99" role="inner"'))
        self.assertEqual(records, [])
        self.assertEqual(errors[0]["id"], "relation/20")

    def test_height_assumptions_and_official_overrides_are_distinct(self):
        parameters = self.parameters()
        scene = prepare(OSM, parameters)
        self.assertEqual(scene["buildings"][0]["height_status"], "illustrative_estimate")
        self.assertEqual(scene["dimension_evidence"][0]["value"], 12)
        parameters["landmarks"] = {"relation/20": {"name": "Test_Landmark", "label": "Test", "height_m": 27,
                                                    "height_status": "official_reported", "height_source": "synthetic test reference"}}
        scene = prepare(OSM, parameters)
        self.assertEqual(scene["buildings"][0]["height_status"], "official_reported")
        self.assertEqual(scene["buildings"][0]["name"], "Test_Landmark")

    def test_source_change_and_missing_landmark_block(self):
        parameters = self.parameters()
        with self.assertRaisesRegex(ValueError, "source hash"):
            prepare(OSM + b"\n", parameters)
        parameters["landmarks"] = {"way/999": {}}
        with self.assertRaisesRegex(ValueError, "landmark missing"):
            prepare(OSM, parameters)

    def test_local_projection_axes_units_and_determinism(self):
        self.assertEqual(local_xy([116, 40], [116, 40]), [0, 0])
        self.assertGreater(local_xy([116.001, 40], [116, 40])[0], 80)
        self.assertGreater(local_xy([116, 40.001], [116, 40])[1], 110)
        self.assertEqual(prepare(OSM, self.parameters()), prepare(OSM, self.parameters()))

    def test_explicit_selection_is_not_silent_missing_source(self):
        parameters = self.parameters()
        parameters["building_source_ids"] = []
        self.assertEqual(prepare(OSM, parameters)["buildings"], [])
        parameters["building_source_ids"] = ["relation/20"]
        self.assertEqual(len(prepare(OSM, parameters)["buildings"]), 1)
        parameters["building_source_ids"] = ["way/999"]
        with self.assertRaisesRegex(ValueError, "selected building missing"):
            prepare(OSM, parameters)


if __name__ == "__main__":
    unittest.main()
