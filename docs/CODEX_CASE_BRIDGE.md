# PrepFOAM Codex Case Bridge

The Codex Case Bridge lets the prepFOAM Workbench and an integrated VS Code
terminal continue one persistent Codex conversation for the active OpenFOAM
Case. It is available only from a trusted VS Code workspace. The public browser
demo keeps the existing restricted, ephemeral Co-Pilot path and cannot obtain
the local App Server endpoint or open a host terminal.

## User workflow

1. Open an OpenFOAM Case root with VS Code Remote-SSH. It must contain
   `constant/` and `system/controlDict`.
2. Trust the workspace, open the prepFOAM Activity Bar, and open the Workbench.
3. Use AI Co-Pilot normally. The `Shared session` badge means turns use the
   Case's persistent Codex App Server thread. `Ephemeral` means the bridge is
   unavailable and the legacy one-turn fallback is active.
4. Select **Open Linked Codex · Resume AI Co-Pilot** in the Sidebar, between
   Case Status and Case Files. The equivalent Command Palette action is
   **prepFOAM: Open Codex in Terminal**. The extension validates the active Case,
   creates a remote terminal in that directory, and resumes the same thread.
   No thread ID or socket path needs to be copied.
5. Exit Terminal Codex before starting a new mutating Workbench turn. The MVP
   holds one write lease for the terminal lifetime, so a second client receives
   a clear busy response rather than writing concurrently. A Terminal opened
   while Workbench is busy waits for ownership and can be cancelled with
   Ctrl-C. The Workbench offers a confirmed **Take over** action; it interrupts
   an identified active turn/process and never releases an unverifiable live
   Terminal lease.
6. Changes under `0/`, `0.orig/`, `constant/`, `system/`, geometry sources, or
   workflow sidecars are detected by the extension. The Workbench refreshes
   the Case context and invalidates case-scoped derived views. Unsaved GUI state
   causes a Reload/Compare/Keep local/Cancel conflict prompt.

If PrepFOAM created a persistent thread before it had any conversation turn,
Codex App Server can report that the thread exists while the TUI reports
`no rollout found`. Terminal handoff now detects this state, performs one
read-only initialization turn, verifies `thread/resume`, and then opens the
same thread. It does not modify OpenFOAM files.

Starting plain `codex` inside a Case is a different conversation. The managed
Case `AGENTS.md` recognizes the phrase **link PrepFOAM** and instructs that
Codex to re-read `.prepfoam/agent/context.md`, `policy.md`, and the actual Case
files. This is useful for synchronizing Case state, but only **Open Linked
Codex** resumes the actual AI Co-Pilot conversation and participates in the
single-writer lease.

When the shared thread is idle, **Fork** preserves the current conversation in
a new active thread and **New** deliberately starts a clean Case thread. Both
actions require confirmation. If a stored thread disappears unexpectedly, the
automatic recovery path is used instead.

## Source-of-truth boundaries

| State | Source of truth |
|---|---|
| Physical Case | Actual files under `0/`, `constant/`, and `system/` |
| UI workflow and provenance | Existing prepFOAM sidecars in the Case |
| Derived agent snapshot | `.prepfoam/agent/context.json` and `context.md` |
| Conversation and active turn | Codex App Server thread on the remote user account |
| Thread binding and write lease | User-local XDG state SQLite registry |
| Mesh/solver/render execution | Existing prepFOAM job service and scheduler |

Chat is never evidence that a file was written, a mesh passed, or a solver
finished. Context is rebuilt deterministically from files, sidecars, validation
evidence, jobs and results.

## Files added to a Case

Opening a Case through the bridge creates or updates:

```text
AGENTS.md
.prepfoam/agent/
  manifest.json
  context.json
  context.md
  policy.md
  activity.jsonl
  provenance.jsonl
```

`AGENTS.md` receives one idempotent managed block; existing user text is
preserved. `manifest.json` contains a portable Case UUID, schema revisions and
detected software versions. Thread IDs, session IDs, socket paths and
credentials are never written to these portable files. Activity/provenance
logs are size-bounded, redact credentials, omit hidden reasoning and record
only normalized visible events.

## Command-line interface

The root launcher uses the active Python environment when possible and falls
back to `micromamba run -n visioncfd`. Override it with `PREPFOAM_PYTHON`.

```bash
./prepfoam status --case "$PWD" --json
./prepfoam context --case "$PWD" --json
./prepfoam validate --case "$PWD" --json
./prepfoam diff --case "$PWD" --json
./prepfoam agent status --case "$PWD" --json
./prepfoam agent thread --case "$PWD" --json
./prepfoam agent open --case "$PWD"
```

Read commands write data only when the Case agent context must first be
materialized or refreshed. `validate` exits with 2 for validation errors and 1
for invalid input or runtime failure. `agent open` is the same remote terminal
handoff used by the extension.

## Recovery

The remote lifecycle manager starts `codex app-server` on a mode-0600 Unix
socket below the current user's XDG state directory. An existing healthy
daemon is reused. App Server restart preserves a valid Codex thread because
the thread is stored by Codex; the bridge reconnects and resumes it. If a
binding refers to a missing thread, it is marked orphaned, a new thread is
created from current Case context, and the UI reports **Recovered into a new
Codex thread**.

A copied Case carrying the same portable UUID is assigned a new identity when
both paths coexist. A moved Case is rebound when the old path no longer exists.
This prevents two live copies from silently sharing a thread.

## Future extension

Only `CodexAppServerBackend` exists today. A deliberately small
`AgentSessionBackend` boundary separates session transport from Case Context,
typed prepFOAM operations, activity events, file watching and terminal
orchestration. Another session backend can be added later without changing
those services. There is no Claude backend, provider selector, generic MCP
server or speculative capability framework in this implementation.

See [troubleshooting](CODEX_CASE_BRIDGE_TROUBLESHOOTING.md),
[security](CODEX_CASE_BRIDGE_SECURITY.md), and
[ADR 0001](adr/0001-codex-case-bridge.md).
