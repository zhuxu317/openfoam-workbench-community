# Seven launch teaching Cases (development workspace)

The gallery has seven registered lessons. Opening a card shows the learning goal, a sample AI request, **Geometry source**, **Mesh method**, solver, editability and validation scope. `OpenSCAD` describes geometry provenance; `blockMesh`, `snappyHexMesh`, `topoSet` and `createPatch` describe different mesh/boundary steps. They are not competing solver choices.

| Lesson | Source | Solver/runtime | Geometry source | Mesh method | Bounded evidence |
| --- | --- | --- | --- | --- | --- |
| Lid-driven cavity | OpenFOAM v2206 `tutorials/incompressible/icoFoam/cavity/cavity` | `icoFoam`, v2206 | Native blockMesh dictionary | `blockMesh` | 400 cells, strict checkMesh OK, 2 steps to 0.02 s |
| Function inlet | Existing `channel_qa_ramp_parabolic_20260930` | `pimpleFoam`, v2206 | Structured rectangular domain | `blockMesh` | Existing bounded run to 0.04 s; boundary-data check, not general validation |
| Cylinder crossflow | OpenFOAM v2206 `tutorials/incompressible/nonNewtonianIcoFoam/offsetCylinder` mesh and U/p, plus saved channel Newtonian settings | `pimpleFoam`, v2206 | Curved native blockMesh arcs | `blockMesh` | 1,800 cells, strict checkMesh OK, 2 steps to 0.02 s and force output; no shedding claim |
| Backward-facing step | OpenFOAM v2206 `tutorials/incompressible/simpleFoam/backwardFacingStep2D` | `simpleFoam`, v2206 | Native blockMesh dictionary | `blockMesh` | 20,540 cells, ordinary checkMesh OK, 3 SIMPLE iterations; strict check flags 65 low-determinant cells; not converged |
| Differentially heated cavity | OpenFOAM v2206 `tutorials/heatTransfer/buoyantSimpleFoam/buoyantCavity` | `buoyantSimpleFoam`, v2206 | Native blockMesh dictionary | `blockMesh` | 2,304 cells, ordinary checkMesh OK, 3 SIMPLE iterations; strict check flags 40 low-determinant cells; not converged |
| Pool fire 2D practice | Existing `pool_fire_roof_practice`, derived from installed v2206 `smallPoolFire2D` | `fireFoam`, v2206 | Native blockMesh dictionary | `blockMesh` + `topoSet` + `createPatch` | Existing practice mesh; no new solver run in this gallery task |
| FM Fire rack | Existing `Ren2017_2x6x3_FMFire_20260926` | `fireFoam`, FM FireFOAM v2306 | Saved OpenSCAD box envelopes and native region inputs | `blockMesh` + `snappyHexMesh` + region extrusion | Existing 10-step short startup only; not fire/suppression qualification |

The four new directories are `data/cases/teaching_{lid_driven_cavity,cylinder_crossflow,backward_facing_step,heated_cavity}_v2206`. Their native inputs came from the installed OpenFOAM v2206 package above. Its `COPYING` states **GPL-3.0-or-later**; the complete text is copied into each new Case's `LICENSES/OpenFOAM-v2206-COPYING`. Original dictionary headers are retained. `.prepfoam/tutorial-source.json` and the Case README describe each adaptation. The cylinder uses the official curved mesh and boundary layout but a bounded Newtonian pimpleFoam setup: U=0.01 m/s, nu=0.001 m2/s, D=2 m, Re=20. The step retains the official block topology and patch layout but relaxes its extreme grading; the heated cavity is reduced to 12x48x4 cells. These are teaching startups, not verified research solutions.

The gallery's `pool_fire_roof_practice_dev` duplicate and built-in pitzDaily card are hidden only; their Case files remain. Existing function, pool and FM source revisions were checked before/after registration and copying and did not change. Gallery covers come from saved box/inlet definitions or actual `polyMesh` at time zero; they are **not** synthetic CFD result fields. Source results are excluded from a copy. Meshes are copied as *unverified*; Case identity and runtime validation are new. The new tutorial copies also carry their scoped `LICENSES` and README. Native export includes those companions when present.

## Seven-card browser acceptance

On the isolated development UI at port 5177, the browser opened every card, checked its nonempty learning goal, AI example, geometry source, mesh method and validation scope against the gallery response, then created seven independent copies through the same dialog used by a reader. Each copy loaded with a new Case ID and no inherited results; each source revision was unchanged immediately after its copy. QA copies are named `launchui_1_20260930_final` through `launchui_7_20260930_final` in the table order above. They are test artifacts, not new gallery entries or validated simulations. The opt-in browser test is `frontend/tests/launch-examples-live.spec.js`; the seven-copy test passed in 1.1 minutes. The separate non-mutating detail/cover test checks refresh persistence.

## Strict mesh-quality findings

Both affected meshes pass ordinary `checkMesh` and advance three solver iterations, but **do not pass** `checkMesh -allGeometry -allTopology`. The sole failed criterion in each strict log is the cell determinant threshold `< 0.001`:

| Case | Under-threshold cells | Minimum determinant | Other measured indicators | Evidence |
| --- | ---: | ---: | --- | --- |
| Backward-facing step | 65 / 20,540 | 7.97169e-05 | Max aspect ratio 125; max non-orthogonality 3.05701; max skewness 0.125515, all reported OK | `data/cases/teaching_backward_facing_step_v2206/.prepfoam/launch-checks/strictCheckMesh.log` |
| Differentially heated cavity | 40 / 2,304 | 0.000430555 | Max aspect ratio 20.5263; non-orthogonality 0; max skewness 3.42234e-14, all reported OK | `data/cases/teaching_heated_cavity_v2206/.prepfoam/launch-checks/strictCheckMesh.log` |

The logs identify the failing cells as `underdeterminedCells`; they do not alone establish the local geometric cause. The step retains multi-block grading and the heated cavity is an anisotropic 12x48x4 grid. These are investigation leads, not a proven diagnosis. Inspect those sets spatially, revise grading/resolution without changing the physical domain, and rerun strict checks and solution-sensitivity/convergence tests before using either Case for quantitative teaching claims. OpenFOAM returns process exit code 0 even when these strict logs say `Failed 1 mesh checks`; the validator parses the result text.

## Reproduce locally

Use a Linux environment with OpenFOAM v2206 and the project's Python environment. Set `OPENFOAM_V2206_ROOT` when the installed root differs from the developer machine. These scripts create only the four named new Cases and update the local gallery registry; they do not touch existing FM, pool or function Cases.

```bash
PYTHONDONTWRITEBYTECODE=1 data/.venv-v06/bin/python scripts/seed_launch_teaching_cases.py
PYTHONDONTWRITEBYTECODE=1 data/.venv-v06/bin/python scripts/validate_launch_teaching_cases.py
PYTHONDONTWRITEBYTECODE=1 data/.venv-v06/bin/python scripts/register_launch_teaching_cases.py
PYTHONDONTWRITEBYTECODE=1 data/.venv-v06/bin/python scripts/render_example_case_cover.py --case data/cases/teaching_lid_driven_cavity_v2206 --kind mesh_geometry
```

Run the cover command for the other new Cases and pool practice; use `--view-plane yz` for heated cavity and `--focus-patch lowerWallStartup` for the step. The current development registry and cover assets live under `data/.prepfoam-cache/gallery/`. Validation logs and reports live under each new Case's `.prepfoam/launch-checks/`. The bounded validator uses one rank, a 120 s maximum per Case, and only 2-3 solver steps. `checkMesh -allGeometry -allTopology` can exit zero while reporting failed checks; inspect `strict_mesh_ok` in `report.json`, not only process status.

## Workbench setting-flow gaps exposed

1. `icoFoam` and `buoyantSimpleFoam` are runnable native inputs, not simplified GUI adapters. The step and curved cylinder topology also cannot be represented by the current rectangular box editor. Their card details say so; use native files/code-server, not a fabricated GUI capability.
2. An existing mesh copied from an example is unverified in the new Case. Check Case must distinguish copied mesh, saved inputs and fresh quality evidence before any later run.
3. The gallery registry and covers are currently local development data; a clean public install will need a reviewed seed-data/package policy for the three existing sources and their associated assets. Do not imply these user Cases ship in Git.
4. A short solver startup does not validate cavity circulation, cylinder shedding, step reattachment, buoyancy steady state, pool fire or FM suppression. The two strict mesh determinant findings should be revisited before using those meshes beyond teaching.
5. The seven-copy browser path works, but launch seeds and registry assets remain local development data. Before a public release, define a packaged, license-reviewed seed set and add a read-only source-to-copy validation check that does not rely on local user Cases.

The existing step gallery copy remains a native teaching Case. Phase 1 adds a separate **Create step example** settings-only path with editable canonical SST Properties and reviewed generation; existing gallery Cases are not rewritten. See [the supported steady step contract](RANS_BACKWARD_STEP.md). Its coarse 2544-cell strict mesh fixture addresses the documented determinant gap for that fixture only, without certifying the older 20540-cell reference mesh.
