# Project Schematic: 0.11.2 development baseline

The schematic is the outer project view. Case workspaces and the YACV/build123d
Geometry Studio retain their current implementations. Normal browser and host
entry starts here. Project actions open saved Case workspaces in separate browser/
Codex tabs, keeping the Project canvas in its original tab. Choose **Templates** to create an independent Case, or
**Load Case** to open existing inputs; return using **Project** in the workspace header. A standalone
`?geometry-studio=1&case_path=...` tab opens Geometry Studio directly.
`?workspace=firefoam&case_path=...#cell=Setup` opens a saved Case at the requested
workspace section. These links do not select or change a solver profile.

The detailed Simulation Tree shows names and action icons without a trailing
metadata column. Global collapse/expand includes Geometry and the registry's
root/result sections. New sections respect the most recent global action.
Setting selection reveals its existing row and scrolls only the tree; the
crosshair action locates the current row again after a manual collapse. Header
collapse remains a deliberate user choice. Add buttons are separate from their
headers. Geometry and Boundary menus are independent and only one is open at a
time; menus support arrows/Home/End, Escape focus return, viewport-safe placement
and dismissal when the trigger moves, outside click or focus leaves the menu.

Missing/unsupported inputs use a leading amber dot. Roles,
counts, generated-file state and execution resources remain in tooltips and
Properties; the dots do not imply validation or simulation readiness.

Check is unavailable while the header Save or a Case load is pending. Snapshot
restoration updates current values before removing obsolete keys, preserving
same-Case identity for synchronous navigation/report watchers. Actual Case
switches, cleared Cases and generation-based stale-response guards remain intact.
Restored solver telemetry keeps its Live log entrance independently of the
saved workflow's ephemeral jobId. Mesh aliases sharing the Overview destination
use that primary row's highlight instead of marking several rows current.

## Ownership

| Module | Responsibility |
| --- | --- |
| `frontend/src/components/ProjectSchematic.vue` | Canvas, cards, drag, pan, zoom, links, inspector |
| `frontend/src/utils/projectSchematic.js` | Active-Case projection, connection types, layout restoration |
| `frontend/src/lib/workspaceNavigation.js` | Project/workspace/standalone entry, Case-scoped tab URLs, explicit cell navigation, template visibility |
| `frontend/src/components/TemplateLibrary.vue` | Shared catalog, filters, covers, favorites and import dialogs |
| `frontend/src/lib/templateLibraryController.js` | Catalog fetch/retry, Tutorial inspection and explicit template import orchestration |
| `frontend/src/lib/caseCreation.js` | Frozen durable creation request, status recovery and repeat-submit guard for picker and templates |
| `frontend/src/App.vue` | Wire controllers, review dirty switches, hydrate through the existing guarded loader |
| Existing Case session and loader | Saved evidence, stale-response guards, drafts, explicit Case loading |
| Existing Geometry Studio / YACV | Geometry editing, revision export and visualization |

## Current interaction contract

- The Systems palette groups Geometry and Parameter Set under **Geometry &
  Generators**, the three analysis entries under **Solvers**, and Report under
  **Reports & Results**. Each definition declares its `paletteGroup`; future
  geometry/blade generators can join the geometry group without changing the
  navigation template. Only available entries are shown. Group headings separate
  bordered lists of contiguous 36px rows with thin neutral separators and a gray
  selected-row marker synchronized with the selected canvas card. Transparent
  category icons remain unchanged. Single-click selects; double-click opens the
  existing workspace/template action.
- One Case is active per page. Only an analysis matching that page's Case application is linked.
  An unlinked card opens Templates; it never changes the current solver. An empty
  Case can enter generic FOAM Analysis Setup before selecting physics.
- Geometry and Parameter Set project current Case resources. Materials remain in
  the detailed workspace rather than a separate Project card. Parameter Set
  includes only explicitly declared geometry variables; nothing is seeded.
- Geometry/Mesh/Setup/Solution/Results cells open new tabs at existing workspace nodes.
  An already-open tab for the same server, Case and system is focused and reused.
  Stage navigation changes only the URL fragment and the selected node, retaining
  the document, drafts and Case load. A closed workspace is opened again. Report
  file views reuse a file-only tab; Plots has a separate viewer tab. A child that
  explicitly switches to another Case releases its original window name.
  The original Project page retains its selection and layout. Each child loads
  saved inputs through the guarded Case loader and keeps independent drafts and
  page identity; unsaved parent text is not copied. A dedicated page token in
  session storage and the transient `from` fragment detect a newly cloned
  session: only that copied storage is cleared before initializing CaseSession.
  Reloading/reusing a workspace retains its own storage. The opener remains
  attached because Chromium uses that relationship to allow tab activation.
  This token is not a task ID or authorization. Tab URLs clear the parent
  interaction hash, so they cannot take over
  its task display binding. Reloading
  a child restores its explicit Case and section; loading a different Case in the
  parent does not retarget existing children. Failed entry has an explicit Retry
  action. New workspace tabs warn before unloading unsaved workflow/source/JSON
  edits; this does not replace existing save and revision-conflict checks.
  Geometry Studio opens the existing Case-scoped tab.
- Report is downstream from the current analysis. Reports opens a new tab with
  the existing read-only Case files view filling the page, focused on
  `postProcessing`; History focuses on `log.solver.txt`. These file-only tabs do
  not mount the 3-D viewport or request results/export. Plots opens the current
  results workspace in a new tab. These are existing
  artifacts/navigation, not an automatic report-generation operation.
- Cards have white surfaces, neutral gray borders/rows and a gray hover state.
  Category icons have transparent containers: color fills their enclosed SVG
  shapes with darker outlines, leaving the area outside the symbol clear. The
  FireFOAM flame uses an orange interior; open strokes such as Wind remain colored
  lines. Palette, card header, rows and inspector share this treatment. Status
  badges retain their established colors rather than whole-row fills, text
  tinting or conflict-colored frames. Green check means an
  input/artifact is present; amber refresh means local edits/pending preparation;
  rose refresh means observed input changes require review/update; red alert
  means a known configuration/native-file conflict. Gray dashed circle means
  absent/unlinked; blue question mark means unverified freshness/setup. Tooltips
  carry the detail. Card headers retain the highest-priority attention badge
  even when collapsed.
- Status projects existing Case evidence and Case-scoped editor dirty/conflict
  signals without changing inputs or automatically rebuilding downstream stages.
  Native preparation receipts identify changed owned files; observed mesh
  `configuration_conflict` is kept distinct from stale inputs. Existing results
  and reports are marked for review when their inputs change; missing output
  remains absent. Ordinary connection synchronization notices are not input
  conflicts. None of these icons certify mesh quality, run eligibility or convergence.
- Auto layout aligns the top edges of the three columns, with analyses stacked
  in the middle and Report on the right. Ports sit at the center of their named
  row; path anchors follow the actual DOM through drag, zoom, collapse and resize.
  The compact layout uses browser storage version `v2`; earlier canvas positions
  are not restored into the changed card/coordinate structure.
- Detail editors stay mounted when switching to Project, preserving unsaved text
  and existing save/conflict guards. Load Case and Templates live outside that view.
- Browsing/closing Templates does not reset the Case or discard edits. Import into
  a different Case reviews unsaved changes first. A completed creation from an
  obsolete Case generation cannot replace a newer selection.
- Template import returns to Project with real Case-derived states. A cell click
  opens detailed settings. Passive host synchronization preserves the current view.
- Empty Case, channel (pimpleFoam/transient/laminar/constant_uniform) and SST step
  (simpleFoam) starters create settings without requiring an installed solver.
  Native preparation, mesh generation and solver execution remain separate actions.
- Example Cases, configured native Tutorials, source/version filters, favorites,
  registration and hide/restore remain available. Catalog errors show Retry; missing
  server examples do not disable the settings starters.
- Picker/preset/Example Case copies use the existing durable creation API. Lost
  responses retain a frozen request ID across refresh. Check/retry resolves the
  original request; loading failure does not mint a new creation request.
- Viewport no longer owns a template catalog or creates a Case from gallery clicks.
  Its Templates action opens the same library, retaining the current renderer.
- Layout and visual links are browser-local, keyed by Case path. Stored layout
  cannot restore business status, revision or readiness. Links validate resource
  type and one input per target, and never invoke backend mutation endpoints.
- A stale mesh is an observed Case condition. The schematic cannot fabricate a
  revision or propagate an invented Ready/Stale status by clicking a demo button.

## Next development boundary

A server-backed Project document, independent Analysis-to-Case bindings, explicit
revision-aware data transfer and design-study scheduling remain future work.
Define those contracts before interpreting canvas links as executable operations.
Native preparation, mesh and solver eligibility/confirmation rules still apply.

## Geometry worker deployment

Use a separate Python 3.12 environment with
`tools/requirements-geometry-studio.txt` for the build123d/YACV workflow. Set
`PREPFOAM_BUILD123D_PYTHON` to its absolute Python path; the OCC fallback can use
the same worker through `PREPFOAM_VIZ_PYTHON`. Gmsh also needs the host's OpenGL
and X11 runtime libraries. VTK mesh import additionally requires PyVista in that
worker environment. Keep machine paths and local service records out of Git.

## Acceptance after the entry refactor (2026-10-25)

1. Reload the normal URL: Project Schematic appears, with Templates, Load Case and
   Import CAD. The standalone Geometry Studio URL still opens Studio directly.
2. Open Templates, select Backward-facing step, name the Case, then Create Case.
   Project shows the new Case; SimpleFOAM Setup opens the existing physics panel
   in a new tab while Project remains available in the original tab.
3. Repeat with Empty Case (generic Setup) and Channel flow (pimpleFoam). These are
   settings examples, not completed simulations; no convergence claim is implied.
4. Open a configuration draft, change a value without saving, return to Project,
   browse Templates and cancel import. Open Setup in a new tab: it loads saved
   configuration and the original tab retains its separate editor draft. Closing
   a child with unsaved JSON prompts before leaving; keeping it open retains text.
5. Load Case still searches/opens existing inputs; template source filtering,
   add/favorite/remove/restore and Tutorial name/destination inspection are retained.
6. Slow/lost creation responses retain a request for Check creation result or
   Retry same request. A failed catalog shows an explicit retry; it never wipes
   the active Case. Geometry/mesh/results callbacks retain Case generation guards.

Run `python scripts/regression_gates.py fast`, `python scripts/regression_gates.py core`,
and `npm run test:ui:entry` in `frontend/` for the separate entry suite. Test API
fixtures are isolated and do not create server Cases. Live acceptance example
names are recorded in the current handoff.

The earlier entry refactor passed fast 383 frontend units plus typecheck/build,
50 portable backend and 29 plugin checks; complete core 53/53; entry suite 28/28.
Current compact-card validation is recorded in the newest handoff/journal. A live
settings-only example is available in Load Case as
`acceptance_step_project_20261025`. The separate three-preset API smoke uses a
temporary root and confirms no native U, mesh or solver output is created.

The compact-card update passed fast (387 frontend units, typecheck/build, 50
portable backend and 29 plugin checks), complete core 55/55 and entry/import
28/28. Added assertions cover top-aligned columns, row-centered wire endpoints
through drag/collapse/resize, removal of Materials and Report navigation without
additional results/export requests during file/history inspection.

The status-color follow-up passed fast (390 frontend units, typecheck/build, 50
portable backend and 29 plugin checks), core 56/56 and entry/import 28/28. It adds
current-Case conflict/dirty projection, changed-artifact review and collapsed-card
attention checks; the real editor conflict persists through Project navigation
and returns to update state when the editor clears that conflict.

Workspace activation regression (2026-10-25): 393 units, typecheck/build, core59/59
and entry28/28 passed. A dedicated native-focus fixture (new60th core scenario)
uses an isolated Chromium profile with Playwright default overrides disabled; it
verifies focus moves from parent to reused child while text and tab count remain
unchanged. It and the full App draft/tab reuse scenario pass2/2. Browser automation
with default focus emulation cannot establish host-tab activation.
