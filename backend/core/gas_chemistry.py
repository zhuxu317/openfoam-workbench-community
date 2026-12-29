"""Install source-backed single-step gas chemistry for FireFOAM v2206."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from pydantic import BaseModel


FuelSpecies = Literal["CH4", "C3H8", "C3H6"]


class GasChemistrySpec(BaseModel):
    fuel: FuelSpecies
    tutorial: str
    reaction_name: str | None = None
    reaction: str | None = None
    thermo_block: str | None = None
    provenance: str


_PROPYLENE_THERMO = """C3H6
{
    specie
    {
        molWeight       42.0813;
    }
    thermodynamics
    {
        Tlow            200;
        Thigh           6000;
        Tcommon         1000;
        highCpCoeffs    ( 6.0387 0.0162964 -5.82131e-06 9.35937e-10 -5.58603e-14 -741.715 -8.43826 );
        lowCpCoeffs     ( 3.83464 0.00329079 5.05228e-05 -6.66251e-08 2.63707e-11 788.717 7.53408 );
    }
    transport
    {
        As              1.67212e-06;
        Ts              170.672;
    }
}"""


CHEMISTRY_SPECS: dict[FuelSpecies, GasChemistrySpec] = {
    "CH4": GasChemistrySpec(
        fuel="CH4",
        tutorial="LES/smallPoolFire3D",
        provenance="OpenFOAM-v2206 fireFoam LES/smallPoolFire3D tutorial",
    ),
    "C3H8": GasChemistrySpec(
        fuel="C3H8",
        tutorial="LES/oppositeBurningPanels",
        provenance="OpenFOAM-v2206 fireFoam LES/oppositeBurningPanels tutorial",
    ),
    "C3H6": GasChemistrySpec(
        fuel="C3H6",
        tutorial="LES/oppositeBurningPanels",
        reaction_name="propyleneReaction",
        reaction="C3H6 + 4.5O2 + 16.92N2 = 3CO2 + 3H2O + 16.92N2",
        thermo_block=_PROPYLENE_THERMO,
        provenance=(
            "C3H6 NASA polynomial from OpenFOAM-v2206 etc/thermoData/thermoData "
            "entry C3H6_propylene; generic Sutherland transport closure and reaction "
            "form follow the stock oppositeBurningPanels tutorial"
        ),
    ),
}


def default_openfoam_root() -> Path:
    configured = os.getenv("PREPFOAM_OPENFOAM_ROOT")
    if configured:
        return Path(configured).expanduser().resolve()
    return Path(__file__).resolve().parents[2] / ".workbench-unconfigured" / "openfoam_root"


def install_single_step_gas_chemistry(
    case: Path,
    fuel: FuelSpecies,
    *,
    openfoam_root: Path | None = None,
) -> dict:
    case = case.resolve()
    spec = CHEMISTRY_SPECS[fuel]
    root = (openfoam_root or default_openfoam_root()).resolve()
    template = root / "tutorials" / "combustion" / "fireFoam" / spec.tutorial
    source_constant = template / "constant"
    required = [
        source_constant / "thermophysicalProperties",
        source_constant / "thermo.compressibleGas",
        source_constant / "reactions",
    ]
    missing = [str(path) for path in required if not path.is_file()]
    if missing:
        raise FileNotFoundError("missing FireFOAM chemistry template: " + ", ".join(missing))

    constant = case / "constant"
    zero = case / "0"
    if not constant.is_dir() or not zero.is_dir():
        raise ValueError("gas chemistry installation requires case 0/ and constant/")
    for source in required:
        shutil.copy2(source, constant / source.name)

    template_fuel = _declared_fuel(constant / "thermophysicalProperties")
    if fuel != template_fuel:
        thermo_path = constant / "thermo.compressibleGas"
        thermo_text = thermo_path.read_text()
        if spec.thermo_block is None or spec.reaction is None or spec.reaction_name is None:
            raise ValueError(f"no explicit conversion from {template_fuel} to {fuel}")
        thermo_path.write_text(
            _replace_named_block(thermo_text, template_fuel, spec.thermo_block)
        )
        properties = constant / "thermophysicalProperties"
        properties.write_text(
            re.sub(
                rf"(^\s*fuel\s+){re.escape(template_fuel)};",
                rf"\g<1>{fuel};",
                properties.read_text(),
                count=1,
                flags=re.MULTILINE,
            )
        )
        reactions = constant / "reactions"
        reactions.write_text(_reaction_dictionary(spec.reaction_name, spec.reaction))

    previous_fields = [name for name in ("CH4", "C3H8", "C3H6") if (zero / name).is_file()]
    if fuel not in previous_fields:
        source_name = template_fuel if (zero / template_fuel).is_file() else None
        if source_name is None:
            source_name = next(iter(previous_fields), None)
        if source_name is None:
            raise ValueError(
                f"cannot create 0/{fuel}: no existing CH4, C3H8, or C3H6 field to adapt"
            )
        source_path = zero / source_name
        (zero / fuel).write_text(_replace_field_object(source_path.read_text(), fuel))
    for name in ("CH4", "C3H8", "C3H6"):
        if name != fuel and (zero / name).is_file():
            (zero / name).unlink()

    replaced_tokens: dict[str, list[str]] = {}
    stale_fuels = {"CH4", "C3H8", "C3H6"} - {fuel}
    for relative in ("system/fvSchemes", "system/fvSolution"):
        path = case / relative
        if not path.is_file():
            continue
        text = path.read_text()
        replaced = sorted(name for name in stale_fuels if re.search(rf"\b{name}\b", text))
        for name in replaced:
            text = re.sub(rf"\b{re.escape(name)}\b", fuel, text)
        path.write_text(text)
        if replaced:
            replaced_tokens[relative] = replaced

    record = {
        "schema": "prepfoam-gas-chemistry-v1",
        "installed_at": datetime.now(timezone.utc).isoformat(),
        "fuel": fuel,
        "template_fuel": template_fuel,
        "template": str(template),
        "provenance": spec.provenance,
        "reaction": _reaction_text(constant / "reactions"),
        "source_hashes": {
            path.name: _sha256(path)
            for path in required
        },
        "installed_hashes": {
            name: _sha256(constant / name)
            for name in ("thermophysicalProperties", "thermo.compressibleGas", "reactions")
        },
        "replaced_system_fuel_tokens": replaced_tokens,
        "limitations": [
            "singleStepReactingMixture is a one-reaction reduced chemistry model",
            "the propylene transport coefficients use the stock tutorial generic closure",
        ] if fuel == "C3H6" else [],
    }
    (case / ".prepfoam_gas_chemistry.json").write_text(json.dumps(record, indent=2) + "\n")
    return record


def _declared_fuel(path: Path) -> str:
    match = re.search(r"^\s*fuel\s+([A-Za-z0-9_]+)\s*;", path.read_text(), re.MULTILINE)
    if not match:
        raise ValueError(f"no fuel declaration in {path}")
    return match.group(1)


def _replace_named_block(text: str, name: str, replacement: str) -> str:
    match = re.search(rf"^{re.escape(name)}\s*$", text, re.MULTILINE)
    if not match:
        raise ValueError(f"thermo species block {name!r} is missing")
    opening = text.find("{", match.end())
    depth = 0
    for index in range(opening, len(text)):
        if text[index] == "{":
            depth += 1
        elif text[index] == "}":
            depth -= 1
            if depth == 0:
                return text[:match.start()] + replacement + text[index + 1:]
    raise ValueError(f"thermo species block {name!r} is unterminated")


def _replace_field_object(text: str, fuel: str) -> str:
    updated, count = re.subn(
        r"(^\s*object\s+)[^;]+;",
        rf"\g<1>{fuel};",
        text,
        count=1,
        flags=re.MULTILINE,
    )
    if count != 1:
        raise ValueError("OpenFOAM field has no FoamFile object entry")
    return updated


def _reaction_dictionary(name: str, reaction: str) -> str:
    return f"""species
(
    O2
    H2O
    C3H6
    CO2
    N2
);

reactions
{{
    {name}
    {{
        type         irreversibleinfiniteReaction;
        reaction     \"{reaction}\";
    }}
}}
"""


def _reaction_text(path: Path) -> str:
    match = re.search(r'reaction\s+"([^"]+)"\s*;', path.read_text())
    return match.group(1) if match else ""


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()
