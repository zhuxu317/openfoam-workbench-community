# Grouped contextual help

The accepted design places one help control beside a section title. Brief help
appears on hover or keyboard focus; clicking, tapping, Enter or Space opens the
full explanation. Escape closes help and restores its trigger without closing
the containing dialog or discarding form edits. Outside interaction dismisses it.

`frontend/src/components/SectionHelp.vue` is the shared control.
`PropertyGroup` accepts `help` and `helpDetails` for existing property sections.
Native manual popovers keep the explanation above dialog and clipped/sidebar
surfaces. Position is clamped to the viewport; parent scrolling dismisses it,
while scrolling its own contents is allowed. Closing a containing dialog,
changing explanatory content or unmounting the component closes the popover.
A polling refresh with identical help content keeps pinned help open.
The existing Close action retains initial focus in dialogs with new header help;
opening a dialog does not automatically display help. The component has no
request, save, job, or input-mutation path.

## Content rules

- Delete obvious instructions, duplicate introductions and repeated disclaimers.
- Keep a short summary; place supporting details in the clicked help view.
- Group explanations by task or section; do not add an icon to every field.
- Preserve visible units, required choices, unsaved/conflict warnings, stale or
  missing results, job state, errors, unavailable capabilities and confirmation
  text. `PropertyNotice` still renders these states; there is no CSS-based bulk
  hiding or conversion of notices.
- Keep scientific values, field editing, validation, permissions and native
  execution controls independent from help presentation.
- Use the shared body typography and translate new help in English/Chinese.

## Migrated surfaces

Project inspector/tutorial description, solver catalog, solver-change guidance,
External CAD, turbomachinery launcher/settings, geometry authoring and boundary
regions, mesh controls/validation, native numerics, native startup/resource scope,
initial fields, monitor explanations, scene capture, convergence, simulation plan,
project figures, report/knowledge and Parameter Study use the shared presentation.
Legacy geometry references retain their reference state and use the existing
External CAD/blockMeshDict action instead of describing a retired Studio route.
Not every older specialist/tutorial page is restyled; dynamic warnings and
scientific/source evidence remain visible on their existing surfaces.

## Verification and delivery

Included in0.11.14 alongside Parameter Study. Fresh Linux fast563/495/35 and the
full191-scenario core pass with0retries; typecheck/build/catalogs/i18n1260 also
pass. Release/package/Harness checks pass28. Earlier diagnostics and corrections
are preserved in JOURNAL, including inline-copy/chart selectors, polling dismissals
and modal initial-focus interception; the final whole-run result is clean.

No service, installed plugin/cache or original Case is replaced by source
publication. Screenshots are isolated test data, not CFD validation. Final commit,
package and remote-readback receipts are stored in acceptance-0.11.14.

References: [popover behavior](https://developer.mozilla.org/en-US/docs/Web/HTML/Reference/Global_attributes/popover)
and [tooltip accessibility](https://developer.mozilla.org/en-US/docs/Web/Accessibility/ARIA/Reference/Roles/tooltip_role).
