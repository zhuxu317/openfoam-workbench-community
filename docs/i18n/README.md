# Interface languages — phase 1

All languages share the same Vue components, controllers and scientific inputs.
## Architecture and contribution

The shared entry is `frontend/src/i18n/index.js`. Vue I18n **11.4.17** is pinned
alongside its message compiler in the lockfile. Composition mode supports the
existing Vue 3/Vite 5 setup ([official installation guide](https://vue-i18n.intlify.dev/guide/installation)).
Frontend installation/build requires Node >=22, matching the pinned dependency's
engine requirement; CI uses Node 22. The standalone plugin client remains Node >=20.
`main.js` installs the plugin once; display helpers also work in isolated component
fixtures and non-component computed functions. There is no DOM text replacement.

English and Simplified Chinese resources live in seven modules under
`frontend/src/i18n/messages/{en,zh-CN}`: common, project, geometry, mesh, physics,
run and results. Keys describe meaning, not English text, line numbers or hashes.
Use `uiText('mesh.generate')` in render/computed code. Store `{key, params}` for
messages that outlive the action that created them; render with `displayMessage`.
The semantic `uiMessages` namespace supplies reactive getters for former `en`
callers; the old English-only source is removed. Do not evaluate translations into
module-level label arrays: use a computed getter or render a label by stable ID.
`PropertyTabs` translates scoped component/tab IDs at render time without changing
them (for example `project.tab_engineering_review`); a status named `review` must
not override a tab named Review & files. Provider English labels remain unchanged.

For complete sentences use named parameters, e.g. `common.deleteNamed` with
`{name}`. Never concatenate translated sentence fragments or use `v-html` on a
message. User names, model identifiers and paths remain text. All shipped modules
must have identical key and parameter sets. Do not add English strings to Chinese
resources to silence the checker. Native names that are intentionally identical
are allowed. `node scripts/checkI18n.mjs` checks keys, modules, parameters, message
syntax and absence of HTML, and runs in fast and unit tests.

`auditI18n.mjs` rejects newly introduced raw template text/label/title/aria-label/
placeholder literals against `deferred-ui.json`. That inventory includes retained
native keywords and out-of-scope legacy UI, not just translation defects. It is
explicitly a template audit, not a JavaScript-string or backend-message scanner.
Reducing the inventory is welcome; refresh it with `--record` only after reviewing
each addition. New application messages should use the shared entry point.

## Preference, fallback and formatting

First visit defaults to English, independent of browser/AI language. The selector
shows the languages' own names, **English** and **简体中文**. The selector is available
in both the Project toolbar and workspace header; only the active surface mounts
it, with the same shared preference and state. Preference is stored per
browser/origin in `ofw:ui-language:v1`; unavailable/invalid stored codes use
English. Storage failure leaves the current UI usable. `html.lang` tracks the
selection. Changing it updates display only: no Case loading, Save, API mutation,
navigation reset or component-key remount is introduced.

`uiText` falls back to English and `missingTranslations()` reports locale/key/count.
`labelById` translates known catalog/status IDs and retains unknown source text;
`catalogLabel` preserves a provider's original English label in English mode.
Never use any of these returned labels as a route, predicate or serialized value.
Availability reasons that enter canonical advice observations use `reasonMessage`: an
English base `reason` plus a display-only `reasonKey`. The latter never enters the
existing observation/protocol. Language changes must not invalidate those facts.

`formatDate`/`formatCount` use Intl with the selected locale. Case-list date/size, draft recovery/task times, geometry draft dates and mesh/
result counts use these helpers. The last-save UI stores an ISO timestamp and
formats it in a computed display, so later language switches remain reactive. Absent/invalid legacy timestamps display “—” so recovery remains usable.
Scientific number inputs, precision overlays, units,
coordinates and OpenFOAM serialization retain their existing numeric semantics.
Do not parse a formatted string back into an input. The system font stack includes
Chinese, Japanese and Korean local fonts; there are no online font requests.

## Phase coverage and remaining work

The shipped 718 keys are complete in both languages. This is a core-operation
pass, **not a claim that every technical panel in the application is translated**.
The exact remaining template inventory is `deferred-ui.json` (including native
identifiers). The source coverage report is generated from explicit key bindings.

| Area | Migrated display surface |
| --- | --- |
| Global / Project | Language selector, global actions, Save states, update notice, Project and Systems actions, built-in System/cell/group labels |
| Project Environment | Runtime/capability/reference controls, known capability summaries, preview/actions and RC warnings; original reference titles/content and backend diagnostics remain literal |
| Load Case | Search, list headings, actions, creation/deletion controls and confirmation, counts, date/size display, preference retention |
| TreeNav | First-level sections, primary geometry/mesh/initial/run/result entries, known registry IDs, add menus and static inspection tooltips |
| Properties / Geometry | Shared row/group labels and tabs, common geometry edit/transform/source actions, source/parameter labels and geometry recovery messages |
| Mesh | Main overview/control/evidence labels, generation preview/actions and prerequisite messages |
| Physics | Primary physics selection and known node display labels, native model identifiers retained |
| Run | Resource/target controls, tabs, prepare/run/start/stop actions, startup limits, known state/time-axis/finding codes |
| Results | Main result navigation, source/field/location/quantity/definition labels and actions, history/bounded-data/convergence notices |
| Viewport | Common geometry/mesh/results switch labels and static view controls; cameras/selections remain unchanged |

Follow-up gaps are explicitly retained in the inventory rather than hidden:

- Deep solver-specific forms, combustion/pyrolysis/spray/radiation editors and
  long scientific explanations, many advanced geometry/viewport tooltips, and
  variable labels assembled inside older JavaScript controllers.
- Full Case inspection/advice explanations, detailed save/recovery reasons and
  source-editor/annotation dialogs beyond the translated common actions.
- Generated Simulation Plan / Report / Knowledge templates and HTML, tutorial
  prose, boundary explanation Markdown, engineering figures and export language.
- The independent Convergence UI remains outside this integration. New features
  should import the same display entry point while retaining scientific IDs.
- Original tool logs/errors, external library descriptions, user names/text and
  unknown/custom models remain usable in their original language by design.

Backend messages are classified at the display boundary: status codes and known
node/model IDs use resources; the existing native startup `finding.code` allows a
small known-code map; dynamic or unknown explanations remain original text.
There is no English-sentence matching for business state, no general error/API
refactor and no expanded execution authorization.

## Japanese / Korean and third-party packages

`ja` / `ko` metadata exists with `available:false` and is absent from the selector.
They are **not shipped languages**. Add the same seven JSON modules, have a CFD
speaker review terminology, run the resource checker and UI layout/state tests,
import their messages and call `registerLanguage(code, nativeName, resources)` at
startup. Registering resources does not fork component/feature code. English
fallback remains available. Custom Systems can later register their own namespaced
text resources; absent resources must retain the supplied original label. This
does not require changing the current custom System contract in phase 1.

## Document and AI language boundaries

UI language, AI answer language and artifact language are separate decisions.
This implementation adds no language instructions to prompts or MCP requests.
Simulation Plan/Knowledge user prose and frozen reports are not rewritten, saved,
regenerated or marked dirty by UI switching. A later artifact-language feature
should take an explicit per-document choice, preview new generated content and
save a new revision; frozen reports retain their original bytes and provenance.
Templates, captions, figure labels and generated HTML need their own reviewed
resources and explicit artifact-generation tests in that later phase.

## Checks

Run the [portable regression gates](../TESTING.md) to check translation keys and deferred UI literals.
