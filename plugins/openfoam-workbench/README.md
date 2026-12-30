# OpenFOAM Workbench for Codex

## Open in the side panel

Send `/openfoam` on its own for the home page. If the composer opens its
menu first, select **OpenFOAM** and send. You can also search with `$openfoam`.
The older `/openfoam-workbench` text invokes the same launcher.
The host handles the Enter key. The launcher requests focus on the matching
tab and provides a link if the panel cannot be confirmed.

| After selecting the skill | Destination |
| --- | --- |
| `local` | The single saved local server |
| `pserver` | A saved server with that ID, name or SSH alias |
| `channel_flow_study` | The matching project on the selected server |
| `local channel_flow_study plan` | Its interactive Simulation Plan on the local server |

A one-time target leaves the saved server selection intact. An unpaired
local preview opens only its home page. Pair it before requesting a named Case.
If the selected SSH connection is unavailable, an empty request can open
the one verified local home. Explicit servers, cases and plans never switch.

The read-only `workbench_launch` tool checks the browser endpoint and returns
a URL. Opening a project leaves existing drafts, inputs and jobs alone.

## Install or update

Use Node.js 20 or newer on the machine running Codex. Extract
`openfoam-workbench-plugin-0.12.8-preview.zip` into a permanent folder.
Run these commands from the extracted folder containing `.agents`.

```sh
codex plugin marketplace add .
codex plugin add openfoam-workbench@openfoam-workbench-preview
```

For an upgrade, follow the [Windows and macOS update guide](../../docs/CODEX_PLUGIN_CLIENT_INSTALL.md).
Keep `~/.openfoam-workbench`, which holds the saved connections and device grants.
Start a new chat and check the client version with `workbench_status`.
A client update leaves existing Workbench servers and running jobs alone.

You can also give Codex this request with the path to your ZIP.

> 请安装这个 OpenFOAM Workbench 插件。保留现有连接和授权，在新版本里核对插件版本、
> 工具清单和可访问的工作区。只做只读检查，不创建算例或启动计算。

## Connect to a workspace

1. Ask Codex to list the saved servers and check the intended host. For a new
   connection, choose a local Workbench or an existing Linux SSH alias.
2. Verify the address and approve pairing on that Workbench. Use the existing
   SSH configuration. Keep credentials, private keys and pairing codes out of chat.
3. Check the workspace ID and select a Case by name. **Check Case** inspects
   saved inputs. Run a separate mesh check when needed.

Use a trusted machine or verified SSH connection. Keep the API off the public
internet. The connector can reconnect its own tunnel. Disconnect closes that
tunnel while jobs continue. Revoke removes authorization until you approve again.

## Try a review without changing a Case

| In Workbench | Ask Codex |
| --- | --- |
| Simulation Plan | “Open the electronics cooling Plan. Preview raising the second chip from 50 W to 80 W.” |
| Boundary Conditions | “Show me the inlet velocity and its units. Wait before changing anything.” |
| Sampling Locations | “Help me add a point from this screenshot. Ask if the depth is unclear.” |
| Parameter study | “Compare these saved design points and flag runs with missing results.” |

Right-click an item and choose **Reference in Codex**. Send the annotation
in the current conversation or paste its `WB-` reference. Browser drafts may
differ from the saved revision. Use **Follow Codex** for a visual review.
Step through one selection at a time, pause or take over. A pause affects
navigation only. Saving inputs, meshing and solving require their own approval.

## Recovery

| What you see | Next step |
| --- | --- |
| Setup or authorization pending | Verify the saved address and approve the intended workspace. |
| SSH unavailable | Check the configured alias, host identity and key or agent on this device. |
| Workspace mismatch | Compare the server and workspace IDs with the browser reference. |
| Revision conflict | Preserve the draft, reread the Case and preview the difference again. |
| Paused or conflicting selection | Check the current Case and visible target before resuming. |
| Job busy or outcome unknown | Inspect the existing operation ID and job logs before retrying. |

## Guides

- [Verify an installation](../../docs/engineering/PREVIEW_VERIFICATION.md) and [check the release notes](../../docs/RELEASE_NOTES.md)
- [Connect to Linux](../../docs/engineering/CODEX_STABLE_CONNECTION.md) and [use the browser editor](../../docs/engineering/CODE_SERVER_WORKSPACE.md)
- [Review saved settings](../../docs/AI_SETTINGS_SUGGESTIONS.md) and [check tutorial evidence](../../docs/engineering/TUTORIAL_EVIDENCE_WORKFLOW.md)
- [Plan a parameter study](../../docs/engineering/PARAMETER_STUDIES.md) and [inspect project environments](../../docs/engineering/PROJECT_ENVIRONMENT_PACKS_20261102.md)

## Maintaining the connector

`scripts/server.mjs` registers MCP tools and routes each request. Add connection
tools in `setupTools.mjs`, page and editor actions in `displayTools.mjs` and
Case operations in `caseTools.mjs`. Use `toolProtocol.mjs` for display checks,
preview and apply guards. Run `npm test` from the plugin directory.

For a browser reference, pass the returned `workspace_id` and `server_id` on
every subsequent Case, display, editor or job request. This pins the call
without changing the selected server. Calls without either ID use the selected
profile where supported. Renewing authorization must preserve workspace identity.

From a source checkout, run `npm ci`, `npm test` and `npm run build` inside
`plugins/openfoam-workbench`. From the repository root, run
`python scripts/package_codex_plugin.py` to build the portable ZIP. The ZIP
includes the runtime bundles, server sources and guides. It does not require
a client-side dependency install. See the [developer handoff](../../docs/engineering/CODEX_DEVELOPMENT_HANDOFF.md).
