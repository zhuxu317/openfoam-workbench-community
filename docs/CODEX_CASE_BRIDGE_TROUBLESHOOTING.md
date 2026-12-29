# Codex Case Bridge troubleshooting

## The badge says Ephemeral

Persistent sessions require all of the following:

- the Workbench is running inside the VS Code extension, not the public browser;
- the VS Code workspace is trusted;
- the selected root is a valid OpenFOAM Case;
- FastAPI is reachable from the remote Extension Host;
- `codex` is installed, logged in and supports App Server remote transport.

Open the **prepFOAM** Output Channel and run **prepFOAM: Check Backend**. Then
run `codex --version` and `codex app-server --help` in the remote terminal.
An ephemeral fallback is labelled explicitly and is not a shared session.

## The thread is busy

Only one mutating client may own a thread. Finish or interrupt the active
Workbench turn, or exit the integrated Terminal Codex. A waiting approval keeps
ownership intentionally. If a client crashed, its heartbeat expires and the
lease becomes reclaimable. A newly opened prepFOAM Terminal waits rather than
failing. **Take over** requires confirmation and only interrupts a process that
the bridge can verify belongs to this Case/thread; otherwise it refuses. Do not
start a second raw `codex resume` process to bypass this guard.

## `no rollout found` when opening Terminal

An App Server thread can exist before its first turn has created a resumable
rollout. Older bridge builds checked only `thread/read`, so the error appeared
during TUI startup. Current builds detect this state, create one read-only
`PrepFOAM Case linked` initialization turn, verify `thread/resume`, and open the
same thread. Use the Sidebar **Open Linked Codex** action after Reload Window;
do not copy the raw thread ID into `codex resume`.

## Recovered into a new thread

The local binding existed, but Codex could not read its thread. PrepFOAM keeps
the Case usable, marks the old binding orphaned and creates a new thread from
the current deterministic context. The physical Case files are unaffected.

## Terminal opens in the wrong place

Use the prepFOAM command rather than constructing the resume command manually.
The extension canonicalizes the active remote Case and supplies it as both the
terminal working directory and Codex `-C` directory. If the selected folder was
moved, refresh/select the Case again.

Typing `link PrepFOAM` inside a separately started plain Codex refreshes its
understanding from the Case context and real dictionaries, but cannot change
that already running TUI's transport into the shared thread. Exit it and use
**Open Linked Codex** when conversational continuity is required.

## External changes are not visible

Save the editor buffer, then check that the modified path is under `0/`,
`0.orig/`, `constant/`, `system/`, a recognized geometry source, or a prepFOAM
workflow sidecar. Use **prepFOAM: Refresh Case** if the watcher was unavailable.
The context revision should advance after a real source hash change:

```bash
./prepfoam context --case "$PWD" --json
./prepfoam diff --case "$PWD" --json
```

When the GUI has uncommitted local state, choose Reload, Compare, Keep local or
Cancel from the conflict prompt; no external edit is silently overwritten.

## App Server diagnostics

Runtime metadata and logs live below the current user's XDG state directory,
normally `~/.local/state/prepfoam/app-server/`. The socket and SQLite registry
must be mode 0600 and the parent directory mode 0700. Do not paste their full
contents into issue reports. Remove secrets and use the prepFOAM Output Channel
plus the final lines of the App Server log.

The bridge does not kill an App Server merely because one Workbench closes;
other terminals or windows may still use it. A stale PID/socket is replaced
only after process identity and health checks fail.
