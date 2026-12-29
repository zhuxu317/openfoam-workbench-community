from __future__ import annotations

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from core.solver_pipeline import (
    SolverPipelineConfig,
    build_solver_execution_plan,
    build_solver_pipeline_context,
    parallel_decomposition_invocations,
    parallel_reconstruction_invocations,
    solver_invocation,
    solver_job_metadata,
    validation_control_entries,
)


class SolverPipelineConfigTests(unittest.TestCase):
    def test_from_request_captures_named_worker_inputs(self) -> None:
        control = SimpleNamespace(application="simpleFoam")
        request = SimpleNamespace(
            physical_model=SimpleNamespace(radiative_fraction=0.35),
            bc_overrides=[SimpleNamespace(field="U")],
            patch_types={"inlet": "patch"},
            bootstrap_template=False,
            initial=SimpleNamespace(uniform_defaults={"p": 1}),
            suppression=None,
            sources=[SimpleNamespace(name="pilot")],
            n_procs=4,
            resume=True,
            capability_bundle="bundle-a",
            fire_phase="free_burn",
        )

        config = SolverPipelineConfig.from_request(
            request,
            control_dict=control,
            validation_only=True,
            solver_profile="profile-a",
        )

        self.assertIs(control, config.cd)
        self.assertFalse(config.bootstrap)
        self.assertTrue(config.resume)
        self.assertTrue(config.validation_only)
        self.assertEqual("profile-a", config.solver_profile)
        self.assertEqual(4, config.n_procs)
        self.assertEqual((request.bc_overrides[0],), config.bc_overrides)
        self.assertEqual((request.sources[0],), config.sources)
        self.assertEqual({"inlet": "patch"}, config.patch_types)

    def test_request_collections_are_snapshotted_before_worker_starts(self) -> None:
        patch_types = {"wall": "wall"}
        bc_overrides = [SimpleNamespace(field="T")]
        sources = [SimpleNamespace(name="burner")]
        request = SimpleNamespace(
            patch_types=patch_types,
            bc_overrides=bc_overrides,
            sources=sources,
            n_procs=1,
            bootstrap_template=True,
        )

        config = SolverPipelineConfig.from_request(
            request,
            control_dict=object(),
            validation_only=False,
            solver_profile=None,
        )
        patch_types["outlet"] = "patch"
        bc_overrides.append(SimpleNamespace(field="p"))
        sources.clear()

        self.assertEqual({"wall": "wall"}, config.patch_types)
        self.assertEqual(1, len(config.bc_overrides))
        self.assertEqual(1, len(config.sources))

    def test_context_normalizes_atomic_bundle_inputs_and_profile_metadata(self) -> None:
        request = SimpleNamespace(
            patch_types={"wall": "wall"},
            suppression=SimpleNamespace(
                enabled=True,
                sprinklers=[SimpleNamespace(enabled=True)],
            ),
            sources=[SimpleNamespace(name="native-override")],
            capability_bundle="fm-bundle",
            fire_phase="suppression",
        )
        config = SolverPipelineConfig.from_request(
            request, control_dict=object(), validation_only=False, solver_profile="profile-a"
        )
        solver = SimpleNamespace(
            key="profile-a", application="fireFoam", openfoam_version="v2306",
            capabilities=("radiation",),
        )

        context = build_solver_pipeline_context(
            config, solver, atomic_bundle="fm-bundle"
        )

        self.assertTrue(context.atomic_fm_bundle)
        self.assertEqual({}, context.patch_types)
        self.assertIsNone(context.suppression)
        self.assertEqual((), context.sources)
        self.assertFalse(context.active_sprinklers)
        self.assertEqual(2, context.profile_metadata["schema_version"])
        self.assertEqual("suppression", context.profile_metadata["fire_phase"])

    def test_context_preserves_generic_inputs_and_detects_active_sprinkler(self) -> None:
        request = SimpleNamespace(
            patch_types={"inlet": "patch"},
            suppression=SimpleNamespace(
                enabled=True,
                sprinklers=[SimpleNamespace(enabled=False), SimpleNamespace(enabled=True)],
            ),
            sources=[SimpleNamespace(name="pilot")],
            capability_bundle=None,
            fire_phase=None,
        )
        config = SolverPipelineConfig.from_request(
            request, control_dict=object(), validation_only=False, solver_profile=None
        )
        solver = SimpleNamespace(
            key="profile-a", application="fireFoam", openfoam_version="v2206",
            capabilities=(),
        )

        context = build_solver_pipeline_context(
            config, solver, atomic_bundle="fm-bundle"
        )

        self.assertFalse(context.atomic_fm_bundle)
        self.assertEqual({"inlet": "patch"}, context.patch_types)
        self.assertIs(request.suppression, context.suppression)
        self.assertEqual((request.sources[0],), context.sources)
        self.assertTrue(context.active_sprinklers)

    def test_execution_plan_prioritizes_validation_over_runtime_feedback(self) -> None:
        request = SimpleNamespace(
            validation_only=True,
            n_procs=8,
            resume=True,
            suppression=SimpleNamespace(
                sprinklers=[SimpleNamespace(enabled=True, activation_mode='live_temperature')]
            ),
        )
        config = SolverPipelineConfig.from_request(
            request, control_dict=object(), validation_only=True, solver_profile=None
        )

        plan = build_solver_execution_plan(config)

        self.assertEqual('validation', plan.mode)
        self.assertEqual(8, plan.n_procs)
        self.assertTrue(plan.resume)

    def test_execution_plan_selects_live_parallel_or_serial_mode(self) -> None:
        cases = (
            (SimpleNamespace(enabled=True, activation_mode='live_temperature'), 8, 'live_feedback'),
            (SimpleNamespace(enabled=True, activation_mode='scheduled'), 4, 'parallel'),
            (SimpleNamespace(enabled=False, activation_mode='live_temperature'), 1, 'serial'),
        )
        for head, n_procs, expected in cases:
            with self.subTest(expected=expected):
                request = SimpleNamespace(
                    validation_only=False,
                    n_procs=n_procs,
                    resume=False,
                    suppression=SimpleNamespace(enabled=True, sprinklers=[head]),
                )
                config = SolverPipelineConfig.from_request(
                    request, control_dict=object(), validation_only=False, solver_profile=None
                )
                self.assertEqual(expected, build_solver_execution_plan(config).mode)

    def test_solver_job_metadata_keeps_run_and_validation_labels_stable(self):
        runtime = solver_job_metadata(False)
        validation = solver_job_metadata(True)
        self.assertEqual((runtime.log_name, runtime.kind), ('log.solver.txt', 'solver'))
        self.assertEqual(
            (validation.log_name, validation.kind),
            ('log.prepareValidate.txt', 'prepare_validate'),
        )


    def test_parallel_invocations_keep_resume_and_region_order_explicit(self):
        self.assertEqual(
            parallel_decomposition_invocations(
                n_procs=4,
                resume=False,
                existing_processor_count=0,
                solid_regions=['panelRegion'],
            ),
            (
                'decomposePar -force',
                'decomposePar -fields',
                'decomposePar -region panelRegion',
            ),
        )
        self.assertEqual(
            parallel_decomposition_invocations(
                n_procs=4,
                resume=True,
                existing_processor_count=4,
                solid_regions=['panelRegion'],
            ),
            (),
        )
        self.assertEqual(
            parallel_reconstruction_invocations(['panelRegion']),
            ('reconstructPar -newTimes', 'reconstructPar -region panelRegion'),
        )


    def test_validation_control_entries_keep_one_step_overrides_stable(self):
        self.assertEqual(
            validation_control_entries(
                start_time='2',
                end_time='2.1',
                delta_t='0.1',
            ),
            (
                ('startFrom', 'startTime'),
                ('startTime', '2'),
                ('stopAt', 'endTime'),
                ('endTime', '2.1'),
                ('deltaT', '0.1'),
                ('writeControl', 'timeStep'),
                ('writeInterval', '1000000'),
                ('adjustTimeStep', 'no'),
            ),
        )


    def test_solver_invocation_keeps_run_mode_commands_explicit(self):
        self.assertEqual(
            solver_invocation("fireFoam", "validation"),
            "fireFoam -noFunctionObjects -case .",
        )
        self.assertEqual(
            solver_invocation("pimpleFoam", "parallel", n_procs=4),
            "mpirun -np 4 pimpleFoam -parallel -case .",
        )
        self.assertEqual(
            solver_invocation("simpleFoam", "serial"),
            "simpleFoam -case .",
        )
        with self.assertRaises(ValueError):
            solver_invocation("fireFoam", "live_feedback")


if __name__ == "__main__":
    unittest.main()
