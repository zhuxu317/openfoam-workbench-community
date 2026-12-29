# Workbench Development Handoff

## Integrated 0.11.9 baseline

Project Add System supports declarative plugin types, repeated instances and
typed file exchange. Each instance has its own workspace; parameters/design
variables are opt-in. Use the generic custom_systems action for saved catalog,
request, preview/save and inbox record. Harness shares these definitions.
External CAD operation requires a separately available tool; Workbench does not
execute imported plugin repositories. Neutral exports can open a Studio draft;
active geometry adoption remains explicit. Native Results, named Scenes and
module status advice are integrated. See the packaged CUSTOM_SYSTEMS_0119.md.


## Friendly external references (0.9.2)

AI suggestion uses one short WB reference for any saved tree/setting target. The browser host owns editing/submission; accepted only validates an annotation, and durable preparation has a separate ready/error status. No hidden metadata or automatic chat sending. Fallback offers explicit Copy/Add and collapsed Details.

Installed 0.8.1 generic `workbench_execute` can resolve a reference after the server adopts 0.9.2. Query `workbench_catalog` without guessing a Case, then execute:

```json
{"case_id":"WB-<22-character-token>","expected_revision":"0000000000000000000000000000000000000000000000000000000000000000","request_id":"fresh-read-id","preview":true,"confirm":false,"headless":true,"action":{"kind":"resolve_settings_reference","reference":"WB-<22-character-token>"}}
```

This envelope is strictly read-only. It resolves the original authorized workspace/Case and returns exact request/base/hash/target, lifecycle/stale status, supported settings and compact saved advice. It cannot apply using the token or zero revision. Missing preparation is not a delivered/ready request; retry the original frozen preparation or select a fresh target. Never select a pending task globally or infer the original Case from current UI. The source plugin skill describes this recipe; the old generic tool already accepts it, so no new installed named tool is needed.

Canonical snapshots stay internal (1 MiB ceiling); external AI context is at most 12 KiB and excludes long geometry/source text. Large FM configurations support advice only. Automatic canonical settings application remains restricted to the existing eligible laminar pimpleFoam box Mesh/Solver keys, with exact explicit human chat confirmation and clean fresh linked/native/revision guards. No new physics, native preparation, mesh or solve capability. Other targets require manual review or separately advertised controlled tools and confirmation.


Reference revision: 1. This is packaged guidance, not a live server-source audit.
Use it when the user reports a product defect or asks what the Linux maintainer
should change. Answer in the user's conversation language.

## Responsibility and Ground Truth

The client-side Codex reproduces user-visible behavior with authorized tools and
collects evidence. The source maintainer diagnoses and tests changes in the
development repository. Neither side automatically receives the other's chat.
Do not edit the installed plugin cache or treat a bundled source ZIP as the
current server. A server version alone does not identify dirty development code.

| Concern | Source ownership / investigation entry |
| --- | --- |
| Plugin tool names and payloads | `plugins/openfoam-workbench/scripts/server.mjs` |
| Connection and SSH lifecycle | `plugins/openfoam-workbench/scripts/connection.mjs` |
| Authorized HTTP boundary | `backend/api/codex_bridge.py` |
| Saved engineering configuration | `backend/core/case_configuration.py` |
| Task/page/revision binding | `backend/core/interaction_sessions.py`, `frontend/src/lib/workbenchInteraction.js` |
| Engineering draft display | `frontend/src/components/CaseConfiguration.vue` |
| Geometry rendering | `frontend/src/components/Viewport.vue`, `StlPreviewCanvas.vue`, `ThreeViewport.vue` |
| Display colors | `frontend/src/utils/patchColors.js`; explicit display overrides may take precedence |
| Static inspection | `backend/core/case_inspection.py`, `backend/core/case_check.py` |
| Engineering constraints | Selected Case Harness under `harness/`; never assume a demo applies |
| Maintainer checkpoint | `docs/CODEX_HANDOFF.md`, newest `docs/JOURNAL.md`, `docs/TODO.md` |

These are maintainer lookup hints, not evidence that the client has read the
connected source. Do not invent source lines or expose arbitrary server files.
Harness owns conditional engineering guidance, not UI bug workarounds. Case
configuration owns dimensions, units and parameter provenance; product code owns
generic rendering, persistence, authorization and failure semantics.

## Collect With Existing Tools

1. Call `workbench_status`. Record only version, protocol, workspace identity and
   nonsecret connection information actually returned. Strip query parameters
   from shared browser URLs; omit verification codes and authorization data.
2. Resolve an explicit Case using `workbench_list_cases` / `workbench_open_case`.
   Read `workbench_get_configuration`, `workbench_get_harness` and
   `workbench_get_action_catalog` only for that Case. Do not dump the entire
   configuration or proprietary source material into a public issue.
3. Query `workbench_ui_status` with this task's `client_session_id` when known.
   Preserve workspace, binding version, Case and saved/displayed revision as
   returned. A live page is distinct from a published visual capture.
4. Use `workbench_request_status` for known requests, or `workbench_operations()`
   and retain only records matching the explicit Case. That tool takes no Case
   argument. Do not repeat writes. Record operation status
   separately from UI status. Reads at different revisions are not one snapshot;
   label inconsistent evidence and re-read or stop conclusions.
5. For visual evidence, ask for a user-provided screenshot or explicit permission
   to read the selected published view using `workbench_views` and
   `workbench_get_viewport`. Check its Case, revision and age. No automatic capture
   or selection of an arbitrary tab. If unavailable, record unavailable.
6. Only run `workbench_check_case` when static engineering evidence is relevant.
   It does not inspect pixels, run checkMesh or certify a renderer. Browser/GPU
   details, UI build hash and current server source fingerprint may not be
   exposed by existing tools: keep them unknown rather than substitute versions.

No diagnostic step changes geometry, launches a model/solver, reads credentials,
or creates a new task/Case merely to inspect the current one. Do not request raw
credential files, private keys, SSH config dumps, unrestricted logs or full chat
exports. Inspect any approved attachment for secrets before sharing it.

## Handoff Template

Use a short Markdown report in chat or a user-approved local output directory.
There is no server issue store in this release. Keep large/private evidence local;
share only reviewed excerpts. Unavailable fields remain `unknown` / `unavailable`.

```text
Title:
Observed at (include timezone):
Client OS / Codex version / plugin version:
Server version / protocol / workspace_id:
Server source fingerprint (or unknown):
UI build fingerprint (or unknown):
Case name / case_id:
Task / UI session / binding version:
Input / saved / displayed / screenshot revision:
request_id / operation_id:
Operation status / UI status:

Steps to reproduce:
Expected:
Observed:
Confirmed facts (each with tool result or reviewed attachment):
Hypotheses (not verified root causes):
Missing evidence / conflicting revisions:
Relevant source ownership (lookup hints only):
Evidence shared with user consent:
Data and operations that must remain unchanged:
Proposed isolated regression test:
Maintainer result / changed build / client retest: pending
```

The maintainer links the fix and regression result to this same record. The
client then retests the same explicit Case/revision, or documents why a copy is
needed. Never overwrite the original evidence with later results.

## Rendering Reports

Keep four claims separate: configuration saved; correct revision displayed;
visual quality inspected; CFD ready. `synced` proves only the display protocol's
acknowledgement, not all four claims. Name-based palette fallback, transparent
materials and overlapping geometry are possible investigation directions, not
confirmed causes from a screenshot alone. Check the actual renderer and display
overrides. Never move boxes, rename physical identities or alter dimensions to
hide a display defect. A minimal synthetic array can be used by the maintainer
for an isolated regression after collecting the original evidence.

## Planned, Not Available

`workbench_get_project_context` and `workbench_export_diagnostics` are proposed
read-only tools, NOT tools provided by this Skill update. Do not call or claim
them. Use advertised tools above until implemented, authorized and tested.
Do not bypass missing background access with arbitrary remote Shell or paths.

Contextual settings requests: select an exact suggestion_request_id from the user's
Workbench handoff; read the Case action catalog/settings_proposal_schema, then retrieve
that request and stage a schema-matching proposal. Source convenience tools are
workbench_get_settings_request/workbench_stage_settings_proposal. Existing-tools clients
can use explicitly requested metadata-only headless workbench_execute with kinds
read_settings_request/stage_settings_proposal. Never scan for a global pending task or
infer approval from response text. Show options and obtain explicit exact human
confirmation in the current chat; use the catalog-typed apply_settings_proposal through
existing workbench_execute with confirm=true, exact request/base/draft/target/digest,
confirmed_changes and actual human_confirmation, plus synced clean client_session_id/
binding_version (headless=false). This saves canonical settings without another browser
Apply/Save click and reports saved revision versus UI synchronization separately. Native
manual conflicts and dirty drafts block; never auto-save/discard/reload to bypass them. Proposals are immutable; cancelled/archived requests
cannot stage/apply. See docs/AI_SETTINGS_SUGGESTIONS.md in the source checkout.


Mesh browser annotations carry flat metadata `case_id`, `base_revision`, `target_kind`,
`target_id`, `suggestion_request_id`. Use that exact selected identity; never choose the
latest pending request. Read the advertised Case catalog and request via typed tools,
or installed0.8.1 `workbench_execute` with exact `case_id`, `expected_revision` from
`base_revision`, fresh operation request_id, `headless:true`, and action
`{kind:read_settings_request,suggestion_request_id:...}`. This handoff explicitly scopes
background access to metadata retrieval/staging. Stage the strict proposal with
`preview:false` and a new operation ID using `stage_settings_proposal`; no Case input
writes or fake approval. The user's actual annotation/comment is authoritative over
the initial question stored in request context. Browser request acceptance is not chat
submission. Stage-only remains non-applying. Application requires subsequent explicit
human chat confirmation and the exact guarded non-headless operation above. A different
chosen option needs a fresh exact target request if this request already holds an immutable
proposal; prose options do not need premature staging. No installed-cache/version change.
