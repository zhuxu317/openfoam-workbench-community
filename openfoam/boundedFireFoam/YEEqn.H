// SPDX-License-Identifier: GPL-3.0-or-later
// Adapted from OpenCFD OpenFOAM v2206 fireFoam. Workbench changes documented in README.md.
// OpenFOAM Workbench contributors, modified for the 2026-12-29 source distribution.
Foam::tmp<Foam::fv::convectionScheme<Foam::scalar>> mvConvection
(
    Foam::fv::convectionScheme<Foam::scalar>::New
    (
        mesh,
        fields,
        phi,
        mesh.divScheme("div(phi,Yi_h)")
    )
);
{
    combustion->correct();
    Qdot = combustion->Qdot();
    Foam::volScalarField Yt(0.0*Y[0]);

    forAll(Y, i)
    {
        if (i != inertIndex && composition.active(i))
        {
            Foam::volScalarField& Yi = Y[i];

            Foam::fvScalarMatrix YiEqn
            (
                Foam::fvm::ddt(rho, Yi)
              + mvConvection->fvmDiv(phi, Yi)
              - Foam::fvm::laplacian(turbulence->alphaEff(), Yi)
             ==
                parcels.SYi(i, Yi)
              + surfaceFilm.Srho(i)
              + combustion->R(Yi)
              + fvOptions(rho, Yi)
            );

            YiEqn.relax();
            fvOptions.constrain(YiEqn);
            YiEqn.solve(mesh.solver("Yi"));
            fvOptions.correct(Yi);
            Yi.max(0.0);
            Yt += Yi;
        }
    }

    Y[inertIndex] = Foam::scalar(1) - Yt;
    Y[inertIndex].max(0.0);

    radiation->correct();

    Foam::volScalarField& he = thermo.he();

    Foam::fvScalarMatrix EEqn
    (
        Foam::fvm::ddt(rho, he) + mvConvection->fvmDiv(phi, he)
      + Foam::fvc::ddt(rho, K) + Foam::fvc::div(phi, K)
      +
        (
            he.name() == "e"
          ? Foam::fvc::div
            (
                Foam::fvc::absolute(phi/Foam::fvc::interpolate(rho), U),
                p,
                "div(phiv,p)"
            )
          : -dpdt
        )
      - Foam::fvm::laplacian(turbulence->alphaEff(), he)
     ==
        Qdot
      + radiation->Sh(thermo, he)
      + parcels.Sh(he)
      + surfaceFilm.Sh()
      + fvOptions(rho, he)
    );

    EEqn.relax();
    fvOptions.constrain(EEqn);
    EEqn.solve();
    fvOptions.correct(he);
    thermo.correct();

    const Foam::dictionary& boundedThermo =
        runTime.controlDict().subDict("boundedThermo");
    const Foam::scalar boundedTmin = boundedThermo.get<Foam::scalar>("min");
    const Foam::scalar boundedTmax = boundedThermo.get<Foam::scalar>("max");
    Foam::volScalarField& boundedT = thermo.T();
    const Foam::scalar observedTmin = min(boundedT).value();
    const Foam::scalar observedTmax = max(boundedT).value();

    if (observedTmin < boundedTmin || observedTmax > boundedTmax)
    {
        boundedT.max(boundedTmin);
        boundedT.min(boundedTmax);
        he = thermo.he(thermo.p(), boundedT);
        thermo.correct();

        Foam::Info<< "boundedFireFoam corrected thermo T from ["
            << observedTmin << ", " << observedTmax << "] to ["
            << min(boundedT).value() << ", " << max(boundedT).value() << ']'
            << Foam::endl;
    }

    Foam::Info<< "min/max(T) = "
        << min(boundedT).value() << ", " << max(boundedT).value() << Foam::endl;
}
