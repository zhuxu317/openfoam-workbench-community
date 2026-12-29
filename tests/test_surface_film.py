from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

from fastapi import HTTPException
from pydantic import TypeAdapter


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from api.solver import (  # noqa: E402
    SuppressionConfig,
    SurfaceFilmPrepareRequest,
    _film_field,
    _normalise_film_boundary_coupling,
    _prepare_surface_film_region,
    _read_obj_vertices,
    _surface_film_face_actions,
    _surface_film_mesh_quality,
    _surface_film_mapping_quality,
    _surface_film_mesh_fingerprints,
    _surface_orientation_from_patch,
    _surface_film_readiness,
    _set_surface_film_active,
    _solid_mesh_regions,
    _write_water_suppression,
)
from core.actions import Action  # noqa: E402


class SurfaceFilmTests(unittest.TestCase):
    def test_copilot_surface_film_action_is_typed_and_bounded(self) -> None:
        adapter = TypeAdapter(Action)
        action = adapter.validate_python({
            "kind": "prepare_surface_film",
            "patches": ["Fuel_Cardboard_BoxArray"],
            "thickness": 0.001,
            "exclude_normal": [0, 0, 1],
            "exclude_normal_tolerance": 1.0,
        })
        self.assertEqual(action.kind, "prepare_surface_film")
        self.assertEqual(action.patches, ["Fuel_Cardboard_BoxArray"])
        self.assertEqual(action.exclude_normal, (0.0, 0.0, 1.0))

        harness_action = adapter.validate_python({
            "kind": "prepare_surface_film",
            "patches": [],
            "use_harness_profile": True,
            "profile_id": "fm-v2306-rack-surface-film-v1",
        })
        self.assertTrue(harness_action.use_harness_profile)
        self.assertEqual(harness_action.patches, [])

        with self.assertRaisesRegex(ValueError, "patches or use_harness_profile"):
            SurfaceFilmPrepareRequest(case_path="/case", patches=[])

        with self.assertRaisesRegex(ValueError, "min < max"):
            adapter.validate_python({
                "kind": "prepare_surface_film",
                "patches": ["Fuel_Cardboard_BoxArray"],
                "bounds": ((0, 0, 0), (1, 0, 1)),
            })

    def test_bounded_wetted_surface_subsets_patch_faces_before_extrusion(self) -> None:
        actions, zones = _surface_film_face_actions(
            ["wetWall"],
            ((-1.5, -1.2, 3.5), (1.5, 1.2, 4.1)),
        )
        rendered = "\n".join(actions)
        self.assertEqual(zones, ["prepFoamFilmZone_0"])
        self.assertIn("source  patchToFace;", rendered)
        self.assertIn("action  subset;", rendered)
        self.assertIn("source  boxToFace;", rendered)
        self.assertIn("box     (-1.5 -1.2 3.5) (1.5 1.2 4.1);", rendered)

    def test_normal_filter_subsets_exact_patch_faces(self) -> None:
        actions, zones = _surface_film_face_actions(
            ["cardboard"],
            None,
            normal=(0, 0, -1),
            normal_tolerance=0.05,
        )
        rendered = "\n".join(actions)
        self.assertEqual(zones, ["prepFoamFilmZone_0"])
        self.assertIn("action  subset;", rendered)
        self.assertIn("source  normalToFace;", rendered)
        self.assertIn("normal  (0 0 -1);", rendered)
        self.assertIn("cos     0.05;", rendered)

    def test_downward_physical_faces_can_be_excluded_from_closed_patch(self) -> None:
        actions, zones = _surface_film_face_actions(
            ["cardboard"],
            None,
            exclude_normal=(0, 0, 1),
            exclude_normal_tolerance=1.0,
        )
        rendered = "\n".join(actions)
        self.assertEqual(zones, ["prepFoamFilmZone_0"])
        self.assertIn("action  subtract;", rendered)
        self.assertIn("source  normalToFace;", rendered)
        self.assertIn("normal  (0 0 1);", rendered)
        self.assertIn("cos     1;", rendered)

    def test_axis_split_creates_independent_top_and_side_face_zones(self) -> None:
        actions, zones = _surface_film_face_actions(
            ["cardboard"],
            None,
            meshing_strategy="axis_split_no_downward",
        )
        rendered = "\n".join(actions)
        self.assertEqual(zones, [
            "prepFoamFilmZone_0_top",
            "prepFoamFilmZone_0_xp",
            "prepFoamFilmZone_0_xm",
            "prepFoamFilmZone_0_yp",
            "prepFoamFilmZone_0_ym",
        ])
        self.assertEqual(rendered.count("source  patchToFace;"), 5)
        for normal in ("(0 0 -1)", "(-1 0 0)", "(1 0 0)", "(0 -1 0)", "(0 1 0)"):
            self.assertIn(f"normal  {normal};", rendered)
        self.assertNotIn("normal  (0 0 1);", rendered)
        self.assertIn("source  faceToPoint;", rendered)
        self.assertIn("source  pointToPoint;", rendered)
        self.assertIn("source  pointToFace;", rendered)
        self.assertIn("option  edge;", rendered)

    def test_connected_carrier_strategy_extrudes_one_zone_from_directional_patches(self) -> None:
        patches = [f"Fuel_Cardboard_BoxArray_{suffix}" for suffix in ("Xp", "Xm", "Yp", "Ym", "Zp")]
        actions, zones = _surface_film_face_actions(
            patches,
            None,
            meshing_strategy="connected_carrier_zones",
        )
        rendered = "\n".join(actions)
        self.assertEqual(zones, ["prepFoamFilmZoneConnected"])
        self.assertEqual(rendered.count("source  patchToFace;"), 5)
        self.assertEqual(rendered.count("source  setToFaceZone;"), 1)
        self.assertEqual(rendered.count("action  new;"), 2)
        self.assertEqual(rendered.count("action  add;"), 4)
        self.assertEqual(
            _surface_orientation_from_patch(
                "region0_to_cardboardXpRegion_cardboardXpRegionZone"
            ),
            "Xp",
        )

    def test_surface_intersection_vertices_ignore_malformed_obj_rows(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "selfInterPoints.obj"
            path.write_text(
                "# surfaceCheck output\n"
                "v 1.25 -2 3e-3\n"
                "v not-a-number 2 3\n"
                "vn 0 0 1\n"
                "v 4 5 6 7\n"
            )
            vertices = _read_obj_vertices(path)
        self.assertEqual(vertices, [[1.25, -2.0, 0.003]])

    def test_axis_split_rejects_conflicting_single_zone_filter(self) -> None:
        with self.assertRaisesRegex(ValueError, "defines its own directional"):
            SurfaceFilmPrepareRequest(
                case_path="/case",
                patches=["wetWall"],
                meshing_strategy="axis_split_no_downward",
                exclude_normal=(0, 0, 1),
            )

    def test_inter_zone_film_fields_use_transform_cyclic_constraint(self) -> None:
        rendered = _film_field(
            "Uf",
            "volVectorField",
            "[0 1 -1 0 0 0 0]",
            "(0 0 0)",
            {
                "top_to_side": "nonuniformTransformCyclic",
                "prepFoamFilmZone_0_top_top": "patch",
            },
        )
        self.assertIn("type            nonuniformTransformCyclic;", rendered)
        self.assertIn("type            slip;", rendered)

    def test_excluded_normal_must_be_nonzero(self) -> None:
        with self.assertRaisesRegex(ValueError, "exclude_normal must be non-zero"):
            SurfaceFilmPrepareRequest(
                case_path="/case",
                patches=["wetWall"],
                exclude_normal=(0, 0, 0),
            )

    def test_surface_film_bounds_require_positive_extent(self) -> None:
        with self.assertRaisesRegex(ValueError, "min < max"):
            SurfaceFilmPrepareRequest(
                case_path="/case",
                patches=["wetWall"],
                bounds=((0, 0, 0), (1, 0, 1)),
            )

    def test_only_primary_film_patch_remains_mapped_to_carrier_region(self) -> None:
        boundary = """    inheritedSolid
    {
        type            mappedWall;
        inGroups        2(wall mappedPatch);
        sampleMode      nearestPatchFace;
        sampleRegion    cardboardRegion;
        samplePatch     coupled;
        offsetMode      uniform;
        offset          (0 0 0);
    }
    region0_to_filmRegion_zone0
    {
        type            mappedWall;
        sampleMode      nearestPatchFace;
        sampleRegion    region0;
        samplePatch     wetWall;
    }
"""
        normalized = _normalise_film_boundary_coupling(
            boundary, {"region0_to_filmRegion_zone0"}
        )
        inherited = normalized.split("region0_to_filmRegion_zone0", 1)[0]
        primary = normalized.split("region0_to_filmRegion_zone0", 1)[1]
        self.assertIn("type            wall;", inherited)
        self.assertNotIn("sampleRegion", inherited)
        self.assertIn("type            mappedWall;", primary)
        self.assertIn("sampleRegion    region0;", primary)

    def test_single_layer_determinant_warning_is_reported_but_not_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            log = Path(directory) / "log.checkMesh"
            log.write_text(
                """Min volume = 1e-05. Max volume = 1e-05. Cell volumes OK.
Mesh non-orthogonality Max: 0 average: 0
Max skewness = 3.3e-15 OK.
***Cells with small determinant (< 0.001) found, number of cells: 96
--> FOAM FATAL ERROR: (openfoam-2206)
failed lookup of region0 (objectRegistry film-case)
"""
            )
            quality = _surface_film_mesh_quality(log)
        self.assertTrue(quality["acceptable"])
        self.assertEqual(quality["low_determinant_cells"], 96)
        self.assertFalse(quality["unexpected_fatal"])

    def test_connected_film_reports_corner_interpolation_metrics(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            log = Path(directory) / "log.checkMesh"
            log.write_text(
                "Face interpolation weight : minimum: 0.0625 average: 0.49\n"
                "Face volume ratio : minimum: 0.067 average: 0.97\n"
                "Mesh non-orthogonality Max: 0 average: 0\n"
                "Max skewness = 1e-12 OK.\n"
            )
            quality = _surface_film_mesh_quality(log)

        self.assertEqual(quality["min_interpolation_weight"], 0.0625)
        self.assertEqual(quality["min_volume_ratio"], 0.067)

    def test_partial_ami_coverage_is_rejected_by_mapping_gate(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            log = Path(directory) / "log.checkMesh.allRegions"
            log.write_text(
                "AMI: Patch source sum(weights) min:1 max:1 average:1\n"
                "AMI: Patch target sum(weights) min:0 max:1 average:0.938562\n"
            )
            quality = _surface_film_mapping_quality(log)
        self.assertTrue(quality["available"])
        self.assertFalse(quality["unit_coverage"])

    def test_film_readiness_invalidates_changed_poly_mesh(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            case = Path(directory)
            for region in ("region0", "filmRegion"):
                poly = (
                    case / "constant/polyMesh"
                    if region == "region0"
                    else case / "constant" / region / "polyMesh"
                )
                poly.mkdir(parents=True)
                for name in ("points", "faces", "boundary"):
                    (poly / name).write_text(f"{region}-{name}\n")
            fingerprints = _surface_film_mesh_fingerprints(case)
            (case / ".prepfoam_surface_film.json").write_text(json.dumps({
                "mesh_fingerprints": fingerprints,
            }))

            self.assertTrue(_surface_film_readiness(case)["mesh_fingerprint_valid"])
            (case / "constant/polyMesh/faces").write_text("changed faces\n")
            readiness = _surface_film_readiness(case)

        self.assertFalse(readiness["mesh_fingerprint_valid"])
        self.assertIn("carrier", readiness["stale_mesh_regions"])

    def test_wrong_oriented_or_negative_tet_faces_are_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            log = Path(directory) / "log.checkMesh"
            log.write_text(
                """43 faces are incorrectly oriented.
607 faces with low quality or negative volume decomposition tets
Cells with small determinant (< 0.001) found, number of cells: 3400
Mesh non-orthogonality Max: 73.5557 average: 9
Max skewness = 6.15801
"""
            )
            quality = _surface_film_mesh_quality(log)
        self.assertFalse(quality["acceptable"])
        self.assertEqual(quality["wrong_oriented_faces"], 43)
        self.assertEqual(quality["low_quality_or_negative_tet_faces"], 607)

    def test_multiregion_mapped_patch_lookup_after_geometry_is_not_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            log = Path(directory) / "log.checkMesh"
            log.write_text(
                """Mesh stats filmRegion
Checking geometry...
Mesh non-orthogonality Max: 22.34 average: 2.4
Max skewness = 0.96529 OK.
--> FOAM FATAL ERROR: (openfoam-2206)
failed lookup of cardboardXpRegion (objectRegistry rack-case)
available objects of type polyMesh:
1(filmRegion)
"""
            )
            quality = _surface_film_mesh_quality(log)
        self.assertTrue(quality["acceptable"])
        self.assertFalse(quality["unexpected_fatal"])

    def test_native_film_region_is_never_overwritten(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            case = Path(directory)
            points = case / "constant/filmRegion/polyMesh/points"
            points.parent.mkdir(parents=True)
            points.write_text("native film mesh")
            with self.assertRaises(HTTPException) as raised:
                _prepare_surface_film_region(case, ["wall"], 0.001)
            self.assertEqual(points.read_text(), "native film mesh")
        self.assertEqual(raised.exception.status_code, 409)

    def test_failed_managed_replacement_restores_previous_film(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            case = Path(directory)
            points = case / "constant/filmRegion/polyMesh/points"
            metadata = case / ".prepfoam_surface_film.json"
            source = case / ".prepfoam/surfaceFilm/wettedSurface_0.obj"
            points.parent.mkdir(parents=True)
            source.parent.mkdir(parents=True)
            points.write_text("accepted film mesh")
            metadata.write_text('{"region":"filmRegion","film_cells":7}\n')
            source.write_text("accepted wetted surface")

            with self.assertRaises(HTTPException):
                _prepare_surface_film_region(case, ["unknownWall"], 0.001)

            self.assertEqual(points.read_text(), "accepted film mesh")
            self.assertEqual(json.loads(metadata.read_text())["film_cells"], 7)
            self.assertEqual(source.read_text(), "accepted wetted surface")

    def test_old_case_without_film_metadata_stays_loadable(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            readiness = _surface_film_readiness(Path(directory))
        self.assertFalse(readiness["ready"])
        self.assertIn("constant/filmRegion/polyMesh/points", readiness["missing"])

    def test_managed_film_can_be_disabled_without_deleting_reusable_region(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            case = Path(directory)
            properties = case / "constant/surfaceFilmProperties"
            points = case / "constant/filmRegion/polyMesh/points"
            properties.parent.mkdir(parents=True)
            points.parent.mkdir(parents=True)
            properties.write_text("FoamFile {}\nactive          true;\n")
            points.write_text("film mesh")

            changed = _set_surface_film_active(case, False)

            self.assertTrue(changed)
            disabled = case / ".prepfoam/surface-film/surfaceFilmProperties.disabled"
            self.assertFalse(properties.exists())
            self.assertIn("active          true;", disabled.read_text())
            self.assertEqual(points.read_text(), "film mesh")
            self.assertNotIn("filmRegion", _solid_mesh_regions(case))

            _set_surface_film_active(case, True)
            self.assertFalse(disabled.exists())
            self.assertIn("active          true;", properties.read_text())
            self.assertIn("filmRegion", _solid_mesh_regions(case))

    def test_suppression_without_film_deactivates_stale_film_region(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            case = Path(directory)
            properties = case / "constant/surfaceFilmProperties"
            points = case / "constant/filmRegion/polyMesh/points"
            properties.parent.mkdir(parents=True)
            points.parent.mkdir(parents=True)
            properties.write_text("FoamFile {}\nactive true;\n")
            points.write_text("film mesh")

            _write_water_suppression(case, SuppressionConfig(surface_film=False))

            self.assertFalse(properties.exists())
            self.assertTrue(
                (case / ".prepfoam/surface-film/surfaceFilmProperties.disabled").is_file()
            )
            self.assertTrue(points.is_file())
            self.assertNotIn("filmRegion", _solid_mesh_regions(case))


if __name__ == "__main__":
    unittest.main()
