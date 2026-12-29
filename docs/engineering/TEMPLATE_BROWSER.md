# Template browser and cover images

The top collection selects all templates, Example Cases or Starter Templates.
Search, source version, distribution and solver apply within the chosen
collection. Target version still marks possible compatibility conflicts and
keeps the existing confirmation when opening a mismatched example.
For registered internal Cases, source version uses the recorded import
provenance, tutorial provenance, or saved environment before legacy metadata.

Example Cases uses the existing server catalog and registration actions.
The live registration projection refreshes stored cover URLs after the
case-owned image changes. Starter Templates keep their existing creation
presets. The browser lazily loads static images and uses one placeholder
for absent or failed images. Gallery covers do not load native mesh or
result datasets.

## Geometry covers bundled with the frontend

The [SVG covers](../../frontend/src/assets/template-covers) are project
drawings. They illustrate the type of problem and use color to distinguish
regions. Dimensions, mesh resolution, temperatures and performance must be
checked in the actual Case. The Francis-99 turbine schematic requires a
separate native import. See [data and image sources](../../THIRD_PARTY_NOTICES.md).

For a registered internal Case, the current cover conventions remain
`preview/cover.webp`, `preview/cover.png`, `preview/preview_three_quarter.png`,
or `postProcessing/report/result.png`. The existing revision-checked
gallery cover endpoint remains supported.
