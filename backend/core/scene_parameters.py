"""Presence-based parameter resolution shared by generated and annotated scenes.

This does not validate devices or choose an entry point's numeric defaults.
Missing, null and explicit zero remain distinct at the caller's schema boundary.
"""

from copy import deepcopy
from dataclasses import dataclass
from typing import Mapping


@dataclass(frozen=True)
class ResolvedParameters:
    values: dict
    origins: dict[str, str]
    source_fields: list[str]
    defaulted_fields: list[str]


def resolve_parameters(supplied: Mapping, layers: list[tuple[str, Mapping]], *, fields=None) -> ResolvedParameters:
    values, origins = {}, {}
    for origin, defaults in layers:
        values.update(deepcopy(dict(defaults)))
        origins.update({key: origin for key in defaults})
    values.update(deepcopy(dict(supplied)))
    origins.update({key: "explicit_input" for key in supplied})
    tracked = set(values) if fields is None else set(fields)
    return ResolvedParameters(
        values=values,
        origins={key: origins.get(key, "unknown") for key in sorted(tracked)},
        source_fields=sorted(tracked & supplied.keys()),
        defaulted_fields=sorted(tracked - supplied.keys()),
    )
