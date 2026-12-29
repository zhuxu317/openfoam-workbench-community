// SPDX-License-Identifier: GPL-3.0-or-later
// Adapted from OpenCFD OpenFOAM v2206 fireFoam. Workbench changes documented in README.md.
// OpenFOAM Workbench contributors, modified for the 2026-12-29 source distribution.
#include "fvCFD.H"
#include "turbulentFluidThermoModel.H"
#include "basicReactingCloud.H"
#include "surfaceFilmModel.H"
#include "pyrolysisModelCollection.H"
#include "radiationModel.H"
#include "SLGThermo.H"
#include "solidChemistryModel.H"
#include "psiReactionThermo.H"
#include "CombustionModel.H"
#include "pimpleControl.H"
#include "fvOptions.H"

int main(int argc, char *argv[])
{
    Foam::argList::addNote
    (
        "FireFOAM v2206 with a post-thermo coupled-boundary temperature guard"
    );

    #include "postProcess.H"
    #include "addCheckCaseOptions.H"
    #include "setRootCaseLists.H"
    #include "createTime.H"
    #include "createMesh.H"
    #include "createControl.H"
    #include "createFields.H"
    #include "createFieldRefs.H"
    #include "initContinuityErrs.H"
    #include "createTimeControls.H"
    #include "compressibleCourantNo.H"
    #include "setInitialDeltaT.H"
    #include "createRegionControls.H"

    const Foam::dictionary& boundedThermoControls =
        runTime.controlDict().subDict("boundedThermo");
    const Foam::scalar boundedThermoMin =
        boundedThermoControls.get<Foam::scalar>("min");
    const Foam::scalar boundedThermoMax =
        boundedThermoControls.get<Foam::scalar>("max");

    if (boundedThermoMin < 0 || boundedThermoMax < boundedThermoMin)
    {
        FatalIOErrorInFunction(boundedThermoControls)
            << "Invalid boundedThermo interval [" << boundedThermoMin
            << ", " << boundedThermoMax << ']'
            << Foam::exit(Foam::FatalIOError);
    }

    turbulence->validate();

    Foam::Info<< "\nStarting time loop\n" << Foam::endl;

    while (runTime.run())
    {
        #include "readTimeControls.H"
        #include "compressibleCourantNo.H"
        #include "solidRegionDiffusionNo.H"
        #include "setMultiRegionDeltaT.H"
        #include "setDeltaT.H"

        ++runTime;

        Foam::Info<< "Time = " << runTime.timeName() << Foam::nl << Foam::endl;

        parcels.evolve();
        surfaceFilm.evolve();

        if (solvePyrolysisRegion)
        {
            pyrolysis.evolve();
        }

        if (solvePrimaryRegion)
        {
            #include "rhoEqn.H"

            while (pimple.loop())
            {
                #include "UEqn.H"
                #include "YEEqn.H"

                while (pimple.correct())
                {
                    #include "pEqn.H"
                }

                if (pimple.turbCorr())
                {
                    turbulence->correct();
                }
            }

            rho = thermo.rho();
        }

        runTime.write();
        runTime.printExecutionTime(Foam::Info);
    }

    Foam::Info<< "End\n" << Foam::endl;
    return 0;
}
