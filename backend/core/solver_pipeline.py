"""Typed input boundary for the background OpenFOAM solver pipeline.

The API request model is intentionally kept at the HTTP boundary.  This
snapshot gives the worker thread one named, stable configuration object instead
of a long positional argument list, while preserving the existing execution
order and model instances.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal


@dataclass(frozen=True)
class SolverPipelineConfig:
    """Inputs captured when a solver job is scheduled.

    The values are copied from the validated API request before the worker
    thread starts.  Lists are copied into tuples and patch types into a new
    dict so later request/UI mutations cannot alter an in-flight job.
    """

    cd: Any
    physical_model: Any | None
    bc_overrides: tuple[Any, ...]
    patch_types: dict[str, str]
    bootstrap: bool
    initial: Any | None
    suppression: Any | None
    sources: tuple[Any, ...]
    n_procs: int
    resume: bool
    validation_only: bool
    solver_profile: str | None
    capability_bundle: str | None
    fire_phase: str | None
    normalized_context: dict | None

    @classmethod
    def from_request(
        cls,
        request: Any,
        *,
        control_dict: Any,
        validation_only: bool,
        solver_profile: str | None,
    ) -> "SolverPipelineConfig":
        """Capture the validated request for a background worker.

        ``request`` remains an API-layer object; the pipeline only receives
        this snapshot.  ``getattr`` keeps this adapter tolerant of small
        request-shape extensions while preserving current defaults.
        """

        return cls(
            cd=control_dict,
            physical_model=getattr(request, "physical_model", None),
            bc_overrides=tuple(getattr(request, "bc_overrides", ()) or ()),
            patch_types=dict(getattr(request, "patch_types", {}) or {}),
            bootstrap=bool(getattr(request, "bootstrap_template", True)),
            initial=getattr(request, "initial", None),
            suppression=getattr(request, "suppression", None),
            sources=tuple(getattr(request, "sources", ()) or ()),
            n_procs=int(getattr(request, "n_procs", 1)),
            resume=bool(getattr(request, "resume", False)),
            validation_only=bool(validation_only),
            solver_profile=solver_profile,
            capability_bundle=getattr(request, "capability_bundle", None),
            fire_phase=getattr(request, "fire_phase", None),
            normalized_context=getattr(request, "normalized_context", None),
        )

@dataclass(frozen=True)
class SolverPipelineContext:
    """Normalized runtime context used by the worker's execution stages."""

    solver: Any
    atomic_fm_bundle: bool
    patch_types: dict[str, str]
    suppression: Any | None
    sources: tuple[Any, ...]
    active_sprinklers: bool
    profile_metadata: dict[str, Any]


def build_solver_pipeline_context(
    config: SolverPipelineConfig,
    solver: Any,
    *,
    atomic_bundle: str,
) -> SolverPipelineContext:
    """Normalize bundle-specific inputs once before any Case mutation.

    An atomic native bundle owns its validated patch/source dictionaries, so
    generic overrides are removed from the worker context.  This is the same
    policy the pipeline previously applied inline, expressed as a named
    boundary that can be tested without starting OpenFOAM.
    """

    atomic_fm_bundle = config.capability_bundle == atomic_bundle
    patch_types = {} if atomic_fm_bundle else dict(config.patch_types)
    suppression = None if atomic_fm_bundle else config.suppression
    sources = () if atomic_fm_bundle else tuple(config.sources)
    active_sprinklers = bool(
        suppression
        and suppression.enabled
        and any(head.enabled for head in suppression.sprinklers)
    )
    profile_metadata = {
        "schema_version": 2,
        "profile": solver.key,
        "application": solver.application,
        "openfoam_version": solver.openfoam_version,
        "capability_bundle": config.capability_bundle,
        "fire_phase": config.fire_phase,
        "capabilities": list(solver.capabilities),
        "normalized_context": config.normalized_context,
    }
    return SolverPipelineContext(
        solver=solver,
        atomic_fm_bundle=atomic_fm_bundle,
        patch_types=patch_types,
        suppression=suppression,
        sources=sources,
        active_sprinklers=active_sprinklers,
        profile_metadata=profile_metadata,
    )


@dataclass(frozen=True)
class SolverJobMetadata:
    """Stable job/log labels captured before a solver worker starts."""

    log_name: str
    kind: str


def solver_job_metadata(validation_only: bool) -> SolverJobMetadata:
    """Select the public job labels for run versus prepare/validate."""
    if validation_only:
        return SolverJobMetadata(
            log_name="log.prepareValidate.txt",
            kind="prepare_validate",
        )
    return SolverJobMetadata(
        log_name="log.solver.txt",
        kind="solver",
    )



SolverExecutionMode = Literal['validation', 'live_feedback', 'parallel', 'serial']


@dataclass(frozen=True)
class SolverExecutionPlan:
    """Selected top-level execution branch for a captured solver job."""

    mode: SolverExecutionMode
    n_procs: int
    resume: bool

def solver_invocation(
    application: str,
    mode: SolverExecutionMode,
    *,
    n_procs: int = 1,
) -> str:
    """Build the stable OpenFOAM process invocation for a selected run mode."""
    if mode == "validation":
        return f"{application} -noFunctionObjects -case ."
    if mode == "parallel":
        return f"mpirun -np {n_procs} {application} -parallel -case ."
    if mode == "serial":
        return f"{application} -case ."
    raise ValueError(f"Solver invocation is not defined for mode {mode!r}")

def parallel_decomposition_invocations(
    *,
    n_procs: int,
    resume: bool,
    existing_processor_count: int,
    solid_regions: tuple[str, ...] | list[str],
) -> tuple[str, ...]:
    """Plan decomposition commands without inspecting or mutating a Case."""
    if resume and existing_processor_count:
        return ()
    latest_option = " -latestTime" if resume else ""
    commands = [f"decomposePar -force{latest_option}"]
    if solid_regions:
        commands.append(f"decomposePar -fields{latest_option}")
    commands.extend(
        f"decomposePar -region {region}{latest_option}"
        for region in solid_regions
    )
    return tuple(commands)


def parallel_reconstruction_invocations(
    solid_regions: tuple[str, ...] | list[str],
) -> tuple[str, ...]:
    """Plan reconstructed primary and solid-region result commands."""
    return (
        "reconstructPar -newTimes",
        *(f"reconstructPar -region {region}" for region in solid_regions),
    )



def validation_control_entries(
    *,
    start_time: str,
    end_time: str,
    delta_t: str,
) -> tuple[tuple[str, str], ...]:
    """Return the temporary controlDict entries for one-step validation."""
    return (
        ("startFrom", "startTime"),
        ("startTime", start_time),
        ("stopAt", "endTime"),
        ("endTime", end_time),
        ("deltaT", delta_t),
        ("writeControl", "timeStep"),
        ("writeInterval", "1000000"),
        ("adjustTimeStep", "no"),
    )



def build_solver_execution_plan(
    config: SolverPipelineConfig,
    *,
    suppression: Any | None = None,
) -> SolverExecutionPlan:
    """Classify execution without inspecting or mutating a Case directory."""

    if config.validation_only:
        mode: SolverExecutionMode = 'validation'
    else:
        suppression_config = suppression if suppression is not None else config.suppression
        live_feedback = bool(
            suppression_config
            and any(
                head.enabled and head.activation_mode == 'live_temperature'
                for head in suppression_config.sprinklers
            )
        )
        if live_feedback:
            mode = 'live_feedback'
        elif config.n_procs > 1:
            mode = 'parallel'
        else:
            mode = 'serial'
    return SolverExecutionPlan(mode=mode, n_procs=config.n_procs, resume=config.resume)
