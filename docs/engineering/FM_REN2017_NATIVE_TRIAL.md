# Ren2017 2x6x3 FM v2306 native trial

This is a bounded engineering trial, not a reconstruction of the published
suppression result. The saved Case has 36 visual carton envelopes and 36
visual pallet envelopes. Promoting those envelopes to gas obstacles and 1D
reactive surfaces is an explicit approximation; the pallet slats, carton
liner and measured sprinkler layout are not resolved. There is no liquid
film in this trial. A bounded pilot-on startup has now been run; no
full-duration fire or sprinkler suppression result is claimed.

## Identity and protection

- Formal Case: `data/cases/Ren2017_2x6x3_FMFire_20260926` (Case ID
  `fdbac6c9-6b23-4ad1-8e2b-975632e31a68`). The 339,627-cell gas mesh,
  1D cardboard/wood regions, native inputs and bounded result now live here.
  The input revision after formatting the native dictionaries was
  `b5eee5de03592072cde27aaf1a56aa492e83e3d4c6d8e2381e4189d492eb1c4a`;
  the four-cell/293.15 K update is currently at revision
  `0f929d0a8e6df6b9ef936d86fd2d2b62f6460421ffd6f4844fbcf608d2f68bbb`.
- Input backup: `data/case_backups/Ren2017_2x6x3_FMFire_20260926-pre-native-3efc8c56.tar.gz`;
  SHA-256 `366ec3a3f69039bba29703e17200d8553c6eee5a5c63120c99d07e5abf404caa`.
- Isolated Case copy `data/cases/Ren2017_2x6x3_FMFire_MeshGroup_20260926`
  contains an earlier grouped mesh. Disposable trials under
  `/tmp/ofw-fm-level0`, `/tmp/ofw-fm-level2`, and
  `/tmp/ofw-fm-physics-smoke-hotpilot-20260926` test mesh and physics variants.
  These temporary paths are evidence locations on this machine, not inputs or
  portable configuration defaults.

## Three distinct states

| Layer | Observed state |
| --- | --- |
| Saved configuration | 72 box envelopes, two material intents, four C2H4 pilot intents, 15 RTI sprinkler intents, seven monitor intents; no film. C2H4 is the user-approved single-fuel surrogate, not the original CH4 pilot specification. |
| Native mesh | Formal Case has 339,627 gas cells plus cardboard/wood 1D regions. Published input and mesh hashes are in `.prepfoam/fm-mesh-published.json`. Strict gas check passed; 1D solids passed positive-volume and mapped-interface checks, not the generic strict 3D determinant test. |
| Native physics | Gas/solid fields, two solid material decks, single-fuel C2H4 chemistry, 15 RTI injectors, no film, and four supported monitors are in the formal Case. Four 1-second pilot **cell sources** with fuel mass and hot-inlet sensible enthalpy are in `system/fvOptions`. They are not four surface inlet patches. |
| Computation | Formal Case completed ten steps to 0.0001 s with the pilot sources active. This proves initialization and early-time source/combustion response only, not one-second cutoff, flame establishment, RTI activation, or suppression. |

The Mac UI later rendered the formal 339,627-cell mesh. Mac acceptance of the
new pilot-on solver result has not yet been performed.

## Mesh and coupling evidence

The preparation code is `backend/core/fm_box_mesh.py` and the explicit trial
CLI is `scripts/prepare_fm_box_mesh.py`. It requires
`--promote-visual-as-trial-envelope`; it never marks physics ready. The mesh
audit is `scripts/audit_fm_interfaces.py`. Its optional `--check-mesh` runs
ordinary `checkMesh` for positive solid cell volumes; `--source-boundary`
checks every original body patch before `createPatch` combines them.

| Trial | Gas cells | Strict gas geometry/topology result | Interpretation |
| --- | ---: | --- | --- |
| 0.20 m, surface level 1, no snap | 181,926 | 2,660 concave cells | Real gas mesh quality problem; ordinary `checkMesh` alone is insufficient. |
| 0.20 m, surface level 1, snap | 181,926 | 2,139 concave cells | Snapping reduced, but did not eliminate, the problem. |
| 0.20 m, surface level 2, snap | 387,292 | 6,234 concave and two low-determinant cells | More refinement is not a validated repair. |
| 0.20 m, surface level 0, no snap | 138,690 | `Mesh OK`; min gas volume 0.0078152 m3 | Candidate **startup-only** geometry; coarse stair-step envelopes, not detailed propagation mesh. |

For the strict-OK startup mesh, the saved pre-merge boundary contains a
nonzero patch for each of the 72 input bodies. `createPatch` groups these into
2,978 cardboard faces and 814 wood faces. Ten normal-extrusion layers produce
29,780 and 8,140 positive-volume solid cells, respectively. The independent
audit found exact gas/solid face signatures, unique opposite normals, exact
top/bottom pairing, and expected cell counts for both regions. Ordinary
`checkMesh` reported minimum volumes 7.8152e-05 and 9.76925e-05 m3.
In `log.checkMesh.allRegions.strict` for the same copy, the gas region is
`Mesh OK` with minimum determinant 0.124954. Each 1D region reports positive
volumes but determinant zero and one failed generic 3D check; this does not
invalidate its independently verified `oneD` columns and mapped interface.

The level-1 grouped trial had 19,440 cardboard and 3,840 wood interface
faces. Its 1D columns have positive minimum volumes and exact mappings, but
strict all-region checking reports zero 3D determinant for 1D `empty` columns;
that generic criterion is not by itself a failed `reactingOneDimFF` interface.
The gas concave-cell finding remains a separate, real failure. No strict
quality claim should be made for the level-1 trial.

For repeatable read-only auditing of the startup copy (with the FM v2306
environment sourced):

```sh
python scripts/audit_fm_interfaces.py --case /tmp/ofw-fm-level0 \
  --source-boundary /tmp/ofw-fm-level0-prepatch/constant/polyMesh/boundary \
  --check-mesh
```

The source-boundary copy is the post-snappy/pre-createPatch mesh. `checkMesh`
logs are in each trial directory. These copies are not a versioned user Case
or deployment artifact.

## Pilot-on bounded solve

The user approved replacing the earlier separate CH4 pilot with the same
C2H4 surrogate used for pyrolysate. Each saved pilot has nominal chemical
power 22,500 W, duration 1 s, and mass flow 0.000477009011365 kg/s using
47168920.21725727 J/kg from the installed FM gas reaction thermochemistry.
These are input rates, **not** an observed 22,500 W per source at startup.

Earlier candidate `floor` faces were roughly 0.17-0.20 m from the central
pilot positions and would move the ignition away from the narrow flue. They
were rejected. The current `system/fvOptions` instead selects one gas cell
at each saved pilot position offset 0.005 m along its saved normal. The four
sources each inject `rho` and C2H4 mass for 1 s. They additionally inject
861.016 W per source of *sensible* enthalpy, calculated from the installed
FM JANAF C2H4 coefficients at an assumed 1000 K inlet on the solver's
298.15 K sensibleEnthalpy basis. Initial gas and solid fields are 293.15 K. This
thermal input is not a second 22.5 kW chemical heat source. The FM
`eddyDissipationModel::correct()` has no temperature ignition threshold:
mixing-controlled reaction begins with available fuel and oxygen. Thus hot
inlet enthalpy is the declared ignition assumption, not a validated flame
kernel or resolved burner nozzle. These cell sources remain a diagnostic
startup approximation; four conformal surface inlets are not generated.

The generated `system/fvOptions` was parsed by FM v2306 and installed via
`apply_native_inputs` with revision/ledger protection. Current SHA-256 is
`b4b63fa9869828c21e4feaf0932d7cef4170221b25a6db4ba5d1e416a66ced1d`.
On the formal Case, `fireFoam` ran ten 1e-5 s steps with a 130 s wall-time
limit and ended normally at 0.0001 s in 76 s. Its log is
`log.fireFoam.pilot-smoke`, and `0.0001/Qdot` is the gas chemical-release
field. All four source options selected one cell each. All 15 injectors
selected `RTIModel` with RTI=112, activation temperature 342 K, C=0.57;
`surfaceFilmModel` selected `none`. Both cardboard and wood pyrolysis
regions advanced without a fatal error. Final gas temperature extrema were
292.63-293.24 K. Gas `Qdot` peaked at 429.52632 W/m3;
`postProcess -latestTime -field Qdot` integrated it to 0.756881525 W at
0.0001 s. The prior 300 K/three-cell result (0.959852154 W) is archived
in `.prepfoam/fm-native-backups/20260926-before-four-cell-293K-smoke/result.tar.gz`.
The short horizon is too early to establish a flame or exercise
one-second source shutdown or RTI activation; no spray suppression claim
follows from initialization. `rho` is injected at the same mass rate as
C2H4: FM's `rhoEqn.H` applies `fvOptions(rho)` in continuity and `YEEqn.H`
applies `fvOptions(rho,Yi)` in species; the energy equation applies
`fvOptions(rho,he)`. The 861.016 W per source is fuel sensible inlet
enthalpy, separate from the four nominal 22.5 kW chemical inputs;
adding 22.5 kW again as `h` would double-count it. `timeStart 0` and
`duration 1` are parsed by `scalarSemiImplicitSource`, but the 0.0001 s
short run cannot demonstrate shutdown at 1 s.

The saved draft `initial_temperature` and native gas/solid `0/T` now all use
293.15 K. The solid `pyrolysisZones.Tmin` is also 293.15 K. Regeneration
protected the existing `0/ph_rgh`: it diverged from the managed base, so
the bulk generator reported a conflict and did not overwrite it. That
pressure-related field is not claimed to have been regenerated.

Read-only OpenFOAM `probes` debug inspection of the four selected points
found old cell IDs `162440, 162642, 162541, 162440`. The user approved
moving the fourth trial source to the nearest independent gas cell within
the central flue. The new audit identifies `162440, 162642, 162541, 162137`.
Ignitor_4's source centre is `(0,-0.05,0.074706)` m; original draft position
`(0.075,-0.025,0.15)` m and the 0.109175 m centre displacement are retained
in saved configuration. The display anchor is `(0.005,-0.05,0.074706)` m so
the normal 0.005 m offset lands in cell 162137. The current audit is
`.prepfoam/fm-native-evidence/pilot-cell-audit.log`; the prior audit is
`pilot-cell-audit.pre-relocation.log`. Distinct cell sources do not replace
four conformal inlet patches or establish nozzle-scale resolution.

The formal Case is a bounded startup trial, not a qualified Ren (2017)
reproduction. Native inlet patches, a resolved pilot footprint, full
1 s operation, source shutoff, time-resolved HRR, RTI-triggered water
injection, and quantitative mesh convergence remain unverified. The
published mesh metadata now binds the unchanged mesh hashes, the format-only
`createPatchDict` update, four pilot cell IDs, solver log, source dictionary,
audit log and `Qdot` field hashes. It records
`pilot_smoke_completed`, not physics qualification. The saved configuration
hash is included in the smoke receipt so later edits stale the short-test
claim. The load API exposes evidence-backed `native_trial` states: 15 RTI
injector inputs, four diagnostic pilot sources and two material regions
generated/short-tested; four functionObjects generated and three monitor
intents pending. This does not imply full qualification.
The typed read-only check reports mesh `recorded_inputs_current`,
`gas_strict_passed_1d_mapping_passed` and smoke `current`, while
`qualified_to_run` remains false. The generated `controlDict` and
`createPatchDict` use tutorial-style headers and multiline lists; FM
`foamDictionary` confirmed their parsed values unchanged before applying
the formatting. The Linux development browser verified native-status tree
and marker labels. Mac reload remains to be checked by the user. Only the
8017 development backend was restarted; production services were untouched.
