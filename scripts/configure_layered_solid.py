#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import math
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from pydantic import BaseModel, Field, model_validator


PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "backend"))

from core.solid_reactions import (
    SolidComponent,
    SolidReactionNetwork,
    render_solid_reaction_network,
)

if __package__:
    from . import tool_locations
else:
    import tool_locations


FOAM_WORD = r"^[A-Za-z][A-Za-z0-9_]*$"
FOAM_ROOT = tool_locations.openfoam_root()
INERT_SOLID_TUTORIAL = Path(
    FOAM_ROOT
) / "tutorials/combustion/fireFoam/LES/compartmentFire"
REACTING_SOLID_TUTORIAL = Path(
    FOAM_ROOT
) / "tutorials/combustion/fireFoam/LES/oppositeBurningPanels"
FOAM_BASHRC = FOAM_ROOT / "etc/bashrc"


class LayerMaterial(BaseModel):
    name: str = Field(pattern=FOAM_WORD)
    material_id: str = Field(min_length=1, max_length=120)
    thickness: float = Field(gt=0)
    cells: int = Field(ge=1, le=200)
    density: float = Field(gt=0)
    heat_capacity: float = Field(gt=0)
    conductivity: float = Field(gt=0)
    absorptivity: float = Field(0.9, ge=0, le=1)
    emissivity: float = Field(0.9, ge=0, le=1)
    reaction_network: SolidReactionNetwork | None = None
    provenance: str = Field(min_length=1, max_length=2000)


class LayeredSolidConfig(BaseModel):
    target: str = Field(min_length=1, max_length=200)
    region: str = Field(pattern=FOAM_WORD)
    source_patches: list[str] = Field(default_factory=list, max_length=100)
    source_face_box: tuple[
        tuple[float, float, float], tuple[float, float, float]
    ] | None = None
    source_face_normal: tuple[float, float, float] | None = None
    source_face_normal_tolerance: float = Field(0.01, gt=0, le=1)
    layers: list[LayerMaterial] = Field(min_length=1, max_length=20)
    orientation: str = Field("surface_to_backing", pattern="^surface_to_backing$")
    interface_thermal_inertia: bool = True
    gas_product_to_carrier: dict[str, str] = Field(default_factory=dict)
    gas_product_mapping_note: str = Field("", max_length=2000)

    @model_validator(mode="after")
    def validate_stack(self):
        names = [layer.name for layer in self.layers]
        if len(names) != len(set(names)):
            raise ValueError("layer component names must be unique")
        reactive = [layer for layer in self.layers if layer.reaction_network is not None]
        if len(reactive) > 1:
            raise ValueError("the v2206 layered mapping supports at most one reactive layer")
        produced_gases = {
            gas.name
            for layer in reactive
            for gas in layer.reaction_network.gas_species
        }
        mapped_gases = set(self.gas_product_to_carrier)
        if reactive and mapped_gases != produced_gases:
            raise ValueError(
                "gas_product_to_carrier must map every and only solid gaseous "
                f"product; expected {sorted(produced_gases)}, got {sorted(mapped_gases)}"
            )
        for carrier in self.gas_product_to_carrier.values():
            if not re.fullmatch(FOAM_WORD, carrier):
                raise ValueError(f"invalid primary carrier species: {carrier!r}")
        if len(set(self.gas_product_to_carrier.values())) > 1:
            raise ValueError(
                "v2206 reactingOneDim exposes only total gas mass flux; one layered "
                "region cannot dynamically map products to multiple carrier species"
            )
        if any(
            product != carrier
            for product, carrier in self.gas_product_to_carrier.items()
        ) and not self.gas_product_mapping_note.strip():
            raise ValueError(
                "non-identity solid-gas carrier mapping requires a provenance/model-form note"
            )
        if len(self.source_patches) != len(set(self.source_patches)):
            raise ValueError("source_patches must be unique")
        if self.source_face_box is not None:
            lower, upper = self.source_face_box
            if not all(lo < hi for lo, hi in zip(lower, upper)):
                raise ValueError("source_face_box lower coordinates must be below upper coordinates")
        if self.source_face_normal is not None and not any(
            abs(value) > 1e-12 for value in self.source_face_normal
        ):
            raise ValueError("source_face_normal must be non-zero")
        normal_sizes = [layer.thickness / layer.cells for layer in self.layers]
        if not all(math.isclose(size, normal_sizes[0], rel_tol=1e-9) for size in normal_sizes[1:]):
            raise ValueError(
                "v2206 linearNormal extrusion requires equal normal cell size in every "
                "layer; choose layer cell counts proportional to physical thicknesses"
            )
        return self

    @property
    def total_thickness(self) -> float:
        return sum(layer.thickness for layer in self.layers)

    @property
    def total_cells_per_column(self) -> int:
        return sum(layer.cells for layer in self.layers)


def foam_header(cls: str, obj: str) -> str:
    return f"""FoamFile
{{
    version     2.0;
    format      ascii;
    class       {cls};
    object      {obj};
}}

"""


def parse_label_list_size(path: Path) -> int:
    match = re.search(r"\n(\d+)\s*\n\(", path.read_text(errors="replace"))
    if not match:
        raise ValueError(f"cannot read OpenFOAM label-list size: {path}")
    return int(match.group(1))


def region_patch_data(case: Path, region: str) -> tuple[list[str], dict[str, str]]:
    path = case / "constant" / region / "polyMesh" / "boundary"
    text = path.read_text(errors="replace")
    names = re.findall(r"^    ([A-Za-z_][A-Za-z0-9_]*)\s*$", text, re.MULTILINE)
    patch_types = {}
    for name in names:
        match = re.search(
            rf"^    {re.escape(name)}\s*\n    \{{(.*?)^    \}}",
            text,
            re.MULTILINE | re.DOTALL,
        )
        type_match = re.search(
            r"^\s*type\s+([^;]+);",
            match.group(1) if match else "",
            re.MULTILINE,
        )
        patch_types[name] = type_match.group(1).strip() if type_match else "patch"
    if not names:
        raise ValueError(f"region boundary has no patches: {path}")
    return names, patch_types


def layer_component_values(config: LayeredSolidConfig, component: str, n_cells: int) -> list[float]:
    layers_by_index = []
    for layer in config.layers:
        layers_by_index.extend([layer.name] * layer.cells)
    period = config.total_cells_per_column
    if n_cells % period:
        raise ValueError(
            f"region cells={n_cells} is not divisible by layers-per-column={period}; "
            "the mesh is not a compatible extrudeToRegionMesh one-dimensional stack"
        )
    return [1.0 if layers_by_index[cell % period] == component else 0.0 for cell in range(n_cells)]


def boundary_entries(
    names: list[str],
    patch_types: dict[str, str],
    *,
    temperature: bool = False,
    radiation_enabled: bool = True,
    interface_thermal_inertia: bool = True,
) -> str:
    entries = []
    for name in names:
        if temperature and name.startswith("region0_to_"):
            qr_neighbour = "qr" if radiation_enabled else "none"
            inertia = (
                "\n        thermalInertia  true;"
                if interface_thermal_inertia
                else ""
            )
            body = """        type            compressible::turbulentTemperatureRadCoupledMixed;
        neighbourField  T;
        kappaMethod     solidThermo;
        qrNbr           %s;
        qr              none;
        value           uniform 298.15;%s""" % (qr_neighbour, inertia)
        elif patch_types[name] in {"empty", "wedge", "symmetry", "symmetryPlane"}:
            body = f"        type            {patch_types[name]};"
        elif temperature:
            body = """        type            externalWallHeatFluxTemperature;
        mode            coefficient;
        Ta              uniform 298.15;
        h               uniform 10;
        kappaMethod     solidThermo;
        value           uniform 298.15;"""
        else:
            body = "        type            zeroGradient;"
        entries.append(f"    {name}\n    {{\n{body}\n    }}")
    return "\n".join(entries)


def nonuniform_scalar_field(
    name: str,
    dimensions: str,
    values: list[float],
    boundary: str,
) -> str:
    formatted = "\n".join(f"{value:.12g}" for value in values)
    return (
        foam_header("volScalarField", name)
        + f"dimensions {dimensions};\n"
        + f"internalField nonuniform List<scalar>\n{len(values)}\n(\n{formatted}\n);\n"
        + f"boundaryField\n{{\n{boundary}\n}}\n"
    )


def uniform_scalar_field(name: str, dimensions: str, value: float, boundary: str) -> str:
    return (
        foam_header("volScalarField", name)
        + f"dimensions {dimensions};\n"
        + f"internalField uniform {value:.12g};\n"
        + f"boundaryField\n{{\n{boundary}\n}}\n"
    )


def inert_thermophysical_properties(config: LayeredSolidConfig) -> str:
    species = " ".join(layer.name for layer in config.layers)
    blocks = []
    for layer in config.layers:
        blocks.append(f"""{layer.name}
{{
    specie {{ molWeight 100; }}
    transport {{ kappa {layer.conductivity:.12g}; }}
    thermodynamics {{ Cp {layer.heat_capacity:.12g}; Hf 0; }}
    equationOfState {{ rho {layer.density:.12g}; }}
}}""")
    return foam_header("dictionary", "thermophysicalProperties") + f"""thermoType
{{
    type            heSolidThermo;
    mixture         multiComponentMixture;
    transport       constIso;
    thermo          hConst;
    energy          sensibleEnthalpy;
    equationOfState rhoConst;
    specie          specie;
}}

species ({species});

""" + "\n\n".join(blocks) + "\n"


def update_pyrolysis_zone(case: Path, config: LayeredSolidConfig) -> None:
    path = case / "constant" / "pyrolysisZones"
    text = path.read_text(errors="replace") if path.is_file() else foam_header(
        "dictionary", "pyrolysisZones"
    )
    blocks = list(re.finditer(
        r"^[A-Za-z_][A-Za-z0-9_]*\s*\n\{(?P<body>.*?)^\}",
        text,
        re.MULTILINE | re.DOTALL,
    ))
    for match in reversed(blocks):
        region = re.search(
            r"^\s*region\s+([A-Za-z][A-Za-z0-9_]*)\s*;",
            match.group("body"),
            re.MULTILINE,
        )
        if region and region.group(1) == config.region:
            text = text[: match.start()] + text[match.end() :]
    begin = f"// PREPFOAM-LAYERED-{config.region}-BEGIN"
    end = f"// PREPFOAM-LAYERED-{config.region}-END"
    block = f"""{begin}
{config.region}Conduction
{{
    active          true;
    pyrolysisModel  thermo;
    region          {config.region};
    noPyrolysisCoeffs {{}}
}}
{end}"""
    pattern = re.compile(re.escape(begin) + r".*?" + re.escape(end), re.DOTALL)
    text = pattern.sub(block, text) if pattern.search(text) else text.rstrip() + "\n\n" + block + "\n"
    path.write_text(text)


def update_reacting_pyrolysis_zone(case: Path, config: LayeredSolidConfig) -> None:
    path = case / "constant" / "pyrolysisZones"
    text = path.read_text(errors="replace") if path.is_file() else foam_header(
        "dictionary", "pyrolysisZones"
    )
    blocks = list(re.finditer(
        r"^[A-Za-z_][A-Za-z0-9_]*\s*\n\{(?P<body>.*?)^\}",
        text,
        re.MULTILINE | re.DOTALL,
    ))
    for match in reversed(blocks):
        region = re.search(
            r"^\s*region\s+([A-Za-z][A-Za-z0-9_]*)\s*;",
            match.group("body"),
            re.MULTILINE,
        )
        if region and region.group(1) == config.region:
            text = text[: match.start()] + text[match.end() :]
    block = f"""{config.region}Pyrolysis
{{
    active          true;
    pyrolysisModel  reactingOneDim;
    region          {config.region};

    reactingOneDimCoeffs
    {{
        gasHSource       false;
        qrHSource        false;
        minimumDelta     1e-12;
        reactionDeltaMin 1e-12;
        moveMesh         false;
    }}

    infoOutput      true;
}}"""
    path.write_text(text.rstrip() + "\n\n" + block + "\n")


def update_region_properties(case: Path, region: str) -> None:
    path = case / "constant" / "regionProperties"
    text = path.read_text(errors="replace") if path.is_file() else foam_header(
        "dictionary", "regionProperties"
    ) + "regions\n(\n    solid ()\n    fluid (region0)\n);\n"
    solid_match = re.search(r"solid\s*\(([^)]*)\)", text, re.DOTALL)
    if not solid_match:
        raise ValueError("constant/regionProperties has no solid region list")
    regions = solid_match.group(1).split()
    if region not in regions:
        regions.append(region)
    text = text[: solid_match.start(1)] + " " + " ".join(regions) + " " + text[solid_match.end(1) :]
    path.write_text(text)


def update_fluid_temperature_interfaces(
    case: Path,
    interface_names: list[str],
    *,
    thermal_inertia: bool = True,
) -> None:
    path = case / "0" / "T"
    if not path.is_file():
        raise ValueError("0/T is required to create coupled solid-fluid temperature interfaces")
    text = path.read_text(errors="replace")
    qr_field = "qr" if fluid_radiation_enabled(case) else "none"
    inertia = "\n        thermalInertia  true;" if thermal_inertia else ""
    body = """        type            compressible::turbulentTemperatureRadCoupledMixed;
        value           uniform 298.15;
        Tnbr            T;
        qrNbr           none;
        qr              %s;
        kappaMethod     fluidThermo;%s""" % (qr_field, inertia)
    for name in interface_names:
        pattern = re.compile(
            rf"(^\s*{re.escape(name)}\s*\n\s*\{{)(.*?)(^\s*\}})",
            re.MULTILINE | re.DOTALL,
        )
        match = pattern.search(text)
        if not match:
            raise ValueError(f"0/T has no fluid-side interface patch named {name}")
        text = text[: match.start()] + match.group(1) + "\n" + body + "\n" + match.group(3) + text[match.end() :]
    path.write_text(text)


def _set_named_block_entry(path: Path, patch_name: str, key: str, value: str) -> None:
    text = path.read_text(errors="replace")
    pattern = re.compile(
        rf"(^\s*{re.escape(patch_name)}\s*\n\s*\{{)(.*?)(^\s*\}})",
        re.MULTILINE | re.DOTALL,
    )
    match = pattern.search(text)
    if not match:
        raise ValueError(f"{path} has no coupled patch named {patch_name}")
    body = match.group(2)
    replacement, count = re.subn(
        rf"(^\s*{re.escape(key)}\s+)[^;]+;",
        rf"\g<1>{value};",
        body,
        count=1,
        flags=re.MULTILINE,
    )
    if not count:
        replacement = body.rstrip() + f"\n        {key:<16}{value};\n"
    path.write_text(
        text[: match.start()]
        + match.group(1)
        + replacement
        + match.group(3)
        + text[match.end() :]
    )


def set_coupled_temperature_thermal_inertia(
    case: Path,
    region: str,
    *,
    time_name: str = "0",
    enabled: bool = True,
) -> dict:
    names, _ = region_patch_data(case, region)
    interfaces = [name for name in names if name.startswith("region0_to_")]
    if not interfaces:
        raise ValueError(f"{region} has no region0_to_* coupled interface patch")
    primary = case / time_name / "T"
    solid = case / time_name / region / "T"
    if not primary.is_file() or not solid.is_file():
        raise FileNotFoundError(
            f"coupled temperature fields are missing under {case / time_name}"
        )
    value = "true" if enabled else "false"
    for interface in interfaces:
        _set_named_block_entry(primary, interface, "thermalInertia", value)
        _set_named_block_entry(solid, interface, "thermalInertia", value)
    return {
        "region": region,
        "time_directory": time_name,
        "interfaces": interfaces,
        "thermal_inertia": enabled,
        "purpose": (
            "implicit half-cell heat-capacity stabilization at coupled interfaces; "
            "OpenFOAM v2206 native boundary-condition option"
        ),
    }


def validate_pyrolysis_carrier_mapping(
    case: Path,
    config: LayeredSolidConfig,
    interface_names: list[str],
) -> dict:
    if not config.gas_product_to_carrier:
        raise ValueError("reactive layered solids require gas_product_to_carrier")
    carrier = next(iter(config.gas_product_to_carrier.values()))
    field = case / "0" / carrier
    if not field.is_file():
        raise ValueError(
            f"pyrolysis carrier field 0/{carrier} is missing from the primary region"
        )
    text = field.read_text(errors="replace")
    for interface in interface_names:
        pattern = re.compile(
            rf"^\s*{re.escape(interface)}\s*\n\s*\{{(?P<body>.*?)^\s*\}}",
            re.MULTILINE | re.DOTALL,
        )
        match = pattern.search(text)
        if not match or not re.search(
            r"^\s*type\s+totalFlowRateAdvectiveDiffusive\s*;",
            match.group("body") if match else "",
            re.MULTILINE,
        ):
            raise ValueError(
                f"0/{carrier} patch {interface} must use "
                "totalFlowRateAdvectiveDiffusive for pyrolysis gas delivery"
            )
    identity = all(
        product == target
        for product, target in config.gas_product_to_carrier.items()
    )
    return {
        "solid_products": sorted(config.gas_product_to_carrier),
        "primary_carrier_species": carrier,
        "mapping": dict(sorted(config.gas_product_to_carrier.items())),
        "identity_mapping": identity,
        "model_form_reduction": not identity,
        "note": config.gas_product_mapping_note,
        "boundary_condition": "totalFlowRateAdvectiveDiffusive",
        "interfaces": interface_names,
    }


def fluid_radiation_enabled(case: Path) -> bool:
    path = case / "constant" / "radiationProperties"
    if not path.is_file():
        return False
    match = re.search(r"^\s*radiation\s+(on|off|yes|no|true|false)\s*;", path.read_text(), re.MULTILINE)
    return bool(match and match.group(1) in {"on", "yes", "true"})


def layered_reaction_network(config: LayeredSolidConfig) -> tuple[SolidReactionNetwork, LayerMaterial]:
    reactive_layers = [layer for layer in config.layers if layer.reaction_network is not None]
    if len(reactive_layers) != 1:
        raise ValueError("a reacting layered stack requires exactly one reactive layer")
    reactive_layer = reactive_layers[0]
    source = reactive_layer.reaction_network
    assert source is not None
    source_names = {component.name for component in source.components}
    inert_components = []
    for layer in config.layers:
        if layer is reactive_layer:
            continue
        if layer.name in source_names:
            raise ValueError(f"inert layer name conflicts with reacting component: {layer.name}")
        inert_components.append(SolidComponent(
            name=layer.name,
            density=layer.density,
            heat_capacity=layer.heat_capacity,
            conductivity=layer.conductivity,
            initial_mass_fraction=0,
            absorptivity=layer.absorptivity,
            emissivity=layer.emissivity,
        ))
    return SolidReactionNetwork(
        name=f"{source.name}_LAYERED",
        topology="general",
        components=[*source.components, *inert_components],
        gas_species=source.gas_species,
        reactions=source.reactions,
        provenance=(
            f"{source.provenance}; spatial layer stack: "
            + "; ".join(layer.provenance for layer in config.layers)
        ),
        source_property_model=source.source_property_model,
    ), reactive_layer


def reactive_component_values(
    config: LayeredSolidConfig,
    reactive_layer: LayerMaterial,
    component: str,
    n_cells: int,
) -> list[float]:
    layer_names = []
    for layer in config.layers:
        layer_names.extend([layer.name] * layer.cells)
    if n_cells % len(layer_names):
        raise ValueError(
            f"region cells={n_cells} is not divisible by layers-per-column={len(layer_names)}; "
            "the mesh is not a compatible extrudeToRegionMesh one-dimensional stack"
        )
    network = reactive_layer.reaction_network
    assert network is not None
    reactive_initials = {
        item.name: item.initial_mass_fraction for item in network.components
    }
    values = []
    for cell in range(n_cells):
        layer_name = layer_names[cell % len(layer_names)]
        if layer_name == reactive_layer.name:
            values.append(reactive_initials.get(component, 0.0))
        else:
            values.append(1.0 if component == layer_name else 0.0)
    return values


def mapped_radiation_boundary(
    names: list[str], patch_types: dict[str, str], interface_names: list[str]
) -> str:
    entries = []
    interfaces = set(interface_names)
    for name in names:
        if name in interfaces:
            body = f"""        type            mappedField;
        sampleRegion    region0;
        sampleMode      nearestPatchFace;
        samplePatch     {name};
        offset          (0 0 0);
        field           qr;
        setAverage      no;
        average         0;
        value           uniform 0;"""
        elif patch_types[name] in {"empty", "wedge", "symmetry", "symmetryPlane"}:
            body = f"        type            {patch_types[name]};"
        else:
            body = "        type            zeroGradient;"
        entries.append(f"    {name}\n    {{\n{body}\n    }}")
    return "\n".join(entries)


def write_reactive_layered_region(case: Path, config: LayeredSolidConfig) -> dict:
    network, reactive_layer = layered_reaction_network(config)
    mesh = case / "constant" / config.region / "polyMesh"
    addressing = mesh / "cellToPatchFaceAddressing"
    if not addressing.is_file():
        raise ValueError(
            f"{config.region} lacks cellToPatchFaceAddressing; only a verified "
            "extrudeToRegionMesh one-dimensional stack is supported"
        )
    n_cells = parse_label_list_size(addressing)
    names, patch_types = region_patch_data(case, config.region)
    interface_names = [name for name in names if name.startswith("region0_to_")]
    if not interface_names:
        raise ValueError(f"{config.region} has no region0_to_* coupled interface patch")
    rendered = render_solid_reaction_network(config.region, network)
    constant = case / "constant" / config.region
    zero = case / "0" / config.region
    system = case / "system" / config.region
    zero.mkdir(parents=True, exist_ok=True)
    system.mkdir(parents=True, exist_ok=True)
    for name, content in rendered.files.items():
        (constant / name).write_text(content)
    shutil.copy2(REACTING_SOLID_TUTORIAL / "constant" / "panelRegion" / "chemistryProperties", constant)
    optical_blocks = []
    for component in network.components:
        optical_blocks.append(f"""    {component.name}
    {{
        absorptivity    {component.absorptivity:.12g};
        emissivity      {component.emissivity:.12g};
    }}""")
    (constant / "radiationProperties").write_text(
        foam_header("dictionary", "radiationProperties")
        + "radiationModel opaqueSolid;\n"
        + "absorptionEmissionModel greyMeanSolidAbsorptionEmission;\n"
        + "greyMeanSolidAbsorptionEmissionCoeffs\n{\n"
        + "\n".join(optical_blocks)
        + "\n}\nscatterModel none;\n"
    )
    scalar_boundary = boundary_entries(names, patch_types)
    component_values = {}
    for component in network.components:
        component_values[component.name] = reactive_component_values(
            config, reactive_layer, component.name, n_cells
        )
    numerical_floor = 1e-12
    first_component = network.components[0].name
    for cell in range(n_cells):
        if component_values[first_component][cell] != 0:
            continue
        host = max(
            network.components,
            key=lambda item: component_values[item.name][cell],
        ).name
        component_values[first_component][cell] = numerical_floor
        component_values[host][cell] -= numerical_floor
    for component in network.components:
        values = component_values[component.name]
        (zero / component.name).write_text(nonuniform_scalar_field(
            component.name, "[0 0 0 0 0 0 0]", values, scalar_boundary
        ))
    (zero / "Y0Default").write_text(
        uniform_scalar_field("Ydefault", "[0 0 0 0 0 0 0]", 0, scalar_boundary)
    )
    (zero / "T").write_text(uniform_scalar_field(
        "T", "[0 0 0 1 0 0 0]", 298.15,
        boundary_entries(
            names,
            patch_types,
            temperature=True,
            radiation_enabled=fluid_radiation_enabled(case),
            interface_thermal_inertia=config.interface_thermal_inertia,
        ),
    ))
    (zero / "p").write_text(
        uniform_scalar_field("p", "[1 -1 -2 0 0 0 0]", 101325, scalar_boundary)
    )
    (zero / "qr").write_text(uniform_scalar_field(
        "qr", "[1 0 -3 0 0 0 0]", 0,
        mapped_radiation_boundary(names, patch_types, interface_names),
    ))
    shutil.copy2(REACTING_SOLID_TUTORIAL / "system" / "panelRegion" / "fvSchemes", system)
    shutil.copy2(REACTING_SOLID_TUTORIAL / "system" / "panelRegion" / "fvSolution", system)
    decomposition = case / "system" / "decomposeParDict"
    if decomposition.is_file():
        shutil.copy2(decomposition, system / "decomposeParDict")
    update_reacting_pyrolysis_zone(case, config)
    update_region_properties(case, config.region)
    update_fluid_temperature_interfaces(
        case,
        interface_names,
        thermal_inertia=config.interface_thermal_inertia,
    )
    carrier_mapping = validate_pyrolysis_carrier_mapping(
        case,
        config,
        interface_names,
    )
    mapping = {
        "schema_version": 1,
        "model": "reactingOneDim",
        "ordering": "surface_to_backing",
        "cell_layer_mapping": "extrudeToRegionMesh cell label modulo nLayers",
        "region_cells": n_cells,
        "columns": n_cells // config.total_cells_per_column,
        "fluid_temperature_interfaces": interface_names,
        "interface_thermal_inertia": config.interface_thermal_inertia,
        "pyrolysis_carrier_mapping": carrier_mapping,
        "reactive_layer": reactive_layer.name,
        "numerical_mass_fraction_floor": {
            "component": first_component,
            "value": numerical_floor,
            "reason": (
                "OpenFOAM v2206 constIsoSolidTransport::operator+= divides by the "
                "cumulative mass fraction while constructing a reactingMixture; a "
                "strict zero in the leading component can raise SIGFPE in spatial stacks"
            ),
        },
        "reaction_network": network.model_dump(mode="json"),
        "config": config.model_dump(mode="json"),
    }
    (constant / "prepfoamLayerMapping.json").write_text(json.dumps(mapping, indent=2) + "\n")
    return mapping


def write_region_extrusion_dicts(case: Path, config: LayeredSolidConfig) -> tuple[Path, Path]:
    if not config.source_patches:
        raise ValueError("source_patches are required to build a layered solid region")
    boundary = case / "constant" / "polyMesh" / "boundary"
    if not boundary.is_file():
        raise ValueError("constant/polyMesh/boundary is required to build a solid region")
    primary_names, _ = region_patch_data(case, "")
    missing = sorted(set(config.source_patches) - set(primary_names))
    if missing:
        raise ValueError(f"source patch(es) are absent from the primary mesh: {missing}")
    system = case / "system"
    system.mkdir(parents=True, exist_ok=True)
    face_set = f"{config.region}Faces"
    face_zone = f"{config.region}Zone"
    actions = []
    for index, patch in enumerate(config.source_patches):
        actions.append(f"""    {{
        name {face_set};
        type faceSet;
        action {'new' if index == 0 else 'add'};
        source patchToFace;
        sourceInfo {{ patch {patch}; }}
    }}""")
    if config.source_face_box is not None:
        lower, upper = config.source_face_box
        lower_text = " ".join(f"{value:.12g}" for value in lower)
        upper_text = " ".join(f"{value:.12g}" for value in upper)
        actions.append(f"""    {{
        name {face_set};
        type faceSet;
        action subset;
        source boxToFace;
        sourceInfo {{ box ({lower_text}) ({upper_text}); }}
    }}""")
    if config.source_face_normal is not None:
        normal = " ".join(f"{value:.12g}" for value in config.source_face_normal)
        actions.append(f"""    {{
        name {face_set};
        type faceSet;
        action subset;
        source normalToFace;
        sourceInfo
        {{
            normal ({normal});
            cos {config.source_face_normal_tolerance:.12g};
        }}
    }}""")
    actions.append(f"""    {{
        name {face_zone};
        type faceZoneSet;
        action new;
        source setToFaceZone;
        sourceInfo {{ faceSet {face_set}; }}
    }}""")
    topo = system / f"topoSetDict.layered.{config.region}"
    topo.write_text(
        foam_header("dictionary", "topoSetDict")
        + "actions\n(\n"
        + "\n".join(actions)
        + "\n);\n"
    )
    extrude = system / f"extrudeToRegionMeshDict.layered.{config.region}"
    extrude.write_text(
        foam_header("dictionary", "extrudeToRegionMeshDict")
        + f"""region {config.region};
faceZones ({face_zone});
oneD true;
sampleMode nearestPatchFace;
extrudeModel linearNormal;
oneDPolyPatchType empty;
nLayers {config.total_cells_per_column};
expansionRatio 1;
adaptMesh true;
linearNormalCoeffs
{{
    thickness {config.total_thickness:.12g};
}}
"""
    )
    return topo, extrude


def create_layered_region_mesh(case: Path, config: LayeredSolidConfig) -> dict:
    region_mesh = case / "constant" / config.region / "polyMesh"
    if region_mesh.exists():
        raise ValueError(f"refusing to overwrite existing solid region mesh: {region_mesh}")
    topo, extrude = write_region_extrusion_dicts(case, config)
    log_path = case / f"log.layeredSolid.{config.region}"
    existing_regions = sorted(
        path.parent.name for path in case.glob("constant/*Region/polyMesh")
    )
    check_regions = " ".join(dict.fromkeys(["region0", *existing_regions, config.region]))
    commands = [
        f"topoSet -dict '{topo.relative_to(case)}'",
        f"extrudeToRegionMesh -dict '{extrude.relative_to(case)}' -overwrite",
        f"checkMesh -regions '({check_regions})' -allGeometry -noTopology",
    ]
    with log_path.open("w", buffering=1) as log:
        for command in commands:
            result = subprocess.run(
                ["bash", "-c", f"source '{FOAM_BASHRC}' >/dev/null 2>&1 && {command}"],
                cwd=case,
                env={**os.environ, "OMP_NUM_THREADS": "1"},
                stdout=log,
                stderr=subprocess.STDOUT,
                text=True,
                timeout=1200,
            )
            if result.returncode:
                raise RuntimeError(
                    f"{command} failed with exit code {result.returncode}; see {log_path}"
                )
    return {
        "region": config.region,
        "source_patches": config.source_patches,
        "source_face_box": config.source_face_box,
        "source_face_normal": config.source_face_normal,
        "cells_per_column": config.total_cells_per_column,
        "thickness": config.total_thickness,
        "normal_cell_size": config.layers[0].thickness / config.layers[0].cells,
        "log": str(log_path),
    }


def reconcile_primary_boundary_fields(case: Path) -> None:
    from _rewrite_bcs import rewrite

    rewrite(case)


def write_inert_layered_region(case: Path, config: LayeredSolidConfig) -> dict:
    if any(layer.reaction_network is not None for layer in config.layers):
        raise ValueError("reactive layer stacks require the reacting layered writer")
    mesh = case / "constant" / config.region / "polyMesh"
    addressing = mesh / "cellToPatchFaceAddressing"
    if not addressing.is_file():
        raise ValueError(
            f"{config.region} lacks cellToPatchFaceAddressing; only a verified "
            "extrudeToRegionMesh one-dimensional stack is supported"
        )
    n_cells = parse_label_list_size(addressing)
    names, patch_types = region_patch_data(case, config.region)
    interface_names = [name for name in names if name.startswith("region0_to_")]
    if not interface_names:
        raise ValueError(f"{config.region} has no region0_to_* coupled interface patch")
    zero = case / "0" / config.region
    constant = case / "constant" / config.region
    system = case / "system" / config.region
    zero.mkdir(parents=True, exist_ok=True)
    system.mkdir(parents=True, exist_ok=True)
    (constant / "thermophysicalProperties").write_text(
        inert_thermophysical_properties(config)
    )
    (constant / "radiationProperties").write_text(
        foam_header("dictionary", "radiationProperties")
        + "radiation on;\nradiationModel opaqueSolid;\n"
        + "absorptionEmissionModel none;\nscatterModel none;\nsootModel none;\n"
    )
    scalar_boundary = boundary_entries(names, patch_types)
    for layer in config.layers:
        values = layer_component_values(config, layer.name, n_cells)
        (zero / layer.name).write_text(
            nonuniform_scalar_field(
                layer.name,
                "[0 0 0 0 0 0 0]",
                values,
                scalar_boundary,
            )
        )
    (zero / "Ydefault").write_text(
        uniform_scalar_field("Ydefault", "[0 0 0 0 0 0 0]", 0, scalar_boundary)
    )
    (zero / "T").write_text(
        uniform_scalar_field(
            "T",
            "[0 0 0 1 0 0 0]",
            298.15,
            boundary_entries(
                names,
                patch_types,
                temperature=True,
                radiation_enabled=fluid_radiation_enabled(case),
                interface_thermal_inertia=config.interface_thermal_inertia,
            ),
        )
    )
    (zero / "p").write_text(
        uniform_scalar_field("p", "[1 -1 -2 0 0 0 0]", 101325, scalar_boundary)
    )
    shutil.copy2(INERT_SOLID_TUTORIAL / "system" / "panelRegion" / "fvSchemes", system)
    shutil.copy2(INERT_SOLID_TUTORIAL / "system" / "panelRegion" / "fvSolution", system)
    decomposition = case / "system" / "decomposeParDict"
    if decomposition.is_file():
        shutil.copy2(decomposition, system / "decomposeParDict")
    update_pyrolysis_zone(case, config)
    update_region_properties(case, config.region)
    update_fluid_temperature_interfaces(
        case,
        interface_names,
        thermal_inertia=config.interface_thermal_inertia,
    )
    mapping = {
        "schema_version": 1,
        "ordering": "surface_to_backing",
        "cell_layer_mapping": "extrudeToRegionMesh cell label modulo nLayers",
        "openfoam_source_basis": (
            "v2206 extrudeToRegionMesh.C calculates layerI as celli % model.nLayers()"
        ),
        "region_cells": n_cells,
        "columns": n_cells // config.total_cells_per_column,
        "fluid_temperature_interfaces": interface_names,
        "interface_thermal_inertia": config.interface_thermal_inertia,
        "config": config.model_dump(mode="json"),
    }
    (constant / "prepfoamLayerMapping.json").write_text(json.dumps(mapping, indent=2) + "\n")
    return mapping


def synchronize_region_decomposition(case: Path, n_procs: int) -> list[str]:
    if n_procs < 1:
        raise ValueError("n_procs must be positive")
    root = case / "system" / "decomposeParDict"
    if not root.is_file():
        raise FileNotFoundError(root)
    text, count = re.subn(
        r"^(\s*numberOfSubdomains\s+)\d+\s*;",
        rf"\g<1>{n_procs};",
        root.read_text(),
        count=1,
        flags=re.MULTILINE,
    )
    if count != 1:
        raise ValueError(f"numberOfSubdomains is missing from {root}")
    root.write_text(text)
    synchronized = []
    for region_system in sorted((case / "system").iterdir()):
        if not region_system.is_dir():
            continue
        region_dict = region_system / "decomposeParDict"
        if region_dict.is_file():
            shutil.copy2(root, region_dict)
            synchronized.append(region_system.name)
    return synchronized


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--case", type=Path, required=True)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--build-region", action="store_true")
    args = parser.parse_args()
    config = LayeredSolidConfig.model_validate_json(args.config.read_text())
    case = args.case.resolve()
    mesh = create_layered_region_mesh(case, config) if args.build_region else None
    if mesh is not None:
        reconcile_primary_boundary_fields(case)
    result = (
        write_reactive_layered_region(case, config)
        if any(layer.reaction_network is not None for layer in config.layers)
        else write_inert_layered_region(case, config)
    )
    if mesh is not None:
        result["mesh_generation"] = mesh
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
