"""Build the display and exchange shapes in FreeCAD, with an optional GUI callback."""

import hashlib
import json
import math
from pathlib import Path
import sys

import FreeCAD as App
import Part
from profiles import (
    SECTIONS,
    HUB,
    CASING,
    STATIONS,
    GAP,
    PITCH,
    RPM,
    SOURCE,
    polar,
    center,
    profile,
    radius,
)

V = App.Vector


def solid(shape):
    if len(shape.Solids) != 1 or not shape.isValid() or shape.Volume <= 0:
        raise ValueError(f"Invalid CAD solid: {len(shape.Solids)} volumes")
    return shape.Solids[0]


def section_wire(section, r=None):
    p, s = profile(section, r)
    edges = []
    for points in (p, s[::-1]):
        curve = Part.BSplineCurve()
        # Close the sacrificial root and tip outside the flow path with planar caps.
        curve.interpolate([V(x, y if r is None else r, z) for x, y, z in points])
        edges.append(curve.toShape())
    return Part.Wire(edges)


def sector(x, gap):
    a = center(x)
    half = math.radians(PITCH / 2)
    ri = radius(HUB, x)
    ro = radius(CASING, x) - gap

    def arc(r):
        return [V(*polar(x, r, a + t)) for t in (-half, 0, half)]

    inner, outer = arc(ri), arc(ro)
    return Part.Wire(
        [
            Part.makeLine(inner[0], outer[0]),
            Part.Arc(*outer).toShape(),
            Part.makeLine(outer[-1], inner[-1]),
            Part.Arc(*reversed(inner)).toShape(),
        ]
    )


def domain(gap=0):
    return solid(Part.makeLoft([sector(x, gap) for x in STATIONS], True, False, False, 3))


def build(out=None, update=None):
    doc = App.newDocument("Rotor37")

    def stage(name, shape):
        obj = doc.addObject("Part::Feature", name)
        obj.Shape = shape
        doc.recompute()
        if out and shape.Faces:
            shape.exportStl(str(out / (name + ".stl")), 0.055)
        if update:
            update(doc, obj)

    wires = [section_wire(s) for s in SECTIONS]
    stage("Sections", Part.makeCompound(wires))
    blank = solid(
        Part.makeLoft(
            [section_wire(SECTIONS[0], 171)] + wires + [section_wire(SECTIONS[-1], 259)],
            True,
            False,
            False,
            3,
        )
    )
    stage("Loft", blank)
    passage = domain()
    stage("Passage", passage)
    blade = solid(blank.common(domain(GAP)))
    stage("Blade", blade)
    fluid = solid(passage.cut(blade))
    stage("Fluid", fluid)
    if not out:
        return doc
    path = out / "Fluid.step"
    fluid.exportStep(str(path))
    readback = solid(Part.read(str(path)))
    error = abs(readback.Volume / fluid.Volume - 1)
    if error > 0.0001 or abs((fluid.Volume + blade.Volume) / passage.Volume - 1) > 1e-4:
        raise ValueError("Exchange or subtracted volume mismatch")
    doc.saveAs(str(out / "Rotor37.FCStd"))
    check = App.openDocument(str(out / "Rotor37.FCStd"))
    solid(check.getObject("Fluid").Shape)
    record = dict(
        source=SOURCE,
        version=App.Version()[:3],
        unit="mm",
        pitch=PITCH,
        profiles=[profile(s) for s in SECTIONS],
        rpm=RPM,
        clearance=GAP,
        blade_mm3=blade.Volume,
        fluid_mm3=fluid.Volume,
        step_error=error,
        area_mm2=readback.Area,
        faces=len(readback.Faces),
        length=readback.BoundBox.XLength,
        sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
    )
    (out / "cad.json").write_text(json.dumps(record))
    print({k: v for k, v in record.items() if k != "profiles"}, flush=True)
    return doc


if __name__ == "__main__":
    build(Path(sys.argv[1]))
