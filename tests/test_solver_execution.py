from __future__ import annotations

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from core.solver_execution import (
    SolverLaunchValidationError,
    apply_legacy_control_overrides,
    validate_solver_launch,
)


def request(**overrides):
    values = {
        "case_path": "/cases/demo",
        "capability_bundle": None,
        "sources": [],
        "suppression": None,
        "fire_phase": None,
        "n_procs": 1,
        "resume": False,
        "end_time": None,
        "write_interval": None,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


class SolverExecutionPolicyTests(unittest.TestCase):
    def profile(self, bundles=("bundle-a",)):
        return SimpleNamespace(key="profile-a", atomic_bundles=list(bundles))

    def test_capability_bundle_requires_profile_support_and_audit(self) -> None:
        with self.assertRaises(SolverLaunchValidationError) as context:
            validate_solver_launch(
                request(capability_bundle="missing"),
                self.profile(),
                validation_only=False,
                capability_audit=lambda _: {"passed": True},
                suppression_gate=lambda _: {"passed": True},
            )
        self.assertEqual(422, context.exception.status_code)
        self.assertIn("does not provide", context.exception.detail)

        with self.assertRaises(SolverLaunchValidationError) as context:
            validate_solver_launch(
                request(capability_bundle="bundle-a"),
                self.profile(),
                validation_only=False,
                capability_audit=lambda _: {
                    "passed": False,
                    "failures": ["fvSolution"],
                },
                suppression_gate=lambda _: {"passed": True},
            )
        self.assertEqual("solver_capability_bundle", context.exception.detail["stage"])

    def test_atomic_bundle_rejects_generic_overrides_and_failed_source_gate(self) -> None:
        burner = SimpleNamespace(name="burner", enabled=True)
        with self.assertRaises(SolverLaunchValidationError) as context:
            validate_solver_launch(
                request(capability_bundle="bundle-a", sources=[burner]),
                self.profile(),
                validation_only=False,
                capability_audit=lambda _: {"passed": True, "failures": []},
                suppression_gate=lambda _: {"passed": True},
            )
        self.assertEqual(["burner"], context.exception.detail["objects"])

        sprinkler = SimpleNamespace(name="spray", enabled=False, activation_mode="scheduled")
        with self.assertRaises(SolverLaunchValidationError) as context:
            validate_solver_launch(
                request(
                    capability_bundle="bundle-a",
                    fire_phase="suppression",
                    suppression=SimpleNamespace(sprinklers=[sprinkler]),
                ),
                self.profile(),
                validation_only=False,
                capability_audit=lambda _: {"passed": True, "failures": []},
                suppression_gate=lambda _: {"passed": False, "reason": "missing evidence"},
            )
        self.assertEqual("source_off_free_burn_gate", context.exception.detail["stage"])

    def test_live_feedback_requires_serial_non_resume_run(self) -> None:
        head = SimpleNamespace(enabled=True, activation_mode="live_temperature")
        for overrides, expected in (
            ({"n_procs": 2}, "serial solver run"),
            ({"resume": True}, "resume is not available"),
        ):
            with self.subTest(overrides=overrides):
                with self.assertRaises(SolverLaunchValidationError) as context:
                    validate_solver_launch(
                        request(
                            suppression=SimpleNamespace(sprinklers=[head]),
                            **overrides,
                        ),
                        self.profile(()),
                        validation_only=False,
                        capability_audit=lambda _: {"passed": True},
                        suppression_gate=lambda _: {"passed": True},
                    )
                self.assertIn(expected, context.exception.detail)

    def test_legacy_short_form_overrides_are_applied_without_validation_logic(self) -> None:
        control = SimpleNamespace(end_time=1.0, write_interval=0.1)
        apply_legacy_control_overrides(
            control,
            request(end_time=2.5, write_interval=0.25),
        )
        self.assertEqual(2.5, control.end_time)
        self.assertEqual(0.25, control.write_interval)


if __name__ == "__main__":
    unittest.main()