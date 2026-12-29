from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable


@dataclass
class SolverLaunchValidationError(Exception):
    status_code: int
    detail: Any


def validate_solver_launch(
    request: Any,
    profile: Any,
    *,
    validation_only: bool,
    capability_audit: Callable[[str], dict],
    suppression_gate: Callable[[Any], dict],
) -> None:
    bundle = request.capability_bundle
    if bundle:
        if bundle not in profile.atomic_bundles:
            raise SolverLaunchValidationError(
                422,
                f'solver profile {profile.key} does not provide {bundle}',
            )
        bundle_audit = capability_audit(bundle)
        if not bundle_audit['passed']:
            raise SolverLaunchValidationError(422, {
                'stage': 'solver_capability_bundle',
                'reason': 'FM v2306 rack bundle is incomplete; no Case files were changed',
                'profile': profile.key,
                'bundle': bundle,
                'failures': bundle_audit['failures'],
                'audit': bundle_audit,
            })
        active_native_overrides = [
            source.name for source in request.sources if source.enabled
        ]
        active_native_overrides.extend(
            head.name
            for head in (request.suppression.sprinklers if request.suppression else [])
            if head.enabled
        )
        if active_native_overrides:
            raise SolverLaunchValidationError(422, {
                'stage': 'solver_capability_bundle',
                'reason': (
                    'The FM v2306 atomic bundle currently preserves its native validated '
                    'burner/spray dictionaries; generic prepFOAM source overrides are not '
                    'yet an atomic FM rewrite'
                ),
                'objects': active_native_overrides,
            })
        if request.fire_phase == 'suppression':
            gate = suppression_gate(request.case_path)
            if not gate['passed']:
                raise SolverLaunchValidationError(422, {
                    'stage': 'source_off_free_burn_gate',
                    'reason': (
                        'Suppression is blocked until a matched source-off free-burn '
                        'Case passes user-declared HRR retention criteria'
                    ),
                    'gate': gate,
                })

    live_feedback = bool(
        request.suppression
        and any(
            head.enabled and head.activation_mode == 'live_temperature'
            for head in request.suppression.sprinklers
        )
    )
    if live_feedback and not validation_only and request.n_procs != 1:
        raise SolverLaunchValidationError(
            422,
            'Live sprinkler temperature feedback currently requires a serial solver run.',
        )
    if live_feedback and not validation_only and request.resume:
        raise SolverLaunchValidationError(
            422,
            'Live sprinkler temperature feedback resume is not available yet; '
            'start the controlled run from its configured start time.',
        )


def apply_legacy_control_overrides(control: Any, request: Any) -> None:
    if request.end_time is not None:
        control.end_time = request.end_time
    if request.write_interval is not None:
        control.write_interval = request.write_interval