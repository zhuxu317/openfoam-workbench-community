# boundedFireFoam

This is a minimal OpenFOAM v2206 `fireFoam` variant. It keeps the stock solver
algorithm, checks temperature after `thermo.correct()`, and, only when it is
outside the declared interval, clamps temperature and reconstructs sensible
enthalpy consistently from the bounded state.

The variant exists because the NIST parallel-panel runtime showed that stock
v2206 `limitTemperature` evaluates the pre-update temperature and reports zero
corrections, while the immediately following `thermo.correct()` can produce a
temperature below the common JANAF range. This is a numerical validity guard,
not a physical model or calibration.

Build after sourcing OpenFOAM v2206:

```bash
wmake openfoam/boundedFireFoam
```

The executable is written to `$FOAM_USER_APPBIN/boundedFireFoam`. Cases need
the standard `limitTemperature` option and an explicit control entry:

```foam
boundedThermo
{
    min 200;
    max 4000;
}
```

The duplicated bounds are intentional and must agree: the stock option guards
the internal energy equation, while this solver-level check also covers
temperature values created on coupled boundaries by the subsequent
thermodynamic inversion. The bounded enthalpy is passed directly back to the
thermo model; reapplying the old energy boundary coefficients between those
operations would undo the boundary correction.
