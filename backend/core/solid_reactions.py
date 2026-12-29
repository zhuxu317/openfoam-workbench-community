from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, model_validator


FOAM_WORD = r"^[A-Za-z][A-Za-z0-9_]*$"
UNIVERSAL_GAS_CONSTANT = 8.31446261815324


class SolidComponent(BaseModel):
    name: str = Field(pattern=FOAM_WORD)
    molecular_weight: float = Field(100.0, gt=0)
    density: float = Field(gt=0)
    heat_capacity: float = Field(gt=0)
    conductivity: float = Field(gt=0)
    initial_mass_fraction: float = Field(0.0, ge=0, le=1)
    formation_enthalpy: float = 0.0
    absorptivity: float = Field(0.9, ge=0, le=1)
    emissivity: float = Field(0.9, ge=0, le=1)


class GasSpeciesThermo(BaseModel):
    name: str = Field(pattern=FOAM_WORD)
    molecular_weight: float = Field(gt=0)
    low_temperature: float = Field(200.0, gt=0)
    high_temperature: float = Field(6000.0, gt=0)
    common_temperature: float = Field(1000.0, gt=0)
    high_cp_coefficients: tuple[float, float, float, float, float, float, float]
    low_cp_coefficients: tuple[float, float, float, float, float, float, float]
    sutherland_as: float = Field(gt=0)
    sutherland_ts: float = Field(gt=0)
    formation_enthalpy: float = 0.0
    provenance: str = Field(min_length=1, max_length=1000)

    @model_validator(mode="after")
    def validate_temperatures(self):
        if not self.low_temperature < self.common_temperature < self.high_temperature:
            raise ValueError(
                "gas thermo temperatures must satisfy low < common < high"
            )
        return self


class SolidReactionStep(BaseModel):
    name: str = Field(pattern=FOAM_WORD)
    reactant: str = Field(pattern=FOAM_WORD)
    solid_product: str | None = Field(None, pattern=FOAM_WORD)
    gas_product: str = Field(pattern=FOAM_WORD)
    solid_yield: float = Field(ge=0, lt=1)
    pre_exponential_factor: float = Field(gt=0)
    activation_energy: float = Field(gt=0)
    reaction_order: float = Field(1.0, gt=0)
    critical_temperature: float = Field(0.0, ge=0)
    heat_of_reaction: float = Field(ge=0)

    @model_validator(mode="after")
    def validate_product(self):
        if (self.solid_product is None) != math.isclose(self.solid_yield, 0.0):
            raise ValueError(
                "solid_product is required exactly when solid_yield is greater than zero"
            )
        if self.solid_product == self.reactant:
            raise ValueError("a reaction cannot produce its own solid reactant")
        return self

    @property
    def activation_temperature(self) -> float:
        return self.activation_energy / UNIVERSAL_GAS_CONSTANT


class SolidReactionNetwork(BaseModel):
    name: str = Field(pattern=FOAM_WORD)
    topology: Literal["series", "general"] = "general"
    components: list[SolidComponent] = Field(min_length=1, max_length=50)
    gas_species: list[GasSpeciesThermo] = Field(min_length=1, max_length=20)
    reactions: list[SolidReactionStep] = Field(min_length=1, max_length=50)
    provenance: str = Field(min_length=1, max_length=2000)
    source_property_model: str = Field("constant", max_length=500)

    @model_validator(mode="after")
    def validate_network(self):
        component_names = [item.name for item in self.components]
        gas_names = [item.name for item in self.gas_species]
        reaction_names = [item.name for item in self.reactions]
        for label, names in (
            ("solid component", component_names),
            ("gas species", gas_names),
            ("reaction", reaction_names),
        ):
            if len(names) != len(set(names)):
                raise ValueError(f"duplicate {label} name")

        initial_total = sum(item.initial_mass_fraction for item in self.components)
        if not math.isclose(initial_total, 1.0, rel_tol=0, abs_tol=1e-9):
            raise ValueError("solid initial mass fractions must sum to one")

        known_components = set(component_names)
        known_gases = set(gas_names)
        produced: set[str] = set()
        consumed: set[str] = set()
        for reaction in self.reactions:
            if reaction.reactant not in known_components:
                raise ValueError(f"unknown solid reactant: {reaction.reactant}")
            if reaction.solid_product not in known_components | {None}:
                raise ValueError(f"unknown solid product: {reaction.solid_product}")
            if reaction.gas_product not in known_gases:
                raise ValueError(f"unknown gaseous product: {reaction.gas_product}")
            if reaction.reactant in consumed:
                raise ValueError(
                    f"v2206 mapping supports one reaction per solid reactant: {reaction.reactant}"
                )
            consumed.add(reaction.reactant)
            if reaction.solid_product:
                if reaction.solid_product in produced:
                    raise ValueError(
                        f"solid product has multiple production paths: {reaction.solid_product}"
                    )
                produced.add(reaction.solid_product)

        roots = {
            item.name for item in self.components if item.initial_mass_fraction > 0
        }
        available = set(roots)
        remaining = list(self.reactions)
        while remaining:
            ready = [item for item in remaining if item.reactant in available]
            if not ready:
                raise ValueError("solid reaction network contains a cycle or unreachable step")
            for reaction in ready:
                remaining.remove(reaction)
                if reaction.solid_product:
                    available.add(reaction.solid_product)

        if self.topology == "series":
            if len(roots) != 1:
                raise ValueError("a series network requires exactly one initial component")
            if len(self.reactions) != len(self.components) - 1:
                raise ValueError(
                    "a v2206 series network requires one solid-producing reaction per transition"
                )
            current = next(iter(roots))
            by_reactant = {item.reactant: item for item in self.reactions}
            visited = 0
            while current in by_reactant:
                reaction = by_reactant[current]
                if not reaction.solid_product:
                    raise ValueError("a series transition must produce the next solid")
                current = reaction.solid_product
                visited += 1
            if visited != len(self.reactions):
                raise ValueError("series reactions do not form one continuous chain")
        return self

    def ordered_reactions(self) -> list[SolidReactionStep]:
        available = {
            item.name for item in self.components if item.initial_mass_fraction > 0
        }
        remaining = list(self.reactions)
        ordered: list[SolidReactionStep] = []
        while remaining:
            ready = [item for item in remaining if item.reactant in available]
            for reaction in ready:
                ordered.append(reaction)
                remaining.remove(reaction)
                if reaction.solid_product:
                    available.add(reaction.solid_product)
        return ordered


class RenderedSolidNetwork(BaseModel):
    files: dict[str, str]
    initial_mass_fractions: dict[str, float]
    effective_densities: dict[str, float]
    formation_enthalpies: dict[str, float]
    warnings: list[str]


def _foam_header(object_name: str) -> str:
    return f"""FoamFile
{{
    version     2.0;
    format      ascii;
    class       dictionary;
    object      {object_name};
}}

"""


def _format_number(value: float) -> str:
    return f"{value:.12g}"


def _format_coefficients(values: tuple[float, ...]) -> str:
    return "(" + " ".join(_format_number(value) for value in values) + ")"


def _reaction_equation(reaction: SolidReactionStep) -> str:
    lhs = reaction.reactant
    if not math.isclose(reaction.reaction_order, 1.0):
        lhs += f"^{_format_number(reaction.reaction_order)}"
    gas_yield = 1.0 - reaction.solid_yield
    products = []
    if reaction.solid_product:
        products.append(
            f"{_format_number(reaction.solid_yield)} {reaction.solid_product}"
        )
    products.append(f"{_format_number(gas_yield)} {reaction.gas_product}")
    return f"{lhs} = " + " + ".join(products)


def _mapped_properties(
    network: SolidReactionNetwork,
) -> tuple[dict[str, float], dict[str, float]]:
    components = {item.name: item for item in network.components}
    gases = {item.name: item for item in network.gas_species}
    densities = {
        item.name: item.density
        for item in network.components
        if item.initial_mass_fraction > 0
    }
    enthalpies = {
        item.name: item.formation_enthalpy
        for item in network.components
        if item.initial_mass_fraction > 0
    }
    for reaction in network.ordered_reactions():
        if not reaction.solid_product:
            continue
        density = densities[reaction.reactant] * reaction.solid_yield
        densities[reaction.solid_product] = density
        gas_yield = 1.0 - reaction.solid_yield
        gas_hf = gases[reaction.gas_product].formation_enthalpy
        enthalpies[reaction.solid_product] = (
            enthalpies[reaction.reactant]
            + reaction.heat_of_reaction
            - gas_yield * gas_hf
        ) / reaction.solid_yield
    for component in network.components:
        densities.setdefault(component.name, component.density)
        enthalpies.setdefault(component.name, component.formation_enthalpy)
    return densities, enthalpies


def render_solid_reaction_network(
    region: str,
    network: SolidReactionNetwork,
) -> RenderedSolidNetwork:
    if not re.fullmatch(FOAM_WORD, region):
        raise ValueError(f"invalid OpenFOAM region name: {region!r}")
    densities, enthalpies = _mapped_properties(network)

    gas_blocks = []
    for gas in network.gas_species:
        gas_blocks.append(f"""{gas.name}
{{
    specie {{ molWeight {_format_number(gas.molecular_weight)}; }}
    thermodynamics
    {{
        Tlow {_format_number(gas.low_temperature)};
        Thigh {_format_number(gas.high_temperature)};
        Tcommon {_format_number(gas.common_temperature)};
        highCpCoeffs {_format_coefficients(gas.high_cp_coefficients)};
        lowCpCoeffs {_format_coefficients(gas.low_cp_coefficients)};
    }}
    transport
    {{
        As {_format_number(gas.sutherland_as)};
        Ts {_format_number(gas.sutherland_ts)};
    }}
}}""")

    thermophysical = _foam_header("thermophysicalProperties") + f"""thermoType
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
foamChemistryFile "<constant>/{region}/reactions";
foamChemistryThermoFile "<constant>/{region}/thermo.solid";

gasThermoType
{{
    transport       sutherland;
    thermo          janaf;
    equationOfState perfectGas;
    specie          specie;
    energy          sensibleEnthalpy;
}}

""" + "\n\n".join(gas_blocks) + "\n"

    solid_blocks = []
    for component in network.components:
        solid_blocks.append(f"""{component.name}
{{
    specie {{ molWeight {_format_number(component.molecular_weight)}; }}
    transport {{ kappa {_format_number(component.conductivity)}; }}
    thermodynamics
    {{
        Cp {_format_number(component.heat_capacity)};
        Hf {_format_number(enthalpies[component.name])};
    }}
    equationOfState {{ rho {_format_number(densities[component.name])}; }}
}}""")
    thermo_solid = _foam_header("thermo.solid") + "\n\n".join(solid_blocks) + "\n"

    solid_names = "\n    ".join(item.name for item in network.components)
    gas_names = "\n    ".join(item.name for item in network.gas_species)
    reaction_blocks = []
    for reaction in network.ordered_reactions():
        reaction_blocks.append(f"""    {reaction.name}
    {{
        type        irreversibleArrheniusSolidReaction;
        reaction    "{_reaction_equation(reaction)}";
        A           {_format_number(reaction.pre_exponential_factor)};
        Ta          {_format_number(reaction.activation_temperature)};
        Tcrit       {_format_number(reaction.critical_temperature)};
    }}""")
    reactions = _foam_header("reactions") + f"""species
(
    {solid_names}
);

gaseousSpecies
(
    {gas_names}
);

reactions
{{
""" + "\n\n".join(reaction_blocks) + "\n}\n"

    mapping = {
        "schema_version": 1,
        "network": network.model_dump(mode="json"),
        "openfoam_v2206_mapping": {
            "effective_density_reason": (
                "pyrolysisChemistryModel v2206 computes solid yield as "
                "rho(product)/rho(reactant), not from reaction coefficients"
            ),
            "effective_densities_kg_m3": densities,
            "formation_enthalpies_J_kg": enthalpies,
            "reaction_equations": {
                item.name: _reaction_equation(item)
                for item in network.ordered_reactions()
            },
            "limitations": [
                "one solid reactant, at most one solid product and one gas product per step",
                "source temperature-dependent properties are reduced to supplied hConst/constIso values",
            ],
        },
    }
    return RenderedSolidNetwork(
        files={
            "thermophysicalProperties": thermophysical,
            "thermo.solid": thermo_solid,
            "reactions": reactions,
            "prepfoamReactionMapping.json": json.dumps(mapping, indent=2) + "\n",
        },
        initial_mass_fractions={
            item.name: item.initial_mass_fraction for item in network.components
        },
        effective_densities=densities,
        formation_enthalpies=enthalpies,
        warnings=[
            "OpenFOAM v2206 solid yields are represented by effective component density ratios.",
            "Temperature-dependent source properties require a future reacting-thermo extension; this writer uses explicitly supplied constant values.",
        ],
    )


def write_solid_reaction_network(
    case: Path,
    region: str,
    network: SolidReactionNetwork,
) -> RenderedSolidNetwork:
    rendered = render_solid_reaction_network(region, network)
    target = case.resolve() / "constant" / region
    target.mkdir(parents=True, exist_ok=True)
    for name, content in rendered.files.items():
        (target / name).write_text(content)
    return rendered


def umd_pmma_network(
    record: dict,
    gas_thermo: GasSpeciesThermo,
    reference_temperature: float = 300.0,
) -> SolidReactionNetwork:
    kinetics = record["Kinetics"]
    thermo = record["Thermodynamics"]
    transport = record["Transport"]
    if kinetics.get("Number of Reactions") != 2:
        raise ValueError("UMD PMMA mapping requires exactly two reactions")
    if str(kinetics.get("Reaction Network", "")).casefold() != "series":
        raise ValueError("UMD PMMA mapping requires a series network")

    def piecewise(specification: dict) -> float:
        boundary = float(specification["Boundary"])
        branch = 0 if reference_temperature <= boundary else 1
        return (
            float(specification["Slope"][branch]) * reference_temperature
            + float(specification["Intercept"][branch])
        )

    density = float(thermo["Density"]["Value"])
    cp = piecewise(thermo["Heat Capacity"])
    kappa = piecewise(transport["Conductivity"])
    initial = [float(value) for value in kinetics["Initial Mass Fraction"]]
    yields = [float(value) for value in kinetics["Solid Yield"]]
    pre_exponential = [float(value) for value in kinetics["Pre-exponential"]]
    activation_energy = [float(value) for value in kinetics["Activation Energy"]]
    orders = [float(value) for value in kinetics["Reaction Order"]]
    heats = [float(value) for value in thermo["Heat of Pyrolysis"]["Value"]]
    emissivity = float(transport["Emissivity"]["Value"])
    component_names = ("PMMA", "PMMA_INT", "PMMA_CHAR")
    return SolidReactionNetwork(
        name="UMD_PMMA_2021",
        topology="series",
        components=[
            SolidComponent(
                name=name,
                density=density,
                heat_capacity=cp,
                conductivity=kappa,
                initial_mass_fraction=initial[0] if index == 0 else 0,
                absorptivity=emissivity,
                emissivity=emissivity,
            )
            for index, name in enumerate(component_names)
        ],
        gas_species=[gas_thermo],
        reactions=[
            SolidReactionStep(
                name="pmmaToIntermediate",
                reactant="PMMA",
                solid_product="PMMA_INT",
                gas_product=gas_thermo.name,
                solid_yield=yields[0],
                pre_exponential_factor=pre_exponential[0],
                activation_energy=activation_energy[0],
                reaction_order=orders[0],
                critical_temperature=0,
                heat_of_reaction=heats[0],
            ),
            SolidReactionStep(
                name="intermediateToChar",
                reactant="PMMA_INT",
                solid_product="PMMA_CHAR",
                gas_product=gas_thermo.name,
                solid_yield=yields[1],
                pre_exponential_factor=pre_exponential[1],
                activation_energy=activation_energy[1],
                reaction_order=orders[1],
                critical_temperature=0,
                heat_of_reaction=heats[1],
            ),
        ],
        provenance=(
            "MaCFP matl-db 2021 UMD PMMA; kinetics and condensed-phase "
            "properties imported without calibration"
        ),
        source_property_model=(
            f"UMD piecewise Cp/k evaluated at {reference_temperature:g} K because "
            "FireFOAM v2206 reactingMixture supports hConst/constIso for this chemistry type"
        ),
    )


def mma_reference_gas_thermo() -> GasSpeciesThermo:
    molecular_weight = 100.1179
    specific_gas_constant = 8314.46261815324 / molecular_weight
    cp_114 = 1480.0
    cp_300 = 1900.0
    slope = (cp_300 - cp_114) / (300.0 - 114.0) / specific_gas_constant
    intercept = cp_114 / specific_gas_constant - slope * 114.0
    coefficients = (intercept, slope, 0.0, 0.0, 0.0, 0.0, 0.0)
    return GasSpeciesThermo(
        name="MMA",
        molecular_weight=molecular_weight,
        low_temperature=114.0,
        common_temperature=300.0,
        high_temperature=1000.0,
        high_cp_coefficients=coefficients,
        low_cp_coefficients=coefficients,
        sutherland_as=1.67212e-6,
        sutherland_ts=170.672,
        formation_enthalpy=0.0,
        provenance=(
            "MMA molecular formula and Cp(114 K)=1.48, Cp(300 K)=1.90 kJ/kg/K "
            "from the repository NIST parallel-panel FDS reference; linear Cp fit. "
            "Sutherland As/Ts are the stock FireFOAM simplePMMApanel numerical "
            "transport closure, not measured MMA transport. Validated range is "
            "therefore limited to the inert solid-network startup test."
        ),
    )


def umd_pmma_reference_network(record: dict) -> SolidReactionNetwork:
    return umd_pmma_network(record, mma_reference_gas_thermo())
