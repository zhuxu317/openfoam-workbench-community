# Project environments and packages — staged implementation, 2026-11-02

The user approved Project-level environment/capability/knowledge management and
retired FM FireFOAM support. Supported stock OpenCFD targets are the five annual
June releases v2206, v2306, v2406, v2506 and v2606. When a package is
labelled RC, require explicit acceptance before binding it.

## Stage 1: Case environment binding

Project's Environment button opens a Runtime / Capability packages / Knowledge
packages manager. The binding is Case-owned, not a server-wide default and not
an independent binding for each card sharing the same Case. Runtime aliases are
host-local; exported bindings require identity review when moved to another host.

The host inventory includes explicitly configured roots and existing installations
under /data/openfoam/openfoam<VERSION>. No client-supplied directory is sourced.
The optional PREPFOAM_OPENFOAM_ROOTS JSON map remains supported. No live .env,
server default selector or active service has been changed by source development.

Preview checks the literal saved application, declared source version, actual
runtime identity, owned executables and required packages. Saving uses both an
independent environment document revision and current Case revision, checks idle
state and recomputes the exact preview. It changes only .prepfoam/environment.json.
It never rewrites native dictionaries or starts a task. Corrupt documents remain
untouched; conflicts retain the browser selection and support draft export.

Bindings pin distribution/version/patch/build label, executable/library identity
fingerprint, selected packages and their exact versions/hashes. Source revision
tracking includes the binding. The existing bounded native startup rechecks the
binding and includes its complete record in the frozen plan and run manifest.
Readback/status retains historical job evidence rather than reinterpreting it
using a newer selection. Package or runtime changes require another preview.

Existing unmanaged, unbound native startup retains its prior stock-v2306 fallback.
Bound startup selects the Case's actual installation across the five targets.
Managed source writers only use a matching adapter version and bound installation;
managed preparation and the dedicated geometry mesher reject a different runtime
instead of silently using global defaults. Their existing narrower qualification
and model constraints remain in force.

An explicitly different declared Case version is rejected with a migration message.
This release does not implement dictionary conversion or a migration-copy wizard.
Use an independently reviewed migrated Case, not a version-label change.

## Stage 2: Declarative capability packages

Bundled, versioned packages cover native flow, RANS inspection, VOF, CHT and stock
fireFoam inspection. Each declares applications, supported versions, scope and
qualification limits. RAS dictionaries require the RANS package; VOF/CHT/stock
fire applications require their corresponding package. Adding or removing native
models after binding invalidates an insufficient selection at the execution gate.

Package loading selects existing reviewed adapters and input checks. It does not
install Python, download executable plugins, grant GPU support, convert fields,
claim model convergence or broaden stock fireFoam into a generic native startup.
Current Case Knowledge/report review remains a separate evidence workflow.

FM profiles are omitted from new solver selection and always unavailable for
execution. Explicit requests and native writes/preparation for recognized FM Cases
are rejected. Old profile records, raw dictionaries, results and audit code remain
readable. A stock Tutorial version of2306 alone no longer identifies it as FM.

## Stage 3: Pinned knowledge reference packages

Each target version has a first-party reference-index package: its official release
overview plus concise native-dictionary/residual-control references. Cross-version
reference entries explicitly retain their documented source version. These are
reference indexes and brief guidance, not a downloaded full-text/RAG library.

Selections persist with hashes and are available through /case/environment/knowledge
and the Case context solver.project_knowledge field. Reference packages grant no
execution authority. Tampered/stale reference contents are excluded from active
agent context. The existing evidence-frozen report-derived .prepfoam/knowledge.json
and its named-reviewer requirements are unchanged.

## API and UI boundaries

- GET /case/environment: inventory, package catalog, saved binding and revisions.
- POST /case/environment/preview: exact input/runtime/package review.
- POST /case/environment/save: guarded metadata-only application.
- GET /case/environment/knowledge: bounded pinned reference context.

The client scopes requests/drafts by Case and discards obsolete responses. No
environment action invokes common Save Case or writes a solver dictionary. After
save, the App refreshes existing Case identity observationally and retains other
drafts. The previous separate Solver runtime inspector is replaced by this Project
entry to avoid competing version selections.
