# Geometry Studio adapters

Geometry Studio exposes one build123d authoring worker and a small
capability contract for optional import/export runtimes. The browser never
renders kernel output itself: YACV consumes the revision-scoped GLB artifact.
A missing optional package cannot be selected accidentally.

| Adapter | Role | Runtime requirement |
| --- | --- | --- |
| `build123d` | Sole parametric authoring path for primitives, booleans and spur gears | `build123d` in the configured worker Python; enabled on the current host |
| `cadquery` | CadQuery-compatible parametric path | CadQuery plus a matching `OCP` wheel in the worker Python; source adapter is present but disabled on the current host |
| `usd-brep` | NVIDIA USD/BRep interoperability and higher-fidelity kernels | NVIDIA `usd_brep` runtime with matching glibc and plugin libraries; capability-gated |
| `occ` | Legacy gmsh/OpenCASCADE compatibility path | gmsh in the configured visualization Python |

The current host uses `data/.venv-v06/bin/python` for build123d and the OCC
fallback. The adapter paths can be changed independently with
`PREPFOAM_BUILD123D_PYTHON`, `PREPFOAM_CADQUERY_PYTHON` and
`PREPFOAM_USD_BREP_PYTHON`. Keep CadQuery and build123d in environments with
compatible OpenCascade bindings; installing an arbitrary `OCP` version into a
shared environment can make one adapter unloadable.

The Gear operation is an MVP spur profile generated from teeth, module, pressure
angle, face width and bore radius. It is intended for parametric CFD drafts and
OpenFOAM semantic mapping; production involute/tooth-profile manufacturing
geometry should be supplied through a dedicated CAD adapter later.
