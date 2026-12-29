# Codex Case Bridge security

## Trust boundary

Full bridge mode is restricted to a trusted VS Code workspace. The extension
runs on the Remote Extension Host and contacts remote FastAPI over loopback.
The Webview never receives authentication secrets or directly opens the Unix
socket. Backend workspace headers are accepted only from a loopback client and
all Case paths are canonicalized against the selected root.

The public browser demo cannot request a persistent session, obtain a
thread/socket descriptor, open a host terminal, submit scheduler work, or use
an arbitrary Case path through bridge endpoints. Its Codex calls remain the
existing restricted ephemeral path and are labelled accordingly.

## Local state

Thread/session IDs, endpoint, daemon PID and machine-local Case bindings are
stored in the current user's XDG state directory, not in the Case. The registry
and Unix socket are mode 0600; their parent is mode 0700. The App Server listens
only on a Unix socket and never on a public TCP interface.

## Portable Case data

Case agent files contain derived scientific/workflow context and normalized
activity/provenance. The writer removes credentials, bearer tokens, local
thread/turn/session identifiers and socket paths, rotates large JSONL logs, and
never records model hidden reasoning. Existing user `AGENTS.md` content is
preserved around the managed block.

## Execution and approval

Workbench turns use Codex to propose/read and continue through existing typed
prepFOAM operations; they deny direct command/file approval requests. Terminal
Codex follows the user's normal interactive Codex approval policy. A persistent
single-writer lease prevents Workbench and Terminal from mutating the same
thread concurrently, including while approval is pending.

The bridge does not weaken existing OpenFOAM safeguards: dangerous Tutorial
directives, untrusted `blockMesh` execution, mesh replacement, solver runs,
scheduler submission and destructive actions keep their existing confirmation
and validation gates.

## Reporting security issues

Include prepFOAM/Codex versions, event types and redacted errors. Do not attach
the registry database, App Server socket, authentication files, complete
environment dumps, private RoomPlan scans or unredacted Case content.
