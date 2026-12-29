from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
import pyvista as pv

from scripts.build_result_video import vtk_export_root
from scripts.render_openfoam_video import (
    FIELD_DEFAULTS,
    camera_from_bounds,
    derive_solid_mass_loss_rate,
    filter_snapshots_for_field,
    scalar_mesh,
)
from scripts.render_sampled_surface_video import (
    sampled_source_hash,
    sampled_surface_series,
)


PROJECT_ROOT = Path(__file__).resolve().parents[1]
RENDERER = PROJECT_ROOT / "scripts" / "render_openfoam_video.py"
SAMPLED_RENDERER = PROJECT_ROOT / "scripts" / "render_sampled_surface_video.py"


class ResultVideoPipelineTests(unittest.TestCase):
    def test_sampled_surface_inventory_is_sorted_and_rejects_missing_fields(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for time_name, fields in (("2", ["T"]), ("0", ["T"]), ("1", ["U"])):
                time_dir = root / time_name
                time_dir.mkdir()
                surface = pv.Plane(i_resolution=2, j_resolution=2)
                if "T" in fields:
                    surface["T"] = np.full(surface.n_points, 300.0 + float(time_name))
                if "U" in fields:
                    surface["U"] = np.tile([1.0, 0.0, 0.0], (surface.n_points, 1))
                surface.save(time_dir / "rackLongitudinal.vtp")

            snapshots, excluded = sampled_surface_series(root, "rackLongitudinal", "T")

            self.assertEqual([time for _, time in snapshots], [0.0, 2.0])
            self.assertEqual(excluded, [1.0])

    def test_sampled_surface_source_hash_changes_with_surface_content(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            paths = []
            for time_name in ("0", "1"):
                time_dir = root / time_name
                time_dir.mkdir()
                path = time_dir / "rackLongitudinal.vtp"
                path.write_text(f"sample-{time_name}")
                paths.append((path, float(time_name)))

            before = sampled_source_hash(paths, None, "rackLongitudinal", "T")
            paths[1][0].write_text("changed")
            after = sampled_source_hash(paths, None, "rackLongitudinal", "T")

            self.assertNotEqual(before, after)

    def test_sampled_surface_source_hash_includes_geometry_overlay(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            snapshot = root / "rackLongitudinal.vtp"
            snapshot.write_text("sample")
            geometry = root / "Fuel_Cardboard_BoxArray.stl"
            geometry.write_text("geometry-a")

            before = sampled_source_hash(
                [(snapshot, 0.0)], None, "rackLongitudinal", "T", [geometry]
            )
            geometry.write_text("geometry-b")
            after = sampled_source_hash(
                [(snapshot, 0.0)], None, "rackLongitudinal", "T", [geometry]
            )

            self.assertNotEqual(before, after)

    def test_two_sampled_surfaces_produce_h264_video_and_manifest(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "source"
            sampled = root / "postProcessing/rackVideoPlanes"
            output = root / "output"
            source.mkdir()
            manifest = source / "manifest.json"
            manifest.write_text('{"case_id":"sampled-rack"}\n')
            geometry = source / "Fuel_Cardboard_BoxArray.stl"
            pv.Cube(center=(0.0, 0.0, 2.0)).save(geometry)
            for time_name, temperature in (("1", 500.0), ("2", 900.0)):
                time_dir = sampled / time_name
                time_dir.mkdir(parents=True)
                surface = pv.Plane(
                    center=(0.0, 0.0, 2.0),
                    direction=(0.0, 1.0, 0.0),
                    i_size=4.0,
                    j_size=3.0,
                    i_resolution=3,
                    j_resolution=3,
                )
                surface["T"] = np.linspace(300.0, temperature, surface.n_points)
                surface.save(time_dir / "rackLongitudinal.vtp")

            result = subprocess.run(
                [
                    sys.executable,
                    str(SAMPLED_RENDERER),
                    "--source-case", str(source),
                    "--source-manifest", str(manifest),
                    "--sampled-root", str(sampled),
                    "--surface-name", "rackLongitudinal",
                    "--output-dir", str(output),
                    "--run-id", "sampled-run",
                    "--media-run-id", "sampled-media",
                    "--case-id", "sampled-rack",
                    "--variant", "medium",
                    "--field", "T",
                    "--color-min", "298",
                    "--color-max", "1300",
                    "--fps", "15",
                    "--width", "640",
                    "--height", "360",
                    "--geometry-stl", str(geometry),
                    "--focus-geometry",
                ],
                capture_output=True,
                text=True,
                timeout=120,
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            payload = json.loads((output / "video-manifest.json").read_text())
            self.assertEqual(
                payload["source_representation"],
                "OpenFOAM sampled surface with static Case geometry overlays",
            )
            self.assertEqual(payload["surface_name"], "rackLongitudinal")
            self.assertEqual(payload["geometry_overlays"][0]["name"], "Fuel_Cardboard_BoxArray")
            self.assertEqual(payload["camera_focus"], "geometry_overlays")
            self.assertEqual(payload["snapshot_count"], 2)
            self.assertEqual(payload["time_range_s"], [1.0, 2.0])
            self.assertTrue((output / payload["video"]).is_file())

    def test_solid_region_vtk_root_matches_foam_to_vtk_layout(self) -> None:
        case = Path("/tmp/case")
        self.assertEqual(vtk_export_root(case, "region0"), case / "VTK")
        self.assertEqual(
            vtk_export_root(case, "pmmaRegion"),
            case / "VTK__pmmaRegion" / "pmmaRegion",
        )

    def test_co2_is_labelled_as_a_mass_fraction_smoke_surrogate(self) -> None:
        self.assertEqual(FIELD_DEFAULTS["CO2"]["unit"], "kg/kg")
        self.assertIn("CO", FIELD_DEFAULTS["CO2"]["label"])

    def test_propylene_is_labelled_as_a_mass_fraction(self) -> None:
        self.assertEqual(FIELD_DEFAULTS["C3H6"]["unit"], "kg/kg")
        self.assertIn("Propylene", FIELD_DEFAULTS["C3H6"]["label"])

    def test_missing_initial_species_snapshot_is_excluded(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            snapshots = []
            for index in range(3):
                snapshot = root / f"case_{index}.vtm"
                snapshot.write_text("placeholder")
                directory = snapshot.with_suffix("")
                directory.mkdir()
                grid = pv.ImageData(dimensions=(2, 2, 2)).cast_to_unstructured_grid()
                if index:
                    grid["CO2"] = np.full(grid.n_points, index * 0.01)
                grid.save(directory / "internal.vtu")
                snapshots.append((snapshot, float(index)))

            available, excluded = filter_snapshots_for_field(snapshots, "CO2")

            self.assertEqual([time for _, time in available], [1.0, 2.0])
            self.assertEqual(excluded, [0.0])

    def test_two_real_snapshots_produce_h264_video_and_manifest(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "source"
            vtk_root = root / "VTK"
            output = root / "output"
            source.mkdir()
            vtk_root.mkdir()
            manifest = source / "manifest.json"
            manifest.write_text('{"case_id":"analytic"}\n')
            files = []
            for index, value in enumerate((300.0, 600.0)):
                time_dir = source / str(index)
                time_dir.mkdir()
                (time_dir / "T").write_text(str(value))
                snapshot = vtk_root / f"case_{index}"
                snapshot.mkdir()
                grid = pv.ImageData(dimensions=(4, 4, 4), spacing=(1.0, 1.0, 1.0))
                grid["T"] = np.linspace(value, value + 100.0, grid.n_points)
                grid["U"] = np.tile([0.0, 0.0, float(index + 1)], (grid.n_points, 1))
                grid.cast_to_unstructured_grid().save(snapshot / "internal.vtu")
                vtm = vtk_root / f"case_{index}.vtm"
                vtm.write_text("placeholder")
                files.append({"name": vtm.name, "time": float(index)})
            (vtk_root / "case.vtm.series").write_text(json.dumps({"files": files}))

            command = [
                sys.executable,
                str(RENDERER),
                "--source-case", str(source),
                "--source-manifest", str(manifest),
                "--vtk-root", str(vtk_root),
                "--output-dir", str(output),
                "--run-id", "test-run",
                "--media-run-id", "test-media",
                "--case-id", "analytic",
                "--variant", "medium",
                "--field", "T",
                "--color-min", "250",
                "--color-max", "800",
                "--fps", "15",
                "--snapshot-hold-seconds", "0.5",
                "--width", "640",
                "--height", "480",
            ]
            result = subprocess.run(command, capture_output=True, text=True, timeout=120)

            self.assertEqual(result.returncode, 0, result.stderr)
            payload = json.loads((output / "video-manifest.json").read_text())
            self.assertEqual(payload["snapshot_count"], 2)
            self.assertEqual(payload["resolution"], [640, 480])
            self.assertEqual(payload["codec"], "H.264")
            self.assertEqual(payload["snapshot_hold_seconds"], 0.5)
            self.assertEqual(payload["expected_duration_seconds"], 1.0)
            self.assertEqual(payload["time_range_s"], [0.0, 1.0])
            self.assertTrue((output / payload["video"]).is_file())
            self.assertGreater((output / payload["video"]).stat().st_size, 0)

    def test_solid_region_density_history_produces_mass_loss_rate_video(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "source"
            vtk_root = root / "VTK__solidRegion"
            output = root / "output"
            source.mkdir()
            vtk_root.mkdir()
            manifest = source / "manifest.json"
            manifest.write_text('{"case_id":"analytic-solid"}\n')
            files = []
            for index, density in enumerate((1200.0, 1190.0)):
                time_dir = source / str(index) / "solidRegion"
                time_dir.mkdir(parents=True)
                (time_dir / "rho").write_text(str(density))
                snapshot = vtk_root / f"case_{index}"
                snapshot.mkdir()
                grid = pv.ImageData(dimensions=(4, 4, 4), spacing=(1.0, 1.0, 1.0))
                grid["rho"] = np.full(grid.n_points, density)
                grid.cell_data["rho"] = np.full(grid.n_cells, density)
                grid.cast_to_unstructured_grid().save(snapshot / "internal.vtu")
                vtm = vtk_root / f"case_{index}.vtm"
                vtm.write_text("placeholder")
                files.append({"name": vtm.name, "time": float(index)})
            (vtk_root / "case.vtm.series").write_text(json.dumps({"files": files}))

            command = [
                sys.executable,
                str(RENDERER),
                "--source-case", str(source),
                "--source-manifest", str(manifest),
                "--vtk-root", str(vtk_root),
                "--output-dir", str(output),
                "--run-id", "test-run",
                "--media-run-id", "test-media",
                "--case-id", "analytic-solid",
                "--variant", "medium",
                "--region", "solidRegion",
                "--field", "solidMassLossRate",
                "--color-min", "0",
                "--color-max", "20",
                "--fps", "15",
                "--width", "640",
                "--height", "480",
            ]
            result = subprocess.run(command, capture_output=True, text=True, timeout=120)

            self.assertEqual(result.returncode, 0, result.stderr)
            payload = json.loads((output / "video-manifest.json").read_text())
            self.assertEqual(payload["region"], "solidRegion")
            self.assertEqual(payload["field"], "solidMassLossRate")
            self.assertEqual(payload["display_geometry"]["scalar_association"], "point")
            self.assertEqual(payload["source_fields"], ["rho"])
            self.assertEqual(payload["unit"], "kg/m³/s")
            self.assertEqual(payload["display_geometry"], {
                "type": "plane",
                "normal": [0.0, 1.0, 0.0],
                "origin": "region_center",
                "scalar_association": "point",
            })
            self.assertEqual(payload["camera"]["projection_axis"], "+y")
            self.assertTrue((output / payload["video"]).is_file())

    def test_solid_mass_loss_rate_uses_physical_snapshot_delta_and_clips_gain(self) -> None:
        previous = pv.ImageData(dimensions=(2, 2, 2)).cast_to_unstructured_grid()
        current = pv.ImageData(dimensions=(2, 2, 2)).cast_to_unstructured_grid()
        previous["rho"] = np.full(previous.n_points, 1200.0)
        current["rho"] = np.full(current.n_points, 1170.0)

        derive_solid_mass_loss_rate(current, previous, 2.5)

        np.testing.assert_allclose(current["solidMassLossRate"], 12.0)
        increased = pv.ImageData(dimensions=(2, 2, 2)).cast_to_unstructured_grid()
        increased["rho"] = np.full(increased.n_points, 1210.0)
        derive_solid_mass_loss_rate(increased, previous, 2.5)
        np.testing.assert_allclose(increased["solidMassLossRate"], 0.0)

    def test_disconnected_solid_region_uses_surface_instead_of_empty_midplane(self) -> None:
        left = pv.Cube(center=(-1.0, 0.0, 0.0), x_length=0.1)
        right = pv.Cube(center=(1.0, 0.0, 0.0), x_length=0.1)
        mesh = left.merge(right).cast_to_unstructured_grid()
        mesh["T"] = np.full(mesh.n_points, 350.0)

        displayed, scalar_name, geometry = scalar_mesh(mesh, "T", "panelRegion")

        self.assertGreater(displayed.n_points, 0)
        self.assertEqual(scalar_name, "T")
        self.assertEqual(geometry, {"type": "exterior_surface"})

    def test_horizontal_thin_solid_uses_positive_z_camera(self) -> None:
        bounds = pv.Cube(
            center=(0.0, 0.0, 0.56),
            x_length=0.07,
            y_length=0.07,
            z_length=0.012,
        ).bounds

        camera = camera_from_bounds(bounds, "pmmaRegion")

        self.assertEqual(camera["projection_axis"], "+z")
        self.assertGreater(camera["position"][2], camera["focal_point"][2])
        self.assertEqual(camera["view_up"], [0.0, 1.0, 0.0])
        self.assertAlmostEqual(camera["parallel_scale"], 0.58 * 0.07)

    def test_parallel_panel_pair_uses_unoccluded_horizontal_diagonal(self) -> None:
        bounds = pv.Cube(
            x_length=0.62,
            y_length=0.38,
            z_length=2.44,
        ).bounds

        camera = camera_from_bounds(bounds, "panelRegion")

        self.assertEqual(camera["projection_axis"], "diagonal(+x,+y)")
        self.assertGreater(camera["position"][0], camera["focal_point"][0])
        self.assertGreater(camera["position"][1], camera["focal_point"][1])
        self.assertEqual(camera["view_up"], [0.0, 0.0, 1.0])

    def test_gas_camera_retains_fixed_positive_x_projection(self) -> None:
        bounds = pv.Cube(x_length=0.1, y_length=2.0, z_length=3.0).bounds

        camera = camera_from_bounds(bounds, "region0")

        self.assertEqual(camera["projection_axis"], "+x")


if __name__ == "__main__":
    unittest.main()
