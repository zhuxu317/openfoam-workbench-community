# From a question to a reviewed case

Open **Project → Start a plan** in the installed app. No solver or Codex
connection is needed for the example plans. To continue in Codex, use the
paired workspace and send the annotated request from the same conversation.
Keep the project page open until the proposal appears. If the client only
returns text, import the structured plan through the JSON option or continue
manually. A sent message alone does not establish that a proposal arrived.

## 1. Review the question

Try this with the channel example.

> Feed 0.60 L/min through a straight 300 × 40 × 10 mm channel. Use a
> uniform inlet, a zero kinematic pressure outlet and four fixed walls.
> What inlet velocity does this imply? Show the setup before creating files.

Check the dimensions and units. Edit a draft or ask for a revision. When
following an edit, take over to adjust the value, undo it or resume following.
A confirmation records a plan version. Reopen it from the confirmed plans
list. Confirming a plan alone leaves the case directory unchanged.

## 2. Create and check a copy

Select **Prepare Case**. Verify the uniform velocity by dividing 0.000010 m³/s
by 0.0004 m². Look for **0.025 m/s**. Confirm a new name. Open **Review in
Project** in the new tab and explicitly apply the parameters to its draft.
The browser holds the transfer for up to 30 minutes at this address. Existing
drafts and saved designs take precedence. Return to the original tab if
creation is interrupted. Check the existing request before trying a new name.

Review the saved units, boundaries and acceptance target and save the case
plan. Preview the proposed changes in the FOAM step. The channel writer
only updates the managed configuration and metadata of a supported uniform
teaching case. It preserves custom inputs. For the regular v2206 workflow,
prepare native files separately. The optional teaching trial below reconstructs
a separate v2306 input set. Each mesh and solver action requires confirmation.

## 3. Compare recorded samples

On the new-plan page, expand **Compare three recorded channel runs**. Choose
one row to preview its flow. The bars show the difference between inlet and
outlet area-averaged kinematic pressure. For transient laminar flow the
startup value depends on the sampling time.

| Sample | Speed (m/s) | Flow (L/min) | Δp at 0.04 s (m²/s²) |
| --- | ---: | ---: | ---: |
| DP1 | 0.015 | 0.36 | 0.00113384 |
| DP2 | 0.020 | 0.48 | 0.00152829 |
| DP3 | 0.025 | 0.60 | 0.00192979 |

Each run used a separate teaching copy, a 24 × 12 × 2 mesh, topology
and geometry checks and eight 0.005 s steps of pimpleFoam on OpenCFD v2306.
The readings are final-step samples. There was no averaging window over
time. The offline gallery has a separate historical 6,144-cell study.
These short runs cannot establish a developed-flow pressure loss.
Channel trials expose monitor series only.

## 4. Check another model

| Model | Try this | Evidence to look for |
| --- | --- | --- |
| Ventola | Set heater power to 70 W and the whole aluminium limit to 85 °C. Inspect the heated underside. | The whole solid uses `region aluminium` and `regionType all`. A patch maximum is local to the selected surface. Check the proposed change to the heat source in `0/aluminium/T`. |
| Four-blade rotor | Select the tutorial and review parameters first. Reverse the signed rotation. | −60 rpm corresponds to −2π rad/s. Check the direction and sliding interface. This is a separate teaching rotor. |
| NACA 0012 | Change the 1 m chord or 5° angle at 30 m/s. | Check the section and stream direction. Far-field and fluid choices still require review. No lift or drag is inferred. |
| Rotor 37 | Adjust an offset, store A and B, rotate and compare sections. | The seven-station approximation is a planning model. A/B slots belong to this tab. Export the design parameters before closing it. |
| Backward step, car and carton fire | Inspect boundary assumptions and plan monitoring locations. | Review the template source and applicable tools. The legacy fire example is for planning. There is no automatic fire run. |

A separate Ventola startup on v2306 passed both region mesh checks
(1,407,580 air cells and 33,234 aluminium cells). With 70 W, 296.95 K inlet
air and 5.530922465685235 m/s, the maximum internal aluminium cell
temperature at iteration 10 was **343.06232118 K** (69.91 °C). The difference
in air mass-flow magnitudes was approximately 0.00166% of inlet flow.
A later temperature or a boundary maximum can differ. Do not declare the
85 °C requirement met from ten iterations.

## 5. Review results and leave a record

On a [reviewed teaching host](engineering/PROJECT_TRIAL_HOST.md), inspect the
mesh check, run limits and monitor outputs. Open the trial results to inspect
samples and export a self-contained HTML report. Refresh evidence if the
inputs have changed. A draft or a stale run needs review before another export.

The [recorded measurements](../frontend/src/lib/verified-trials.json) include
the measurement definitions, limits and hashes. Compare a local run using
the [read-only verifier](engineering/PROJECT_TRIAL_HOST.md). No machine
profile, raw run logs or private project files are shipped in the examples.
