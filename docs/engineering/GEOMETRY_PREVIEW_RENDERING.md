# Geometry Preview Rendering

## 2026-10-28: Coplanar domain guide on committed CAD

The actual `tutorial_car_aero_20261028` viewport reproduces triangular streaks on
wheel caps. Its 5 STL bodies contain 3076 triangles without duplicate triangles;
37 CAD-face ranges partition those bodies without overlap. Actual materials are
opaque with depth testing/writing, and clipping is reasonable (near0.07867,
far12.97007;24-bit depth buffer). This is separate from the older near-plane defect.

`geometry_workbench.py` projects body spans into the legacy `geometry.domain`.
`Viewport.vue` treated these spans as a CFD enclosure. The generated transparent
box touches the wheels at y=±0.96m and the body's x extrema. Coplanar transparent
box faces then fail/pass depth tests differently from the opaque CAD triangles as
the view moves. Hiding this display-only fill removes the streaks with unchanged
geometry, materials and camera in an isolated live browser.

The fix omits an inferred CFD domain for Geometry Studio unless explicit
`params.domain_bounds` exist. Explicit/legacy domain guides use edges only, with
no filled planes and no depth writes. Camera fitting still uses body bounds when
there is no real domain. CAD surfaces remain two-sided for open/imported surfaces;
no global depth-test disable, vertex displacement or Case rewrite is used.

The new regression fails before the fix and passes afterward. All7 isolated
render tests pass, including interior pixel checks at three camera angles for a
solid touching a domain guide. Fast five-stage gates and core74 pass. After
deployment, the actual car Case retains5bodies/37CAD faces, no invented envelope,
and passes three rotation checks. No mesh or solver task is started.

## Historical draft-array regression

## Scope

2026-09-21, isolated development worktree `feat/codex-daily-workflow`.
Baseline HEAD: `6a1e1c1e0704b75bf19e05f8e4ea6a31efd53e97`, dirty before and after
this work. No new commit, plugin release, production deployment or Case mutation.
Frontend changes are served by the existing development Vite on port 5177;
the development backend on 8017 was not restarted. Plugin 0.5.3 remains compatible.

Target read-only evidence: `Ren2017_2x6x3_FMFire_20260921`, Case ID
`deeedb3f-9ada-4875-953e-8e210a85c712`, revision
`efc16f7a2b49f51cec910d0c33063f85d2526e0a39b254fc243bd6d045a66357`.
The actual saved workflow was replayed in the running frontend with `case/load`
intercepted and returned from its existing metadata. All non-GET API calls were
intercepted; Codex bridge calls returned an explicit read-only replay error.
This avoids load-time sidecar migration, history saves and task-binding changes.
The connection-unavailable banner in these screenshots is intentional isolation,
not evidence that the user's authorized Mac session has disconnected.

## Confirmed Cause

- The 73 deterministic draft modules have primitive matrices but no individual
  `bbox_min`/`bbox_max`. Their aggregate preview/domain bounds are present.
- `Viewport.vue` substituted zero boxes for missing per-module bounds. The
  resulting zero span reached `StlPreviewCanvas.vue` camera clipping.
- The observed near/far planes were `1e-7 / 30.407953646932665 m`, giving a depth
  range ratio over 300 million. Restoring only this bad near plane in the new
  opaque renderer reproduces nonuniform face pixels in the regression test.
  Thus disabling transparency alone is insufficient.
- There were 73 uniquely named drawn body meshes, not duplicate module draws.
  The Case has no source/group display overrides. Missing material display
  association meant object-name fallback produced 10 distinct body colors.
- Blanket double-sided transparency also made ordinary solid previews harder
  to interpret. This is removed for body surfaces; two-sided visibility is kept
  for imported/open CAD surfaces. Boundary/device overlays remain transparent.

## Changes and Ownership

| File | Responsibility |
| --- | --- |
| `frontend/src/utils/cameraViewState.js` | Complete module bounds, otherwise saved preview/domain fallback; finite clipping range including panned geometry |
| `frontend/src/components/Viewport.vue` | Pass correct bounds and shared appearance metadata to the viewer and legend |
| `frontend/src/utils/geometryBrowser.js` | Display-only material colors from exact targets; source/group precedence; no wildcard/ambiguous binding |
| `frontend/src/components/StlPreviewCanvas.vue` | Opaque body surfaces, overlay separation, live body/face color updates without geometry or camera replacement |

Material intent uses `Component.target` or the known-value
`parameters.geometry_targets` list. Exact object/stable IDs only; conflicting
material identities or unknown target lists do not create an inferred binding.
Existing module material metadata remains usable. Group mode prioritizes explicit
group colors, then source colors, then material display; source mode allows
explicit source colors to override groups. Existing name/palette fallback remains
for objects without these display inputs. No new physical default or material
assignment is created, and no Case-specific name rule was added.

## Tests

- Baseline targeted frontend tests: 26 passed before edits.
- Full frontend unit suite: 165 passed, zero failures/skips.
- Typecheck and production build: passed. Build retains the existing large-chunk
  warning; no dependencies or lockfiles changed.
- Backend configuration tests: 17 passed. Existing Starlette warning retained.
- Browser: 8 passed, comprising 5 new rendering and 3 existing configuration-sync
  tests. These use isolated local servers and synthetic fixtures, no user Case.
- `git diff --check`: passed; source index remains empty.

The independently authored synthetic array tests cover four camera views/scales,
desktop and 430px width, opaque surfaces, color-only updates, camera/mesh identity,
selection, CAD face visibility, STL body colors and invalid/zero bounds. Interior
pixel samples exclude antialiased edges using ray tests and require constant
planar shading. Injecting the old bad near plane must fail that pixel criterion.
The tests cannot certify every GPU, self-overlapping source model or transparent
object arrangement.

```sh
cd frontend
npm run test:unit
npm run typecheck
npx playwright test tests/geometry-preview-render.spec.js tests/configuration-sync-ui.spec.js --reporter=line --output=/tmp/ofw-render-results
cd ..
PYTHONDONTWRITEBYTECODE=1 micromamba run -n visioncfd python -m unittest tests.test_case_configuration -v
git diff --check
```
