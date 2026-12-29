"""Versioned OpenFOAM solver capability profiles exposed by prepFOAM."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Optional
from core.config import settings


V2206_ROOT = Path(settings.prepfoam_openfoam_roots.get("stock-2206") or settings.prepfoam_openfoam_root)
V2206_BASHRC = str(V2206_ROOT / "etc/bashrc")
FM_V2306_ROOT = Path(settings.prepfoam_fm_firefoam_root)
FM_V2306_BASHRC = str(FM_V2306_ROOT / "OpenFOAM-v2306/etc/bashrc")
FM_V2306_FIREFOAM = FM_V2306_ROOT / "FireFOAM-v2306"
FM_V2306_TUTORIAL = FM_V2306_ROOT / "runs/burningBoxesSuppression"

# Historical FM identifier retained by archived audit/receipt code only.
# New solver selection uses the stock catalog default and application lookup.
DEFAULT_FIRE_PROFILE = "fm-firefoam-v2306"
LEGACY_FIRE_PROFILE = "openfoam-firefoam-v2206"
FM_CHARRING_RACK_BUNDLE = "fm-charring-rack"


@dataclass(frozen=True)
class SolverPreset:
    key: str
    application: str
    description: str
    openfoam_version: str
    bashrc: str
    tags: tuple[str, ...] = ()
    capabilities: tuple[str, ...] = ()
    atomic_bundles: tuple[str, ...] = ()
    transient: bool = True
    bootstrap_tutorial_path: Optional[str] = None
    environment_exports: tuple[tuple[str, str], ...] = ()
    default_end_time: float = 1.0
    default_delta_t: float = 0.001
    default_write_interval: float = 0.1
    default_max_co: float = 0.6
    default_max_di: float = 0.25
    default_max_delta_t: float = 0.1
    default_for_fire: bool = False

    def available(self) -> bool:
        if self.key.startswith('fm-'):
            return False
        return Path(self.bashrc).is_file() and (
            self.application != "fireFoam"
            or self.key != DEFAULT_FIRE_PROFILE
            or (FM_V2306_FIREFOAM / "build/bin/fireFoam").is_file()
        )


SOLVERS: list[SolverPreset] = [
    SolverPreset(
        key=DEFAULT_FIRE_PROFILE,
        application="fireFoam",
        description="FM FireFOAM v2306.",
        openfoam_version="v2306",
        bashrc=FM_V2306_BASHRC,
        tags=("combustion", "LES", "radiation", "rack", "suppression"),
        capabilities=(
            "reactingOneDimFF",
            "pyrolysisVelocityCoupled",
            "filmPyrolysisTemperatureCoupledFF",
            "thermoSingleLayer",
            "thermoSurfaceFilm",
            "multiRegion",
        ),
        atomic_bundles=(FM_CHARRING_RACK_BUNDLE,),
        bootstrap_tutorial_path=str(FM_V2306_TUTORIAL),
        environment_exports=(
            ("PATH", f"{FM_V2306_FIREFOAM}/build/bin:$PATH"),
            ("LD_LIBRARY_PATH", f"{FM_V2306_FIREFOAM}/build/lib:$LD_LIBRARY_PATH"),
        ),
        default_end_time=0.05,
        default_delta_t=0.001,
        default_write_interval=0.05,
        default_max_co=0.6,
        default_max_di=0.25,
        default_max_delta_t=0.1,
        default_for_fire=True,
    ),
    SolverPreset(
        key=LEGACY_FIRE_PROFILE,
        application="fireFoam",
        description="Stock OpenFOAM v2206 fireFoam.",
        openfoam_version="v2206",
        bashrc=V2206_BASHRC,
        tags=("combustion", "LES", "radiation", "legacy"),
        capabilities=("reactingOneDim", "thermoSingleLayer", "thermoSurfaceFilm"),
        bootstrap_tutorial_path=(
            str(V2206_ROOT / "tutorials/combustion/fireFoam/LES/smallPoolFire3D")
        ),
        default_end_time=0.05,
        default_delta_t=0.001,
        default_write_interval=0.05,
        default_max_co=0.6,
    ),
    SolverPreset(
        key="buoyantPimpleFoam-v2206",
        application="buoyantPimpleFoam",
        description="Transient buoyant non-reacting compressible flow.",
        openfoam_version="v2206",
        bashrc=V2206_BASHRC,
        tags=("buoyancy", "transient"),
        default_end_time=10.0,
        default_delta_t=0.005,
        default_write_interval=0.5,
        default_max_co=0.8,
    ),
    SolverPreset(
        key="pimpleFoam-v2206",
        application="pimpleFoam",
        description="Transient incompressible flow.",
        openfoam_version="v2206",
        bashrc=V2206_BASHRC,
        tags=("incompressible", "transient"),
        default_end_time=10.0,
        default_delta_t=0.001,
        default_write_interval=0.5,
        default_max_co=1.0,
    ),
    SolverPreset(
        key="simpleFoam-v2206",
        application="simpleFoam",
        description="Steady-state incompressible SIMPLE flow.",
        openfoam_version="v2206",
        bashrc=V2206_BASHRC,
        tags=("incompressible", "steady"),
        transient=False,
        default_end_time=1000.0,
        default_delta_t=1.0,
        default_write_interval=100.0,
        default_max_co=1.0,
    ),
    SolverPreset(
        key="rhoPimpleFoam-v2206",
        application="rhoPimpleFoam",
        description="Transient compressible PIMPLE flow.",
        openfoam_version="v2206",
        bashrc=V2206_BASHRC,
        tags=("compressible", "transient"),
        default_end_time=1.0,
        default_delta_t=0.0005,
        default_write_interval=0.05,
        default_max_co=0.6,
    ),
    SolverPreset(
        key='chtMultiRegionSimpleFoam-v2306', application='chtMultiRegionSimpleFoam',
        description='OpenCFD2306 steady fluid/solid conjugate heat transfer.',
        openfoam_version='v2306', bashrc=str(Path(settings.prepfoam_openfoam_cht_root) / 'etc/bashrc') if settings.prepfoam_openfoam_cht_root else '',
        tags=('thermal', 'multi-region', 'steady'), capabilities=('multiRegion', 'heatConduction'),
        transient=False, default_end_time=1000, default_delta_t=1, default_write_interval=1000,
    ),
]


def get_solver(key_or_application: str, profile: str | None = None) -> Optional[SolverPreset]:
    if profile:
        return next((item for item in SOLVERS if item.key == profile), None)
    exact = next((item for item in SOLVERS if item.key == key_or_application), None)
    if exact:
        return exact
    matches = [item for item in SOLVERS if item.application == key_or_application and not item.key.startswith('fm-')]
    if len(matches) == 1:
        return matches[0]
    return next((item for item in matches if item.default_for_fire), matches[0] if matches else None)


def legacy_solver(application: str) -> Optional[SolverPreset]:
    if application == "fireFoam":
        return get_solver(LEGACY_FIRE_PROFILE)
    return get_solver(application)


def shell_prefix(profile: SolverPreset) -> str:
    exports = " ".join(
        f'export {name}="{value}";' for name, value in profile.environment_exports
    )
    return f"unset DESTDIR; source '{profile.bashrc}' >/dev/null 2>&1; {exports}".strip()
