# Parameter studies

Introduced in Workbench 0.11.14. The connected server must advertise the study
action; updating the client alone does not update an older service.

A Project parameter-study System groups design points without expanding the main
schematic into one solver card per point. The baseline stays unchanged. Each
bound point has an independent Case, a parameter snapshot and an exact saved
input revision. Definitions and bindings use a Case-owned compare-and-swap document.

The first workflow supports bounded Cartesian grids or explicit points, Case
binding/parameter review, observed native task states, native numeric-table metrics,
constraints, candidate ranking, scatter comparison and CSV export. Creating a
module/grid does not start computation. Independent Case creation/configuration
and task submission use the existing separately advertised controlled tools;
planned max_parallel is intent, not an activated compute reservation. Automatic
optimization and desktop CAD generation are not added by this module.

Codex uses `parameter_study` through generic workbench_execute: catalog → create
(with Project revision and unique instance ID) → grid → save complete definitions
→ create/configure independent Cases through existing Case tools → bind exact
point/Case revisions → read. Explicit user study/sweep/multiple-operating-point/
optimization requests select this workflow, including the phrase 参数学习. A general
explanation about parameters does not create anything. Unknown ranges, units,
objectives, software paths or physical values stay unknown.

Optional configuration_path refers to the saved configuration's dot path. Matched
numeric values can verify the point parameters; otherwise binding stays unverified
unless the user explicitly reviews the exact parameters. This is separate from
native preparation, mesh quality, convergence and physical validation.

Metric definitions name a real relative table path and native series. Values come
from the actual Case or latest completed native source, never manual score fields.
Missing/incomplete data is absent, not zero. Current native data must match the
latest successful task and bound input revision to enter candidate ranking.
Different sampled coordinates block a global best label. Ranking is by the first
selected objective among feasible current points, not a Pareto optimizer or a
convergence certificate. Baseline/point/input edits make prior bindings stale;
no original Case or result is deleted.

## Result checks in 0.12.2

Native startup stores bounded table hashes in the task registry on completion.
Tables added later, edited files, and earlier runs without a receipt remain
visible for review and cannot earn first place. Missing series and mismatched
coordinates cannot qualify. Startup-only tasks provide a screening comparison.
A qualified candidate requires a full run with explicit scientific approval.
The built-in startup action never makes that claim. The study response includes
a digest of the metric definitions and the CSV identifies task and evidence.
Removing a design point releases the binding and preserves the independent Case.

## Channel flow acceptance

Open `channel_flow_study` in Project. Choose **Channel flow → Design points**
to inspect each Case, open its Results or export the CSV. **Comparison** uses
the smallest pressure drop among points meeting the outlet flow constraint.
Under **Study definition**, change the lower bound for outlet flow and save.
The expected screening leaders are DP2 at 0.45 L/min and DP3 at 0.60 L/min.
At 0.80 L/min there is no feasible point. Restore 0.45 after testing.
The frozen report keeps the original constraint.

| Point | Inlet speed (m/s) | Mean outlet flow (L/min) | Mean pressure drop (Pa) |
|---|---:|---:|---:|
| DP1 | 0.010 | 0.240 | 0.459392 |
| DP2 | 0.020 | 0.480 | 1.011908 |
| DP3 | 0.030 | 0.720 | 1.648355 |

These are screening results for a 300 × 40 × 10 mm rectangular channel
with four no-slip walls, uniform steady inlet, zero kinematic pressure at
the outlet and kinematic viscosity 1e-6 m²/s. The transient laminar calculation
uses 48 × 16 × 8 cells, a 0.02 s step and a 60 s stop time. The 60 s row of
`postProcessing/channelStudy/0/window.dat` contains means over (55, 60] s.
Each step contributes one sample. Multiply outlet sum(phi) by 60,000 for
L/min and the inlet minus outlet area-mean p by 1,000 kg/m³ for Pa.
Require flow within 1% of speed times inlet area, maximum relative flux
imbalance below 0.5%, pressure drift from (50, 55] s below 1% and an
independent DP2 repeat within 2%. No mesh or time-step independence claim.

### Reproduction

1. With the Workbench Python environment, run
   `python scripts/channel_study.py prepare /path/to/new/batch`. Transfer
   the complete batch and script to an isolated Linux working directory.
2. With stock v2206 sourced, run `python3 channel_study.py solve batch`.
   The four serial runs each use blockMesh, checkMesh and pimpleFoam with
   a 300 s timeout per command. Use `python3 channel_study.py visualize batch`
   to export mesh and field snapshots from temporary copies for a desktop
   without OpenFOAM. Keep the adjacent `visuals` directory with the batch.
3. Transfer the files over a trusted connection and check the run receipt
   digests against the solver host. Run
   `python scripts/channel_study.py verify /path/to/returned/batch` on
   the desktop. Validation checks inputs, all files in the receipts, solver
   completion, mesh evidence, monitors, windows and repeat.
4. With the destination service stopped, explicitly set PREPFOAM_CASES_ROOT
   and PREPFOAM_JOB_DB to its Case root and job registry. Back up existing
   state first. Run `python scripts/channel_study.py install /path/to/returned/batch`.
   The installer refuses name collisions. It creates a design-only baseline,
   three native Cases and import records tied to their inputs, summary and
   four surfaceFieldValue tables. Keep the repeat with the original batch.
   The installer does not grant scientific approval or start a remote task.
5. On a disposable copy, edit a point's `0/U`. The point becomes stale.
   Changing either a raw monitor table or the window summary suspends
   screening. Reopen after restoring the original bytes and check all three
   rows and the exported CSV against the values above.
