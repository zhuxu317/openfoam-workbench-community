from __future__ import annotations

import hashlib
import io
import json
import math
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from backend.core.room_capture import (
    BUNDLE_SCHEMA,
    ENTITY_GROUPS,
    NormalizedRoom,
    RoomCaptureError,
    compile_room_to_scad,
    consistency_report,
    import_room_capture,
    legal_regions,
    normalize_captured_room,
    room_interior_mesh_seed,
)
ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests/fixtures/room_capture"
sys.path.insert(0, str(ROOT / "backend"))
from backend.api import case as case_api


def column_major(rows: list[list[float]]) -> list[float]:
    return [rows[row][column] for column in range(4) for row in range(4)]


def transform(*, translation=(0.0, 0.0, 0.0), angle_y=0.0) -> list[float]:
    cosine, sine = math.cos(angle_y), math.sin(angle_y)
    x, y, z = translation
    return column_major([
        [cosine, 0.0, sine, x],
        [0.0, 1.0, 0.0, y],
        [-sine, 0.0, cosine, z],
        [0.0, 0.0, 0.0, 1.0],
    ])


def raw_room(**updates) -> dict:
    room = {
        "version": 2,
        "referenceOriginTransform": transform(),
        "sections": [],
        "walls": [], "floors": [], "doors": [], "windows": [],
        "openings": [], "objects": [],
    }
    room.update(updates)
    return room


def raw_entity(identifier: str, dimensions, *, translation=(0, 0, 0), angle_y=0, parent=None, confidence="high", category="storage"):
    return {
        "identifier": identifier,
        "dimensions": list(dimensions),
        "transform": transform(translation=translation, angle_y=angle_y),
        "parentIdentifier": parent,
        "confidence": {confidence: {}},
        "category": {category: {}},
        "attributes": {},
    }


def bundle(files: dict[str, bytes]) -> bytes:
    manifest = {
        "schema_version": BUNDLE_SCHEMA,
        "source": "apple-roomplan",
        "captured_room_version": "2",
        "os_version": "iPadOS test",
        "units": "m",
        "source_up_axis": "Y",
        "capture_timestamp": "2026-08-12T00:00:00Z",
        "files": {name: hashlib.sha256(value).hexdigest() for name, value in files.items()},
        "contains": {
            "json": "captured-room.json" in files,
            "usdz": "captured-room.usdz" in files,
            "metadata": "usdz-metadata.json" in files,
            "normalized": "normalized-room.json" in files,
        },
    }
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as archive:
        archive.writestr("manifest.json", json.dumps(manifest))
        for name, value in files.items():
            archive.writestr(name, value)
    return stream.getvalue()


class RoomCaptureTests(unittest.TestCase):
    def test_case_picker_excludes_room_capture_and_keeps_other_geometry_cases(self) -> None:
        original_root = case_api.CASES_ROOT
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            saved_sources = {
                "room_scan": {"source": "room_capture"},
                "normalized_scan": {},
                "roomplan_unrelated": {"source": "openscad"},
            }
            for name, params in saved_sources.items():
                directory = root / name
                directory.mkdir()
                (directory / "freeform.scad").write_text("module Solid_Wall_001() {}\n")
                (directory / case_api.METADATA_SIDECAR).write_text(
                    json.dumps({"schema_version": "1", "workflow": {"geometry": {"params": params}}})
                )
            capture = root / "normalized_scan" / ".prepfoam" / "room_capture"
            capture.mkdir(parents=True)
            (capture / "normalized-room.json").write_bytes(
                (FIXTURES / "minimal-room.normalized.json").read_bytes()
            )
            unrelated = root / "notes"
            unrelated.mkdir()
            (unrelated / "freeform.scad").write_text("cube(1);\n")
            try:
                case_api.CASES_ROOT = root
                cases = case_api.list_loadable_cases()["cases"]
            finally:
                case_api.CASES_ROOT = original_root

        self.assertEqual([row["name"] for row in cases], ["roomplan_unrelated"])
        self.assertEqual(cases[0]["mesh_kind"], "geometry-only")

    def test_legacy_bundle_and_saved_room_schemas_match(self) -> None:
        schemas = ROOT / "docs/schemas"
        room_schema = json.loads((schemas / "prepfoam-room-capture-1.0.schema.json").read_text())
        bundle_schema = json.loads((schemas / "prepfoam-room-capture-bundle-1.0.schema.json").read_text())
        fixture = json.loads((FIXTURES / "minimal-room.normalized.json").read_text())
        self.assertEqual(fixture["schema"], room_schema["properties"]["schema"]["const"])
        self.assertEqual(bundle_schema["properties"]["source"]["const"], "apple-roomplan")

    def test_synthetic_room_schema_geometry_and_legal_regions(self) -> None:
        room = NormalizedRoom.model_validate_json(
            (FIXTURES / "minimal-room.normalized.json").read_text()
        )
        expected = json.loads((FIXTURES / "minimal-room.expected.json").read_text())
        self.assertEqual(room.world_bounds, expected["room_bounds"])
        self.assertEqual(len(room.walls), expected["wall_count"])
        self.assertEqual(len(room.doors), expected["door_count"])
        self.assertEqual(len(room.windows), expected["window_count"])
        self.assertEqual(len(room.objects), expected["object_count"])
        self.assertEqual(legal_regions(room), {
            "sprinkler": expected["sprinkler_legal_region"],
            "ignition": expected["ignition_legal_region"],
        })
        seed = room_interior_mesh_seed(room)
        self.assertEqual(seed, [0.0, 0.0, 1.872])
        self.assertGreater(seed[2], max(entity.world_bounds[1][2] for entity in room.objects))
        scad, warnings = compile_room_to_scad(room)
        self.assertIn("difference()", scad)
        self.assertEqual(scad.count("module Solid_Wall_RoomShell()"), 1)
        self.assertNotIn("module Solid_Wall_001()", scad)
        self.assertIn("Solid_Furniture_Bed_001", scad)
        self.assertIn("module Solid_Ceiling_Inferred_001()", scad)
        self.assertIn("linear_extrude(height=WALL_THICKNESS)", scad)
        self.assertIn("translate([0,0,2.6])", scad)
        self.assertNotIn("module Door", scad)
        self.assertNotIn("module Window", scad)
        self.assertEqual(
            [warning["code"] for warning in warnings],
            ["inferred_perimeter_closure", "inferred_ceiling", "semantic_cfd_proxies"],
        )

        explicit = room.model_copy(deep=True)
        ceiling = explicit.floors[0].model_copy(deep=True)
        ceiling.identifier = "ceiling-main"
        ceiling.category = "ceiling"
        ceiling.transform[11] = 2.66
        ceiling.dimensions[2] = 0.12
        ceiling.world_bounds = [[-2.0, -1.5, 2.6], [2.0, 1.5, 2.72]]
        explicit.ceilings = [ceiling]
        explicit_scad, explicit_warnings = compile_room_to_scad(explicit)
        self.assertIn("module Solid_Ceiling_001()", explicit_scad)
        self.assertNotIn("Solid_Ceiling_Inferred", explicit_scad)
        self.assertNotIn("inferred_ceiling", {warning["code"] for warning in explicit_warnings})

    def test_room_mesh_seed_requires_a_floor_and_avoids_full_height_obstacles(self) -> None:
        room = NormalizedRoom.model_validate_json(
            (FIXTURES / "minimal-room.normalized.json").read_text()
        )
        without_floor = room.model_copy(deep=True)
        without_floor.floors = []
        self.assertIsNone(room_interior_mesh_seed(without_floor))

        blocked = room.model_copy(deep=True)
        obstacle = blocked.objects[0].model_copy(deep=True)
        obstacle.identifier = "full-room-obstacle"
        obstacle.world_bounds = [[-2.0, -1.5, 0.0], [2.0, 1.5, 2.6]]
        blocked.objects = [obstacle]
        self.assertIsNone(room_interior_mesh_seed(blocked))

    def test_geometry_only_room_capture_load_hydrates_missing_interior_mesh_seed(self) -> None:
        room = NormalizedRoom.model_validate_json(
            (FIXTURES / "minimal-room.normalized.json").read_text()
        )
        with tempfile.TemporaryDirectory() as temporary:
            case = Path(temporary) / "room_scan"
            capture = case / ".prepfoam" / "room_capture"
            capture.mkdir(parents=True)
            (capture / "normalized-room.json").write_text(room.model_dump_json(by_alias=True))
            geometry = {
                "case_path": str(case),
                "params": {"source": "room_capture", "minimum_confidence": "low"},
            }
            workflow = case_api._build_workflow_patch(
                case,
                {"workflow": {"geometry": geometry}},
            )

        params = workflow["geometry"]["params"]
        self.assertEqual(params["location_in_mesh"], [0.0, 0.0, 1.872])
        self.assertEqual(params["location_in_mesh_mode"], "custom")
        self.assertEqual(params["location_in_mesh_source"], "room_capture_interior")

    def test_furniture_uses_category_aware_cfd_proxies_without_changing_module_identity(self) -> None:
        room = normalize_captured_room(raw_room(objects=[
            raw_entity("chair", [0.6, 1.0, 0.6], category="chair"),
            raw_entity("table", [1.6, 0.8, 0.9], category="table"),
            raw_entity("storage", [1.0, 1.8, 0.6], category="storage"),
        ]))

        scad, warnings = compile_room_to_scad(room)
        chair = scad.split("module Solid_Furniture_Chair_001()", 1)[1].split(
            "module Solid_Furniture_Table_001()", 1
        )[0]
        table = scad.split("module Solid_Furniture_Table_001()", 1)[1].split(
            "module Solid_Furniture_Storage_001()", 1
        )[0]
        storage = scad.split("module Solid_Furniture_Storage_001()", 1)[1].split(
            "Solid_Furniture_Chair_001();", 1
        )[0]

        self.assertIn("union()", chair)
        self.assertEqual(chair.count("cube(["), 6)
        self.assertIn("union()", table)
        self.assertEqual(table.count("cube(["), 5)
        self.assertNotIn("union()", storage)
        self.assertEqual(storage.count("cube(["), 1)
        semantic_warning = next(
            warning for warning in warnings if warning["code"] == "semantic_cfd_proxies"
        )
        self.assertEqual(semantic_warning["proxy_counts"], {"chair": 1, "table": 1})
        self.assertEqual(semantic_warning["bounding_box_count"], 1)

    def test_y_up_translation_becomes_z_up_without_mirror(self) -> None:
        entity = raw_entity("box", [2, 1, 4], translation=(1, 2, 3), angle_y=math.pi / 6)
        room = normalize_captured_room(raw_room(objects=[entity]))
        normalized = room.objects[0]
        self.assertAlmostEqual(normalized.transform[3], 1.0)
        self.assertAlmostEqual(normalized.transform[7], -3.0)
        self.assertAlmostEqual(normalized.transform[11], 2.0)
        rotation = [normalized.transform[0:3], normalized.transform[4:7], normalized.transform[8:11]]
        determinant = (
            rotation[0][0] * (rotation[1][1] * rotation[2][2] - rotation[1][2] * rotation[2][1])
            - rotation[0][1] * (rotation[1][0] * rotation[2][2] - rotation[1][2] * rotation[2][0])
            + rotation[0][2] * (rotation[1][0] * rotation[2][1] - rotation[1][1] * rotation[2][0])
        )
        self.assertAlmostEqual(determinant, 1.0, places=6)

    def test_reference_origin_is_composed_not_transposed(self) -> None:
        room = normalize_captured_room(raw_room(
            referenceOriginTransform=transform(translation=(10, 20, 30)),
            objects=[raw_entity("box", [1, 1, 1], translation=(1, 2, 3))],
        ))
        matrix = room.objects[0].transform
        self.assertEqual([matrix[3], matrix[7], matrix[11]], [11.0, -33.0, 22.0])

    def test_floor_contact_negative_coordinates_and_rotated_bounds(self) -> None:
        floor_transform = column_major([
            [1, 0, 0, -2],
            [0, 0, -1, -0.025],
            [0, 1, 0, -1],
            [0, 0, 0, 1],
        ])
        floor = raw_entity("floor", [4, 3, 0], category="floor")
        floor["transform"] = floor_transform
        room = normalize_captured_room(raw_room(
            floors=[floor],
            objects=[raw_entity("bed", [2, 1, 1], translation=(-2, 0.5, -1), angle_y=math.pi / 4, category="bed")],
        ))
        floor = room.floors[0]
        bed = room.objects[0]
        self.assertAlmostEqual(floor.world_bounds[1][2], 0.0)
        self.assertAlmostEqual(bed.world_bounds[0][2], 0.0)
        self.assertLess(bed.world_bounds[0][0], -2.5)
        self.assertGreater(bed.world_bounds[1][1], 1.5)

    def test_parent_opening_is_subtracted_and_never_a_solid(self) -> None:
        wall = raw_entity("wall", [4, 2.6, 0], translation=(0, 1.3, 0), category="wall")
        door = raw_entity("door", [0.9, 2, 0], translation=(0, 1, 0), parent="wall", category="door")
        room = normalize_captured_room(raw_room(walls=[wall], doors=[door]))
        scad, _ = compile_room_to_scad(room)
        self.assertGreaterEqual(scad.count("difference()"), 1)
        self.assertIn("module Solid_Wall_RoomShell()", scad)
        self.assertNotRegex(scad, r"module\s+.*Door")

        door.pop("parentIdentifier")
        room = normalize_captured_room(raw_room(walls=[wall], doors=[door]))
        scad, warnings = compile_room_to_scad(room)
        self.assertGreaterEqual(scad.count("difference()"), 1)
        self.assertTrue(any(
            row.get("code") == "opening_without_parent_spatial_subtraction"
            for row in warnings
        ))

    def test_low_confidence_objects_can_be_disabled(self) -> None:
        room = normalize_captured_room(raw_room(
            walls=[raw_entity("wall", [4, 2.6, 0], category="wall")],
            objects=[raw_entity("uncertain", [1, 1, 1], confidence="low")],
        ))
        scad, warnings = compile_room_to_scad(room, minimum_confidence="medium")
        self.assertNotIn("Furniture", scad)
        self.assertTrue(any(row.get("code") == "low_confidence_disabled" for row in warnings))

    def test_normalized_bundle_is_preferred_and_hash_checked(self) -> None:
        normalized = (FIXTURES / "minimal-room.normalized.json").read_bytes()
        captured = json.dumps(raw_room()).encode()
        payload = bundle({"normalized-room.json": normalized, "captured-room.json": captured})
        room, files, evidence = import_room_capture(payload, "room.prepfoam-room.zip")
        self.assertEqual(evidence["input_mode"], "normalized-room")
        self.assertEqual(len(room.walls), 4)
        damaged = bytearray(payload)
        with zipfile.ZipFile(io.BytesIO(payload)) as source:
            manifest = json.loads(source.read("manifest.json"))
        manifest["files"]["normalized-room.json"] = "0" * 64
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, "w") as archive:
            archive.writestr("manifest.json", json.dumps(manifest))
            archive.writestr("normalized-room.json", normalized)
            archive.writestr("captured-room.json", captured)
        with self.assertRaisesRegex(RoomCaptureError, "SHA-256 mismatch"):
            import_room_capture(stream.getvalue(), "room.prepfoam-room.zip")

    def test_json_only_and_missing_optional_collections(self) -> None:
        payload = json.dumps({
            "version": 3,
            "walls": [raw_entity("wall", [3, 2.6, 0], category="wall")],
            "objects": [],
        }).encode()
        room, _files, evidence = import_room_capture(payload, "CapturedRoom.json")
        self.assertEqual(evidence["input_mode"], "json-only-fallback")
        codes = {warning["code"] for warning in room.warnings}
        self.assertIn("unverified_captured_room_version", codes)
        self.assertIn("missing_floor", codes)

    def test_normalized_json_can_be_imported_without_an_apple_bundle(self) -> None:
        payload = (FIXTURES / "minimal-room.normalized.json").read_bytes()
        room, files, evidence = import_room_capture(payload, "normalized-room.json")
        self.assertEqual(evidence["input_mode"], "normalized-json")
        self.assertIn("normalized-room.json", files)
        self.assertEqual(room.source["type"], "synthetic-fixture")

    def test_bundle_rejects_private_manifest_fields_and_unknown_members(self) -> None:
        files = {"captured-room.json": json.dumps(raw_room()).encode()}
        payload = bundle(files)
        with zipfile.ZipFile(io.BytesIO(payload)) as source:
            manifest = json.loads(source.read("manifest.json"))
        manifest["gps"] = [1, 2]
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, "w") as archive:
            archive.writestr("manifest.json", json.dumps(manifest))
            archive.writestr("captured-room.json", files["captured-room.json"])
        with self.assertRaisesRegex(RoomCaptureError, "forbidden privacy"):
            import_room_capture(stream.getvalue(), "private.zip")

        stream = io.BytesIO()
        with zipfile.ZipFile(stream, "w") as archive:
            archive.writestr("manifest.json", "{}")
            archive.writestr("../escape", "bad")
        with self.assertRaisesRegex(RoomCaptureError, "unsupported bundle member"):
            import_room_capture(stream.getvalue(), "escape.zip")

    def test_bundle_accepts_single_directory_wrapper_from_ios_share_sheet(self) -> None:
        normalized = (FIXTURES / "minimal-room.normalized.json").read_bytes()
        plain = bundle({"normalized-room.json": normalized})
        with zipfile.ZipFile(io.BytesIO(plain)) as source:
            stream = io.BytesIO()
            with zipfile.ZipFile(stream, "w") as target:
                for name in source.namelist():
                    target.writestr(f"minimal-room/{name}", source.read(name))
        room, _files, evidence = import_room_capture(
            stream.getvalue(), "minimal-room.prepfoam-room.zip"
        )
        self.assertEqual(evidence["input_mode"], "normalized-room")
        self.assertEqual(len(room.walls), 4)

    def test_metadata_mismatch_is_a_warning_not_silent_source_selection(self) -> None:
        room = NormalizedRoom.model_validate_json(
            (FIXTURES / "minimal-room.normalized.json").read_text()
        )
        metadata = json.dumps({"UUID": "AAAAAAAA-BBBB-CCCC-DDDD-EEEEEEEEEEEE"}).encode()
        report = consistency_report(room, {"usdz-metadata.json": metadata}, {"manifest": None})
        self.assertEqual(report["status"], "warning")
        self.assertFalse(next(row for row in report["checks"] if row["name"] == "metadata_identifier_mapping")["passed"])

    def test_normalized_and_raw_disagreement_is_reported(self) -> None:
        room = NormalizedRoom.model_validate_json(
            (FIXTURES / "minimal-room.normalized.json").read_text()
        )
        captured = json.dumps(raw_room()).encode()
        report = consistency_report(
            room,
            {"captured-room.json": captured},
            {"manifest": None, "input_mode": "normalized-room"},
        )
        self.assertEqual(report["status"], "warning")
        checks = {row["name"]: row["passed"] for row in report["checks"]}
        self.assertFalse(checks["captured_room_identifiers"])
        self.assertFalse(checks["captured_room_entity_counts"])
        self.assertFalse(checks["captured_room_world_bounds"])

if __name__ == "__main__":
    unittest.main()
