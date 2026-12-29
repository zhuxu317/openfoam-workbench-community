// SPDX-License-Identifier: GPL-3.0-or-later
// OpenFOAM Workbench contributors, modified for the 2026-12-29 source distribution.
#ifndef prepFoam_RTIModel_H
#define prepFoam_RTIModel_H

#include "InjectionModel.H"
#include "distributionModel.H"
#include "Function1.H"
#include "vectorList.H"

namespace Foam
{

template<class CloudType>
class RTIModel
:
    public InjectionModel<CloudType>
{
    List<Tuple2<vector, vector>> positionAxis_;
    labelList injectorCells_;
    labelList injectorTetFaces_;
    labelList injectorTetPts_;
    scalar duration_;
    const label parcelsPerInjector_;
    autoPtr<Function1<scalar>> flowRateProfile_;
    autoPtr<Function1<scalar>> Umag_;
    autoPtr<Function1<scalar>> thetaInner_;
    autoPtr<Function1<scalar>> thetaOuter_;
    autoPtr<distributionModel> sizeDistribution_;
    mutable label nInjected_;
    labelList injectorOrder_;
    vectorList tanVec1_;
    vectorList tanVec2_;

    const scalar responseTimeIndex_;
    const scalar activationTemperature_;
    const scalar ambientTemperature_;
    const scalar conductionFactor_;
    scalar minimumInjectionTime_;
    scalar linkTemperature_;
    scalar activationTime_;
    scalar lastUpdateTime_;

    void updateActivation();
    scalar sprayTime(const scalar carrierTime) const;

public:

    TypeName("RTIModel");

    RTIModel
    (
        const dictionary& dict,
        CloudType& owner,
        const word& modelName
    );

    RTIModel(const RTIModel<CloudType>& model);

    virtual autoPtr<InjectionModel<CloudType>> clone() const
    {
        return autoPtr<InjectionModel<CloudType>>
        (
            new RTIModel<CloudType>(*this)
        );
    }

    virtual ~RTIModel() = default;

    virtual void updateMesh();
    virtual scalar timeEnd() const;
    virtual label parcelsToInject(const scalar time0, const scalar time1);
    virtual scalar volumeToInject(const scalar time0, const scalar time1);

    virtual void setPositionAndCell
    (
        const label parcelI,
        const label nParcels,
        const scalar time,
        vector& position,
        label& cellOwner,
        label& tetFacei,
        label& tetPti
    );

    virtual void setProperties
    (
        const label parcelI,
        const label nParcels,
        const scalar time,
        typename CloudType::parcelType& parcel
    );

    virtual bool fullyDescribed() const;
    virtual bool validInjection(const label parcelI);
#if OPENFOAM >= 2306
    virtual void info();
#else
    virtual void info(Ostream& os);
#endif
};

}

#endif
