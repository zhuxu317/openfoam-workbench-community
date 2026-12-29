# Case showcase

Open [the gallery](../../frontend/public/demos.html) locally. Keep its adjacent
`demos/` folder or build a single file with
`python3 scripts/package_demos.py /path/to/new-demos.html` in the repository.
The seven previews and the ten template entries serve different purposes.
The gallery works without a running Workbench. Use Templates to create a Case.

## Carton layout

Choose a sprinkler or monitor and click inside the dashed frame. The front
view fixes Y and the plan view fixes Z. Use the numeric fields to set the
third coordinate. Select a marker or its coordinate row to move it. Choose
the plus button for another point. Export JSON before closing or reloading.
The prompt includes committed marker coordinates. Pasting it into Codex is optional.

The boxes follow the four 42-inch solids in the
[FM source](../../examples/tutorial-projects/fm-cartons-tutorial/case/system/snappyHexMeshDict)
converted at 0.0254 m/in. The cross shows the reference cone injector in
[coneInjectionDict](../../examples/tutorial-projects/fm-cartons-tutorial/case/constant/coneInjectionDict).
It stays separate from the proposed devices. The crop is a drawing extent.
Collision checks cover box envelopes and exact duplicate points only.
These coordinates carry no spray, activation or sampling settings. Keep the
historical FM inputs intact.

## Francis-99

Open Templates → Francis-99 turbine. The [benchmark reference](https://dataverse.no/dataset.xhtml?persistentId=doi:10.18710/WLBL7M)
provides context. Supply an extracted, reviewed native OpenFOAM case on
the Workbench host and select a fresh destination. Check the source
version and operating point. Inspect the runner, cyclic or coupled patches
and field coverage. A historical diagnostic import had 35 patches, five
fields, two failed strict mesh checks and a start time of 100. A copy
without that restart state requires review before any solver attempt.

## How the illustrations were made

The [carton layout](carton-layout.png) and [blade sections](rotor37-sections.png)
are fresh captures of this release's offline gallery. Regenerate them with
`DEMO_SCREENSHOTS=/path/to/output node frontend/tests/demo-gallery.mjs`
after installing the frontend and Playwright Chromium. The Rotor 37 view
uses [reconstructed sections](../../scripts/rotor37/profiles.py).

The template covers and the two gallery drawings are original SVG schematics.
For a cooling comparison, read the [assumptions](../../examples/tutorial-projects/electronics-cooling-ventola/case/README.md)
before interpreting the recorded single-grid pilot. The Francis-99 illustration
contains no benchmark mesh. See [sources and licenses](../../THIRD_PARTY_NOTICES.md).
