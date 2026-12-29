# Electronics cooling · Ventola heat sink

Independent reconstruction of the lowest-flow condition from [Ventola et al., 2016](https://doi.org/10.3390/en9080608). The aluminium base and fins use the saved surface from the OpenCFD v2306 pilot. The air duct, heat-source patch, initial fields and paired thermal interfaces are defined in the native dictionaries.

Review `system/blockMeshDict` for the original fluid/solid topology. The reference mesh workflow was `blockMesh`, `splitMeshRegions -cellZones -overwrite`, then `checkMesh -allRegions -allTopology -allGeometry`. The supplied starter omits the generated volume mesh and fields.

The drawing is a schematic of the heat sink. Use `sources/reproduction-inputs.json` to distinguish reported inputs from reconstruction assumptions. A new run needs mesh-sensitivity and energy-balance checks before comparison with the experiment.

## Source and changes

© 2016 Luigi Ventola, Gabriele Curcuruto, Matteo Fasano, Saverio Fotia,
Vincenzo Pugliese, Eliodoro Chiavazzo and Pietro Asinari.
[Unshrouded Plate Fin Heat Sinks for Electronics Cooling](https://doi.org/10.3390/en9080608),
Energies 9(8), 608. The paper is distributed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).

Workbench converted the reported dimensions and lowest-flow point to SI units,
reconstructed duct and fin geometry, and created OpenFOAM dictionaries with
explicit assumptions. This distribution contains no paper figures or PDF.
Keep the attribution with copies of the reconstruction.
