from __future__ import annotations

import csv
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pyvista as pv

from scripts import compare_completion_fire_cases as comparisons
from scripts.compare_completion_fire_cases import (
    aggregate_replicates,
    comparison_metrics,
    cumulative_solid_loss_at_time,
    initial_solid_density,
    integrated_scalar,
    integrated_volume,
    patch_area_average,
    resampled_mass_loss_rate,
    segmented_cumulative_solid_loss,
    segmented_solid_loss_series,
    validate_snapshot_fields,
    validate_frozen_plan,
)


class CompletionFireComparisonTests(unittest.TestCase):
    def test_integrated_scalar_uses_cell_volume(self) -> None:
        mesh = pv.ImageData(dimensions=(3, 2, 2), spacing=(0.5, 1.0, 1.0))
        mesh.cell_data["Qdot"] = np.full(mesh.n_cells, 2000.0)
        mesh.point_data["Qdot"] = np.full(mesh.n_points, 9999.0)
        self.assertAlmostEqual(integrated_scalar(mesh, "Qdot"), 2000.0)

    def test_integrated_volume_supports_field_free_initial_vtk(self) -> None:
        mesh = pv.ImageData(dimensions=(3, 2, 2), spacing=(0.5, 2.0, 3.0))
        self.assertAlmostEqual(integrated_volume(mesh), 6.0)

    def test_initial_density_comes_from_case_material_evidence(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            case = Path(temporary)
            (case / ".prepfoam_materials.json").write_text(json.dumps({
                "assignments": [{
                    "target": "sample",
                    "region": "pmmaRegion",
                    "rho": 1210.0,
                }],
            }))
            density, evidence = initial_solid_density(case, "pmmaRegion")
            self.assertEqual(density, 1210.0)
            self.assertEqual(evidence["target"], "sample")
            self.assertEqual(len(evidence["sha256"]), 64)

    def test_uncomputed_initial_snapshot_can_be_excluded_but_later_missing_field_fails(self) -> None:
        mesh = pv.ImageData(dimensions=(2, 2, 2))
        mesh.cell_data["T"] = np.full(mesh.n_cells, 298.15)

        self.assertEqual(
            validate_snapshot_fields(
                mesh, 0.0, ("Qdot", "T"), allow_uncomputed_initial=True
            ),
            ["Qdot"],
        )
        with self.assertRaisesRegex(RuntimeError, "t=0.01 s.*Qdot"):
            validate_snapshot_fields(
                mesh, 0.01, ("Qdot", "T"), allow_uncomputed_initial=True
            )

    def test_metrics_interpolate_without_time_or_amplitude_fitting(self) -> None:
        metrics = comparison_metrics(
            np.asarray([0.0, 2.0]),
            np.asarray([0.0, 4.0]),
            np.asarray([0.0, 1.0, 2.0]),
            np.asarray([0.0, 1.0, 2.0]),
        )
        self.assertEqual(metrics["sample_count"], 3)
        self.assertAlmostEqual(metrics["bias"], 1.0)
        self.assertAlmostEqual(metrics["mae"], 1.0)
        self.assertAlmostEqual(metrics["peak_error"], 2.0)

    def test_patch_average_prefers_face_cell_values_over_interpolated_points(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            snapshot = Path(temporary) / "case_0" / "internal.vtu"
            boundary = snapshot.parent / "boundary"
            boundary.mkdir(parents=True)
            surface = pv.Plane(i_size=2.0, j_size=1.0, i_resolution=2, j_resolution=1)
            surface.cell_data["T"] = np.full(surface.n_cells, 400.0)
            surface.point_data["T"] = np.full(surface.n_points, 900.0)
            surface.save(boundary / "heated.vtp")
            self.assertAlmostEqual(patch_area_average(snapshot, "heated", "T"), 400.0)

    def test_mass_loss_rate_uses_frozen_one_second_resampling(self) -> None:
        time_values, rate = resampled_mass_loss_rate(
            np.asarray([0.0, 10.0, 20.0]),
            np.asarray([0.03, 0.02, 0.01]),
            0.01,
        )
        np.testing.assert_allclose(time_values, np.arange(21, dtype=float))
        np.testing.assert_allclose(rate, np.full(21, 100.0), atol=1e-12)

    def test_replicate_aggregation_preserves_missing_tail(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            paths = []
            for index, values in enumerate(([1.0, 2.0, 3.0], [2.0, 4.0])):
                path = Path(temporary) / f"r{index}.csv"
                with path.open("w", newline="") as stream:
                    writer = csv.writer(stream)
                    writer.writerow(["Time", "Value"])
                    writer.writerow(["[s]", "[-]"])
                    for time_value, value in enumerate(values):
                        writer.writerow([time_value, value])
                paths.append(path)
            time_values, mean, minimum, maximum = aggregate_replicates(paths, ["Value"])
            np.testing.assert_allclose(time_values, [0.0, 1.0, 2.0])
            np.testing.assert_allclose(mean, [1.5, 3.0, 3.0])
            np.testing.assert_allclose(minimum, [1.0, 2.0, 3.0])
            np.testing.assert_allclose(maximum, [2.0, 4.0, 3.0])

    def test_frozen_plan_verifies_case_identity_and_experimental_hashes(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "benchmark_runs" / "run-1" / "case-1" / "medium"
            (source / "system").mkdir(parents=True)
            (source / "system" / "controlDict").write_text("application fireFoam;\n")
            experiment = root / "database" / "reference.csv"
            experiment.parent.mkdir()
            experiment.write_text("Time,Value\n0,1\n")
            digest = hashlib.sha256(experiment.read_bytes()).hexdigest()
            plan = {
                "schema": "prepfoam-comparison-plan-v1",
                "status": "frozen_before_target_completion",
                "run_id": "run-1",
                "case_id": "case-1",
                "variant": "medium",
                "experiment": {
                    "files": [{"path": "database/reference.csv", "sha256": digest}]
                },
            }
            with patch.object(comparisons, "PROJECT_ROOT", root):
                verified = validate_frozen_plan(plan, "case-1", source)
                self.assertEqual(verified[0]["sha256"], digest)
                experiment.write_text("Time,Value\n0,2\n")
                with self.assertRaisesRegex(RuntimeError, "hash mismatch"):
                    validate_frozen_plan(plan, "case-1", source)

    def test_frozen_plan_rejects_a_different_variant(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "benchmark_runs" / "run-1" / "case-1" / "medium"
            (source / "system").mkdir(parents=True)
            (source / "system" / "controlDict").write_text("application fireFoam;\n")
            plan = {
                "schema": "prepfoam-comparison-plan-v1",
                "status": "frozen_before_target_completion",
                "run_id": "run-1",
                "case_id": "case-1",
                "variant": "fine",
                "experiment": {"files": []},
            }
            with patch.object(comparisons, "PROJECT_ROOT", root):
                with self.assertRaisesRegex(RuntimeError, "variant"):
                    validate_frozen_plan(plan, "case-1", source)

    def test_cumulative_solid_loss_uses_the_record_at_the_persisted_time(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            log = Path(temporary) / "log.solver.txt"
            log.write_text(
                "Time = 10\n"
                "    Total solid mass lost    [kg] = -0.012\n"
                "Time = 10.5\n"
                "    Total solid mass lost    [kg] = -0.013\n"
                "Time = 11\n"
                "    Total solid mass lost    [kg] = -0.014\n"
            )

            time_value, loss = cumulative_solid_loss_at_time(log, 10.5)

            self.assertEqual(time_value, 10.5)
            self.assertEqual(loss, 0.013)

    def test_restart_segments_sum_only_each_persisted_interval(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            first = root / "log.initial"
            first.write_text(
                "Time = 302.6535\n"
                "Total solid mass lost [kg] = -0.020\n"
                "Time = 311.3343\n"
                "Total solid mass lost [kg] = -0.023\n"
            )
            continuation = root / "log.continuation"
            continuation.write_text(
                "Time = 400\n"
                "Total solid mass lost [kg] = -0.004\n"
                "Time = 450\n"
                "Total solid mass lost [kg] = -0.006\n"
            )

            total, evidence = segmented_cumulative_solid_loss([
                (first, 302.6535),
                (continuation, 450.0),
            ])

            self.assertAlmostEqual(total, 0.026)
            self.assertEqual(evidence[0]["selected_time_s"], 302.6535)
            self.assertEqual(evidence[1]["selected_time_s"], 450.0)
            self.assertEqual(len(evidence[0]["sha256"]), 64)

    def test_restart_loss_series_applies_segment_offsets_and_cutoffs(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            first = root / "log.initial"
            first.write_text(
                "Time = 1\nTotal solid mass lost [kg] = -0.001\n"
                "Time = 2\nTotal solid mass lost [kg] = -0.002\n"
                "Time = 3\nTotal solid mass lost [kg] = -0.003\n"
            )
            continuation = root / "log.continuation"
            continuation.write_text(
                "Time = 2.5\nTotal solid mass lost [kg] = -0.0005\n"
                "Time = 4\nTotal solid mass lost [kg] = -0.002\n"
            )

            times, losses, evidence = segmented_solid_loss_series([
                (first, 2.0),
                (continuation, 4.0),
            ])

            np.testing.assert_allclose(times, [0.0, 1.0, 2.0, 2.5, 4.0])
            np.testing.assert_allclose(losses, [0.0, 0.001, 0.002, 0.0025, 0.004])
            self.assertAlmostEqual(
                evidence[-1]["cumulative_loss_through_segment_kg"], 0.004
            )


if __name__ == "__main__":
    unittest.main()
