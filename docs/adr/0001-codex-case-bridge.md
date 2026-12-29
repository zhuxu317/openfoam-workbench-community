# ADR 0001: Codex App Server as the Case session bridge

- Status: Accepted
- Date: 2026-08-16

## Context

PrepFOAM previously invoked `codex exec --ephemeral` for every Co-Pilot turn.
That discarded conversational continuity and could not hand a Case session to
an integrated Remote-SSH terminal. Physical Case state, UI sidecars, jobs and
chat also needed explicit source-of-truth boundaries.

## Decision

Use the installed Codex App Server over a current-user Unix WebSocket as the
single persistent session backend. Maintain one default thread per local
Case-binding, with portable Case UUIDs and a machine-local SQLite registry.
Both Workbench and Terminal resume that thread; a heartbeat-backed single-write
lease serializes mutating clients.

Build deterministic Case Context independently of the Codex protocol. Store
only portable derived context, policy and normalized activity in the Case.
Keep thread/session/socket/PID information in XDG local state. Actual OpenFOAM
files remain authoritative. Existing prepFOAM actions and job services remain
authoritative for mutations and runtime state.

Use a thin `AgentSessionBackend` protocol with one implementation,
`CodexAppServerBackend`. Preserve `codex exec --ephemeral` only as an explicitly
labelled fallback. Full bridge access is available only to trusted VS Code
workspaces; public browser requests cannot access it.

## Consequences

- Conversation continues across Workbench and remote Terminal without manual
  thread/socket handling.
- App Server restarts and missing threads have explicit recovery behavior.
- Copied and moved Cases cannot silently collide.
- The MVP holds the write lease for a Terminal's lifetime. Per-turn Terminal
  multiplexing would require a controlled terminal proxy and is deferred.
  Additional terminals wait; confirmed takeover interrupts only a verified
  Workbench turn or matching terminal process.
- Another agent backend may later implement the same small session interface,
  but no multi-provider framework is introduced now.

## Protocol basis

The implementation was verified against Codex CLI 0.147.0 and the official
App Server schema: `initialize`, `thread/start`, `thread/resume`, `thread/read`,
`thread/fork`, `turn/start`, `turn/interrupt` and notifications. Core behavior
does not depend on experimental methods.

References: [Codex App Server](https://developers.openai.com/codex/app-server/)
and [Codex CLI reference](https://developers.openai.com/codex/cli/reference/).
