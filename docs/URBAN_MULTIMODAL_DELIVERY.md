# Urban Multimodal Demo and Co-Pilot References

Delivery checkpoint: 2026-09-08. Geometry/mesh demonstration only; no CFD solve.
Existing demo directories, source inputs and running jobs were preserved. No
commit, push, dependency installation or Templates/OpenFOAM edit was performed.

## Open the Demo

Load `showcase_urban_heatwave_campus_multimodal_v2` from Example Cases or Load Case.
The gallery title explicitly marks illustrative heights. Under Geometry,
Parameters, expand **Dimension evidence** and filter by name, OSM ID or status.
Expand a record to see its source and conversion/estimation assumptions.

For mesh inspection, hide Atmosphere_Open and Ceiling. To inspect buildings
alone, leave CampusBuildings visible and hide the four Ground_* patches. Disable
Patch names and Boundary face edges for a clear surface silhouette; re-enable
edges and zoom into a building for local discretization. These are display
controls, not physical modifications. Dense full-campus edge views remain busy;
automatic label collision avoidance is a follow-up enhancement.

## Inputs and Claims

Input pack: `database/Demo/urban-heatwave-campus/interpretation/height-review-v2/`.
Its README records reference roles and license boundaries. `height-policy.json`
contains explicit assumptions; `building-height-inventory.json` binds all records
to the SHA-256 of `gis/buildings.geojson`. The builder checks identity, footprint,
positive included heights and provenance before accepting the inventory.

| Evidence status | Records | Interpretation |
| --- | ---: | --- |
| OSM levels derived | 102 | Reported levels times explicitly assumed storey height |
| OSM reported height | 1 | Source tag, not independently surveyed |
| Official levels derived | 1 | Library four floors times assumed 3 m/storey |
| Illustrative estimate | 76 | User-approved nearest observed-neighbor estimate |
| Unresolved/excluded | 15 | Not modelled; not silently replaced with zero |

180 building solids are included. No random skyline heights were introduced.
Estimates use up to five observed donors, record donor evidence, and never
become donors themselves. The official library record is OSM way 506437297;
12 m is a conversion, not an official height measurement. Roof-only objects,
ruins and the elevated water tower are not fabricated as ground extrusions.
Review plan and 3-D evidence drawings are in `review-views/`; the review 3-D
diagram explicitly exaggerates heights 8x, while actual CAD and Workbench use 1:1.

Sources include the pinned OSM extract, university campus map/library material,
and the paper's visual context. Their roles are not interchangeable: image
appearance does not establish surveyed dimensions. OSM-derived material requires
OpenStreetMap/ODbL attribution. Third-party paper/aerial artwork is not granted
promotional redistribution rights by this work. No restricted LiDAR was acquired.

## Reproduce Safely

Use the existing backend and visualization environments documented in AGENTS.md.
The commands below create NEW outputs; choose unused inventory/case names.

```sh
python scripts/build_urban_height_inputs.py \
  --source database/Demo/urban-heatwave-campus/gis/buildings.geojson \
  --policy database/Demo/urban-heatwave-campus/interpretation/height-review-v2/height-policy.json \
  --output /tmp/urban-height-inventory-reproduction.json

"$PREPFOAM_VIZ_PYTHON" scripts/build_showcase_demos.py \
  --demo urban-heatwave-campus --case-suffix _reproduction_v1 \
  --urban-height-inventory /tmp/urban-height-inventory-reproduction.json --refined
```

The inventory path requires a new suffixed urban Case and rejects replacement.
FreeCAD builds the compound; OpenSCAD supplies a display-only raised rim, avoiding
the former coplanar slab. Existing compound/STL geometry is reused by snappy.
The delivered Case retains original auxiliary geometry and metadata backups under
`.prepfoam/geometry/guide-rim-update/` and `height-evidence-update/`.

## Actual Validation

| Check | Evidence/result |
| --- | --- |
| Source binding | Pinned GIS hash, copied inventory and UI records match |
| CAD | 180 closed valid solids; compound validity and recompute passed |
| Mesh size | 431,419 cells, one meshing process, no solver |
| Ordinary checkMesh | Mesh OK in `log.checkMesh.basic` |
| Strict full check | FAILED 3 checks in `log.checkMesh` |
| Concave cells | 18,451 |
| Low-quality face tets | 3 |
| Small-determinant cells | 5 |
| Nonorthogonality | Max 64.9959 degrees; average 13.6822 |
| Skewness | Max 3.9894 |
| Patch coverage | Seven nonempty patches; CampusBuildings 46,922 faces |
| Real browser | Geometry, evidence filtering, mesh rendering/isolation passed |

`DEMO_BUILD_REPORT.json` preserves mesh settings, timings and diagnostics.
checkMesh returned exit code zero despite failed strict checks: the log content
is authoritative. VTK slicing additionally warned of non-manifold triangulation;
slice output is not a mesh-quality certificate. Preview cache version 10 no
longer treats shallow multi-layer meshes as 2-D purely by aspect ratio.

The buildings remain one CAD compound and one physical mesh patch, not individually
pickable buildings. The site uses a local approximate projection and flat terrain.
Roofs, facade detail, material/radiation/heat sources, meteorology and validated
thermal boundary conditions are not supplied. Thin/small buildings may be poorly
resolved. Do not claim survey accuracy, solver readiness or validated heatwave results.

## Co-Pilot References

See [Supplemental Co-Pilot References](COPILOT_REFERENCES.md) for limits, privacy,
storage and test commands. Ordinary chat, check, plan, continuation and recovery
accept case-scoped reference IDs. PNG/JPEG/WebP/PDF conversion is bounded and
isolated from the lightweight backend interpreter. Originals are append-only;
failed batches roll back. Files, hashes, IDs and paths are checked before use.

Only providers declaring image support are accepted for image turns. Current
verified route is Codex CLI with attached normalized images, not the persistent
text bridge. Unsupported providers return a structured error, never silent text-only
fallback. Upload itself does not call a model. Sending a reference-bearing message
does. Documents remain untrusted evidence; model interpretation can be wrong.

Real browser upload/reload/isolation/invalid-PDF tests and actual upload-convert-
Codex image-response tests passed. A tiny 2x2 preliminary image was misinterpreted;
the 512x512 test passed again at final audit. This proves transport, not reliable
engineering inference. Native OS/VS Code clipboard forwarding was not tested.
Process/resource isolation is not a hardened multi-tenant container sandbox;
deployment quotas, tenant authorization and parser patching remain operational work.

## Verification Commands and Results

```sh
PYTHONDONTWRITEBYTECODE=1 PREPFOAM_REFERENCE_PYTHON="$PREPFOAM_VIZ_PYTHON" \
  micromamba run -n visioncfd python -m unittest \
  tests.test_copilot_references tests.test_copilot_reference_worker tests.test_urban_height_inputs -v
# 22 tests: 21 passed, one explicit live-model skip

PYTHONDONTWRITEBYTECODE=1 PREPFOAM_RUN_REFERENCE_MODEL_TEST=1 \
  micromamba run -n visioncfd python -m unittest tests.test_copilot_references.ReferenceLiveModelTests -v
# 1 passed, real model quota used with synthetic nonprivate image

PYTHONDONTWRITEBYTECODE=1 "$PREPFOAM_VIZ_PYTHON" -m unittest \
  tests.test_urban_height_inputs tests.test_showcase_builder tests.test_preview_catalog -v
# 17 passed

micromamba run -n visioncfd python scripts/export_action_catalog.py --check
cd frontend
npm run test:unit
npm run typecheck
npx playwright test tests/copilot-references.spec.js tests/freeform-real-examples.spec.js
PREPFOAM_RUN_REFERENCE_UPLOAD_TEST=1 npx playwright test tests/copilot-references-live.spec.js
npx playwright test tests/refined-showcases.spec.js --grep multimodal_v2
```

113 frontend unit tests and typecheck passed. Browser suites require the existing
servers and their normal authentication; do not copy credentials into commands
or reports. The live upload suite retains fresh reference-only test directories
for inspection and never invokes a model. Existing Starlette/httpx and PyVista
deprecation warnings were not changed. Full repository discovery was not rerun
as part of this focused Goal; no global regression-free claim is made.

The public preview includes the [campus starter](../examples/tutorial-projects/urban-heatwave-campus/case/README.md) and original schematic covers. Historical showcase screenshots and result directories are omitted.
