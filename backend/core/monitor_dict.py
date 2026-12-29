"""Render Monitor configurations as OpenFOAM `functionObjects` syntax.

Generates the dictionary text that gets injected into `system/controlDict`
between `// VISIONCFD-MONITORS-BEGIN` / `// VISIONCFD-MONITORS-END` markers
so the writer is idempotent (re-running the solver overwrites the block).
"""

from __future__ import annotations

from dataclasses import dataclass, field


BEGIN_MARKER = "// VISIONCFD-MONITORS-BEGIN"
END_MARKER = "// VISIONCFD-MONITORS-END"


@dataclass
class CrossSection:
    name: str
    origin: tuple[float, float, float]
    normal: tuple[float, float, float]
    fields: list[str] = field(default_factory=lambda: ["T", "U", "p_rgh"])
    surface_format: str = "vtp"   # XMLPolyData — readable by vtk.js


@dataclass
class PatchMonitor:
    name: str
    patch: str
    operation: str = "average"            # sum / average / min / max / areaIntegrate / volumetricFlowRate
    fields: list[str] = field(default_factory=lambda: ["T"])
    write_interval: int = 1               # in time steps


@dataclass
class VolumeMonitor:
    name: str
    operation: str = "volIntegrate"
    fields: list[str] = field(default_factory=lambda: ["Qdot"])
    region_type: str = "all"
    region_name: str = ""
    weight_field: str = ""
    write_interval: int = 1


@dataclass
class CloudMonitor:
    name: str = "water_inventory"
    cloud: str = "reactingCloud1"
    write_interval: int = 1


@dataclass
class DerivedField:
    name: str
    expression: str
    dimensions: str = "[0 0 0 0 0 0 0]"


@dataclass
class ProbePoint:
    name: str
    position: tuple[float, float, float]
    fields: list[str] = field(default_factory=lambda: ["T", "U"])


@dataclass
class IsoSurface:
    name: str
    iso_field: str = "T"               # field whose iso-surface is extracted
    iso_value: float = 600.0
    fields: list[str] = field(default_factory=lambda: ["T", "U"])
    surface_format: str = "vtp"


@dataclass
class MonitorSet:
    cross_sections: list[CrossSection] = field(default_factory=list)
    patch_monitors: list[PatchMonitor] = field(default_factory=list)
    volume_monitors: list[VolumeMonitor] = field(default_factory=list)
    cloud_monitors: list[CloudMonitor] = field(default_factory=list)
    derived_fields: list[DerivedField] = field(default_factory=list)
    probes: list[ProbePoint] = field(default_factory=list)
    iso_surfaces: list[IsoSurface] = field(default_factory=list)


def render(monitors: MonitorSet) -> str:
    """Build the `functions {...}` block as OpenFOAM dict text."""

    lines: list[str] = [BEGIN_MARKER, "functions", "{"]
    for derived in monitors.derived_fields:
        lines += _render_derived_field(derived)
    for cs in monitors.cross_sections:
        lines += _render_cross_section(cs)
    for iso in monitors.iso_surfaces:
        lines += _render_iso_surface(iso)
    for pm in monitors.patch_monitors:
        lines += _render_patch_monitor(pm)
    for vm in monitors.volume_monitors:
        lines += _render_volume_monitor(vm)
    for cm in monitors.cloud_monitors:
        lines += _render_cloud_monitor(cm)
    if monitors.probes:
        lines += _render_probes(monitors.probes)
    lines += ["}", END_MARKER, ""]
    return "\n".join(lines)


def _render_derived_field(field: DerivedField) -> list[str]:
    expression = field.expression.replace('"', '\\"')
    return [
        f"    {field.name}_expression",
        "    {",
        "        type            exprField;",
        "        libs            (fieldFunctionObjects);",
        f"        field           {field.name};",
        f'        expression      "{expression}";',
        f"        dimensions      {field.dimensions};",
        "        autowrite       true;",
        "        store           true;",
        "        writeControl    writeTime;",
        "        writeInterval   1;",
        "    }",
        "",
    ]


def _render_cross_section(cs: CrossSection) -> list[str]:
    fields = " ".join(cs.fields)
    return [
        f"    {cs.name}",
        "    {",
        "        type            surfaces;",
        "        libs            (sampling);",
        "        writeControl    writeTime;",
        f"        surfaceFormat   {cs.surface_format};",
        f"        fields          ({fields});",
        "        interpolationScheme cellPoint;",
        "        surfaces",
        "        {",
        "            plane",
        "            {",
        "                type        plane;",
        "                planeType   pointAndNormal;",
        "                pointAndNormalDict",
        "                {",
        f"                    point  ({cs.origin[0]:.4f} {cs.origin[1]:.4f} {cs.origin[2]:.4f});",
        f"                    normal ({cs.normal[0]:.4f} {cs.normal[1]:.4f} {cs.normal[2]:.4f});",
        "                }",
        "            }",
        "        }",
        "    }",
        "",
    ]


def _render_iso_surface(iso: IsoSurface) -> list[str]:
    fields = " ".join(iso.fields)
    return [
        f"    {iso.name}",
        "    {",
        "        type            surfaces;",
        "        libs            (sampling);",
        "        writeControl    writeTime;",
        f"        surfaceFormat   {iso.surface_format};",
        f"        fields          ({fields});",
        "        interpolationScheme cellPoint;",
        "        surfaces",
        "        {",
        "            iso",
        "            {",
        "                type            isoSurface;",
        f"                isoField        {iso.iso_field};",
        f"                isoValue        {iso.iso_value:.4f};",
        "                interpolate     true;",
        "            }",
        "        }",
        "    }",
        "",
    ]


def _render_patch_monitor(pm: PatchMonitor) -> list[str]:
    fields = " ".join(pm.fields)
    # `volumetricFlowRate` is a separate function-object type; route it.
    if pm.operation == "volumetricFlowRate":
        return [
            f"    {pm.name}",
            "    {",
            "        type            patchFlowRate;",
            "        libs            (fieldFunctionObjects);",
            f"        patch           {pm.patch};",
            "        writeControl    timeStep;",
            f"        writeInterval   {pm.write_interval};",
            "    }",
            "",
        ]
    return [
        f"    {pm.name}",
        "    {",
        "        type            surfaceFieldValue;",
        "        libs            (fieldFunctionObjects);",
        "        regionType      patch;",
        f"        name            {pm.patch};",
        f"        operation       {pm.operation};",
        f"        fields          ({fields});",
        "        writeFields     false;",
        "        log             true;",
        "        writeControl    timeStep;",
        f"        writeInterval   {pm.write_interval};",
        "    }",
        "",
    ]


def _render_volume_monitor(vm: VolumeMonitor) -> list[str]:
    fields = " ".join(vm.fields)
    region = ["        regionType      all;"]
    if vm.region_type == "cellZone":
        region = [
            "        regionType      cellZone;",
            f"        name            {vm.region_name};",
        ]
    weight = [f"        weightField     {vm.weight_field};"] if vm.weight_field else []
    return [
        f"    {vm.name}",
        "    {",
        "        type            volFieldValue;",
        "        libs            (fieldFunctionObjects);",
        *region,
        f"        operation       {vm.operation};",
        *weight,
        f"        fields          ({fields});",
        "        writeFields     false;",
        "        log             true;",
        "        writeControl    timeStep;",
        f"        writeInterval   {vm.write_interval};",
        "    }",
        "",
    ]


def _render_cloud_monitor(cm: CloudMonitor) -> list[str]:
    return [
        f"    {cm.name}",
        "    {",
        "        type            cloudInfo;",
        "        libs            (lagrangianFunctionObjects);",
        "        log             true;",
        "        writeControl    timeStep;",
        f"        writeInterval   {cm.write_interval};",
        f"        clouds          ({cm.cloud});",
        "    }",
        "",
    ]


def _render_probes(probes: list[ProbePoint]) -> list[str]:
    """All probe points share one `probes` functionObject — OpenFOAM convention."""
    all_fields: set[str] = set()
    for p in probes:
        all_fields.update(p.fields)
    fields_str = " ".join(sorted(all_fields))
    out = [
        "    probes",
        "    {",
        "        type            probes;",
        "        libs            (sampling);",
        "        writeControl    timeStep;",
        "        writeInterval   1;",
        f"        fields          ({fields_str});",
        "        probeLocations",
        "        (",
    ]
    for p in probes:
        out.append(f"            ({p.position[0]:.4f} {p.position[1]:.4f} {p.position[2]:.4f})  // {p.name}")
    out += ["        );", "    }", ""]
    return out


def inject_into_controldict(control_dict_text: str, monitors_block: str) -> str:
    """Insert/replace the monitors block in a controlDict text."""
    if BEGIN_MARKER in control_dict_text and END_MARKER in control_dict_text:
        before = control_dict_text.split(BEGIN_MARKER)[0].rstrip() + "\n\n"
        after = control_dict_text.split(END_MARKER, 1)[1].lstrip("\n")
        return before + monitors_block.rstrip() + "\n\n" + after
    # Append before the trailing "// *** //" footer if present, else at end.
    footer = "// ************************************************************************* //"
    if footer in control_dict_text:
        head, tail = control_dict_text.rsplit(footer, 1)
        return head.rstrip() + "\n\n" + monitors_block.rstrip() + "\n\n" + footer + tail
    return control_dict_text.rstrip() + "\n\n" + monitors_block
