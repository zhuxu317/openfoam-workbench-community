# Code, data and distribution scope

The [MIT license](LICENSE) covers original Workbench code and drawings.
It allows commercial use. Include the copyright and permission notice with
copies. Preserve the following separate licenses and attribution when
redistributing components, exporting cases or building packages.

## Interactive section previews

The NACA 0012 outline is generated from the symmetric thickness polynomial
in [NASA CR-145194, equation 39b](https://ntrs.nasa.gov/citations/19770017113).
Workbench uses its own sampled coordinates with a finite trailing edge.
The blade preview reuses the seven reconstructed Rotor 37 sections
described below. Neither preview includes third-party application code or a simulation result.

## Solver sources and case inputs

- **OpenFOAM-derived code and dictionaries.** The optional
  [native sources](openfoam/README.md) include a modified OpenCFD v2206
  fireFoam variant and the RTI extension. See [GPL-3.0-or-later](openfoam/COPYING)
  and [upstream licensing](https://www.openfoam.com/licensing).
  The [step reference](harness/common/backward_step_reference.json) carries
  its own attribution and [license copy](harness/common/backward_step_COPYING).
  The preview distributes source without solver executables. Provide
  corresponding source when distributing covered binaries.
- **FM cartons.** The [FM Global tutorial](https://github.com/fmglobal/fireFoam/tree/3868e9c5a440b76945d169d86437fbe82e0e1063/tutorials/burningBoxesSuppression)
  is included under the [upstream GPL](examples/tutorial-projects/fm-cartons-tutorial/case/LICENSES/FM-FireFOAM-LICENSE).
  The [source record](examples/tutorial-projects/fm-cartons-tutorial/case/.prepfoam/tutorial-source.json)
  identifies all 74 original files including the license. The offline
  layout converts the four envelopes and reference injector to metres.
- **Test fragments.** The [fixture inventory](tests/fixtures/cases/README.md)
  distinguishes copied or adapted FM and OpenFOAM inputs from synthetic
  test cases. Keep the license copies in that directory.

## Geometry and illustrations

- **Campus.** Map data © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright).
  The bundled campus database is provided under
  [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/).
  [Data and changes](examples/tutorial-projects/urban-heatwave-campus/case/LICENSES/OpenStreetMap.md)
  identify the footprints, inferred heights and derived geometry.
- **Heat sink.** Luigi Ventola and coauthors, [Energies 9, 608 (2016)](https://doi.org/10.3390/en9080608),
  [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
  The [reconstruction notes](examples/tutorial-projects/electronics-cooling-ventola/case/README.md#source-and-changes)
  credit all authors and explain the geometry, SI conversion and assumptions.
  No article figures or PDF are included.
- **Rotor 37.** The [section generator](scripts/rotor37/profiles.py) and
  offline gallery reconstruct numerical sections from [NASA TP-1337](https://ntrs.nasa.gov/citations/19780025165),
  a US government work listed for public use. The reconstruction is an
  independent approximation. No NASA insignia, scans or endorsement are included.
- **Illustrations.** The template covers, generic CAD symbol and gallery
  schematics are project drawings. The Francis-99 card illustrates a
  turbine. Users supply the actual mesh separately.

## Viewer and packages

- The bundled CAD viewer uses [YACV 0.12.1](https://github.com/yeicor-3d/yet-another-cad-viewer/tree/5d2c0cd5fec8c94f0f5c245bfe18863cde4746c6).
  Keep its [MIT notice](frontend/public/yacv/YACV-LICENSE), bundled
  dependency notices, [build record](frontend/public/yacv/build.json)
  and [local changes](tools/yacv/workbench.patch). The viewer icon and
  environment image come from that upstream revision. Poly Haven provides
  [Qwantani Afternoon](https://polyhaven.com/a/qwantani_afternoon) under
  [CC0](https://polyhaven.com/license).
- The npm lockfiles and Python requirements identify other dependencies.
  Their own licenses apply. The packaged Codex client includes
  `dist/THIRD_PARTY_NOTICES.txt` for its bundled modules. Review dependencies
  again when changing a bundle or distributing another binary.
- Product names identify compatible tools. External CAD software, solver
  installations and user-supplied cases require their own permissions.
  No affiliation or endorsement is implied.

For new examples, provide the author, source revision, distribution terms,
changes and required notices beside the data. Exclude files with unclear rights.
