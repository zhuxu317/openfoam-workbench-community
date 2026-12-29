from __future__ import annotations

import math
import os
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from core.airflow import (
    AirflowConfig,
    AxisAlignedCoordinateTransform,
    ForcedFlowBoundary,
    PorousCellZone,
    apply_airflow_config,
    extract_fds_airflow,
    plan_fds_screen_zones,
    transform_fds_airflow,
)
from tests.test_surface_source_boundaries import field_text


BOUNDARY = """FoamFile
{
    version 2.0;
    format ascii;
    class polyBoundaryMesh;
    object boundary;
}
2
(
    supply
    {
        type wall;
        nFaces 1;
        startFace 0;
    }
    return
    {
        type wall;
        nFaces 1;
        startFace 1;
    }
)
"""

CELL_ZONES = """FoamFile
{
    version 2.0;
    format ascii;
    class regIOobject;
    object cellZones;
}
1
(
    screenZone
    {
        type cellZone;
        cellLabels List<label> 1(0);
    }
)
"""


class AirflowTests(unittest.TestCase):
    def test_axis_aligned_transform_maps_bounds_and_screen_orientation(self) -> None:
        transform = AxisAlignedCoordinateTransform(
            matrix=((0, 1, 0), (1, 0, 0), (0, 0, 1)),
            translation=(-3.6576, -2.4384, 0.0),
            provenance="audited FDS to prepFOAM room coordinates",
        )
        source = """
&SURF ID='S', GEOMETRY='CYLINDRICAL', THICKNESS=0.001 /
&PART ID='SX', DRAG_LAW='SCREEN', FREE_AREA_FRACTION=0.5,
 ORIENTATION=1,0,0, SURF_ID='S', STATIC=.TRUE. /
&INIT XB=1,2,3,4,5,6, PART_ID='SX' /
"""

        imported = transform_fds_airflow(extract_fds_airflow(source), transform)

        self.assertEqual(imported.screens[0].orientation, (0.0, 1.0, 0.0))
        transformed_bounds = imported.screens[0].placement_bounds[0]
        for actual, expected in zip(
            transformed_bounds,
            (-0.6576, 0.3424, -1.4384, -0.4384, 5.0, 6.0),
        ):
            self.assertAlmostEqual(actual, expected)

    def test_axis_aligned_transform_rejects_non_permutation_matrix(self) -> None:
        with self.assertRaisesRegex(ValueError, "exactly one"):
            AxisAlignedCoordinateTransform(
                matrix=((1, 1, 0), (0, 1, 0), (0, 0, 1)),
                provenance="invalid test",
            )

    @unittest.skipUnless(os.environ.get("PREPFOAM_RUN_REFERENCE_DATA_TESTS") == "1",
                         "reference-data integration: set PREPFOAM_RUN_REFERENCE_DATA_TESTS=1 with the database inputs")
    def test_fds_datacenter_fan_screen_and_leaks_are_extracted_without_guessing(self) -> None:
        path = (
            ROOT
            / "database/fm_datacenter_smoke_transport/model_reference/fds/"
            "FDS_Input_Files/FM_Datacenter_Veltest_Low.fds"
        )
        imported = extract_fds_airflow(path.read_text(), source_revision="fds-test")

        self.assertEqual(len(imported.fans), 1)
        self.assertAlmostEqual(imported.fans[0].volume_flow_rate, 3.769538618)
        self.assertEqual(len(imported.screens), 14)
        self.assertEqual(len(imported.leaks), 311)
        screen = imported.screens[0]
        self.assertGreater(len(screen.placement_bounds), 0)
        self.assertEqual(len(screen.placement_bounds[0]), 6)
        expected_permeability = 3.44e-9 * 0.5**1.6
        expected_drag = 4.30e-2 * 0.5**2.13
        self.assertAlmostEqual(screen.permeability, expected_permeability)
        self.assertAlmostEqual(screen.drag_coefficient, expected_drag)
        self.assertAlmostEqual(screen.darcy_per_m2, 1.0 / expected_permeability)
        self.assertAlmostEqual(
            screen.forchheimer_per_m,
            2.0 * expected_drag / math.sqrt(expected_permeability),
        )
        self.assertTrue(any("not converted" in warning for warning in imported.warnings))
        self.assertGreater(
            sum(leak.resolved_endpoint_count for leak in imported.leaks),
            len(imported.leaks),
        )

    @unittest.skipUnless(os.environ.get("PREPFOAM_RUN_REFERENCE_DATA_TESTS") == "1",
                         "reference-data integration: set PREPFOAM_RUN_REFERENCE_DATA_TESTS=1 with the database inputs")
    def test_datacenter_screen_triplets_form_six_anisotropic_zone_plans(self) -> None:
        path = (
            ROOT
            / "database/fm_datacenter_smoke_transport/model_reference/fds/"
            "FDS_Input_Files/FM_Datacenter_Veltest_Low.fds"
        )
        imported = extract_fds_airflow(path.read_text(), source_revision="fds-test")
        transformed = transform_fds_airflow(
            imported,
            AxisAlignedCoordinateTransform(
                matrix=((0, 1, 0), (1, 0, 0), (0, 0, 1)),
                translation=(-3.6576, -2.4384, 0),
                provenance="audited room transform",
            ),
        )

        plans, warnings = plan_fds_screen_zones(
            transformed,
            provenance="pinned FDS data-center input",
        )

        self.assertEqual(len(plans), 6)
        self.assertEqual(warnings, [])
        rack = next(plan for plan in plans if "RX-SCREEN" in plan.source_particle_ids)
        self.assertEqual(
            set(rack.source_particle_ids),
            {"RX-SCREEN", "RY-SCREEN", "RZ-SCREEN"},
        )
        self.assertTrue(all(value > 0 for value in rack.porous_zone.darcy))
        self.assertTrue(all(value is not None for value in rack.zone_thickness_by_axis))

    def test_synthetic_fan_and_screen_triplet_mapping(self) -> None:
        source = """
&SURF ID='fan', VOLUME_FLOW=2.5 /
&VENT ID='out', SURF_ID='fan', XB=0,0,0,1,0,1 /
&SURF ID='screen', THICKNESS=0.002 /
"""
        for name, normal in (("RX", "1,0,0"), ("RY", "0,1,0"), ("RZ", "0,0,1")):
            source += (
                f"&PART ID='{name}', DRAG_LAW='SCREEN', FREE_AREA_FRACTION=0.6, "
                f"ORIENTATION={normal}, SURF_ID='screen' /\n"
                f"&INIT XB=1,2,3,4,5,6, PART_ID='{name}' /\n"
            )
        imported = extract_fds_airflow(source, source_revision="synthetic")
        self.assertEqual(imported.fans[0].volume_flow_rate, 2.5)
        self.assertEqual(imported.fans[0].vent_bounds, [(0, 0, 0, 1, 0, 1)])
        self.assertEqual(len(imported.screens), 3)
        self.assertAlmostEqual(imported.screens[0].permeability, 3.44e-9 * 0.6**1.6)
        transformed = transform_fds_airflow(imported, AxisAlignedCoordinateTransform(
            matrix=((0, 1, 0), (1, 0, 0), (0, 0, 1)),
            translation=(0, 0, 0), provenance="synthetic axis swap",
        ))
        plans, warnings = plan_fds_screen_zones(transformed, provenance="synthetic")
        self.assertEqual(warnings, [])
        self.assertEqual(len(plans), 1)
        self.assertEqual(set(plans[0].source_particle_ids), {"RX", "RY", "RZ"})
        self.assertTrue(all(value > 0 for value in plans[0].porous_zone.darcy))

    def test_screen_placement_and_leak_endpoints_remain_source_coordinates(self) -> None:
        source = """
&SURF ID='S', GEOMETRY='CYLINDRICAL', THICKNESS=0.001 /
&PART ID='SX', DRAG_LAW='SCREEN', FREE_AREA_FRACTION=0.5,
 ORIENTATION=1,0,0, SURF_ID='S', STATIC=.TRUE. /
&INIT XB=1,1.1,2,3,4,5, PART_ID='SX' /
&VENT ID='A', XB=0,0,0,1,0,1 /
&VENT ID='B', XB=2,2,0,1,0,1 /
&HVAC ID='L', TYPE_ID='LEAK', VENT_ID='A', VENT2_ID='B', AREA=0.01 /
"""

        imported = extract_fds_airflow(source)

        self.assertEqual(imported.screens[0].placement_bounds, [(1, 1.1, 2, 3, 4, 5)])
        self.assertEqual(imported.leaks[0].vent_bounds, (0, 0, 0, 1, 0, 1))
        self.assertEqual(imported.leaks[0].vent2_bounds, (2, 2, 0, 1, 0, 1))
        self.assertEqual(imported.leaks[0].resolved_endpoint_count, 2)

    def test_screen_resistance_is_scaled_to_explicit_cell_zone_thickness(self) -> None:
        source = """
&SURF ID='S', GEOMETRY='CYLINDRICAL', THICKNESS=0.001 /
&PART ID='SX', DRAG_LAW='SCREEN', FREE_AREA_FRACTION=0.5,
 ORIENTATION=1,0,0, SURF_ID='S', STATIC=.TRUE. /
"""
        screen = extract_fds_airflow(source).screens[0]
        zone = screen.prepfoam_zone(
            name="screen",
            cell_zone="screenZone",
            zone_thickness=0.02,
            provenance="FDS source revision abc",
        )

        self.assertAlmostEqual(zone.darcy[0], screen.darcy_per_m2 * 0.1)
        self.assertEqual(zone.darcy[1:], (0.0, 0.0))
        self.assertAlmostEqual(zone.forchheimer[0], screen.forchheimer_per_m * 0.1)

    def test_apply_writes_volumetric_flow_and_darcy_forchheimer(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            case = Path(directory)
            (case / "constant" / "polyMesh").mkdir(parents=True)
            (case / "0").mkdir()
            (case / "constant" / "polyMesh" / "boundary").write_text(BOUNDARY)
            (case / "constant" / "polyMesh" / "cellZones").write_text(CELL_ZONES)
            for field, value in {
                "U": "(0 0 0)",
                "T": "293.15",
                "O2": "0.233",
                "N2": "0.767",
                "p_rgh": "0",
            }.items():
                kind = "volVectorField" if field == "U" else "volScalarField"
                (case / "0" / field).write_text(
                    field_text(kind, "[0 0 0 0 0 0 0]", value)
                    .replace("Burner_Inlet", "supply", 1)
                    .replace(
                        "    }\n}\n",
                        "    }\n    return\n    {\n        type zeroGradient;\n    }\n}\n",
                        1,
                    )
                )
            config = AirflowConfig(
                forced_boundaries=[
                    ForcedFlowBoundary(
                        name="supply_flow",
                        patch_name="supply",
                        role="inlet",
                        volume_flow_rate=0.25,
                        temperature=293.15,
                        mass_fractions={"O2": 0.233, "N2": 0.767},
                        provenance="measured flow",
                    ),
                    ForcedFlowBoundary(
                        name="return_flow",
                        patch_name="return",
                        role="outlet",
                        volume_flow_rate=0.25,
                        provenance="measured flow",
                    ),
                ],
                porous_cell_zones=[
                    PorousCellZone(
                        name="screen_loss",
                        cell_zone="screenZone",
                        darcy=(0, 1.0e6, 0),
                        forchheimer=(0, 200, 0),
                        provenance="sourced screen law",
                    )
                ],
            )

            applied = apply_airflow_config(case, config)

            velocity = (case / "0" / "U").read_text()
            options = (case / "constant" / "fvOptions").read_text()
            self.assertIn("type                flowRateInletVelocity;", velocity)
            self.assertIn("volumetricFlowRate constant 0.25;", velocity)
            self.assertIn("type                flowRateOutletVelocity;", velocity)
            self.assertIn("type            explicitPorositySource;", options)
            self.assertIn("cellZone        screenZone;", options)
            self.assertIn("(0 1000000 0)", options)
            self.assertEqual(len(applied["forced_boundaries"]), 2)

    def test_missing_patch_or_cell_zone_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            case = Path(directory)
            (case / "constant" / "polyMesh").mkdir(parents=True)
            (case / "constant" / "polyMesh" / "boundary").write_text(BOUNDARY)
            config = AirflowConfig(porous_cell_zones=[PorousCellZone(
                name="missing",
                cell_zone="absent",
                darcy=(1, 0, 0),
                forchheimer=(0, 0, 0),
                provenance="test",
            )])
            with self.assertRaisesRegex(ValueError, "missing from mesh"):
                apply_airflow_config(case, config)


if __name__ == "__main__":
    unittest.main()
