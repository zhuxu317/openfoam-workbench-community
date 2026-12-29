# Geometry Studio

Geometry Studio is a build123d-first, revision based geometry workspace. It
owns the parametric document, operation history, validation and OpenFOAM
semantic patch map. YACV displays each draft through a revision-scoped GLB.
Workbench only opens a session, imports a confirmed revision, and marks the
existing mesh stale when the active geometry hash changes. It never writes
constant/polyMesh directly.

## YACV-first viewer

The frontend uses Yet Another CAD Viewer (YACV) for every geometry draft
instead of maintaining a second custom Three.js viewport. YACV receives the
current build123d revision as a same-origin model.glb artifact and owns camera,
model tree, clipping, measurement and topology inspection. The YACV canvas is the
primary Geometry Studio body. Workbench links are an optional overlay for
parametric dimensions, OpenFOAM patch mapping, validation and revision actions;
they do not replace YACV's model tree or camera controls. The release vendors a
version-pinned YACV static build under frontend/public/yacv; set
VITE_YACV_VIEWER_URL only when an internal deployment should replace it. The retired
frontend/src/components/GeometryStudioViewport.vue is removed. The viewer assets
include the upstream YACV license file.

build123d is the only enabled geometry authoring source. The parametric
document, operation graph, OpenFOAM patch map and revision manifest stay in
Geometry Studio; YACV is replaceable presentation infrastructure.

## Workbench and Codex tabs

Open a Case in Workbench and click **Geometry Studio** in the header or file
menu. The modal shows the active adapter and session. **Tab** opens a separate
browser tab with `geometry-studio=1`, `case_path` and `case_id` query values.
The Codex Workbench plugin exposes the same operation as
`workbench_open_geometry_studio`; the Codex host controls opening the returned
browser URL.

The standalone tab can start a session without loading a Workbench Case into
the main page. It opens the active Geometry Studio revision when the Case has
one. An old OpenFOAM Case with no Geometry Studio revision starts with an empty
draft; load an example or create a primitive before committing a revision.

## Native adapter status

The adapter contract is in `backend/core/geometry_studio.py`; the isolated
worker is `scripts/geometry_studio_worker.py`. The fallback `occ` adapter uses
gmsh/OpenCASCADE from the configured `viz311` Python and currently provides
the demonstrable MVP path: box, cylinder, sphere, transforms, booleans,
tessellated preview, validation, BRep/USD mesh artifact, STL and patch-map.

The official NVIDIA adapter is capability detected and remains disabled when
`usd_brep` is unavailable. NVIDIA's official source is cloned separately at
`data/usd-brep-runtime` for local installation work. Its documented build is:

```sh
cd data/usd-brep-runtime
./prebuild.sh
./repo.sh build
uv run --locked --group gui python tools/scripts/smlib_gui_smoke.py
```

On the current host, `./prebuild.sh` cannot load the bundled Packman Python
because it requires glibc 2.32–2.35 while the host provides glibc 2.28. No
system glibc was changed. A clean glibc 2.35 Docker runtime completed
`./prebuild.sh && ./repo.sh build -j6`. Native `_omni_solid` and `usd_brep`
boolean/tessellation/USD export passed, and the official GUI smoke passed with
2 objects, 746 points and 5 actors. The current host 8017 backend still uses
the occ fallback because host Python cannot load those glibc 2.35 binaries.
Run the backend/worker in the same glibc 2.35 runtime and set
`PREPFOAM_USD_BREP_PYTHON` to its Python 3.12 interpreter, with
`PYTHONPATH`, `LD_LIBRARY_PATH` and `OMNISOLID_PLUGIN_PATH` pointing at the
release tree. Do not edit `.env` for this task.

## Parametric kernel adapters

The adapter matrix and environment setup are documented in docs/GEOMETRY_ADAPTERS.md. The current live path uses build123d as the authoring path; occ remains a compatibility fallback for legacy cases, and leaves CadQuery/USD BRep disabled until their matching runtimes are installed.

## Examples and revision flow

Recipes are in `examples/geometry-studio/`:

- `cylinder-wind-tunnel`: box minus cylinder with external-flow patches;
- `t-junction-manifold`: three cylinders fused into a manifold;
- `heat-sink-fin-block`: a base and repeated fins.

Use **Load example → Validate → Export → Commit → Import**. Commit creates an
immutable `geometry/revisions/rXXXXXX` manifest and export directory. Import
updates `geometry/active.json` and the Workbench workflow patch, including
`mesh_stale=true`. Validation failures block commit. Advanced NURBS authoring,
exact USD BRep export and full native SMLib GUI editing depend on the official
adapter and remain capability gated.
