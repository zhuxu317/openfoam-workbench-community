# Pool fire 2D: hands-on practice

Open a dedicated Case, carry out one task at a time, and inspect the saved
outcome before continuing. This is an illustrative learning exercise, not a
precomputed reference solution or an experimental validation.

## Open the practice Case

In Project choose **Templates → Tutorials → Pool fire 2D · v2206**.
The practice opens in a separate tab. Viewing the card leaves cases unchanged.
Check the environment before choosing the card.

- Clicking the card opens the first saved practice, or creates an independent
  copy and prepares its starting mesh when there are no saved practices.
- The **+** beside **Tutorial** opens **New practice**. Accept the suggested
  unused name (for example `pool_fire_roof_practice_2`) or enter your own, then
  click **Create practice**. Names must be safe directory names, up to 80 characters.
  If the name becomes occupied, the dialog suggests another name and waits for
  confirmation; it does not automatically retry or overwrite the existing Case.
- **Tutorial options** (the three dots) also offers **New practice** and lists
  existing practices with their saved progress. Discovery reads each direct
  Case directory's `.prepfoam/learning.json`, independently of gallery visibility.
  New practices also register a Tutorial-
  derived **Example Cases** entry; removing that gallery entry does not remove
  the practice from Tutorial options or delete its files/progress.
- The prepared local example is named `pool_fire_roof_practice`. It starts with
  the original pool-fire mesh, no roof, no lesson probes and no solver results.
  It is local data, not a tutorial binary bundled in Git.

Cards display a square cover and the title underneath. Hover details retain the
source/runtime information without a repeated Tutorial badge or version row.
The [schematic](../../frontend/src/assets/template-covers/pool-fire.svg) illustrates the setup. Displaying it starts no simulation.

The backend and the configured **stock OpenFOAM v2206** installation must be
available. The source is `combustion/fireFoam/LES/smallPoolFire2D` below that
installation's tutorials directory. See [Linux deployment](../DEPLOYMENT_LINUX.md).
A different/missing runtime produces an error, not an implicit solver substitution.
FM inputs are available for inspection only.

The initial mesh uses the existing registered recipe:
`blockMesh → topoSet → createPatch -overwrite → checkMesh -allGeometry -allTopology`.
Only the new editable Case and ordinary mesh caches receive generated files.
No solver or AI request starts when opening/creating a practice.

## Work through the interface

The small strip above the viewport shows one current task. **Open …** expands
the corresponding Simulation Tree section and selects its Properties panel.
The strip is exclusive to dedicated practice Cases, not every 2D Case.

| Step | Participate | What allows the next step |
| --- | --- | --- |
| Workspace | Open Geometry and BC; locate Tree, Properties, Viewport and Co-Pilot | Explicit acknowledgement of the UI tour |
| Roof | Click **Screenshot + AI**, draw a rectangle above the inlet, review and submit the prepared request | Saved wall patch bounds match the roof and no fluid block occupies it |
| Boundary | Select the new roof wall and inspect its BCs | Explicit engineering review, not automatic physical validation |
| Mesh | Prepare and send the mesh request; inspect the regenerated wall and inlet | Current formal mesh with matching source fingerprint and a recorded checkMesh pass |
| Solver | Inspect solver selection and dictionary panels | Explicit review; preserve the Tutorial profile |
| Initial Conditions | Inspect Uniform defaults and original initial fields | Explicit review; do not replace the Tutorial's fuel/ignition physics |
| Probes | Click **Screenshot + AI**, circle the three gas locations and submit | All three exact named probes and coordinates exist in the saved workflow |
| Run | Review/send the 3 s request in Co-Pilot | Applied probes, finite wall/probe histories reaching 3 s, and a saved T field |
| Results | View T and request the report from real samples | Samples plus the supported PNG and Markdown artifacts exist |

**Check & continue** reads Case evidence; it does not execute or repair the task.
It returns an actionable reason when evidence is missing. During annotation,
the selected drawing tool and task are prefilled, but you still draw and submit.
No direct "Add lesson probes" shortcut bypasses the learning activity.

The roof task now starts with a short request:

> Add a wall here, 0.5 m wide and 0.1 m thick.

You do not need to type the mesh recipe, field names or radiation constraints.
The backend reads those from the saved practice's Harness. Draw above the inlet
as the step indicates; the lesson places the underside 0.5 m above it. If you
want different dimensions/positions, review that change explicitly: the lesson's
fixed acceptance checks will no longer describe the same exercise.

In Mesh, boundary names and dimensions follow the camera and avoid one another
and the controls. Short leaders connect displaced labels to their boundary.
Names with no room are left in the Patches list rather than stacked on the model.
You can also right-click a displayed patch name to open its existing patch menu.

Co-Pilot supports multiline drafts: Shift+Enter inserts a new line, Enter sends.
Drag the input area's **upper edge** to adjust its height; double-click that
edge to reset. Long messages scroll inside the input. There is no corner resize
handle. None of these display changes modify the Case.

Mesh/run/report requests fill an **unsent** Co-Pilot draft. Review it and send
explicitly. Existing Co-Pilot Auto/Step application rules still apply. A
configured AI provider and the existing supported Actions are required; the
tutorial does not grant extra permissions or invent results.

## Coordinates and quantities

All lengths are metres. **+Y is up** and Z is the thin empty direction.
Domain: `(-0.5, 0, -0.01)` to `(0.5, 1, 0.01)`, one cell through Z.

| Item | Specification |
| --- | --- |
| Roof | x=-0.25..0.25, y=0.50..0.60, full Z; wall `ceilingBlockWall` |
| `plume_T` | (0, 0.25, 0), gas T |
| `below_roof_T` | (0, 0.45, 0), gas T |
| `beside_roof_T` | (0.30, 0.55, 0), gas T |
| `roof_Tmax` | max(T) on `ceilingBlockWall`, gas-side wall temperature |
| Output | endTime=3 s, fields every 0.1 s |

The roof is an excluded gas volume, not a conducting solid. Neither gas probe
temperature nor gas-side wall T predicts an internal solid temperature or a
thermocouple response. A 3 s run is not proof of convergence or engineering safety.
Missing samples, failed ignition or all-ambient T require diagnosis.

## Resume, evidence and limits

Progress lives in `.prepfoam/learning.json` inside the Case. It survives reload
and Case renaming. Loading does not advance a step. Earlier saved evidence is
rechecked: undoing the roof, moving probes or changing the mesh source can send
the lesson back to the affected task. Ordinary Cases receive no learning marker.

The evidence checker is a bounded teaching aid, not solver readiness or a
validation certificate. Review steps are acknowledgements. Geometry checking
is scoped to this Cartesian four-sided roof. Run checking expects standard
`surfaceFieldValue.dat`, scalar `probes/*/T`, and serial/reconstructed T output;
reconstruct parallel results before checking. Samples older than mesh installation
are rejected, but this is not a full immutable run-provenance system.
Wrong/duplicate probe names or alternate monitor output names need correction
to the specified lesson contract.

Use the existing solver controls and logs for numerical/physics failures.
Opening the lesson never resets results. Ask before overwriting any existing run.
Malformed or different-version progress is reported rather than silently migrated.

## Teaching content and tests

`harness/tutorials/pool_fire_2d.json` holds the ordered tasks, UI targets,
coordinates, prompts and gate keys. No upstream input files are bundled in it.
This is bounded teaching data, not an executable Harness plugin or a universal
physics default. Backend and frontend use the same versioned definition; reload
the backend and rebuild/reload the frontend after changing that definition.

Validation performed for this implementation:
- Offline backend tests with temporary Cases and real HTTP boundaries.
- Frontend unit tests, typecheck and isolated browser tests for progression,
  annotation prefill and unsent drafts.
- Live browser load of the prepared Case, nonblank Mesh/screenshot and annotation
  prefill. No AI submission or solver execution; UI advance was intercepted to
  keep the practice at its first step.
- Real strict checkMesh on the initial 22,500-cell mesh: Mesh OK; no concave cells,
  maximum non-orthogonality 0, maximum skewness approximately 1.39e-13.

A full AI roof edit, remesh, probe application and 3 s transient remains separate
end-to-end acceptance; this change does not claim it has been completed.

```bash
PYTHONDONTWRITEBYTECODE=1 micromamba run -n visioncfd python -m unittest tests.test_learning_tutorial -v
cd frontend
npm run test:unit
npm run typecheck
npx playwright test tests/pool-fire-tutorial-ui.spec.js --output=/tmp/ofw-practice-tests --reporter=line
# Optional: a running backend/frontend and a NEW prepared practice Case.
PREPFOAM_PRACTICE_CASE=/absolute/path/to/new/practice \
  npx playwright test tests/pool-fire-practice-live.spec.js --output=/tmp/ofw-practice-live --reporter=line
```
