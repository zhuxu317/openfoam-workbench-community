"""FM v2306 RTI injection entries from versioned sprinkler intentions."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass


_WORD = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")


@dataclass(frozen=True)
class RTIInjectionPlan:
    text: str
    head_names: tuple[str, ...]
    parcel_total: int
    example_fields: tuple[str, ...]


def _parameter(head: dict, name: str, unit: str | None = None):
    item = head.get("parameters", {}).get(name)
    if not isinstance(item, dict) or item.get("value") is None:
        raise ValueError(f"{head.get('name', '<unnamed>')}.{name}: value required")
    if unit is not None and item.get("unit") != unit:
        raise ValueError(f"{head['name']}.{name}: expected unit {unit}")
    return item["value"]


def _number(head: dict, name: str, unit: str, *, minimum: float = 0) -> float:
    value = _parameter(head, name, unit)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= minimum:
        raise ValueError(f"{head['name']}.{name}: finite value above {minimum} required")
    return float(value)


def _vector(head: dict, name: str, *, normalized: bool = False) -> tuple[float, float, float]:
    unit = "1" if normalized else "m"
    value = _parameter(head, name, unit)
    if not isinstance(value, list) or len(value) != 3 or any(
        isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v)
        for v in value
    ):
        raise ValueError(f"{head['name']}.{name}: finite 3D vector required")
    magnitude = math.sqrt(sum(v * v for v in value))
    if normalized:
        if magnitude <= 1e-12:
            raise ValueError(f"{head['name']}.{name}: zero direction")
        return tuple(v / magnitude for v in value)
    return tuple(float(v) for v in value)


def _fmt(value: float) -> str:
    return f"{value:.12g}"


def render_fm_v2306_rti_injections(configuration: dict) -> RTIInjectionPlan:
    """Render one runtime thermal link per head; never invent activation time."""
    blocks: list[str] = []
    names: list[str] = []
    examples: list[str] = []
    parcel_total = 0
    for head in configuration.get("sprinklers", []):
        name = head.get("name")
        if not isinstance(name, str) or not _WORD.fullmatch(name) or name in names:
            raise ValueError(f"invalid or duplicate sprinkler name: {name}")
        if _parameter(head, "activation_mode") != "rti":
            raise ValueError(f"{name}.activation_mode: only runtime RTI supported")
        if head.get("parameters", {}).get("activation_time", {}).get("value") is not None:
            raise ValueError(f"{name}.activation_time: fixed time conflicts with runtime RTI")
        position = _vector(head, "position")
        direction = _vector(head, "direction", normalized=True)
        rti = _number(head, "response_time_index", "(m s)^0.5")
        tact = _number(head, "activation_temperature", "K")
        tamb = _number(head, "ambient_temperature", "K")
        c_factor = _number(head, "conduction_factor", "(m/s)^0.5", minimum=-1)
        if tact <= tamb or c_factor < 0:
            raise ValueError(f"{name}: activation temperature must exceed ambient; C >= 0")
        duration = _number(head, "duration", "s")
        mass_rate = _number(head, "mass_flow_rate", "kg/s")
        parcel_rate = _number(head, "parcels_per_second", "1/s")
        count = parcel_rate * duration
        if abs(count - round(count)) > 1e-6 or count > 2_000_000_000:
            raise ValueError(f"{name}.parcels_per_second: duration must yield supported integer total")
        parcel_total += round(count)
        velocity = _parameter(head, "velocity_distribution")
        if not isinstance(velocity, dict) or velocity.get("type") != "uniform":
            raise ValueError(f"{name}.velocity_distribution: uniform speed required")
        speed = velocity.get("speed")
        if not isinstance(speed, (int, float)) or speed <= 0 or not math.isfinite(speed):
            raise ValueError(f"{name}.velocity_distribution.speed: positive finite m/s required")
        angles = _parameter(head, "spray_angles")
        distribution = _parameter(head, "droplet_size_distribution")
        if not isinstance(angles, dict) or not 0 <= angles.get("inner_half_angle_deg", -1) < angles.get("outer_half_angle_deg", -1) <= 90:
            raise ValueError(f"{name}.spray_angles: invalid cone half angles")
        if not isinstance(distribution, dict) or distribution.get("type") != "RosinRammler":
            raise ValueError(f"{name}.droplet_size_distribution: RosinRammler required")
        diameter = [distribution.get(key) for key in ("min", "scale", "max")]
        shape = distribution.get("shape")
        if any(not isinstance(v, (int, float)) or not math.isfinite(v) or v <= 0 for v in (*diameter, shape)) or not diameter[0] <= diameter[1] <= diameter[2]:
            raise ValueError(f"{name}.droplet_size_distribution: invalid diameter bounds/shape")
        for key, value in head["parameters"].items():
            if isinstance(value, dict) and value.get("status") == "example":
                examples.append(f"{name}.{key}")
        pos = " ".join(_fmt(value) for value in position)
        axis = " ".join(_fmt(value) for value in direction)
        blocks.append(f"""    {name}
    {{
        type RTIModel;
        SOI 0;
        responseTimeIndex {_fmt(rti)};
        activationTemperature {_fmt(tact)};
        ambientTemperature {_fmt(tamb)};
        conductionFactor {_fmt(c_factor)};
        duration {_fmt(duration)};
        positionAxis ((({pos}) ({axis})));
        massTotal {_fmt(mass_rate * duration)};
        parcelsPerInjector {round(count)};
        parcelBasisType mass;
        flowRateProfile constant 1;
        Umag constant {_fmt(speed)};
        thetaInner constant {_fmt(angles['inner_half_angle_deg'])};
        thetaOuter constant {_fmt(angles['outer_half_angle_deg'])};
        sizeDistribution
        {{
            type RosinRammler;
            RosinRammlerDistribution
            {{
                minValue {_fmt(diameter[0])};
                maxValue {_fmt(diameter[2])};
                lambda {_fmt(diameter[1])};
                n {_fmt(shape)};
            }}
        }}
    }}""")
        names.append(name)
    return RTIInjectionPlan(
        "injectionModels\n{\n" + "\n\n".join(blocks) + "\n}\n",
        tuple(names), parcel_total, tuple(examples)
    )
