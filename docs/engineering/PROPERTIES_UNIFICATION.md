# Properties unification and acceptance

Goal started 2026-10-26. Preserve the existing CaseSession and native transaction
boundaries; no release, branch or commit is part of this goal.

## Contract

- A selected object has one title and compact categorized name/value/unit rows.
- Overview, controls, topology, quality and validation have distinct navigation.
- Descriptors describe presentation and exact source bindings, not a second Case
  store or a universal OpenFOAM schema. Specialized editors remain supported.
- The selected installation/version and existing files determine capability.
  Unsupported presentation is distinct from incompatible physics. Unknown keys,
  includes and custom values stay accessible through the existing source editor.
- Editing stages the existing draft. Saving, native preparation, meshing and
  solving retain their existing revision, preview and explicit-action contracts.
- Status/errors are separate from properties; long explanations are expandable.
- Design parameters remain opt-in. A displayed property is not a design variable.

## Work sequence

1. Shared property rows, groups, notices and actions; preserve accessible labels.
2. Mesh and steady SST step settings, including field groups and exact sources.
3. Numerics, physics and execution presentation; preserve specialized editors.
4. Actual-App draft/revision/Case-switch tests plus native input preservation.
5. Disposable classic cases, workflow diagrams, screenshots and acceptance record.

## Acceptance matrix

| Example | Purpose | Required evidence |
| --- | --- | --- |
| Transient laminar channel | vector inlet, time controls, viscosity, custom source values | UI edit/save/reload, units, input preservation |
| Steady SST backward-facing step | k/omega, kinematic pressure, mesh preparation and invalidation | field groups, distinct mesh views, retained draft, native smoke where available |
| Buoyant thermal box | temperature, thermal properties, compressible pressure | profile-specific units/options, unsupported/unknown state, native checks where available |

the reference host's configured profiles were unavailable at goal entry; this was not an
installation inventory. Follow-up found stock v2306 and v2606 rc2 in /data/openfoam,
not yet registered by the current v2206/FM adapters. the test host has stock v2206
and FM installations. Record UI, static/native-file, mesh/startup and quantitative
validation separately. Use new disposable fixtures; existing Cases are not tests.

## Extension boundary

Add presentation descriptors only for known source bindings and units. A new
OpenFOAM version or custom model can keep its native files and advanced editor
without first implementing a bespoke form. Presentation support and solver/model
compatibility are separate questions. Dedicated inlet charts and specialized
editors remain appropriate; the shared row is not a universal CFD schema.
