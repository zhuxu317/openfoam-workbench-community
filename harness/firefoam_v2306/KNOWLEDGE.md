# FireFOAM v2306 reusable knowledge

## What the completed tutorial proves

- The pinned OpenFOAM v2306 and FM FireFOAM build can execute the coupled gas,
  Lagrangian water spray, surface film and one-dimensional reacting-solid
  path. A 32-rank run reached 60 s normally.
- The gas, film and solid regions are real coupled meshes, not display-only
  surfaces. Their reference sizes are 115,352, 18,800 and 376,000 cells, and
  all three `checkMesh` runs ended with `Mesh OK`.
- Water transfer is observable across every stage: 6.0 kg was introduced by
  60 s, 5.8406 kg was absorbed by the surface film, film coverage reached
  0.35175, and the solid produced 0.12923 kg cumulative pyrolysate.
- The reference output is reproducible enough for a capability regression:
  HRR peaked near 173 kW and ended near 58.7 kW in the completed run.

This proves execution and coupling capability. It is not validation of a
material, flame-spread rate, sprinkler layout, or suppression outcome.

## General contract for prepFOAM

### Version and capability gate

- Treat OpenFOAM/FireFOAM version, compiled libraries, dictionary schema and
  boundary-condition availability as one capability profile. Do not copy an
  FM boundary condition into stock v2206 and call the Case migrated.
- A generated Case should declare the solver profile it requires. Before mesh
  or solve, verify the exact solver and libraries can load every selected
  model and boundary condition.
- Preserve source/build provenance in validation output. The exercised
  reference uses OpenFOAM commit `c423ebecc1cd1b4bb878e51705a59a1875d9d608`
  and FireFOAM commit `3868e9c5a440b76945d169d86437fbe82e0e1063`.

### Atomic physics bundle

For an FM film-coupled charring solid, generate and validate the bundle rather
than individual dictionary fragments:

1. `reactingOneDimFF` with `filmCoupled true` and an explicit solid region.
2. `pyrolysisVelocityCoupled` on the gas velocity interface, including the
   charring choice and virgin/char heats of combustion.
3. `filmPyrolysisTemperatureCoupledFF` on both sides of the gas/solid thermal
   interface with the same film region mapping.
4. `thermoSingleLayer` for the film and `thermoSurfaceFilm` for parcel-to-film
   interaction.
5. The complete film field set and mapped patches required at startup.
6. Gas chemistry/species and solid gas products that use the same fuel and
   heat-of-combustion interpretation.

Missing any one item is a setup failure, not a parameter-tuning problem.

### Mesh generation

- Drive refinement from physics zones: fuel inlet/pilot, gas-solid coupling
  faces, near-wall plume, expected flame-spread path, spray cone and film
  receiving surfaces. A global preset alone cannot express these needs.
- Report the achieved local cell size on each physics zone and the number of
  cells across its smallest relevant feature. Refinement level without base
  cell size is not an actionable resolution statement.
- Validate every generated region. For gas, run the full topology and geometry
  audit. For an extruded one-dimensional solid, also verify positive volumes,
  column thickness/layer count and one-to-one mapped interface weights; generic
  3-D topology diagnostics may be inappropriate for coincident column points.
- Coupling quality is part of mesh quality: require nonempty source/target
  patches, matching coverage, correct normals, and finite mapping weights.
  `Mesh OK` in the gas region alone is insufficient.
- Keep `locationInMesh` away from faces and refinement boundaries, preserve
  gradual transitions (`nCellsBetweenLevels`), and distinguish peak cells
  during snappy refinement from final retained cells.
- The tutorial starts from a 6 in background grid, refines nested regions to
  3 in and 1.5 in, and uses level 2 on box surfaces. Those values describe
  this geometry; they are reference evidence, not universal defaults.

### Model setup and time integration

- Separate ignition, self-sustained burning and suppression into explicit
  phases. First prove that HRR and pyrolysis survive after the pilot is off;
  only then enable suppression and attribute a change to water.
- Size the timestep from all active constraints. Gas Courant number alone is
  insufficient when solid diffusion, film Courant number and parcels are
  active. The tutorial uses adaptive stepping with `maxCo=2`, `maxDi=0.25`
  and `maxDeltaT=0.005 s`; these are regression inputs, not generic safe
  values.
- Record cumulative transfers, not only pictures: fuel/pilot power, pyrolysate
  mass, HRR, injected parcel mass, film-absorbed mass, film coverage,
  evaporation and mass balance.
- Require a short serial startup and a parallel restart gate before a long
  run. A successful visual frame is not a substitute for clean logs and
  quantitative coupling evidence.

## Parameters that must not become defaults

- `qExtra=20 kW/m2`, `TcharStart=750 K`, `TcharOxiMax=800 K`, the C2H4 fuel,
  virgin/char HOC, solid kinetics and optical/thermal properties are tied to
  this tutorial material and forcing.
- The burner remains active through the 60 s run. It continually supplies
  roughly 50--60 kW and therefore prevents this Case from being a neutral
  lateral-spread or source-off self-sustain test.
- Spray starts at 30 s, uses 30 kg over 150 s, a 60-degree cone, 4 m/s speed
  and a uniform 1--2 mm diameter distribution. These demonstrate the coupling
  path; they are not a sprinkler design model.
- Film wetting, contact-angle, heat-transfer and dripping coefficients are
  tutorial closure choices and require material/surface evidence before reuse.

## Recommended prepFOAM acceptance ladder

1. **Schema gate:** selected solver profile provides the requested models and
   all coupled dictionaries/fields are internally complete.
2. **Mesh gate:** gas plus every region pass the appropriate quality audit;
   physics-zone resolution and interface mapping are reported.
3. **Startup gate:** serial and target-parallel runs advance cleanly with all
   active models loaded.
4. **Free-burn gate:** pilot-off HRR, pyrolysate and heated area remain above
   user-declared, evidence-backed criteria.
5. **Suppression gate:** activation, injected/absorbed water, film coverage
   and pre/post water response are nonzero and mass-consistent.
6. **Regression gate:** a known tutorial still falls inside its recorded
   numerical envelope after generator or model-template changes.

## Concrete prepFOAM gaps for the next implementation phase

- The current Draft/Balanced/Fine OpenSCAD strategies mainly select a global
  base cell size, surface levels, `minRefinementCells` and
  `nCellsBetweenLevels`. The freeform snappy writer can express refinement
  regions, but the product does not yet plan or report semantic physics zones.
- Generated base/model dictionaries are intentionally v2206-oriented. There
  is no end-to-end FM v2306 profile that owns environment selection, model
  bundle generation, required initial fields, region build order and runtime
  validation.
- Current mesh success is too easy to summarize as a single `checkMesh`
  outcome. Multi-region FireFOAM needs per-region results plus interface
  coverage/mapping and achieved-resolution evidence stored with the Case.
- Suppression readiness needs a stateful gate. A sprinkler configuration
  should not advance directly from clean startup to a suppression claim when
  the matched source-off free-burn branch has not sustained combustion.

The next implementation should therefore add a solver capability registry,
a physics-zone mesh plan and an all-region acceptance artifact before it
changes numerical presets. Keep user-supplied geometry, materials, ignition
and suppression parameters explicit; the harness supplies regression evidence,
not scientific values for a new Case.
