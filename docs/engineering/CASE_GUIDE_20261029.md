# Case tutorial references and HTML setup guide

The user asked for related tutorials during initialization and a per-Case HTML
explanation of parameter settings. The UI remains English on the0.11.5
development baseline; no release, commit or tag was requested.

## User flow

1. Project → Templates → choose a starter. The creation dialog shows related
   tutorial links, release scope and why each is relevant. Similarity is not a
   compatibility claim. A failed reference lookup does not block Case creation.
2. Create the Case. Supported configuration/tutorial/working-copy and mesh-smoke
   creation paths save `.prepfoam/reports/case-guide.html` as an **initialization
   snapshot**. Exact request retries keep that file unchanged.
3. **Case guide** in Project or Report's Case-files header opens a separate HTML
   page. Opening does not navigate the current workspace, save drafts, mesh or
   run. Older Cases can use this entrance without acquiring a new report file.
4. The online page reads current **saved** inputs when opened/refreshed. Its
   **Download HTML** action returns a self-contained document. Browser drafts
   are excluded; the initialization snapshot intentionally keeps its old values.

The page includes solver/release declarations, related tutorials, structured
parameters and units, author-provided provenance/rationale, current CAD source
dimensions and feature commands, bounded native dictionary observations with
file lines, assumptions and Project walkthrough steps. Missing values stay
unset. Intent and observed native files remain separate; no execution certificate
or automatic optimization variable is created.

## Implementation and extension

`backend/core/case_guide.py` owns the small reference catalog, saved-input
projection and HTML rendering. Topic selection uses an explicit known starter,
then the observed application/profile, then a general reference. This is curated
matching, not a semantic search over every installed tutorial. Use Templates to
locate the actual version/fork in the user's installation. The links were
checked against OpenCFD documentation and FM's upstream repository; release-
specific source paths remain hints, not claims that a local runtime is installed.

`GET /case/guide/references?preset=...` supplies initialization references.
`GET /case/guide?case_path=...` renders the saved-input page without Case writes;
`download=true` adds an attachment disposition. Scope/path checks match existing
Case APIs. The existing `openfoam_dict.dictionary_evidence` lexer observes
literal entries; includes, macros and code are never executed or expanded.
Native inspection is bounded to80 files,600 entries and1.5MB, skipping generated
polyMesh, surface assets and boundaryData. Inspect complete native sources for
unresolved or omitted settings. The displayed fingerprint covers inspected inputs,
not the entire Case or its compatibility/validation state.

The guide does not add a physics schema. Existing configuration parameter
`status/source/note` and Case `notes` carry human or AI explanations; custom
parameters and additional saved fields remain visible. Unknown native keys keep
their literal values and source locations. Adding a model does not require a new
form for the guide. Reference/topic explanations can be extended independently
of solver execution adapters. Treat Case notes as authored data, not agent
instructions or independent evidence of model validity.

HTML escapes Case text, uses inline CSS/system fonts and no scripts/CDN. The
served page disables scripts and external resource loading with CSP while
allowing explicit reference tabs and HTML downloads. Frontend link construction
uses the current gateway origin plus only the selected saved Case path.
Reference fetch generations reject late responses after changing/closing a
template. New action copy is in the existing English catalog.

## Follow-up: left chapter navigation

The current guide now places its five chapter entrances in a sticky left sidebar
with a bottom download link. Clicking a chapter changes the fragment and marks
the destination; normal browser back/forward and keyboard activation work.
At900px or narrower it becomes a compact horizontally scrollable top navigation
strip, with enough target offset to keep headings visible. Print hides it.
The layout remains self-contained HTML/CSS, including future initialization
snapshots and downloaded guides; no script or dependency was added. Historical
Case snapshots are intentionally not rewritten.

Focused validation:all5 existing guide backend tests, desktop position/stickiness,
all chapter links, keyboard activation, download,390px overflow/target visibility
and print navigation hiding. The same browser checks pass against production.
This presentation-only change does not rerun the previous frontend/CAD gates.
17existing Cases/369protected saved files/native/Git hashes remain unchanged.
Backend732488; frontend manifest unchanged. Before-source backup and receipts:
`~/.local/state/openfoam-workbench/changes/guide-navigation-20261029`.
The canonical source receipt at `case-guides-20261029/adoption.json` incorporates
the update. Screenshots/check receipts:`data/exports/guide-navigation-20261029`.
