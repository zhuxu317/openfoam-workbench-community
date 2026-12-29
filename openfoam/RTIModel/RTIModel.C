// SPDX-License-Identifier: GPL-3.0-or-later
// OpenFOAM Workbench contributors, modified for the 2026-12-29 source distribution.
#include "RTIModel.H"
#include "PstreamReduceOps.H"
#include "mathematicalConstants.H"
#include "unitConversion.H"
#include "volFields.H"

using namespace Foam::constant::mathematical;

template<class CloudType>
Foam::RTIModel<CloudType>::RTIModel
(
    const dictionary& dict,
    CloudType& owner,
    const word& modelName
)
:
    InjectionModel<CloudType>(dict, owner, modelName, typeName),
    positionAxis_(this->coeffDict().lookup("positionAxis")),
    injectorCells_(positionAxis_.size()),
    injectorTetFaces_(positionAxis_.size()),
    injectorTetPts_(positionAxis_.size()),
    duration_(this->coeffDict().getScalar("duration")),
    parcelsPerInjector_(this->coeffDict().getLabel("parcelsPerInjector")),
    flowRateProfile_
    (
        Function1<scalar>::New("flowRateProfile", this->coeffDict(), &owner.mesh())
    ),
    Umag_(Function1<scalar>::New("Umag", this->coeffDict(), &owner.mesh())),
    thetaInner_
    (
        Function1<scalar>::New("thetaInner", this->coeffDict(), &owner.mesh())
    ),
    thetaOuter_
    (
        Function1<scalar>::New("thetaOuter", this->coeffDict(), &owner.mesh())
    ),
    sizeDistribution_
    (
        distributionModel::New
        (
            this->coeffDict().subDict("sizeDistribution"),
            owner.rndGen()
        )
    ),
    nInjected_(this->parcelsAddedTotal()),
    injectorOrder_(identity(positionAxis_.size())),
    tanVec1_(),
    tanVec2_(),
    responseTimeIndex_(this->coeffDict().getScalar("responseTimeIndex")),
    activationTemperature_
    (
        this->coeffDict().getScalar("activationTemperature")
    ),
    ambientTemperature_(this->coeffDict().getScalar("ambientTemperature")),
    conductionFactor_(this->coeffDict().getScalar("conductionFactor")),
    minimumInjectionTime_
    (
        this->coeffDict().template lookupOrDefault<scalar>
        (
            "minimumInjectionTime",
            -GREAT
        )
    ),
    linkTemperature_
    (
        this->template getModelProperty<scalar>
        (
            "linkTemperature",
            ambientTemperature_
        )
    ),
    activationTime_
    (
        this->template getModelProperty<scalar>("activationTime", -1.0)
    ),
    lastUpdateTime_
    (
        this->template getModelProperty<scalar>
        (
            "lastUpdateTime",
            owner.db().time().value()
        )
    )
{
    if (responseTimeIndex_ <= SMALL)
    {
        FatalIOErrorInFunction(this->coeffDict())
            << "responseTimeIndex must be positive" << exit(FatalIOError);
    }
    if (activationTemperature_ <= ambientTemperature_)
    {
        FatalIOErrorInFunction(this->coeffDict())
            << "activationTemperature must exceed ambientTemperature"
            << exit(FatalIOError);
    }
    if (conductionFactor_ < 0)
    {
        FatalIOErrorInFunction(this->coeffDict())
            << "conductionFactor must be non-negative" << exit(FatalIOError);
    }

    updateMesh();
    tanVec1_.setSize(positionAxis_.size());
    tanVec2_.setSize(positionAxis_.size());

    const Time& time = owner.db().time();
    duration_ = time.userTimeToTime(duration_);
    if (minimumInjectionTime_ > -0.5*GREAT)
    {
        minimumInjectionTime_ = time.userTimeToTime(minimumInjectionTime_);
    }
    flowRateProfile_->userTimeToTime(time);
    Umag_->userTimeToTime(time);
    thetaInner_->userTimeToTime(time);
    thetaOuter_->userTimeToTime(time);

    forAll(positionAxis_, i)
    {
        vector& axis = positionAxis_[i].second();
        axis.normalise();

        vector tangent = Zero;
        scalar tangentMagnitude = 0;
        Random& random = this->owner().rndGen();
        while (tangentMagnitude < SMALL)
        {
            const vector candidate = random.sample01<vector>();
            tangent = candidate - (candidate & axis)*axis;
            tangentMagnitude = mag(tangent);
        }
        tanVec1_[i] = tangent/tangentMagnitude;
        tanVec2_[i] = axis^tanVec1_[i];
    }

    this->volumeTotal_ = flowRateProfile_->integrate(0, duration_);
    Info<< "    RTI thermal link: RTI=" << responseTimeIndex_
        << ", Tact=" << activationTemperature_
        << " K, C=" << conductionFactor_;
    if (minimumInjectionTime_ > -0.5*GREAT)
    {
        Info<< ", minimum injection time=" << minimumInjectionTime_ << " s";
    }
    Info<< endl;
    if (activationTime_ >= 0)
    {
        Info<< "    RTI thermal link restored as activated at "
            << activationTime_ << " s" << endl;
    }
}


template<class CloudType>
Foam::RTIModel<CloudType>::RTIModel(const RTIModel<CloudType>& model)
:
    InjectionModel<CloudType>(model),
    positionAxis_(model.positionAxis_),
    injectorCells_(model.injectorCells_),
    injectorTetFaces_(model.injectorTetFaces_),
    injectorTetPts_(model.injectorTetPts_),
    duration_(model.duration_),
    parcelsPerInjector_(model.parcelsPerInjector_),
    flowRateProfile_(model.flowRateProfile_.clone()),
    Umag_(model.Umag_.clone()),
    thetaInner_(model.thetaInner_.clone()),
    thetaOuter_(model.thetaOuter_.clone()),
    sizeDistribution_(model.sizeDistribution_.clone()),
    nInjected_(model.nInjected_),
    injectorOrder_(model.injectorOrder_),
    tanVec1_(model.tanVec1_),
    tanVec2_(model.tanVec2_),
    responseTimeIndex_(model.responseTimeIndex_),
    activationTemperature_(model.activationTemperature_),
    ambientTemperature_(model.ambientTemperature_),
    conductionFactor_(model.conductionFactor_),
    minimumInjectionTime_(model.minimumInjectionTime_),
    linkTemperature_(model.linkTemperature_),
    activationTime_(model.activationTime_),
    lastUpdateTime_(model.lastUpdateTime_)
{}


template<class CloudType>
void Foam::RTIModel<CloudType>::updateMesh()
{
    bitSet reject(positionAxis_.size());
    forAll(positionAxis_, i)
    {
        if
        (
            !this->findCellAtPosition
            (
                injectorCells_[i],
                injectorTetFaces_[i],
                injectorTetPts_[i],
                positionAxis_[i].first(),
                !this->ignoreOutOfBounds_
            )
        )
        {
            reject.set(i);
        }
    }

    const label rejected = reject.count();
    if (rejected)
    {
        reject.flip();
        inplaceSubset(reject, injectorCells_);
        inplaceSubset(reject, injectorTetFaces_);
        inplaceSubset(reject, injectorTetPts_);
        inplaceSubset(reject, positionAxis_);
        Info<< "    " << rejected << " RTI positions rejected, out of bounds"
            << endl;
    }
}


template<class CloudType>
void Foam::RTIModel<CloudType>::updateActivation()
{
    if (activationTime_ >= 0)
    {
        return;
    }

    const scalar currentTime = this->owner().db().time().value();
    const scalar deltaT = currentTime - lastUpdateTime_;
    if (deltaT <= SMALL)
    {
        return;
    }

    const volScalarField& gasTemperature =
        this->owner().mesh().template lookupObject<volScalarField>("T");
    const volVectorField& gasVelocity =
        this->owner().mesh().template lookupObject<volVectorField>("U");

    scalar localTemperature = 0;
    scalar localSpeed = 0;
    label localCount = 0;
    forAll(injectorCells_, i)
    {
        if (injectorCells_[i] >= 0)
        {
            localTemperature += gasTemperature[injectorCells_[i]];
            localSpeed += mag(gasVelocity[injectorCells_[i]]);
            ++localCount;
        }
    }

    const scalar temperatureSum = returnReduce(localTemperature, sumOp<scalar>());
    const scalar speedSum = returnReduce(localSpeed, sumOp<scalar>());
    const label sampleCount = returnReduce(localCount, sumOp<label>());
    if (!sampleCount)
    {
        lastUpdateTime_ = currentTime;
        return;
    }

    const scalar carrierTemperature = temperatureSum/sampleCount;
    const scalar carrierSpeed = speedSum/sampleCount;
    const scalar convectiveRate =
        sqrt(max(carrierSpeed, scalar(1e-6)))/responseTimeIndex_;
    const scalar conductiveRate = conductionFactor_/responseTimeIndex_;
    const scalar totalRate = convectiveRate + conductiveRate;
    const scalar equilibriumTemperature =
    (
        convectiveRate*carrierTemperature
      + conductiveRate*ambientTemperature_
    )/totalRate;

    const scalar previousTemperature = linkTemperature_;
    linkTemperature_ = equilibriumTemperature
        + (linkTemperature_ - equilibriumTemperature)*exp(-totalRate*deltaT);

    if
    (
        previousTemperature < activationTemperature_
     && linkTemperature_ >= activationTemperature_
    )
    {
        const scalar fraction =
            (activationTemperature_ - previousTemperature)
           /(linkTemperature_ - previousTemperature);
        activationTime_ = lastUpdateTime_ + fraction*deltaT;
        Info<< nl << "[prepFoam RTIModel] " << this->modelName()
            << " activated at " << activationTime_ << " s"
            << " (link=" << linkTemperature_ << " K, gas="
            << carrierTemperature << " K, speed=" << carrierSpeed
            << " m/s)" << nl << endl;
    }

    lastUpdateTime_ = currentTime;
}


template<class CloudType>
Foam::scalar Foam::RTIModel<CloudType>::sprayTime
(
    const scalar carrierTime
) const
{
    return activationTime_ < 0
        ? -1
        : carrierTime - max(activationTime_, minimumInjectionTime_);
}


template<class CloudType>
Foam::scalar Foam::RTIModel<CloudType>::timeEnd() const
{
    return GREAT;
}


template<class CloudType>
Foam::label Foam::RTIModel<CloudType>::parcelsToInject
(
    const scalar,
    const scalar time1
)
{
    updateActivation();
    const scalar elapsed = sprayTime(time1 + this->SOI_);
    if (elapsed < 0 || this->volumeTotal_ <= ROOTVSMALL)
    {
        return 0;
    }

    const scalar targetVolume =
        flowRateProfile_->integrate(0, min(elapsed, duration_));
    const scalar volumeFraction = targetVolume/this->volumeTotal_;
    const label targetParcels = ceil
    (
        positionAxis_.size()*parcelsPerInjector_*volumeFraction
    );
    return max(targetParcels - nInjected_, 0);
}


template<class CloudType>
Foam::scalar Foam::RTIModel<CloudType>::volumeToInject
(
    const scalar time0,
    const scalar time1
)
{
    updateActivation();
    if (activationTime_ < 0)
    {
        return 0;
    }

    const scalar start = max(sprayTime(time0 + this->SOI_), scalar(0));
    const scalar end = min
    (
        max(sprayTime(time1 + this->SOI_), scalar(0)),
        duration_
    );
    return end > start ? flowRateProfile_->integrate(start, end) : 0;
}


template<class CloudType>
void Foam::RTIModel<CloudType>::setPositionAndCell
(
    const label parcelI,
    const label,
    const scalar,
    vector& position,
    label& cellOwner,
    label& tetFacei,
    label& tetPti
)
{
    Random& random = this->owner().rndGen();
    random.shuffle(injectorOrder_);
    const label injector = injectorOrder_[parcelI % positionAxis_.size()];
    position = positionAxis_[injector].first();
    cellOwner = injectorCells_[injector];
    tetFacei = injectorTetFaces_[injector];
    tetPti = injectorTetPts_[injector];
}


template<class CloudType>
void Foam::RTIModel<CloudType>::setProperties
(
    const label parcelI,
    const label,
    const scalar time,
    typename CloudType::parcelType& parcel
)
{
    Random& random = this->owner().rndGen();
    const label injector = injectorOrder_[parcelI % positionAxis_.size()];
    const scalar elapsed = max(sprayTime(time), scalar(0));
    const scalar inner = thetaInner_->value(elapsed);
    const scalar outer = thetaOuter_->value(elapsed);
    const scalar coneAngle = degToRad(random.position<scalar>(inner, outer));
    const scalar alpha = sin(coneAngle);
    const scalar beta = twoPi*random.sample01<scalar>();

    vector direction =
        alpha
       *(
            tanVec1_[injector]*cos(beta)
          + tanVec2_[injector]*sin(beta)
        )
      + cos(coneAngle)*positionAxis_[injector].second();
    direction.normalise();

    parcel.U() = Umag_->value(elapsed)*direction;
    parcel.d() = sizeDistribution_().sample();
    ++nInjected_;
}


template<class CloudType>
bool Foam::RTIModel<CloudType>::fullyDescribed() const
{
    return false;
}


template<class CloudType>
bool Foam::RTIModel<CloudType>::validInjection(const label)
{
    return true;
}


template<class CloudType>
#if OPENFOAM >= 2306
void Foam::RTIModel<CloudType>::info()
{
    InjectionModel<CloudType>::info();
    Log_<< "      - RTI link temperature         = " << linkTemperature_ << nl
        << "      - RTI activation time          = " << activationTime_ << nl;
#else
void Foam::RTIModel<CloudType>::info(Ostream& os)
{
    InjectionModel<CloudType>::info(os);
    os  << "      - RTI link temperature         = " << linkTemperature_ << nl
        << "      - RTI activation time          = " << activationTime_ << nl;
#endif
    if (this->writeTime())
    {
        this->setModelProperty("linkTemperature", linkTemperature_);
        this->setModelProperty("activationTime", activationTime_);
        this->setModelProperty("lastUpdateTime", lastUpdateTime_);
    }
}
