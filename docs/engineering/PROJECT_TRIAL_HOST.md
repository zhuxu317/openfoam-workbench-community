# Local Project teaching trials

This optional path uses a dedicated, already running Lima guest. The default install has no trial capability. Operators should review the guest and limit access to the local owner. A normal Workbench runtime selection, a Codex connection and a file preview do not enable it.

| Tutorial | Trusted reconstruction | Mesh check | Limit |
| --- | --- | --- | --- |
| Uniform channel | Teaching box, three lengths, constant volume flow and outlet kinematic pressure | blockMesh and checkMesh with topology and geometry checks, 24 × 12 × 2 cells | pimpleFoam, 8 steps of 0.005 s |
| Ventola | Stock template, typed power, +X inlet speed, temperature and one selected maximum | blockMesh, splitMeshRegions, checkMesh on both regions | chtMultiRegionSimpleFoam, 10 iterations |
| Four-blade rotor | Stock tutorial with signed angular speed from 1 to 120 rpm | blockMesh, checkMesh, rotor zone and AMI face counts | pimpleFoam, 250 steps, 0.05 s |

## Optional local FreeCAD preview

The car lesson can use a local FreeCAD installation independently of the guest. With a trusted installation, set `PREPFOAM_PROJECT_FREECAD_PYTHON` to the absolute path of its bundled Python executable in the backend environment only. Verify it can import FreeCAD and Part in isolated mode. Leave this unset to keep the diagram alone. The teaching preview starts a separate process with a temporary home and accepts only two finite dimensions within the displayed bounds. The bundled builder returns an STL preview and a STEP download. It never loads user macros or imports the preview into the active Case. Before meshing, review wheel overlaps, ground contact and the exterior fluid volume.

## Operator review

Use an isolated, single-user Workbench with its own workspace and one backend process on loopback. Do not expose the UI or the API through a public proxy. Keep the profile outside any Case or web directory. Use the Workbench Python environment from the backend directory.

1. Review the guest. Require an unprivileged user, no host mounts, no forwarded agent or X11, no guest port exposures and no containerd. The tested configuration used a dedicated 2 CPU, 5 GiB Apple Silicon guest with stock OpenCFD v2306 under `/usr/lib/openfoam/openfoam2306`. It also needs Python 3, setpriv and bash. The runner does not disable the guest network. Apply site isolation separately.
2. Inspect the reviewed Lima executable, instance configuration, bundled templates, guest runtime and the five root-owned OpenFOAM programs. Check the machine is running. Use a separate private directory per service.
3. Point `PREPFOAM_CASES_ROOT` at the same absolute workspace for inspection and service startup. Substitute local paths in this example. The inspection checks the guest. It does not submit a Case.

```sh
umask 077
export PREPFOAM_CASES_ROOT=/path/to/disposable/cases
mkdir -p /path/to/private-review
python -m core.project_trial --cli /path/to/limactl --home /path/to/lima-home --vm teaching > /path/to/private-review/candidate.json
```

4. Inspect the candidate before enabling the service. Only after approval, place the reviewed JSON at a new private path, mode 0600. Set `PREPFOAM_TUTORIAL_REVIEW` to its absolute path for this backend process and launch it normally. Restart the backend without that variable to withdraw the capability. Changes to reviewed files, runtime or workspace require review again. Do not replace a running service or guest while trials are active.

## Reproducing a startup trial

Use a new teaching copy for each point. Save the Simulation Plan, review the proposed changes and apply them if needed. **Generate trial mesh** starts only after confirmation. Wait for **Mesh checked** and inspect the counts before confirming **Run 8 steps** or **Run 10 iterations**. An unavailable action may indicate an unreviewed host, a pending edit or settings outside the teaching model. Resolve the cause before continuing. Keep existing Cases and custom dictionaries intact.

### Uniform channel

Start with `channel-teaching` and the constant, uniform inlet. The Case retains its `pimpleFoam-v2206` profile. Applying the Plan updates the managed teaching configuration. The optional v2306 teaching guest reconstructs its own dictionaries from that configuration. It does not bind a runtime, prepare the Case's native files or publish a mesh to the Case. Existing native inputs, custom settings, ramped inlets and multi-point Plans require a separate workflow.

The startup guard accepts lengths of 1–5000 mm, inlet speed above zero and at most 0.1 m/s, inlet Courant estimate at most 0.25, cell aspect ratio at most 50 and outlet kinematic pressure magnitude at most 100 m²/s². These bounds limit the demonstration. They do not validate the laminar model.

For comparison, keep the box at 300 × 40 × 10 mm with water at rest, kinematic viscosity 10⁻⁶ m²/s, four no-slip walls and zero outlet kinematic pressure. Each copy uses one row.

| Point | Inlet speed (+X) | Volume flow | Expected mesh |
| --- | --- | --- | --- |
| DP1 | 0.015 m/s | 0.36 L/min | 576 cells, 975 points |
| DP2 | 0.020 m/s | 0.48 L/min | 576 cells, 975 points |
| DP3 | 0.025 m/s | 0.60 L/min | 576 cells, 975 points |

Read eight samples from 0.005 to 0.04 s. The guest writes `sum(phi)` and `areaAverage(p)` on the two end patches under `postProcessing/{inletQ,outletQ,inletP,outletP}/0/surfaceFieldValue.dat`. The inlet has negative outward flux. The displayed flow magnitudes are positive in m³/s. The pressure difference is inlet minus outlet in m²/s². It is a startup reading, unsuitable for comparing developed-flow friction losses. No channel surface field is returned.

### Ventola

Start with `electronics-cooling-ventola`, retain the template's inlet conditions, set the heating power to 70 W and select maximum temperature over **all aluminium**. An 85 °C upper limit can be used to review the monitor setup. Check both regions independently. The reference mesh has 1,407,580 air cells and 33,234 aluminium cells. At iteration 10, `volFieldValue` reports the maximum across aluminium internal cells. The solver's Min/max T trace and patch temperatures can differ. Keep the air inlet and outlet mass fluxes in kg/s. Ten iterations cannot establish compliance with the limit.

## Evidence and recovery

Completed Ventola and rotor trials retain a compact final field for Project. Ventola renders adjacent aluminium cells on the exterior, and the rotor renders speed on the top plane of its single layer. Keep the review and evidence directory together. Arbitrary Cases cannot supply geometry to this reader.

Each browser request uses the exact Case, Plan and shared draft revisions. Separate confirmations identify a specific operation and current state. The guest receives only reconstructed inputs and fixed commands. Handwritten source, custom libraries, arbitrary commands, screenshots and user-provided meshes are excluded. The checked mesh is fingerprinted before solve. There is one active stage per process. A stop request is observed by the guest runner.

Evidence is in `trial-state/<fingerprint>/<run ID>/<stage>` beside the review. The mesh stage retains the command logs, including `log.blockMesh` and `log.checkMesh`. Keep raw logs private as they may identify the guest and its working directories. Reopening an unchanged Case and Plan retrieves the summary. A revision change creates a separate review context. Each run uses a private guest directory named `/tmp/ofw-project-<run ID>`. A successful mesh is retained there for the separately confirmed solve. The runner removes the temporary directory on completion of the solve. A service restart can interrupt monitoring. Verify the guest is idle and review the specific run before cleaning up abandoned trial directories. Never infer convergence, compliance, mesh publication or a production solve from this UI.

## Verify saved logs offline

Use the Workbench Python environment from the repository root. Select one finished **run directory** with its original `mesh/` and `solve/` folders. The v0.12.8 format includes all mesh command logs. Older runs with only `log.checkMesh` lack the evidence required by this check. Keep the directory private and use a local, ordinary directory without links.

```sh
python -B scripts/verification/verify_project_trial.py "/path/to/one/channel/run" --kind channel --compare DP2
python -B scripts/verification/verify_project_trial.py "/path/to/one/cooling/run" --kind ventola --compare ventola
```

Omit `--compare` for a standalone summary. For channels, choose `DP1`, `DP2` or `DP3` as defined above. The command reads a fixed set of log and monitor files. It checks the v2306 commands and their completion, mesh evidence, required time steps and field support. It prints JSON to stdout without connecting to the guest, opening a Case, reading the host review or launching any OpenFOAM command.

- `readings_match` compares mesh counts, steps and monitor summaries with the bundled `frontend/src/lib/verified-trials.json`. Floating-point readings use relative tolerance 10⁻⁷ and absolute tolerance 10⁻¹². The derived `imbalance_pct` is the absolute difference of flow magnitudes divided by inlet magnitude, multiplied by 100.
- `identical_evidence` compares SHA-256 digests of the raw command logs and monitor files. New runs normally differ because timestamps and execution times vary. Staged input and surface files are outside this check. Matching readings cannot establish identical inputs, convergence or achievement of a design goal.
- Exit status is `0` for a successful read with no comparison or matching readings, `1` for different readings, and `2` for invalid arguments or missing, linked, changed or malformed evidence.
