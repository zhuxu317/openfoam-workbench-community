# Verify a Workbench preview

Keep generated data outside the installation. Set PREPFOAM_CASES_ROOT,
PREPFOAM_JOB_DB and PREPFOAM_PLUGIN_DB to the preserved workspace and
database locations. Back up the existing SQLite databases with the SQLite
backup API before switching a service. Check for active tasks. Reuse an
existing job database only with the workspace that owns its paths.

For a built preview, set PREPFOAM_FRONTEND_MODE=preview on the backend,
set PREPFOAM_FRONTEND_PORT and PREPFOAM_BACKEND_PORT to the actual ports
and point the web proxy at the same backend with PREPFOAM_BACKEND_URL.
An immutable deployment may supply its file manifest digest through
PREPFOAM_SOURCE_SHA256. The running service reports that configured digest.

Run this from the installed source directory, adjusting the two example ports.

```sh
python3 scripts/verify_preview.py --port 18120 --backend-port 18121 --cases "$PREPFOAM_CASES_ROOT"
```

The check compares both homepage URLs and the main script byte for byte,
then checks the API, manifest, case root, job history and workspace identity.
Compare the returned Case list and workspace ID with the previous installation.
A live /health endpoint alone is insufficient. Use /api/ready to isolate failures.
A saved Codex profile needs its own user approval to access a workspace.
Keep credentials and pairing codes out of verification records.

For a copied Case, request GET /api/case/input-fingerprint with its
URL-encoded case_path on each installation. Compare native_sha256 for
0, 0.orig, constant and system, then content_sha256 for those files plus
tracked Workbench sidecars. Inspect files to explain a mismatch. Linked
inputs must be resolved separately. Installed libraries, external includes,
calculation results and workspace credentials are outside this comparison.
A matching transfer digest never replaces the local revision required for
edits, previews or run approval.
