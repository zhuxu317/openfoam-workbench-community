"""Pure suppression dictionary rendering and sprinkler validation."""
from __future__ import annotations

from math import sqrt
from typing import Any

def foam_vector(values: tuple[float, float, float]) -> str:
    return "(" + " ".join(f"{value:.9g}" for value in values) + ")"


def normalised_direction(head: Any) -> tuple[float, float, float]:
    magnitude = sum(value * value for value in head.direction) ** 0.5
    if magnitude <= 1e-12:
        raise ValueError(f"{head.name}: sprinkler direction must be non-zero")
    return tuple(value / magnitude for value in head.direction)


def validate_sprinkler(head: Any) -> None:
    if head.cone_inner_angle >= head.cone_outer_angle:
        raise ValueError(f"{head.name}: inner cone angle must be below outer cone angle")
    if not (
        head.droplet_min_diameter <= head.droplet_mean_diameter
        <= head.droplet_max_diameter
    ):
        raise ValueError(
            f"{head.name}: droplet diameters must satisfy min <= mean <= max"
        )
    if head.activation_mode == "rti_predicted" and head.predicted_activation_time is None:
        raise ValueError(
            f"{head.name}: RTI-predicted activation requires a predicted activation time"
        )
    if (
        head.activation_mode == "rti_runtime"
        and head.activation_temperature <= head.ambient_temperature
    ):
        raise ValueError(
            f"{head.name}: RTI runtime activation temperature must exceed ambient temperature"
        )


def effective_activation_time(head: Any) -> float | None:
    if head.activation_mode == "rti_predicted":
        if head.predicted_activation_time is None:
            raise ValueError(
                f"{head.name}: RTI-predicted activation requires a predicted activation time"
            )
        return head.predicted_activation_time
    if head.activation_mode == "live_temperature":
        return (
            head.triggered_activation_time
            if head.triggered_activation_time is not None
            else 1.0e30
        )
    if head.activation_mode == "rti_runtime":
        return None
    return head.activation_time


def render_reacting_cloud(suppression: Any) -> str:
    heads = [head for head in suppression.sprinklers if head.enabled]
    active = suppression.enabled and bool(heads)
    models = []
    if active:
        for head in heads:
            validate_sprinkler(head)
            direction = normalised_direction(head)
            mass_total = head.mass_flow_rate * head.duration
            runtime_rti = head.activation_mode == "rti_runtime"
            activation_time = 0.0 if runtime_rti else effective_activation_time(head)
            model_type = "RTIModel" if runtime_rti else "coneInjection"
            rti_coefficients = ""
            if runtime_rti:
                rti_coefficients = f"""            responseTimeIndex   {head.response_time_index:.9g};
            activationTemperature {head.activation_temperature:.9g};
            ambientTemperature  {head.ambient_temperature:.9g};
            conductionFactor    {head.conduction_factor:.9g};
"""
            models.append(f"""        {head.name}
        {{
            type                {model_type};
            SOI                 {activation_time:.9g};
{rti_coefficients}            duration            {head.duration:.9g};
            positionAxis
            (
                (({foam_vector(head.position)[1:-1]}) ({foam_vector(direction)[1:-1]}))
            );
            massTotal           {mass_total:.9g};
            parcelsPerInjector  {head.parcels_per_injector};
            parcelBasisType     mass;
            flowRateProfile     constant 1;
            Umag                constant {head.injection_velocity:.9g};
            thetaInner          constant {head.cone_inner_angle:.9g};
            thetaOuter          constant {head.cone_outer_angle:.9g};
            sizeDistribution
            {{
                type            RosinRammler;
                RosinRammlerDistribution
                {{
                    minValue    {head.droplet_min_diameter:.9g};
                    maxValue    {head.droplet_max_diameter:.9g};
                    lambda      {head.droplet_mean_diameter:.9g};
                    n           {head.distribution_spread:.9g};
                }}
            }}
        }}""")
    injection_models = "\n\n".join(models)
    water_temperature = heads[0].water_temperature if heads else 300.0
    surface_film_coeffs = ""
    if suppression.surface_film:
        surface_film_coeffs = """    thermoSurfaceFilmCoeffs
    {
        interactionType splashBai;
        deltaWet 0.0005;
        Adry 2630;
        Awet 1320;
        Cf 0.6;
    }
"""
    return f"""FoamFile
{{
    version     2.0;
    format      ascii;
    class       dictionary;
    object      reactingCloud1Properties;
}}

solution
{{
    active          {'true' if active else 'false'};
    coupled         {'yes' if active else 'no'};
    transient       yes;
    cellValueSourceCorrection yes;
    maxCo           0.3;

    sourceTerms
    {{
        schemes
        {{
            rho         explicit 1;
            U           explicit 1;
            Yi          explicit 1;
            h           explicit 1;
            radiation   explicit 1;
        }}
    }}
    interpolationSchemes
    {{
        rho         cell;
        U           cellPoint;
        thermo:mu   cell;
        T           cell;
        Cp          cell;
        kappa       cell;
        p           cell;
    }}
    integrationSchemes
    {{
        U           Euler;
        T           analytical;
    }}
}}

constantProperties
{{
    rho0            1000;
    T0              {water_temperature:.9g};
    Cp0             4187;
    constantVolume  false;
}}

subModels
{{
    particleForces
    {{
        sphereDrag;
        gravity;
    }}
    injectionModels
    {{
{injection_models}
    }}
    dispersionModel none;
    patchInteractionModel standardWallInteraction;
    heatTransferModel RanzMarshall;
    compositionModel singlePhaseMixture;
    phaseChangeModel liquidEvaporation;
    devolatilisationModel none;
    surfaceReactionModel none;
    stochasticCollisionModel none;
    surfaceFilmModel {'thermoSurfaceFilm' if suppression.surface_film else 'none'};
    radiation off;

    standardWallInteractionCoeffs
    {{
        type {suppression.wall_interaction};
    }}
    RanzMarshallCoeffs
    {{
        BirdCorrection true;
    }}
    singlePhaseMixtureCoeffs
    {{
        phases
        (
            liquid {{ H2O 1; }}
        );
    }}
    liquidEvaporationCoeffs
    {{
        enthalpyTransfer enthalpyDifference;
        activeLiquids ( H2O );
    }}
{surface_film_coeffs}
}}

cloudFunctions
{{}}
"""
