# Cross-Client Development Handoff and Plugin Delivery

Status: guidance and marketplace export implemented; context/diagnostic APIs and
automatic personal-client updates are not implemented. No publication or server
deployment is implied. Reviewed on 2026-09-21 against Codex CLI 0.155.1 and the
official sources below. Mac device update acceptance remains outstanding.

## Scope and Immediate Workflow

The development repository owns this design; no new GitHub repository is created.
Mac Codex collects evidence through the connected workspace; Linux Codex reads
the actual source, reproduces in isolation and implements reviewed fixes. The
shared artifact is a versioned issue report, not shared chat memory or unrestricted
repository access. No vector database or full source dump is needed.

The plugin's [handoff reference](../../plugins/openfoam-workbench/skills/workbench/references/development-handoff.md)
contains the current source-ownership map, existing tool sequence, privacy rules
and report template. SKILL.md routes product-defect requests to it. The packager
includes Markdown references; this reference must survive ZIP and marketplace
delivery. Packaged background is a versioned hint, not live server evidence.

1. Client collects explicit workspace/Case/task identities, saved/displayed
   revisions, operation outcome and user-approved visual evidence.
2. Separate observed facts, hypotheses and missing evidence. `applied`, `synced`,
   visually inspected and computationally ready are independent statements.
3. Maintainer reads AGENTS/handoff and the actual dirty worktree. Record HEAD plus
   a scoped source fingerprint; HEAD alone cannot identify uncommitted changes.
4. Reproduce in a fixture or authorized input-only copy. Do not alter original
   Cases, rename physics to fix colors, or change dimensions to hide fragments.
5. Link source change, tests and build to the original report. Client retests on
   Mac; a Linux browser test cannot substitute for that result.

## Proposed Read-Only Interfaces

These are an implementation backlog, not part of the current MCP schema.

| Proposed tool | Contract |
| --- | --- |
| `workbench_get_project_context(topic)` | Bounded allowlisted topics such as connection, display, configuration and inspection; actual server build/source identity; document revision/hash and relevant ownership links |
| `workbench_export_diagnostics(case_id, ui_session_id)` | Explicit authorized Case and optional owned UI session; bounded report with evidence identities, read consistency and separate operation/display/visual/physics status |

Reuse existing product context and architecture documents rather than create a
second set of capability rules. Current architecture and source documentation
are not automatically safe to disclose: curate product-facing sections; do not
export full JOURNAL/AGENTS, machine paths, credentials, proprietary Case inputs,
raw stderr, uploaded papers or chat transcripts. No caller-supplied server path.

Unknown source/UI fingerprint remains unknown. Runtime source identity must be
bound to what the process loaded, not merely a newly edited file on disk. Include
scope with a source hash; do not claim a partial hash proves the entire build.
Reports must detect revision changes during collection, label mixed evidence,
and avoid interpreting unavailable screenshots as an absent page. Captures need
explicit consent and Case/session/revision matching. Diagnostics may not mutate
Cases, execute CFD, launch another model or automatically publish a GitHub issue.

Acceptance for these future tools: authorization/Case isolation; bounded output;
no credentials or arbitrary paths; deterministic document IDs; dirty-source and
stale UI distinctions; revision-race handling; no mutation/model/CFD; Mac-to-Linux
handoff on one issue and retest on a recorded build.

## Distribution Is Not Deployment

There are three independently versioned artifacts:

- Codex plugin client, Skill and bundled helpers on the user's computer.
- Workbench backend and its protocol/capabilities on the chosen Linux instance.
- Workbench frontend actually loaded by the browser.

Updating the client cannot deploy a backend, switch SSH ports or prove the browser
has loaded newer frontend code. Preserve `~/.openfoam-workbench` and its grants.
Do not replace services, read credentials or repair authorization during updates.

## Git Marketplace, Without Copying ZIPs

The official CLI supports Git marketplace sources and explicit refresh. The
existing exported marketplace name is `openfoam-workbench-preview`. Current ZIP
installs point to a LOCAL extracted directory; changing Linux source or pushing
GitHub does not update that directory on a Mac.

The packager can now create both a ZIP and a NEW publishable directory:

```sh
python scripts/package_codex_plugin.py \
  --output /tmp/workbench-release-review.zip \
  --marketplace-output /tmp/workbench-marketplace-review
```

Both destinations must be unused and separate; no existing archive/directory is
overwritten. The directory contains `.agents/plugins/marketplace.json`, bundled
MCP JavaScript, notices, setup helper, server source ZIP and documentation. It is
not a Git repo yet. This command never commits, pushes, configures Codex or installs
anything. An I/O failure is an unsuccessful build: review/discard only the newly
created output, never publish it. Raw development sources alone lack the bundled
`dist` required by mcp.json; do not point users at an unbuilt development branch.

Release maintainer steps, requiring a separate publication decision:

1. Select a release repository or branch with a stable marketplace name; the
   existing project repository is sufficient. Keep preview separate from stable.
2. Set coherent client manifest/package versions and release notes. Never replace
   a published version's bytes. Client 0.5.3 exports the new handoff guidance;
   the delivered v0.5.2 archive remains unchanged. Its compatible server can
   remain 0.5.2; client installation is not server deployment.
3. Build/tests/license-and-secret review, then publish only the reviewed export
   and tag its Git revision. Do not publish Cases, credentials, local machine
   configuration, dependency caches or screenshots. No publishing occurs here.
4. Preserve the prior release for rollback. Updating dependencies/tool scope
   requires review, even if a user opts into automatic future client updates.

Once a REAL release URL and branch exist, a Mac can subscribe once (placeholders
below are NOT a currently published repository):

```sh
codex plugin marketplace list
# Only when replacing the existing local openfoam-workbench-preview source:
codex plugin remove openfoam-workbench@openfoam-workbench-preview
codex plugin marketplace remove openfoam-workbench-preview
codex plugin marketplace add <release-repository-url> --ref <release-branch>
codex plugin add openfoam-workbench@openfoam-workbench-preview
```

Check the new source is readable and retain the old ZIP/path before removing the
local registration. Do not remove unrelated marketplaces or connection settings.
The removal above is a one-time explicit migration, not every-update behavior.
For an already configured Git marketplace, the verified CLI command surface is:

```sh
codex plugin marketplace upgrade openfoam-workbench-preview
codex plugin add openfoam-workbench@openfoam-workbench-preview
```

Then use a new Codex conversation and inspect plugin version, server version and
capabilities separately. Refreshing a marketplace is not proof that an existing
MCP process/active conversation loaded a new executable. Record the install
result; do not promise active-task hot replacement. These command forms were
checked locally; remote publication and Mac upgrade behavior are not yet tested.

## What Can Be Automatic?

| Installation type | Verified support and limits |
| --- | --- |
| Local extracted ZIP marketplace | No remote subscription; copying/reinstalling remains necessary |
| Personal Git marketplace | Official add/upgrade workflow removes ZIP transfer; no verified push-triggered immediate reload contract for this Mac |
| Admin-managed GitHub workspace marketplace | Official docs describe daily sync and Sync now; requires the relevant workspace/admin feature, not assumed for personal installs |

For the personal preview, prefer an explicit "update Workbench plugin" request
with the native marketplace commands first. A later opt-in client updater could
check a reviewed channel between tasks, preserve rollback and verify signatures
or pinned revisions; it must not modify its own running cache, silently add
permissions, schedule jobs without consent or replace an active task. No such
updater or launchd/cron job is installed by this change.

Official references (the admin page is NOT a personal-client guarantee):

- [Plugin marketplaces and CLI refresh](https://developers.openai.com/plugins/build/plugins#add-a-marketplace-from-the-cli).
- [Workspace GitHub import and daily sync](https://learn.chatgpt.com/docs/enterprise/plugin-management).
- [App-server plugin APIs](https://learn.chatgpt.com/docs/app-server): documented as under development; do not build a production updater around undocumented app internals.

## Validation and Remaining Work

Run `python -m unittest tests.test_plugin_packaging -v`, plugin `npm test`, Skill
and manifest validation, and a real packager build in an unused temporary path.
Verify ZIP/tree parity, references, deterministic ZIP bytes, rejection of existing
destinations and symlinks, and absence of credential/Case files. This validates
delivery structure, not publication or automatic updates on a Mac.

Next: implement the two read-only APIs with security tests; choose and authorize
the release channel; publish a tested version; verify one migration and one
upgrade on the actual Mac while preserving its existing connection.
