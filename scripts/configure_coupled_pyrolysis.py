#!/usr/bin/env python3
"""Configure a snappyHexMesh fireFoam case with coupled thin-solid pyrolysis."""

from __future__ import annotations

import argparse
import importlib.util
import json
import re
import shutil
import sys
from dataclasses import asdict, dataclass, replace
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "backend"))
from core.materials import material_by_id
from core.solid_reactions import (
    SolidReactionNetwork,
    write_solid_reaction_network,
)

if __package__:
    from . import tool_locations
else:
    import tool_locations
TUTORIAL = tool_locations.openfoam_root() / "tutorials/combustion/fireFoam/LES/oppositeBurningPanels"


@dataclass(frozen=True)
class SolidMaterial:
    region: str
    solid: str
    char: str
    rho: float
    cp: float
    kappa: float
    char_rho: float
    char_cp: float
    char_kappa: float
    pre_exponential_factor: float
    activation_temperature: float
    critical_temperature: float
    thickness: float
    layers: int
    absorptivity: float
    emissivity: float
    gas_species: str
    reaction_equation: str
    reaction_network: SolidReactionNetwork | None = None


def material_from_library(material_id: str, region: str) -> SolidMaterial:
    record = material_by_id(material_id)
    thermal = record["thermal"]
    pyrolysis = record["pyrolysis"]
    return SolidMaterial(
        region=region,
        solid=pyrolysis["solid"],
        char=pyrolysis["char"],
        rho=thermal["rho"],
        cp=thermal["cp"],
        kappa=thermal["kappa"],
        char_rho=pyrolysis["char_rho"],
        char_cp=pyrolysis["char_cp"],
        char_kappa=pyrolysis["char_kappa"],
        pre_exponential_factor=pyrolysis["pre_exponential_factor"],
        activation_temperature=pyrolysis["activation_temperature"],
        critical_temperature=pyrolysis["critical_temperature"],
        thickness=pyrolysis["default_thickness"],
        layers=pyrolysis["default_layers"],
        absorptivity=thermal["absorptivity"],
        emissivity=thermal["emissivity"],
        gas_species=pyrolysis.get("gas_species", pyrolysis["gas_surrogate"]),
        reaction_equation=pyrolysis.get(
            "reaction_equation",
            f"{pyrolysis['solid']} = {pyrolysis['char']} + "
            f"{pyrolysis.get('gas_species', pyrolysis['gas_surrogate'])}",
        ),
        reaction_network=(
            SolidReactionNetwork.model_validate(pyrolysis["reaction_network"])
            if pyrolysis.get("reaction_network") else None
        ),
    )


MATERIALS = (
    material_from_library("corrugated_cardboard_demo", "cardboardRegion"),
    material_from_library("wood_pallet_demo", "woodRegion"),
)


def foam_header(cls: str, obj: str, location: str = "") -> str:
    location_line = f'    location    "{location}";\n' if location else ""
    return f"""/*--------------------------------*- C++ -*----------------------------------*\\
| =========                 |                                                 |
| \\      /  F ield         | OpenFOAM: The Open Source CFD Toolbox           |
|  \\    /   O peration     | Version:  v2206                                 |
|   \\  /    A nd           | Website:  www.openfoam.com                      |
|    \\/     M anipulation  |                                                 |
\\*---------------------------------------------------------------------------*/
FoamFile
{{
    version     2.0;
    format      ascii;
    class       {cls};
{location_line}    object      {obj};
}}
// * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * //

"""


def scalar_field(obj: str, dimensions: str, internal: str, boundary: str) -> str:
    return (
        foam_header("volScalarField", obj)
        + f"dimensions      {dimensions};\n\n"
        + f"internalField   uniform {internal};\n\n"
        + "boundaryField\n{\n"
        + boundary.rstrip()
        + "\n}\n\n\n// ************************************************************************* //\n"
    )


def patch_names(boundary_path: Path) -> list[str]:
    text = boundary_path.read_text(errors="replace")
    return re.findall(r"^    ([A-Za-z_][A-Za-z0-9_]*)\s*$", text, re.MULTILINE)


def region_patches(case: Path, region: str) -> tuple[list[str], str, dict[str, str]]:
    boundary_path = case / "constant" / region / "polyMesh" / "boundary"
    text = boundary_path.read_text(errors="replace")
    names = patch_names(boundary_path)
    interface = next((name for name in names if name.startswith("region0_to_")), "")
    patch_types = {}
    for name in names:
        match = re.search(
            rf"^    {re.escape(name)}\s*\n    \{{(.*?)^    \}}",
            text,
            re.MULTILINE | re.DOTALL,
        )
        type_match = re.search(r"^\s*type\s+([^;]+);", match.group(1), re.MULTILINE) if match else None
        patch_types[name] = type_match.group(1).strip() if type_match else "patch"
    if not interface or len(names) < 2:
        raise RuntimeError(f"Cannot identify solid patches for {region}: {names}")
    return names, interface, patch_types


def write_region_constant(case: Path, material: SolidMaterial) -> None:
    root = case / "constant" / material.region
    root.mkdir(parents=True, exist_ok=True)
    if material.reaction_network is not None:
        write_solid_reaction_network(case, material.region, material.reaction_network)
        shutil.copy2(TUTORIAL / "constant" / "panelRegion" / "chemistryProperties", root)
        optical_blocks = []
        for component in material.reaction_network.components:
            optical_blocks.append(f"""    {component.name}
    {{
        absorptivity    {component.absorptivity};
        emissivity      {component.emissivity};
    }}""")
        (root / "radiationProperties").write_text(
            foam_header("dictionary", "radiationProperties")
            + "radiationModel  opaqueSolid;\n\n"
            + "absorptionEmissionModel greyMeanSolidAbsorptionEmission;\n\n"
            + "greyMeanSolidAbsorptionEmissionCoeffs\n{\n"
            + "\n".join(optical_blocks)
            + "\n}\n\nscatterModel    none;\n"
        )
        return
    (root / "thermophysicalProperties").write_text(
        foam_header("dictionary", "thermophysicalProperties")
        + f"""thermoType
{{
    type            heSolidThermo;
    mixture         reactingMixture;
    transport       constIso;
    thermo          hConst;
    equationOfState rhoConst;
    specie          specie;
    energy          sensibleEnthalpy;
}}

chemistryReader foamChemistryReader;
foamChemistryFile "<constant>/{material.region}/reactions";
foamChemistryThermoFile "<constant>/{material.region}/thermo.solid";

gasThermoType
{{
    transport       sutherland;
    thermo          janaf;
    equationOfState perfectGas;
    specie          specie;
    energy          sensibleEnthalpy;
}}

{material.gas_species}
{{
    specie {{ molWeight 16.0428; }}
    thermodynamics
    {{
        Tlow 200; Thigh 6000; Tcommon 1000;
        highCpCoeffs (1.63543 0.0100844 -3.36924e-06 5.34973e-10 -3.15528e-14 -10005.6 9.9937);
        lowCpCoeffs (5.14988 -0.013671 4.91801e-05 -4.84744e-08 1.66694e-11 -10246.6 -4.64132);
    }}
    transport {{ As 1.67212e-06; Ts 170.672; }}
}}
"""
    )
    (root / "thermo.solid").write_text(
        foam_header("dictionary", "thermo.solid")
        + f"""{material.solid}
{{
    specie {{ molWeight 100; }}
    transport {{ kappa {material.kappa}; }}
    thermodynamics {{ Cp {material.cp}; Hf -1.0e6; }}
    equationOfState {{ rho {material.rho}; }}
}}

{material.char}
{{
    specie {{ molWeight 50; }}
    transport {{ kappa {material.char_kappa}; }}
    thermodynamics {{ Cp {material.char_cp}; Hf 0; }}
    equationOfState {{ rho {material.char_rho}; }}
}}
"""
    )
    (root / "reactions").write_text(
        foam_header("dictionary", "reactions")
        + f"""species
(
    {material.solid}
    {material.char}
);

gaseousSpecies
(
    {material.gas_species}
);

reactions
{{
    pyrolysisReaction
    {{
        type        irreversibleArrheniusSolidReaction;
        reaction    "{material.reaction_equation}";
        A           {material.pre_exponential_factor};
        Ta          {material.activation_temperature};
        Tcrit       {material.critical_temperature};
    }}
}}
"""
    )
    shutil.copy2(TUTORIAL / "constant" / "panelRegion" / "chemistryProperties", root)
    (root / "radiationProperties").write_text(
        foam_header("dictionary", "radiationProperties")
        + f"""radiationModel  opaqueSolid;

absorptionEmissionModel greyMeanSolidAbsorptionEmission;

greyMeanSolidAbsorptionEmissionCoeffs
{{
    {material.solid}
    {{
        absorptivity    {material.absorptivity};
        emissivity      {material.emissivity};
    }}
    {material.char}
    {{
        absorptivity    0.95;
        emissivity      0.95;
    }}
}}

scatterModel    none;
"""
    )


def simple_region_boundary(
    names: list[str],
    interface: str,
    patch_types: dict[str, str],
    coupled: str = "",
) -> str:
    entries = []
    for name in names:
        if name == interface:
            body = coupled or "        type            zeroGradient;"
        elif patch_types.get(name) in {"empty", "wedge", "symmetry", "symmetryPlane"}:
            body = f"        type            {patch_types[name]};"
        else:
            body = "        type            zeroGradient;"
        entries.append(f"    {name}\n    {{\n{body}\n    }}")
    return "\n\n".join(entries)


def write_region_zero(case: Path, material: SolidMaterial) -> None:
    names, interface, patch_types = region_patches(case, material.region)
    zero = case / "0" / material.region
    zero.mkdir(parents=True, exist_ok=True)
    coupled_t = """        type            compressible::turbulentTemperatureRadCoupledMixed;
        Tnbr            T;
        kappaMethod     solidThermo;
        qrNbr           qr;
        qr              none;
        value           uniform 300;"""
    temperature_path = zero / "T"
    if material.reaction_network is None or not temperature_path.is_file():
        temperature_path.write_text(scalar_field(
            "T", "[0 0 0 1 0 0 0]", "300",
            simple_region_boundary(names, interface, patch_types, coupled_t),
        ))
    solid_initials = (
        [
            (component.name, str(component.initial_mass_fraction))
            for component in material.reaction_network.components
        ]
        if material.reaction_network is not None
        else [(material.solid, "1"), (material.char, "0")]
    )
    for field, initial in [*solid_initials, ("Y0Default", "0")]:
        obj = "Ydefault" if field == "Y0Default" else field
        (zero / field).write_text(scalar_field(
            obj, "[0 0 0 0 0 0 0]", initial,
            simple_region_boundary(names, interface, patch_types),
        ))
    (zero / "p").write_text(scalar_field(
        "p", "[1 -1 -2 0 0 0 0]", "101325",
        simple_region_boundary(names, interface, patch_types),
    ))
    qr_interface = f"""        type            mappedField;
        sampleRegion    region0;
        sampleMode      nearestPatchFace;
        samplePatch     {interface};
        offset          (0 0 0);
        field           qr;
        setAverage      no;
        average         0;
        value           uniform 0;"""
    (zero / "qr").write_text(scalar_field(
        "qr", "[1 0 -3 0 0 0 0]", "0",
        simple_region_boundary(names, interface, patch_types, qr_interface),
    ))


def write_region_system(case: Path, material: SolidMaterial) -> None:
    root = case / "system" / material.region
    root.mkdir(parents=True, exist_ok=True)
    shutil.copy2(TUTORIAL / "system" / "panelRegion" / "fvSchemes", root)
    shutil.copy2(TUTORIAL / "system" / "panelRegion" / "fvSolution", root)


def load_bc_module():
    path = PROJECT_ROOT / "scripts" / "_rewrite_bcs.py"
    spec = importlib.util.spec_from_file_location("prepfoam_rewrite_bcs", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Cannot import {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def replace_patch_block(path: Path, patch: str, body: str) -> None:
    text = path.read_text()
    pattern = re.compile(
        rf"(^    {re.escape(patch)}\s*\n    \{{)(.*?)(^    \}})",
        re.MULTILINE | re.DOTALL,
    )
    updated, count = pattern.subn(
        lambda match: f"{match.group(1)}\n{body.rstrip()}\n{match.group(3)}",
        text,
        count=1,
    )
    if count != 1:
        raise RuntimeError(f"Patch {patch} missing from {path}")
    path.write_text(updated)


def write_gas_fields(case: Path, burner: str, mass_flow: float) -> None:
    load_bc_module().rewrite(case)
    gas_temperature = case / "0" / "T"
    text = gas_temperature.read_text()
    text = text.replace(
        "compressible::turbulentTemperatureRadCoupledMixed",
        "compressible::turbulentTemperatureCoupledBaffleMixed",
    )
    text = re.sub(r"^\s*qrNbr\s+[^;]+;\n", "", text, flags=re.MULTILINE)
    text = re.sub(r"^\s*qr\s+[^;]+;\n", "", text, flags=re.MULTILINE)
    gas_temperature.write_text(text)
    blocks = {
        "U": f"""        type            flowRateInletVelocity;
        massFlowRate    constant {mass_flow};
        value           uniform (0 0 0);""",
        "T": """        type            fixedValue;
        value           uniform 900;""",
        "CH4": """        type            totalFlowRateAdvectiveDiffusive;
        value           uniform 1;""",
        "O2": """        type            fixedValue;
        value           uniform 0;""",
        "N2": """        type            calculated;
        value           uniform 0;""",
        "Ydefault": """        type            fixedValue;
        value           uniform 0;""",
        "k": """        type            fixedValue;
        value           uniform 1e-4;""",
        "nut": """        type            zeroGradient;""",
        "alphat": """        type            zeroGradient;""",
        "p": """        type            calculated;
        value           $internalField;""",
        "p_rgh": """        type            fixedFluxPressure;
        value           $internalField;""",
        "ph_rgh": """        type            fixedFluxPressure;
        value           $internalField;""",
    }
    for field, body in blocks.items():
        replace_patch_block(case / "0" / field, burner, body)

    radiation_boundaries = "\n".join(
        f"""    {patch}
    {{
        type            MarshakRadiation;
        value           uniform 0;
    }}"""
        for patch in patch_names(case / "constant" / "polyMesh" / "boundary")
    )
    (case / "0" / "G").write_text(
        scalar_field("G", "[1 0 -3 0 0 0 0]", "0", radiation_boundaries)
    )


def write_pyrolysis_zones(case: Path, materials=MATERIALS) -> None:
    blocks = []
    for material in materials:
        blocks.append(f"""{material.solid}Pyrolysis
{{
    active          true;
    pyrolysisModel  reactingOneDim;
    region          {material.region};

    reactingOneDimCoeffs
    {{
        gasHSource       false;
        qrHSource        false;
        minimumDelta     1e-12;
        reactionDeltaMin 1e-12;
        moveMesh         false;
    }}

    infoOutput      true;
}}""")
    (case / "constant" / "pyrolysisZones").write_text(
        foam_header("dictionary", "pyrolysisZones")
        + "\n\n".join(blocks)
        + "\n"
    )


def patch_entry(text: str, key: str, value: str) -> str:
    updated, count = re.subn(
        rf"^(\s*{re.escape(key)}\s+)[^;]+;",
        rf"\g<1>{value};",
        text,
        count=1,
        flags=re.MULTILINE,
    )
    if count:
        return updated
    return updated.rstrip() + f"\n{key:<20} {value};\n"


def write_runtime_controls(case: Path, end_time: float, write_interval: float) -> None:
    control = case / "system" / "controlDict"
    text = control.read_text()
    for key, value in (
        ("application", "fireFoam"),
        ("startFrom", "startTime"),
        ("startTime", "0"),
        ("stopAt", "endTime"),
        ("endTime", str(end_time)),
        ("deltaT", "0.001"),
        ("writeControl", "adjustable"),
        ("writeInterval", str(write_interval)),
        ("writeFormat", "binary"),
        ("adjustTimeStep", "yes"),
        ("maxCo", "0.5"),
        ("maxDi", "0.25"),
        ("maxDeltaT", "0.01"),
    ):
        text = patch_entry(text, key, value)
    control.write_text(text)

    shutil.copy2(TUTORIAL / "constant" / "combustionProperties", case / "constant")
    (case / "constant" / "additionalControls").write_text(
        foam_header("dictionary", "additionalControls")
        + "solvePrimaryRegion true;\n"
    )
    (case / "constant" / "fvOptions").write_text(
        foam_header("dictionary", "fvOptions")
        + """limitGasTemperature
{
    type            limitTemperature;
    min             250;
    max             2500;
    selectionMode   all;
}
"""
    )
    radiation = case / "constant" / "radiationProperties"
    text = radiation.read_text()
    text = patch_entry(text, "radiation", "off")
    text = patch_entry(text, "radiationModel", "none")
    text = patch_entry(text, "solverFreq", "5")
    text = patch_entry(text, "transmissivityModel", "none")
    text = re.sub(
        r"fvDOMCoeffs\s*\{.*?\}",
        "P1Coeffs\n{\n    C C [0 0 0 0 0 0 0] 0;\n}",
        text,
        count=1,
        flags=re.DOTALL,
    )
    radiation.write_text(text)

    solution = case / "system" / "fvSolution"
    text = solution.read_text()
    text = re.sub(
        r"^    G\s*$",
        '    "(G|GFinal)"',
        text,
        count=1,
        flags=re.MULTILINE,
    )
    text = text.replace(
        '"(CH4|O2|H2O|CO2|h).*"      1;',
        '"(CH4|O2|H2O|CO2).*"        1;\n'
        '        "h.*"                        0.5;',
    )
    solution.write_text(text)


def update_metadata(
    case: Path,
    burner: str,
    mass_flow: float,
    end_time: float,
    write_interval: float,
) -> None:
    physics = {
        "schema_version": 1,
        "solver": "fireFoam",
        "source": "OpenFOAM-v2206 oppositeBurningPanels reactingOneDim",
        "model": "coupled_reactingOneDim",
        "purpose": "qualitative warehouse flame-spread demonstration",
        "materials": [
            {
                **asdict(material),
                "role": "pyrolyzing_solid",
                "gas_surrogate": "CH4",
            }
            for material in MATERIALS
        ],
        "ignition": {
            "patch": burner,
            "mass_flow_kg_s": mass_flow,
            "temperature_K": 900,
            "fuel": "CH4",
            "location": [0.0, -1.035, 0.36],
            "solid_hot_spot": {
                "region": "cardboardRegion",
                "temperature_K": 500,
                "box_min": [-0.35, -1.15, 0.08],
                "box_max": [0.35, -0.92, 0.70],
            },
        },
        "validation": {
            "status": "prepared",
            "expected_evidence": [
                "Evolving pyrolysis in region: cardboardRegion",
                "Evolving pyrolysis in region: woodRegion",
                "Total gas mass produced",
            ],
        },
    }
    (case / ".prepfoam_physics.json").write_text(json.dumps(physics, indent=2) + "\n")

    metadata_path = case / ".viscfd_metadata.json"
    payload = json.loads(metadata_path.read_text()) if metadata_path.is_file() else {}
    workflow = payload.setdefault("workflow", {})
    workflow["solverConfig"] = {
        "application": "fireFoam",
        "transient": True,
        "description": "Coupled gas / cardboard / wood reactingOneDim fire spread",
    }
    workflow["controlDict"] = {
        "application": "fireFoam",
        "start_from": "startTime",
        "start_time": 0,
        "end_time": end_time,
        "delta_t": 0.001,
        "write_control": "adjustable",
        "write_interval": write_interval,
        "purge_write": 0,
        "write_format": "binary",
        "write_precision": 6,
        "adjust_time_step": True,
        "max_co": 0.5,
        "max_di": 0.25,
        "max_delta_t": 0.01,
    }
    workflow["initial"] = {
        "uniform_defaults": [],
        "regions": [{
            "name": "corner_ignition_burner",
            "shape": "box",
            "role": "ignition",
            "target_region": "region0",
            "box_min": [-0.23, -1.08, 0.14],
            "box_max": [0.23, -0.99, 0.58],
            "field_values": [
                {"field": "T", "value": "900"},
                {"field": "CH4", "value": "1"},
            ],
        }, {
            "name": "cardboard_corner_ignition",
            "shape": "box",
            "role": "ignition",
            "target_region": "cardboardRegion",
            "box_min": [-0.35, -1.15, 0.08],
            "box_max": [0.35, -0.92, 0.70],
            "field_values": [{"field": "T", "value": "500"}],
        }],
    }
    workflow["physicalModel"] = physics
    geometry = workflow.get("geometry", {})
    geometry["patches"] = patch_names(case / "constant" / "polyMesh" / "boundary")
    geometry.setdefault("params", {})["solid_regions"] = [
        material.region for material in MATERIALS
    ]
    workflow["geometry"] = geometry
    payload["case_name"] = case.name
    payload.setdefault("schema_version", "1")
    metadata_path.write_text(json.dumps(payload, indent=2) + "\n")


def write_material_regions(case: Path, materials: list[SolidMaterial]) -> None:
    case = case.resolve()
    if not materials:
        raise RuntimeError("At least one pyrolyzing material assignment is required")
    for material in materials:
        if material.reaction_network is None:
            if (
                not re.fullmatch(r"[A-Za-z0-9_ .^+*()=-]+", material.reaction_equation)
                or material.reaction_equation.count("=") != 1
                or not re.search(rf"\b{re.escape(material.solid)}\b", material.reaction_equation)
                or not re.search(rf"\b{re.escape(material.gas_species)}\b", material.reaction_equation)
            ):
                raise RuntimeError(
                    f"Invalid single-step reaction for {material.region}: "
                    f"{material.reaction_equation!r}"
                )
        if not (case / "constant" / material.region / "polyMesh" / "points").is_file():
            raise RuntimeError(f"Missing solid region mesh: {material.region}")
        write_region_constant(case, material)
        write_region_zero(case, material)
        write_region_system(case, material)
    write_pyrolysis_zones(case, materials)


def configure(case: Path, burner: str, mass_flow: float, end_time: float, write_interval: float) -> None:
    case = case.resolve()
    if not (case / "constant" / "polyMesh" / "points").is_file():
        raise RuntimeError(f"Missing primary mesh: {case}")
    primary_patches = patch_names(case / "constant" / "polyMesh" / "boundary")
    if burner not in primary_patches:
        raise RuntimeError(f"Missing ignition patch {burner}; patches={primary_patches}")
    for material in MATERIALS:
        if not (case / "constant" / material.region / "polyMesh" / "points").is_file():
            raise RuntimeError(f"Missing solid region mesh: {material.region}")
        write_region_constant(case, material)
        write_region_zero(case, material)
        write_region_system(case, material)
    write_pyrolysis_zones(case)
    write_gas_fields(case, burner, mass_flow)
    write_runtime_controls(case, end_time, write_interval)
    update_metadata(case, burner, mass_flow, end_time, write_interval)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--case", type=Path, required=True)
    parser.add_argument("--burner", default="Ignition_Corner_Burner")
    parser.add_argument("--mass-flow", type=float, default=0.001)
    parser.add_argument("--end-time", type=float, default=8.0)
    parser.add_argument("--write-interval", type=float, default=0.25)
    parser.add_argument("--materials-only", action="store_true")
    parser.add_argument(
        "--material",
        action="append",
        default=[],
        metavar="ID|REGION|THICKNESS|LAYERS",
    )
    parser.add_argument("--override", action="append", default=[])
    args = parser.parse_args()
    if args.materials_only:
        materials = []
        if args.override and len(args.override) != len(args.material):
            raise SystemExit("Pass one --override JSON object per --material")
        for index, raw in enumerate(args.material):
            try:
                material_id, region, thickness, layers = raw.split("|", 3)
            except ValueError as exc:
                raise SystemExit(f"Invalid --material value: {raw!r}") from exc
            overrides = json.loads(args.override[index]) if args.override else {}
            if overrides.get("reaction_network") is not None:
                overrides["reaction_network"] = SolidReactionNetwork.model_validate(
                    overrides["reaction_network"]
                )
            allowed = {field.name for field in SolidMaterial.__dataclass_fields__.values()} - {
                "region", "solid", "char",
            }
            unknown = sorted(set(overrides) - allowed)
            if unknown:
                raise SystemExit(f"Unsupported material override(s): {unknown}")
            materials.append(replace(
                material_from_library(material_id, region),
                thickness=float(thickness),
                layers=int(layers),
                **overrides,
            ))
        write_material_regions(args.case, materials)
        print(json.dumps({
            "case": str(args.case.resolve()),
            "regions": [material.region for material in materials],
            "mode": "materials-only",
        }, indent=2))
        return
    configure(args.case, args.burner, args.mass_flow, args.end_time, args.write_interval)
    print(json.dumps({
        "case": str(args.case.resolve()),
        "regions": [material.region for material in MATERIALS],
        "burner": args.burner,
        "mass_flow": args.mass_flow,
    }, indent=2))


if __name__ == "__main__":
    main()
