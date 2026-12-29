# prepFoam RTIModel for OpenFOAM/FireFOAM v2206 and v2306

This runtime injection model extends FireFOAM's reacting parcel cloud with a
sprinkler thermal link. It samples carrier-phase `T` and `U` at the head every
solver step, integrates RTI plus conduction-factor response, and begins the
configured cone spray only after the link reaches its activation temperature.
An optional `minimumInjectionTime` delays water release without delaying or
overwriting the computed RTI activation time. This supports a staged dry-fire
gate followed by suppression while retaining the actual thermal-link history;
if omitted, injection begins at activation exactly as before.

Build it in the target OpenFOAM shell:

```bash
source /path/to/OpenFOAM-v2306/etc/bashrc
wmake libso
```

Cases load `libprepFoamRTIModel.so` from `system/controlDict` and select
`type RTIModel` inside the solver-version cloud dictionary
(`constant/reactingCloud1Properties` in v2206 or
`constant/suppressionCloudProperties` in the FM v2306 solver). prepFoam builds the
library on demand and copies this source under `.prepfoam/openfoam/RTIModel`
so an exported case retains its non-standard model provenance.

The model stores link temperature, activation time, and last update time in
the normal cloud output properties. A `latestTime` restart therefore restores
the trigger state. It supports serial and decomposed runs. The RTI link is a
lumped thermal-response model; nozzle-specific spray distributions and film
wetting still require sourced input and a prepared compatible film region.
