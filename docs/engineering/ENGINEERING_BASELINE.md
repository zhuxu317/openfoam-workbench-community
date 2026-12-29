# Engineering baseline: instance, write, module and release boundaries

This is a source checkpoint, not a claim that every legacy writer is conflict-safe.
The original Workbench Case root and this development root remain separate. Do
not migrate or delete Cases as part of a service cleanup.

## Instance ownership

- Supported launchers set `PREPFOAM_INSTANCE_LOCK=1`. Startup takes a nonblocking
  advisory lock at `<cases_root>/.prepfoam/backend.lock` and refuses a second
  backend on that Case root. Lock lifetime follows the backend process.
- `/health.runtime` and `/api/codex-bridge/info.runtime` report the server
  release, source commit, first-read tracked-dirty state, actual Case root,
  configured ports, frontend mode and
  build fingerprint if an immutable preview build is configured. `unknown` and
  `not_enforced` are deliberate values, not successful verification.
- A raw `uvicorn` launch without the lock setting is outside this singleton
  contract. code-server and external tools do not take the backend lock.
- A Vite dev server has no immutable frontend build; its identity reports
  `mode=dev` and a null build hash. A preview service hashes its manifest.

## Input write protection

- The versioned configuration executor already checks `case_id`, revision and
  request ID. The current OpenSCAD UI also sends an expected Case revision for
  source previews, parameter updates, module removal and mesh submission. A
  mismatch returns 409 before those operations start. The mesh worker checks
  captured input hashes again on startup.
- Solver dictionary edits use the shared Case lock and a file revision. The
  validated writer now rechecks that file after `foamDictionary` validation and
  before replacement; a code-server save during validation is preserved with
  HTTP 409. The Simulation Tree related-source editor uses the same lock and
  writer. blockMesh dimensions/AI edits recheck source hashes after staging,
  and formal staged mesh installation checks the mesh recipe under a Case lock.
- These guards are optimistic checks, not an atomic transaction with an
  external code-server save. Older callers may omit `expected_revision`.
  Changes during a running mesh are not comprehensively prevented.
- Solver preparation, CAD/FreeCAD import and other legacy writers still need
  an entrypoint-by-entrypoint audit before claiming that
  graphical forms and code-server can safely edit the same files concurrently.
  Until then, review the current disk revision and diff before regenerating.

## Bounded module extraction

`backend/core/solver_log.py` now owns pure solver residual parsing/downsampling;
`backend/core/openscad_csg.py` owns pure CSG primitive parsing used by both
OpenSCAD preview and Case loading; `frontend/src/lib/scadParameterHints.js`
owns pure OpenSCAD parameter hints.
Behavioral tests lock these functions. The large `solver.py`, `openscad.py` and
`Viewport.vue` modules remain otherwise intact. Future extraction should follow
characterization tests for each handler before moving stateful code.

## Release contract

`release.json` is the release version record. The packager checks frontend and
plugin package/lock/manifest versions against it before creating an archive,
then includes the record in server and marketplace bundles. Runtime identity
reports the running server version and source commit separately; a matching
version string alone does not prove that a Mac plugin or a service was updated.
New archives are never written over existing exports.

## Baseline acceptance

Before committing a new baseline, run backend discovery, frontend unit/typecheck/
build, plugin tests/build, package tests and `git diff --check`. Confirm listener
ownership and compare running `/health.runtime` to this checkout after a
controlled development-service restart. Do not infer CFD readiness from these
software tests; no solver or mesh is launched in this baseline.
