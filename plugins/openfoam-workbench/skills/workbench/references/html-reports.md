# Workbench HTML reports

## Start with the evidence

- Resolve the authorized Case and its saved input revision. Use
  `workbench_read_study_document` with `report-history` and the exact
  `frozen-report` ID when reviewing a previous report. Read `report-draft`
  before revising its prose. Check the selected run, saved fields and
  post-processing outputs for that Case. Record the run ID or source paths
  and time range, along with the input revision that produced them when known.
- If there are only initial conditions or mesh files, prepare a setup review
  with the geometry, mesh and available inputs. State which outputs are
  pending. If a run is partial, label its last verified output and limit
  findings to that interval. If the input revision of a run is missing or
  differs from the current Case, label the provenance or earlier revision
  beside the results. File presence alone establishes neither convergence
  nor a successful run.
- Use saved outputs for report writing. A request for a report does not by
  itself authorize running a solver, changing Case inputs or publishing it.

## Use the Warp Fire report layout as a starting point

- Lead with the engineering question, the main finding supported by evidence,
  and the result coverage. Keep Case identity, solver and version, mesh size,
  and run interval near the top when observed. Use short sections linked from
  a table of contents.
- Put a representative post-processing view next to the metric it explains.
  Use a time scrubber or a paused animation with play and pause controls when
  saved time series make the change meaningful. Keep a labeled still for print
  and offline review. For each view record the field and units, region, section
  or surface, time range, and color range. Use a fixed scale for comparisons
  unless there is an engineering reason to show and label a changing scale.
  For a single snapshot, use a still.
- Back conclusions with labeled plots, units, and traceable data. Identify the
  definition, sample window and reference for any comparison. Separate
  observed differences from possible causes. End with limitations and enough
  run and post-processing detail to reproduce the shown evidence.

## Deliver and verify

- Use the Workbench Report draft and frozen HTML export for the saved evidence
  and narrative when available. A connected plugin may expose only reads of
  study documents. Use supported Workbench Report controls for saving and
  freezing, or explicitly deliver a standalone draft if those controls are
  unavailable. Link a companion report back to the exact Case revision and
  frozen report ID when one exists.
- The current frozen HTML preview is script-free and does not embed arbitrary
  animations. For interactive playback, deliver a standalone HTML report with
  inline assets or a portable folder containing relative assets such as an
  MP4/WebM clip, representative stills and CSV data. Keep full native field
  dumps outside the HTML. Use the user's authorized artifact destination.
- Open the delivered HTML in a browser. Verify that figures, controls and
  local assets work from the delivered location and spot-check displayed
  values and time labels against the recorded sources.
