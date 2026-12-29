# Continuous Task Display

Development delivery, 2026-09-20, plugin/server 0.5.2. Goal remains active pending
actual Mac acceptance. Work only in the isolated
`feat/codex-daily-workflow` worktree, backend 8017 / UI 5177. Production services,
reference Cases and existing revisions are not deployment targets.

## Contract

Workspace authorization, task routing and optional visual sharing are distinct.
`client_session_id` is explicitly returned to the current task and supplied in
subsequent interactive calls. It is not a credential or a process-wide active
Case. The installed MCP SDK exposes request/session and optional MCP task IDs,
not an established portable Codex conversation identity contract. No inference
from process identity is made. Host browser opening uses the returned URL, not
an invented Codex right-pane API or computer-click navigation.

Reference: [official MCP documentation](https://developers.openai.com/codex/mcp/).
The desktop browser adapter and Mac right-pane behavior still need device
acceptance; the Linux browser test does not establish that host integration.

`workbench_begin_interaction(request_id, label, ui_session_id?)` binds a chosen
registered page or returns a task-specific display URL. Page registration works
on the homepage, without Case selection, screenshot sharing or geometry.
The URL uses the plugin's current local forwarded frontend port and contains
only a routing ID. Browser local-owner checks and grant validity still apply.
`workbench_open_case` remains read-only and does not navigate tabs.

`workbench_present_case` sends present/focus/highlight commands with a separate
command ID and expected binding version. One task has one page; one page has one
task. Duplicate commands do not reselect an old Case after manual navigation.
`workbench_ui_status` reports the task or available registered pages.
Successful display acks consume the current command, retaining its idempotency
record. Refresh/rebind restores the Case snapshot, not old focus/highlight actions.
Failure/conflict belongs to the exact binding and saved revision; a new command
starts pending rather than inheriting a prior failure. `ui_detail` explains a
current error. Failed acks never overwrite the last successfully displayed
revision/time with a version that did not render.

Default interactive mutations require the explicit task ID/binding version.
The server rechecks page liveness, Case, displayed revision and conflict state
before existing business validation/mutation. Creation requires a live page,
then directs only that page to the new Case. Explicit background requests may
use `headless:true`; never use it silently to bypass an interactive display error.
Older REST clients without interaction metadata retain their existing contract.

## Data and Recovery

`core/interaction_sessions.py` uses the existing private SQLite store for task,
page, display command and current Case-event records. Session IDs do not grant
access; connection ownership and revocation are rechecked. Page IDs are tab-local,
and page-instance IDs invalidate old documents. A same-origin Web Lock prevents
duplicated tabs (which copy sessionStorage) from stealing the original page ID.
A process epoch invalidates old
heartbeats after backend restart. Default deployment is a single backend process.

The current transport is 500 ms UI polling plus HTTP commands/acks. A single
saved-state observer detects revision changes from plugin, UI and external input
writers, assigns monotonic event sequence numbers and computes changed sections.
Events wake snapshot application; they are not a replayable navigation queue.
Partial/unknown operation evidence is not published as complete success. The
existing slower connection poll no longer applies competing saved snapshots
while a task binding is active.

Frontend saved snapshots, editor draft/base revision and confirmed displayed
revision are distinct. Numerical changes retain unchanged geometry references.
The Engineering draft editor updates clean JSON/tables; dirty input is retained,
including typing during the first fetch and changing away/back to a Case. A
comparison and explicit load-server action are provided; no automatic merge.

Three.js readiness includes module loading/error state, an explicit render and
the following animation frame. A heartbeat, HTTP success or a Vue assignment
alone is not a display acknowledgement. Acks name Case/revision/event sequence
and binding version; the server checks the actual revision under the Case lock.
Geometry failure stays visible. Optional view publication records the observed
display revision separately from the current saved revision, never substitutes
the latter for the former, and does not enable automatic screenshot upload. The
0.5.1 hardening also makes the frontend emit null when an optional visual capture
has no acknowledged display revision (including unbound legacy pages), or when
the acknowledged state changes during capture. A workflow/file-read revision
is not a rendering certificate.
Version0.5.2 also delegates to the active Mesh/Results viewer. VTK must render
its current scene before acknowledgement; wrong-Case/hidden/pending/error states
cannot pass. A historical Benchmark Results source reports conflict. The visible
no-mesh/no-results state can be acknowledged as an empty panel, not as evidence
of a mesh/solution or engineering readiness. Directed highlight uses existing
selection, rejects hidden/missing targets, and never persists a physical change.
Requested configuration/inspection panel failures propagate to the display ack.

Business request IDs and display command IDs are separate. An applied save with
a later lost page remains applied plus pending/offline; it is not repeated or
claimed to roll back. `workbench_request_status` remains the recovery path for
uncertain business requests. Old acknowledgements cannot certify a newer save
or another Case. A new forwarding origin can rebind a task after its old page's
lease expires, not take over a live page belonging to another tab/task.

## Implementation Map

| Area | Files |
| --- | --- |
| Task/page lifecycle, events, guards | `backend/core/interaction_sessions.py` |
| Scoped HTTP boundaries | `backend/api/codex_bridge.py` |
| Existing writes, completion timestamps | `backend/core/case_configuration.py`, `backend/core/plugin_workspace.py` |
| Explicit MCP task/display tools, interactive write defaults | `plugins/openfoam-workbench/scripts/server.mjs` |
| Frontend protocol and cancellation generation | `frontend/src/lib/workbenchInteraction.js` |
| Homepage registration and status | `frontend/src/components/CodexConnection.vue` |
| Saved-state application via existing Case loader | `frontend/src/App.vue` |
| Local JSON/base/conflict state | `frontend/src/components/CaseConfiguration.vue` |
| Actual render completion | `Viewport.vue`, `StlPreviewCanvas.vue`, `ThreeViewport.vue`, `VtkMeshViewer.vue`, `VtkResultViewer.vue` |
| Saved inspection refresh and scoped identity | `CaseReadiness.vue` |

## Limits and Remaining Work

- Actual Mac Codex/browser and its right-side page host still require device
  acceptance. Linux evidence is not a substitute; the Goal remains active.
- Single backend process, 500 ms polling, no SSE or multi-worker scalability
  claim. Observation hashes bounded saved inputs and can cost more on large
  Cases; load testing and expired-session pruning are follow-up work.
- Duplicate-tab protection uses Web Locks on a secure/localhost origin. The
  tested Chromium supports it; unsupported/older browser fallback is not
  certified for duplicated sessionStorage tabs.
- Hidden/suspended pages cannot certify a render frame; they remain pending.
  Mesh/Results acknowledgement has synthetic real-VTK browser regression tests;
  remote Mac and large production result sets are not device-validated.
- Drafts survive Case switches within the live app, not arbitrary browser
  crashes. Resolve JSON and workflow conflicts explicitly; no automatic merge.
- Saved device/material/film intentions remain uncompiled engineering drafts,
  not generated physical dictionaries, regions, validated meshes or runnable CFD.
- No production deployment, commit, push, automated screenshots or arbitrary
  script execution. All existing unrelated edits remain intact.

Live acceptance command (creates only its own development draft and test grant):

```sh
cd plugins/openfoam-workbench
npm run build
OFW_ISOLATED_TEST=1 OFW_BACKEND_URL=http://127.0.0.1:8017 \
  OFW_UI_URL=http://127.0.0.1:5177 node tests/interaction-live.mjs
```
