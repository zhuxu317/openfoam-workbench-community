"""Rewrite 0/ boundary conditions for fireFoam/OpenFOAM cases."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

HEADER = """/*--------------------------------*- C++ -*----------------------------------*\\
| =========                 |                                                 |
| \\\\      /  F ield         | OpenFOAM: The Open Source CFD Toolbox           |
|  \\\\    /   O peration     | Version:  v2206                                 |
|   \\\\  /    A nd           | Website:  www.openfoam.com                      |
|    \\\\/     M anipulation  |                                                 |
\\*---------------------------------------------------------------------------*/
FoamFile
{{
    version     2.0;
    format      ascii;
    class       {cls};
    object      {obj};
}}
// * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * //

dimensions      {dims};

internalField   uniform {internal};

boundaryField
{{
{boundary}
}}


// ************************************************************************* //
"""


BOUNDARY_RADIATION_HEADER = """/*--------------------------------*- C++ -*----------------------------------*\\
| =========                 |                                                 |
| \\\\      /  F ield         | OpenFOAM: The Open Source CFD Toolbox           |
|  \\\\    /   O peration     | Version:  v2206                                 |
|   \\\\  /    A nd           | Website:  www.openfoam.com                      |
|    \\\\/     M anipulation  |                                                 |
\\*---------------------------------------------------------------------------*/
FoamFile
{
    version     2.0;
    format      ascii;
    class       dictionary;
    object      boundaryRadiationProperties;
}
// * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * //

"""


def block(lines: str) -> str:
    return "".join(f"        {ln}\n" for ln in lines.strip("\n").splitlines())


# ---- field-by-field BC definitions -----------------------------------------

FIELDS = {
    "U": dict(
        cls="volVectorField",
        dims="[0 1 -1 0 0 0 0]",
        internal="(0 0 0)",
        atm=block("""
type            pressureInletOutletVelocity;
value           uniform (0 0 0);
"""),
        wall=block("type            noSlip;"),
        mapped=block("""
type            mappedFlowRate;
nbrPhi          phiGas;
value           uniform (0 0 0);
"""),
    ),
    "T": dict(
        cls="volScalarField",
        dims="[0 0 0 1 0 0 0]",
        internal="300",
        atm=block("""
type            inletOutlet;
inletValue      $internalField;
value           $internalField;
"""),
        wall=block("type            zeroGradient;"),
        mapped=block("""
type            compressible::turbulentTemperatureRadCoupledMixed;
Tnbr            T;
kappaMethod     fluidThermo;
qrNbr           none;
qr              qr;
value           $internalField;
"""),
    ),
    "p": dict(
        cls="volScalarField",
        dims="[1 -1 -2 0 0 0 0]",
        internal="101325",
        atm=block("""
type            calculated;
value           $internalField;
"""),
        wall=block("""
type            calculated;
value           $internalField;
"""),
        mapped=block("""
type            calculated;
value           $internalField;
"""),
    ),
    "p_rgh": dict(
        cls="volScalarField",
        dims="[1 -1 -2 0 0 0 0]",
        internal="0",
        atm=block("""
type            prghTotalHydrostaticPressure;
p0              $internalField;
gamma           1;
value           $internalField;
"""),
        wall=block("""
type            fixedFluxPressure;
value           $internalField;
"""),
        mapped=block("""
type            fixedFluxPressure;
value           $internalField;
"""),
    ),
    "ph_rgh": dict(
        cls="volScalarField",
        dims="[1 -1 -2 0 0 0 0]",
        internal="0",
        atm=block("""
type            fixedFluxPressure;
value           $internalField;
"""),
        wall=block("""
type            fixedFluxPressure;
value           $internalField;
"""),
        mapped=block("""
type            fixedFluxPressure;
value           $internalField;
"""),
    ),
    "k": dict(
        cls="volScalarField",
        dims="[0 2 -2 0 0 0 0]",
        internal="1e-4",
        atm=block("""
type            inletOutlet;
inletValue      $internalField;
value           $internalField;
"""),
        wall=block("type            zeroGradient;"),
        mapped=block("type            zeroGradient;"),
    ),
    "nut": dict(
        cls="volScalarField",
        dims="[0 2 -1 0 0 0 0]",
        internal="0",
        atm=block("type            zeroGradient;"),
        wall=block("type            zeroGradient;"),
        mapped=block("""
type            nutUSpaldingWallFunction;
value           uniform 0;
"""),
    ),
    "alphat": dict(
        cls="volScalarField",
        dims="[1 -1 -1 0 0 0 0]",
        internal="0",
        atm=block("type            zeroGradient;"),
        wall=block("type            zeroGradient;"),
        mapped=block("""
type            compressible::alphatWallFunction;
value           uniform 0;
"""),
    ),
    "CH4": dict(
        cls="volScalarField",
        dims="[0 0 0 0 0 0 0]",
        internal="0",
        atm=block("""
type            inletOutlet;
inletValue      $internalField;
value           $internalField;
"""),
        wall=block("type            zeroGradient;"),
        mapped=block("""
type            totalFlowRateAdvectiveDiffusive;
value           $internalField;
"""),
    ),
    "O2": dict(
        cls="volScalarField",
        dims="[0 0 0 0 0 0 0]",
        internal="0.23301",
        atm=block("""
type            inletOutlet;
inletValue      $internalField;
value           $internalField;
"""),
        wall=block("type            zeroGradient;"),
        mapped=block("type            zeroGradient;"),
    ),
    "N2": dict(
        cls="volScalarField",
        dims="[0 0 0 0 0 0 0]",
        internal="0.76699",
        atm=block("""
type            calculated;
value           $internalField;
"""),
        wall=block("""
type            calculated;
value           $internalField;
"""),
        mapped=block("""
type            calculated;
value           $internalField;
"""),
    ),
    "Ydefault": dict(
        cls="volScalarField",
        dims="[0 0 0 0 0 0 0]",
        internal="0",
        atm=block("""
type            inletOutlet;
inletValue      $internalField;
value           $internalField;
"""),
        wall=block("type            zeroGradient;"),
        mapped=block("type            zeroGradient;"),
    ),
}


# Radiation fields use wildcard BCs — keep them; the existing files already
# use the ".*" pattern which matches every patch name (Floor, Ceiling, ...).
RADIATION_FIELDS = {"G", "IDefault"}


def write_field(
    zero: Path,
    name: str,
    spec: dict,
    patches: list[str],
    patch_types: dict[str, str] | None = None,
    inert_mapped_patches: set[str] | None = None,
    fuel_species: str = "CH4",
) -> None:
    boundary = _boundary_field(
        name, spec, patches, patch_types, inert_mapped_patches, fuel_species,
    )
    body = HEADER.format(obj=name, boundary=boundary, **spec)
    (zero / name).write_text(body)
    print(f"  wrote {name}")


def rewrite(
    case: Path,
    patch_types: dict[str, str] | None = None,
) -> None:
    zero = case / "0"
    patches = _boundary_patches(case)
    effective_patch_types = _boundary_patch_types(case)
    effective_patch_types.update(patch_types or {})
    inert_mapped_patches = _inert_mapped_patches(case, patches)
    radiation_enabled = _radiation_enabled(case)
    fuel_species = _primary_fuel_species(case)
    fields = dict(FIELDS)
    if fuel_species != "CH4":
        fields.pop("CH4")
        fields[fuel_species] = FIELDS["CH4"]
    print(f"[bcs] rewriting BCs in {zero}")
    print(f"[bcs] patches: {patches}")
    for name, spec in fields.items():
        effective_spec = spec
        if name == "T" and not radiation_enabled:
            effective_spec = {
                **spec,
                "mapped": spec["mapped"].replace(
                    "qr              qr;", "qr              none;"
                ),
            }
        write_field(
            zero,
            name,
            effective_spec,
            patches,
            patch_types=effective_patch_types,
            inert_mapped_patches=inert_mapped_patches,
            fuel_species=fuel_species,
        )
    _write_boundary_radiation_properties(case, patches)
    print(f"[bcs] kept wildcard BCs for: {sorted(RADIATION_FIELDS)}")


def _radiation_enabled(case: Path) -> bool:
    path = case / "constant" / "radiationProperties"
    if not path.is_file():
        return False
    match = re.search(
        r"^\s*radiation\s+(on|off|yes|no|true|false)\s*;",
        path.read_text(errors="replace"),
        re.MULTILINE,
    )
    return bool(match and match.group(1) in {"on", "yes", "true"})


def _primary_fuel_species(case: Path) -> str:
    path = case / "constant" / "thermophysicalProperties"
    if not path.is_file():
        return "CH4"
    match = re.search(
        r"^\s*fuel\s+([A-Za-z_][A-Za-z0-9_]*)\s*;",
        path.read_text(errors="replace"),
        re.MULTILINE,
    )
    return match.group(1) if match else "CH4"


def _boundary_patches(case: Path) -> list[str]:
    boundary = case / "constant" / "polyMesh" / "boundary"
    if not boundary.exists():
        return ["Atmosphere_Open", "Floor", "Ceiling", "Stack"]
    lines = boundary.read_text().splitlines()
    patches: list[str] = []
    for idx, line in enumerate(lines[:-1]):
        name = line.strip()
        if not name or name in {"(", ")", "FoamFile"}:
            continue
        if lines[idx + 1].strip() == "{" and not name.startswith("//"):
            patches.append(name)
    return patches or ["Atmosphere_Open", "Floor", "Ceiling", "Stack"]


def _boundary_patch_types(case: Path) -> dict[str, str]:
    boundary = case / "constant" / "polyMesh" / "boundary"
    if not boundary.exists():
        return {}
    text = boundary.read_text()
    result = {}
    for match in re.finditer(
        r"^\s{4}([A-Za-z_][A-Za-z0-9_]*)\s*\n\s*\{(.*?)^\s{4}\}",
        text,
        flags=re.MULTILINE | re.DOTALL,
    ):
        type_match = re.search(r"^\s*type\s+([^;]+);", match.group(2), re.MULTILINE)
        if type_match:
            result[match.group(1)] = type_match.group(1).strip()
    return result


def _boundary_field(
    field_name: str,
    spec: dict,
    patches: list[str],
    patch_types: dict[str, str] | None = None,
    inert_mapped_patches: set[str] | None = None,
    fuel_species: str = "CH4",
) -> str:
    entries: list[str] = []
    for patch in patches:
        patch_type = (patch_types or {}).get(patch)
        if patch_type in {"symmetry", "symmetryPlane", "empty", "wedge"}:
            bc = block(f"type            {patch_type};")
        elif (
            patch_type == "mappedWall"
            and patch in (inert_mapped_patches or set())
            and field_name in {"U", fuel_species}
        ):
            bc = spec["wall"]
        elif patch_type == "mappedWall":
            bc = spec["mapped"]
        elif patch_type == "patch":
            bc = spec["atm"]
        elif patch_type == "wall":
            bc = spec["wall"]
        elif _is_open_patch(patch):
            bc = spec["atm"]
        else:
            bc = spec["wall"]
        entries.append(f"    {patch}\n    {{\n{bc}    }}")
    return "\n\n".join(entries)


def _inert_mapped_patches(case: Path, patches: list[str]) -> set[str]:
    zones = case / "constant" / "pyrolysisZones"
    if not zones.is_file():
        return set()
    text = zones.read_text(errors="replace")
    inert_regions = set()
    for match in re.finditer(
        r"^[A-Za-z_][A-Za-z0-9_]*\s*\n\s*\{(.*?)^\}",
        text,
        re.MULTILINE | re.DOTALL,
    ):
        body = match.group(1)
        model_match = re.search(
            r"^\s*pyrolysisModel\s+([^;]+);", body, re.MULTILINE
        )
        region_match = re.search(r"^\s*region\s+([^;]+);", body, re.MULTILINE)
        if (
            model_match
            and region_match
            and model_match.group(1).strip() in {"thermo", "noPyrolysis"}
        ):
            inert_regions.add(region_match.group(1).strip())
    return {
        patch
        for patch in patches
        if any(patch.startswith(f"region0_to_{region}_") for region in inert_regions)
    }


def _is_open_patch(patch: str) -> bool:
    name = patch.lower()
    return any(token in name for token in ("atmosphere", "open", "outlet", "inlet"))


def _material_emissivity(patch: str) -> float:
    name = patch.lower()
    if "steel" in name or name.startswith("solid_"):
        return 0.70
    if "wood" in name:
        return 0.90
    if "cardboard" in name or "carton" in name or "box" in name:
        return 0.85
    return 1.00


def _write_boundary_radiation_properties(case: Path, patches: list[str]) -> None:
    path = case / "constant" / "boundaryRadiationProperties"
    if not path.exists():
        return
    entries = []
    patch_types = _boundary_patch_types(case)
    for patch in patches:
        if patch_types.get(patch) == "mappedWall":
            entries.append(f"""{patch}
{{
    type            opaqueDiffusive;
    wallAbsorptionEmissionModel
    {{
        type        solidAbsorption;
    }}
}}""")
        else:
            entries.append(f"""{patch}
{{
    type            lookup;
    emissivity      {_material_emissivity(patch):.2f};
    transmissivity  0.0;
}}""")
    path.write_text(
        BOUNDARY_RADIATION_HEADER
        + "\n\n".join(entries)
        + "\n\n\n// ************************************************************************* //\n"
    )
    print("  wrote boundaryRadiationProperties [material emissivity]")


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--case", type=Path, required=True)
    p.add_argument("--patch-types-file", type=Path)
    args = p.parse_args()
    patch_types = None
    if args.patch_types_file:
        patch_types = json.loads(args.patch_types_file.read_text())
        allowed = {"wall", "patch", "symmetry", "empty"}
        invalid = {name: kind for name, kind in patch_types.items() if kind not in allowed}
        if invalid:
            raise ValueError(f"Unsupported patch types: {invalid}")
    rewrite(args.case, patch_types=patch_types)


if __name__ == "__main__":
    main()
