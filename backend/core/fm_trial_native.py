"""Generate bounded FM v2306 trial inputs from installed tutorial structure."""

from __future__ import annotations

import math
import re
from pathlib import Path

from .fm_box_mesh import _readable_header
from .fm_trial_monitors import render_fm_v2306_monitors
from .fm_trial_sprinklers import render_fm_v2306_rti_injections


GAS_PATCHES = ("floor", "ceiling", "sides")
REGIONS = {
    "Cardboard": ("cardboardRegion", "CardboardBodies"),
    "Hardwood": ("woodRegion", "WoodPalletBodies"),
}


def _block(text: str, key: str) -> str:
    match = re.search(r"(?m)^\s*" + re.escape(key) + r"\s*(?://[^\n]*)?\n\s*\{", text)
    if not match:
        raise ValueError(f"tutorial block missing: {key}")
    start = text.index("{", match.start())
    depth = 0
    for i in range(start, len(text)):
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
            if depth == 0:
                return text[start:i + 1]
    raise ValueError(f"unterminated tutorial block: {key}")


def _field(template: str, entries: list[tuple[str, str]], *, region: str | None = None) -> str:
    prefix = template[:template.index("boundaryField")]
    if region:
        prefix = prefix.replace('location    "0"', f'location    "0/{region}"')
    blocks = "\n\n".join(f"    {name}\n    {body}" for name, body in entries)
    return prefix + "boundaryField\n{\n" + blocks + "\n}\n"


def _param(material: dict, key: str) -> float:
    item = material["parameters"].get(key, {})
    value = item.get("value")
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
        raise ValueError(f"{material['name']}.{key}: positive finite parameter required")
    return float(value)


def _solid_thermo(material: dict) -> str:
    p = lambda key: _param(material, key)
    return f'''FoamFile
{{
    version 2.0;
    format ascii;
    class dictionary;
    object thermo.solid;
}}

v
{{
    specie {{ nMoles 1; molWeight 100; }}
    transport {{ kappa {p("virgin_conductivity"):.12g}; }}
    thermodynamics {{ Cp {p("virgin_heat_capacity"):.12g}; Hf {-p("heat_of_pyrolysis"):.12g}; }}
    equationOfState {{ rho {p("virgin_density"):.12g}; }}
}}

char
{{
    specie {{ nMoles 1; molWeight 50; }}
    transport {{ kappa {p("char_conductivity"):.12g}; }}
    thermodynamics {{ Cp {p("char_heat_capacity"):.12g}; Hf 0; }}
    equationOfState {{ rho {p("char_density"):.12g}; }}
}}
'''


def _solid_reactions(material: dict) -> str:
    p = lambda key: _param(material, key)
    return f'''species (v char);
gaseousSpecies (gas);
reactions
{{
    charReaction
    {{
        type irreversibleArrheniusSolidReaction;
        reaction "v^{p("reaction_order"):.12g} = char + gas";
        A {p("pre_exponential_factor"):.12g};
        Ta {p("activation_energy") / 8.31446261815324:.12g};
        Tcrit 400;
    }}
}}
'''


def _pyrolysis_zones(materials: list[dict], initial_temperature_k: float) -> str:
    blocks = []
    for material in materials:
        region, _ = REGIONS[material["name"]]
        blocks.append(f'''{region}Pyrolysis
{{
    active true;
    pyrolysisModel reactingOneDimFF;
    region {region};
    pyrolysisRegion {region};
    reactingOneDimFFCoeffs
    {{
        gasHSource no;
        qrHSource no;
        filmCoupled false;
        radFluxName Qr;
        moveMesh false;
        minimumDelta 1e-6;
        useChemistrySolvers false;
        TcharStart 750;
        TcharOxiMax 800;
        Tmin {initial_temperature_k:.12g};
        Tmax 2000;
    }}
    infoOutput true;
}}''')
    return '''FoamFile
{
    version 2.0;
    format ascii;
    class dictionary;
    location "constant";
    object pyrolysisZones;
}

''' + "\n\n".join(blocks) + "\n"


def generate_native_trial(configuration: dict, fm_tutorials: Path, mesh_case: Path) -> tuple[dict[str, str], list[str]]:
    if configuration.get("solver_profile") != "fm-firefoam-v2306":
        raise ValueError("FM v2306 profile required")
    if len(configuration.get("ignitors", [])) != 4 or len(configuration.get("sprinklers", [])) != 15:
        raise ValueError("expected four pilot and fifteen sprinkler intents")
    initial_temperature_k = configuration.get("parameters", {}).get("initial_temperature", {}).get("value")
    if (isinstance(initial_temperature_k, bool) or not isinstance(initial_temperature_k, (int, float))
            or not math.isfinite(initial_temperature_k) or initial_temperature_k <= 0):
        raise ValueError("initial_temperature: positive finite K value required")
    for ignitor in configuration["ignitors"]:
        if ignitor["parameters"]["fuel_species"]["value"] != "C2H4":
            raise ValueError(f"{ignitor['name']}.fuel_species must be C2H4 before native generation")
    materials = configuration.get("materials", [])
    if {item["name"] for item in materials} != set(REGIONS):
        raise ValueError("cardboard and hardwood material intents required")
    material_by_name = {item["name"]: item for item in materials}
    box = fm_tutorials / "burningBoxesSuppression"
    panel = fm_tutorials / "parallelPanel" / "8-ft-panel-pmma"
    if not box.is_dir() or not panel.is_dir():
        raise FileNotFoundError("installed FM v2306 tutorial roots required")
    required = [mesh_case / "constant" / "polyMesh" / "boundary"] + [
        mesh_case / "constant" / region / "polyMesh" / "boundary" for region, _ in REGIONS.values()
    ]
    if not all(path.is_file() for path in required):
        raise ValueError("published gas and both solid meshes required")
    gas_boundary = required[0].read_text()
    solid_boundary = {region: (mesh_case / "constant" / region / "polyMesh" / "boundary").read_text()
                      for region, _ in REGIONS.values()}
    for name in (*GAS_PATCHES, *(f"region0_to_{region}_{group}" for region, group in REGIONS.values())):
        if not re.search(r"(?m)^\s*" + re.escape(name) + r"\s*$", gas_boundary):
            raise ValueError(f"gas mesh patch missing: {name}")
    for region, group in REGIONS.values():
        for name in (f"{group}_top", f"region0_to_{region}_{group}", "oneDEmptyPatch"):
            if not re.search(r"(?m)^\s*" + re.escape(name) + r"\s*$", solid_boundary[region]):
                raise ValueError(f"{region} mesh patch missing: {name}")
    files: dict[str, str] = {}
    # Source fields remain the installed FM tutorial, with exact existing mesh patch names.
    fields = ("U", "T", "p", "p_rgh", "ph_rgh", "C2H4", "O2", "N2", "Ydefault", "IDefault", "alphat", "nut", "fmm", "flm")
    for field in fields:
        source = panel if field == "T" else box
        template = (source / "0" / ("ph_rgh.orig" if field == "ph_rgh" else field)).read_text()
        if field == "ph_rgh":
            template = template.replace("object      ph_rgh.orig;", "object      ph_rgh;")
        if field == "T":
            template, count = re.subn(r"(?m)^(internalField\s+uniform\s+)[0-9.eE+-]+;",
                                      lambda match: f"{match.group(1)}{initial_temperature_k:.12g};", template)
            if count != 1:
                raise ValueError("tutorial gas T internalField not found exactly once")
        entries = []
        for patch in GAS_PATCHES:
            source_patch = "ground" if patch == "floor" else "outlet" if patch == "ceiling" else "sideOpen"
            if field == "T" and patch == "sides":
                source_patch = '"(side|Radgauge)"'
            if field == "IDefault" and patch != "floor":
                source_patch = '".*"'
            entries.append((patch, _block(template, source_patch)))
        for material in materials:
            region, group = REGIONS[material["name"]]
            source_patch = "region0_to_fuelRegion_fuel" if field == "T" else (
                "region0_to_solidFuelRegion_solidFuel" if field == "U" else '"region0_to_solidFuel.*"'
            )
            body = _block(template, source_patch)
            body = body.replace("fuelRegion", region).replace("solidFuelRegion", region)
            if field == "U":
                body = re.sub(r"hocVirgin\s+[^;]+;", f'hocVirgin {_param(material, "virgin_heat_of_combustion"):.12g};', body)
                body = re.sub(r"hocChar\s+[^;]+;", f'hocChar {_param(material, "char_heat_of_combustion"):.12g};', body)
            entries.append((f"region0_to_{region}_{group}", body))
        files[f"0/{field}"] = _field(template, entries)
    for material in materials:
        region, group = REGIONS[material["name"]]
        for field in ("T", "Ydefault", "Y0Default", "p", "qr", "v"):
            source = panel / "0" / "fuelRegion" / field
            template = source.read_text()
            if field == "T":
                template, count = re.subn(r"(?m)^(internalField\s+uniform\s+)[0-9.eE+-]+;",
                                          lambda match: f"{match.group(1)}{initial_temperature_k:.12g};", template)
                if count != 1:
                    raise ValueError("tutorial solid T internalField not found exactly once")
            if field == "p":
                entries = [('".*"', _block(template, '".*"'))]
            else:
                entries = [
                    (f"{group}_top", _block(template, "fuel_top")),
                    (f"region0_to_{region}_{group}", _block(template, "region0_to_fuelRegion_fuel")),
                    ("oneDEmptyPatch", "{ type empty; }" if field == "qr" else _block(template, "oneDEmptyPatch" if field == "T" else "fuel_side")),
                ]
            entries = [(name, body.replace("fuelRegion", region).replace("fuel_top", f"{group}_top")) for name, body in entries]
            files[f"0/{region}/{field}"] = _field(template, entries, region=region)
        for name in ("thermophysicalProperties", "chemistryProperties", "radiationProperties"):
            template = (box / "constant" / "solidFuelRegion" / name).read_text()
            files[f"constant/{region}/{name}"] = template.replace("solidFuelRegion", region)
        files[f"constant/{region}/thermo.solid"] = _solid_thermo(material)
        files[f"constant/{region}/reactions"] = _solid_reactions(material)
        for name in ("fvSchemes", "fvSolution"):
            files[f"system/{region}/{name}"] = (box / "system" / "solidFuelRegion" / name).read_text()
    files["constant/pyrolysisZones"] = _pyrolysis_zones(materials, initial_temperature_k)
    for name in ("thermophysicalProperties", "reactions", "thermo.compressibleGas", "combustionProperties",
                 "turbulenceProperties", "radiationProperties", "additionalControls", "g", "hRef", "pRef",
                 "fuelCloudProperties"):
        files[f"constant/{name}"] = (box / "constant" / name).read_text()
    radiation_model = files["constant/radiationProperties"]
    radiation_model = radiation_model.replace("radScaling          true;", "radScaling          false; // No tutorial burner patch; use EhrrCoeff=0.22 with fvDOM.")
    radiation_model = re.sub(r"(?m)^(\s*patch[12]\s+)\([^;]*\);", r"\1();", radiation_model)
    files["constant/radiationProperties"] = radiation_model
    for name in ("fvSchemes", "fvSolution"):
        files[f"system/{name}"] = (box / "system" / name).read_text()
    injection = render_fm_v2306_rti_injections(configuration)
    cloud = (box / "constant" / "suppressionCloudProperties").read_text()
    cloud = cloud.replace("#include \"coneInjectionDict\"", injection.text.removeprefix("injectionModels\n{\n").removesuffix("\n}\n"))
    cloud = re.sub(r"\bsurfaceFilmModel\s+thermoSurfaceFilm\s*;", "surfaceFilmModel none;", cloud)
    cloud = re.sub(r"(standardWallInteractionCoeffs\s*\{\s*type\s+)escape\s*;", r"\1rebound;", cloud)
    cloud = re.sub(r"(object\s+)reactingCloud1Properties\s*;", r"\1suppressionCloudProperties;", cloud)
    if "#include \"coneInjectionDict\"" in cloud or cloud.count("type RTIModel;") != 15:
        raise ValueError("failed to assemble 15 RTI injectors from FM cloud template")
    files["constant/suppressionCloudProperties"] = cloud
    # No surfaceFilmProperties/film region: the installed no-film panel tutorial does the same.
    radiation = (panel / "constant" / "boundaryRadiationProperties").read_text()
    radiation = radiation[:radiation.index('"(wall|ground|side|HFgauge|outlet|burner|Radgauge)"')]
    radiation += '"(floor|ceiling|sides)"\n{\n    type lookup;\n    absorptivity 1;\n    emissivity 1;\n}\n'
    for material in materials:
        region, group = REGIONS[material["name"]]
        radiation += f'\nregion0_to_{region}_{group}\n{{\n    type lookup;\n    absorptivity {_param(material, "virgin_emissivity"):.12g};\n    emissivity {_param(material, "virgin_emissivity"):.12g};\n}}\n'
    files["constant/boundaryRadiationProperties"] = radiation
    rendered = render_fm_v2306_monitors(configuration)
    files["system/fmTrialFunctions"] = rendered.text
    files["system/controlDict"] = _readable_header("controlDict") + '''
application         fireFoam;
startFrom           startTime;
startTime           0;
stopAt              endTime;
endTime             0.0001;
deltaT              0.00001;
writeControl        timeStep;
writeInterval       10;
writeFormat         ascii;
writePrecision      8;
runTimeModifiable   no;
adjustTimeStep      no;
maxCo               0.5;
maxDi               0.25;
maxDeltaT           0.00001;
libs                ("libprepFoamRTIModel.so");

''' + rendered.text
    blockers = [f"{item.name}.{item.field}: {item.reason}" for item in rendered.blockers]
    blockers.append("four pilot inlet patches at saved centres are not yet resolved on the published mesh")
    blockers.append("RTI library must be built for the selected FM v2306 runtime before execution")
    return files, blockers
