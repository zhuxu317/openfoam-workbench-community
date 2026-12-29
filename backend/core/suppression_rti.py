"""Pure RTI activation prediction used by suppression endpoints."""
from __future__ import annotations

from math import exp, sqrt
from typing import Sequence


def predict_activation(
    samples: Sequence[tuple[float, float, float]],
    *,
    response_time_index: float,
    activation_temperature: float,
    ambient_temperature: float,
    conduction_factor: float,
) -> dict:
    ordered = sorted(samples, key=lambda sample: sample[0])
    if any(right[0] <= left[0] for left, right in zip(ordered, ordered[1:])):
        raise ValueError("RTI sample times must be strictly increasing")
    if not ordered:
        raise ValueError("RTI prediction requires at least one sample")

    element_temperature = ambient_temperature
    trace = [{
        "time": ordered[0][0],
        "element_temperature": element_temperature,
    }]
    activation_time = (
        ordered[0][0]
        if element_temperature >= activation_temperature
        else None
    )
    for left, right in (zip(ordered, ordered[1:]) if activation_time is None else ()):
        dt = right[0] - left[0]
        gas_temperature = 0.5 * (left[1] + right[1])
        gas_velocity = 0.5 * (left[2] + right[2])
        convective_rate = sqrt(max(gas_velocity, 1.0e-6)) / response_time_index
        conductive_rate = conduction_factor / response_time_index
        total_rate = convective_rate + conductive_rate
        equilibrium = (
            convective_rate * gas_temperature
            + conductive_rate * ambient_temperature
        ) / total_rate
        previous_temperature = element_temperature
        element_temperature = equilibrium + (
            element_temperature - equilibrium
        ) * exp(-total_rate * dt)
        trace.append({
            "time": right[0],
            "element_temperature": element_temperature,
        })
        if previous_temperature < activation_temperature <= element_temperature:
            fraction = (
                (activation_temperature - previous_temperature)
                / (element_temperature - previous_temperature)
            )
            activation_time = left[0] + fraction * dt
            break

    return {
        "activated": activation_time is not None,
        "activation_time": activation_time,
        "last_element_temperature": element_temperature,
        "method": "RTI lumped-link prediction using prescribed gas temperature and velocity history",
        "closed_loop": False,
        "trace": trace,
    }
