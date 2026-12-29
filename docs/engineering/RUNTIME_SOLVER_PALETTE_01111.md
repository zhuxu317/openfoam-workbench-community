# Runtime-bound solver palette — 0.11.11

The Project solver palette follows the **saved Case environment**, rather than
the three historical SimpleFOAM, FireFOAM and FOAM Analysis display cards.
The canvas cards and their saved layouts remain compatible; other applications
continue to use the generic FOAM Analysis workspace.

The already observed saved-Case evidence revision also refreshes the catalog
and the environment button's saved-version label. This covers same-Case changes
made by external Codex/API clients without another polling loop. Repeated status
observations with the same revision do not re-probe. Environment editing retains
its existing draft and base revision: an external binding change updates the
saved label, invalidates the old preview and asks the user to refresh saved state
before reviewing/saving again. Refresh retains the draft. Ordinary input saves
also preserve it; the native revision-conflict protections remain unchanged.

## User flow

1. Save an environment binding in Project. Viewing a draft runtime selection does
   not change the palette or server default.
2. The sidebar shows the runtime version/channel, the observed program count,
   the current application and a short list of common installed solvers.
3. **Browse all solvers** opens searchable, categorized installed programs.
   The same dialog is available from the toolbar when the sidebar is hidden in
   a narrow window. Custom solver System instances retain their sidebar entries.
4. A selected entry explains its integration scope. The saved application's
   entry can open its existing Setup workspace. Other entries lead to choosing
   an existing Case or browsing/importing an example; browsing never changes
   the current application or starts a computation.

The first label proves executable presence only. Existing profile adapters and
prepared-native startup preflight are separate observations. Actual models,
native inputs, capability packages, resource admission and execution guards
remain authoritative. The palette does not expand the managed physics scope.
Stock fireFoam discovery does not restore FM FireFOAM execution support.

## Discovery and identity

`GET /api/solver/runtime-catalog?case_path=...` resolves the authorized Case with
the existing path boundary. It returns canonical `case_path` and an exact
`requested_case_path` echo so legal aliases/trailing slashes remain usable.
The frontend requires the exact requested echo and rejects old generations
after Case changes or environment saves.

The reader validates the saved environment through `bound_runtime`, including
the application, pinned packages and runtime fingerprint. It derives the bin
directory from that verified application's path. Names come from that same
installation's `META-INFO/manifest*.txt` solver paths or actual solver
`Make/files` executable declarations, intersected with owned executable files.
It does not classify every binary or every `*Foam` name as a solver. Binary-only
installations lacking both sources and manifests can use literal stock tutorial
applications; this evidence and its incomplete coverage remain visible.

Metadata reads and source/tutorial traversal are bounded. External symlinks are
excluded. Each request performs fresh discovery; there is no persisted or
cross-runtime cache. `catalog_revision` binds observed source metadata, binary
stats and the verified runtime fingerprint. A stale or failed binding produces
an explicit empty list, rather than retaining old apparent availability.

The authenticated Case-ID endpoint is
`GET /api/codex-bridge/cases/{case_id}/solver-catalog`, exposed by the read-only
`workbench_get_solver_catalog` plugin tool. It shares the same payload builder.
Installing this source does not update an already installed plugin cache.
