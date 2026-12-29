# Workbench tutorial projects

This directory contains six project bundles in Templates → Start a Case.
Choose an unused Case name. Creation never overwrites an existing Case. Loading that Case restores
its saved Project description on a new browser/device. Existing browser layout
edits take precedence. Opening a card does not generate a mesh or start a solver.

| Preset | Geometry | Learning workflow |
| --- | --- | --- |
| FM carton fire | Four 42-inch cartons at the original FM searchableBox positions, converted to metres | Review gas / solidFuelRegion / filmRegion dictionaries, pyrolysis, radiation, sprinkler inputs and required report evidence |
| Data-center cooling | Six rack envelopes, a cooling unit and floor | Review illustrative heat loads, supply/return conditions, thermal models, mesh targets and mass/energy balance |
| Car aerodynamics study | Simplified rounded body and four stationary wheels | Review external flow, explicitly declared body length / cabin height, independent manual variants and force-report requirements |
| Fluid–solid thermal verification | Two layers with a shared interface | Compare heat flux and interface temperature against the analytical solution |
| [Electronics cooling](electronics-cooling-ventola/case/README.md) | Ventola heat sink with air and aluminium regions | Review the low-flow reconstruction. The historical temperature image comes from a separate run. |
| [Urban heatwave](urban-heatwave-campus/case/README.md) | University of Aveiro campus | Inspect the 180 building envelopes, land cover and assumptions on heights. Keep the map attribution. |

These are inspection and editing tutorials. FM includes upstream native source
inputs. Check each model's provenance and the [distribution notes](../../THIRD_PARTY_NOTICES.md). No bundle
contains a mesh, solver output, certified cooling metric, drag coefficient or
optimization result. The existing step/laminar-box adapters do not qualify these
custom CAD workflows. FM FireFOAM is a distinct runtime from stock OpenFOAM.

The FM inputs and LICENSE are copied byte-for-byte from
[fmglobal/fireFoam](https://github.com/fmglobal/fireFoam/tree/3868e9c5a440b76945d169d86437fbe82e0e1063/tutorials/burningBoxesSuppression)
at commit `3868e9c5a440b76945d169d86437fbe82e0e1063`, under GPL-3.0-or-later.
`.prepfoam/tutorial-source.json` records exact input hashes. CAD carton envelopes
are an independent build123d reproduction of the dictionary box bounds. The car and data-center CAD models use illustrative Workbench assumptions.

Each preset contains a bounded `case/` payload and `bundle-manifest.json`. The
installer verifies every file before copying. Each bundle has its own geometry or configuration source. The car alone declares two design variables through
`.prepfoam/design-study.json`; editing a CAD dimension does not automatically
declare every dimension as a design variable.

Only the carton, car and data-center bundles have editable build123d sources.
Regenerate one of those in an isolated checkout with the configured worker.

```sh
python scripts/build_tutorial_projects.py --template car-aero-tutorial
```

Omitting `--template` rebuilds all three editable CAD bundles. This updates
tracked geometry and manifests without meshing or solving. Review source/geometry changes and updated
manifest hashes together. The app only copies prebuilt assets, so creating a
tutorial Case does not require a CAD recomputation.
