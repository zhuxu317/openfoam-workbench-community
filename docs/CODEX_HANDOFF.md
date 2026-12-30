# Developer handoff

## 2026-12-31 · 0.12.8 preview

Begin in [Project](PROJECT_FIRST.md). The unbound plan library and a Case's
Simulation Plan have separate histories. Confirm a version before the
independent-copy dialog. Check the destination before accepting transferred
values. Expired or mismatched offers cannot replace a draft. Use a new
temporary workspace to test real writes, never a user's project.

See [tests](TESTING.md) and the [teaching host review](engineering/PROJECT_TRIAL_HOST.md).
The default app is web only. Treat recorded trials as startup evidence.
The desktop annotation gesture and the solver host need their own checks.

## 2026-12-29 · 0.12.7 developer preview

Start with [setup](../README.md#installation) and the [support matrix](SUPPORT.md).
Work on an isolated copy with separate cases. The launcher prints the
verified loopback URL and owns its two child services until Ctrl+C. No
maintainer host, port, case, credential or desktop application is assumed.

Run [fast and core checks](TESTING.md) and test the production VTK reader
against a compiled frontend. Use the first channel exercise on a fresh home
directory. Check both narrow and wide layouts, keyboard input and both languages.
Do not auto-install CAD or solver software. Keep case writing, native input
preparation, mesh generation, solver execution and public release separate.

## Release checks

The public snapshot starts with a fresh Git history. Recreate the offline
HTML with `scripts/package_demos.py`. Run the gallery test on the packaged
file as well as the checkout. Check the tutorial receipts, upstream notices
and package contents again when replacing assets. Keep the private history,
generated cases and host settings outside this repository.

## Current limits

- The Ventola review used imported OpenFOAM v2306 mesh evidence. A managed
  end-to-end run needs a separately approved compatible Linux host.
- Verify the 75,731 air wall faces and 1,560 aluminium wall faces by full
  region and patch ID. Selection sets live in `.prepfoam/regional-selections.json`.
- The browser can prepare a Codex reference. Chat submission and tool
  authorization belong to the paired host.
- Consult [open tasks](TODO.md) and [third-party notices](../THIRD_PARTY_NOTICES.md)
  before distributing the build.
