"""Parameterised rack-storage geometry + mesh builder.

Importable as a library and runnable as a CLI:

  * `backend/api/geometry.py` can shell out to it with arbitrary parameters
  * tests and other scripts can call `build()` directly without re-creating
    the gmsh boilerplate

Output is a `Result` dataclass (printed as JSON when invoked from the CLI)
so callers get the case path, mesh stats, and the resolved geometry
parameters in a single payload.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

import gmsh


@dataclass
class RackParams:
    """Parametric description of a rack-storage segment.

    All distances in metres. Defaults reproduce the FM Global 2x2x3 paper
    case validated in the E2E run (2026-06-08 journal entry).

    Two optional fields model the steel rack frame itself:
      * `shelf_thickness` — a thin horizontal slab under each tier's box.
        Zero (default) puts the box directly on the previous tier.
      * `tier_gap`        — vertical air space between the top of one
        tier's box and the bottom of the next tier's shelf. Zero (default)
        means tiers touch — backwards-compatible with the paper preset.
    """

    nx: int = 2
    ny: int = 2
    nz: int = 3
    unit: float = 1.0
    flue: float = 0.15
    base_z: float = 0.33
    pad_x: float = 1.5
    pad_y: float = 1.5
    pad_top: float = 1.5
    mesh_size_in: float = 0.22
    mesh_size_out: float = 0.55
    mesh_size_min: float = 0.18
    mesh_size_max: float = 0.6
    shelf_thickness: float = 0.0
    tier_gap: float = 0.0

    def tier_pitch(self) -> float:
        """Vertical pitch between two consecutive shelves."""
        return self.unit + self.shelf_thickness + self.tier_gap

    def stack(self) -> tuple[float, float, float]:
        # nz tiers, each (shelf + box), separated by (nz - 1) air gaps.
        stack_z = self.nz * (self.unit + self.shelf_thickness) + (self.nz - 1) * self.tier_gap
        return (
            self.nx * self.unit + (self.nx - 1) * self.flue,
            self.ny * self.unit + (self.ny - 1) * self.flue,
            stack_z,
        )

    def domain(self) -> tuple[float, float, float]:
        sx, sy, sz = self.stack()
        return (
            sx + 2 * self.pad_x,
            sy + 2 * self.pad_y,
            self.base_z + sz + self.pad_top,
        )


@dataclass
class Result:
    case_path: str
    mesh_path: str
    nodes: int
    tets: int
    domain: tuple[float, float, float]
    stack: tuple[float, float, float]
    patches: list[str] = field(
        default_factory=lambda: ["Floor", "Ceiling", "Atmosphere_Open", "Stack"]
    )
    params: dict = field(default_factory=dict)
    # Per-parameter dimension overlays (Tier-1) and feature highlights (Tier-2).
    # Consumed by ThreeViewport on Properties hover so a user can see, in 3D,
    # which distance / cell each parametric value drives.
    param_annotations: list[dict] = field(default_factory=list)


def build(params: RackParams, case_path: Path) -> Result:
    """Build the parametric rack mesh and write `mesh.msh` to `case_path`."""

    case_path.mkdir(parents=True, exist_ok=True)
    out = case_path / "mesh.msh"

    dom_x, dom_y, dom_z = params.domain()
    stack_x, stack_y, stack_z = params.stack()
    x0 = (dom_x - stack_x) / 2.0
    y0 = (dom_y - stack_y) / 2.0
    z0 = params.base_z

    gmsh.initialize()
    try:
        gmsh.model.add("visioncfd_rack")
        gmsh.option.setNumber("General.Terminal", 1)
        gmsh.option.setNumber("Mesh.Algorithm3D", 1)
        gmsh.option.setNumber("Mesh.MeshSizeMin", params.mesh_size_min)
        gmsh.option.setNumber("Mesh.MeshSizeMax", params.mesh_size_max)
        gmsh.option.setNumber("Mesh.OptimizeNetgen", 1)

        domain = gmsh.model.occ.addBox(0, 0, 0, dom_x, dom_y, dom_z)

        pitch = params.tier_pitch()
        stacks = []
        for k in range(params.nz):
            z_shelf = z0 + k * pitch
            z_box = z_shelf + params.shelf_thickness
            for j in range(params.ny):
                for i in range(params.nx):
                    xs = x0 + i * (params.unit + params.flue)
                    ys = y0 + j * (params.unit + params.flue)
                    if params.shelf_thickness > 0.0:
                        shelf_tag = gmsh.model.occ.addBox(
                            xs, ys, z_shelf,
                            params.unit, params.unit, params.shelf_thickness,
                        )
                        stacks.append((3, shelf_tag))
                    box_tag = gmsh.model.occ.addBox(
                        xs, ys, z_box,
                        params.unit, params.unit, params.unit,
                    )
                    stacks.append((3, box_tag))

        gmsh.model.occ.cut(
            [(3, domain)], stacks, removeObject=True, removeTool=True
        )
        gmsh.model.occ.synchronize()

        floor, ceiling, atm, stack_faces = _classify_surfaces(dom_x, dom_y, dom_z)
        gmsh.model.addPhysicalGroup(2, floor, name="Floor")
        gmsh.model.addPhysicalGroup(2, ceiling, name="Ceiling")
        gmsh.model.addPhysicalGroup(2, atm, name="Atmosphere_Open")
        gmsh.model.addPhysicalGroup(2, stack_faces, name="Stack")
        vols = [t for d, t in gmsh.model.getEntities(3)]
        gmsh.model.addPhysicalGroup(3, vols, name="FluidRegion")

        _refine_near_stack(params, x0, y0, z0, stack_x, stack_y, stack_z)

        gmsh.model.mesh.generate(3)
        gmsh.option.setNumber("Mesh.MshFileVersion", 2.2)
        gmsh.write(str(out))

        n_nodes = len(gmsh.model.mesh.getNodes()[0])
        n_tets = sum(
            len(gmsh.model.mesh.getElementsByType(4, t)[0])
            for t in [tag for d, tag in gmsh.model.getEntities(3)]
        )
    finally:
        gmsh.finalize()

    return Result(
        case_path=str(case_path),
        mesh_path=str(out),
        nodes=n_nodes,
        tets=n_tets,
        domain=(dom_x, dom_y, dom_z),
        stack=(stack_x, stack_y, stack_z),
        params=asdict(params),
        param_annotations=_param_annotations(
            params, x0, y0, z0, stack_x, stack_y, stack_z, dom_x, dom_y, dom_z,
        ),
    )


def _param_annotations(
    p: RackParams,
    x0: float, y0: float, z0: float,
    sx: float, sy: float, sz: float,
    dom_x: float, dom_y: float, dom_z: float,
) -> list[dict]:
    """Compute per-parameter overlays for the 3D viewport.

    Two kinds:
      * dimension     — a CAD-style dim line between p0..p1, offset along
                        `offset_dir` by `offset` metres, with a text label.
      * highlight_boxes — one or more AABBs to flash on hover (count params).

    Coordinates are in the same world frame as the geometry mesh, so
    Three.js can render them directly without any extra transform.
    """
    # Useful offsets — large enough to stay clear of the geometry but
    # small enough to read on screen for compact cases.
    extend = max(0.35, min(p.pad_x, p.pad_y) * 0.25)
    a: list[dict] = []

    # First box footprint (used as the canonical reference for many dims).
    box_z0 = z0 + p.shelf_thickness          # bottom of the box
    box_z1 = box_z0 + p.unit                 # top of the box
    bx0, by0 = x0, y0                        # first column / first row

    # --- DIMENSIONS -------------------------------------------------------
    a.append({
        "param": "unit", "label": "unit (box edge)", "value": p.unit, "unit_str": "m",
        "kind": "dimension",
        "p0": [bx0, by0, box_z0], "p1": [bx0 + p.unit, by0, box_z0],
        "offset_dir": [0, -1, 0], "offset": extend,
    })

    if p.nx > 1 or p.ny > 1:
        a.append({
            "param": "flue", "label": "flue (column gap)", "value": p.flue, "unit_str": "m",
            "kind": "dimension",
            "p0": [bx0 + p.unit, by0, box_z0],
            "p1": [bx0 + p.unit + p.flue, by0, box_z0],
            "offset_dir": [0, -1, 0], "offset": extend * 0.6,
        })

    a.append({
        "param": "base_z", "label": "base_z (floor → stack)", "value": p.base_z, "unit_str": "m",
        "kind": "dimension",
        "p0": [bx0, by0, 0.0], "p1": [bx0, by0, z0],
        "offset_dir": [-1, 0, 0], "offset": extend,
    })

    a.append({
        "param": "pad_x", "label": "pad_x (stack → ±X wall)", "value": p.pad_x, "unit_str": "m",
        "kind": "dimension",
        "p0": [0.0, by0 + sy * 0.5, box_z0],
        "p1": [bx0, by0 + sy * 0.5, box_z0],
        "offset_dir": [0, 0, 1], "offset": extend * 0.7,
    })
    a.append({
        "param": "pad_y", "label": "pad_y (stack → ±Y wall)", "value": p.pad_y, "unit_str": "m",
        "kind": "dimension",
        "p0": [bx0 + sx * 0.5, 0.0, box_z0],
        "p1": [bx0 + sx * 0.5, by0, box_z0],
        "offset_dir": [0, 0, 1], "offset": extend * 0.7,
    })
    a.append({
        "param": "pad_top", "label": "pad_top (stack top → ceiling)", "value": p.pad_top, "unit_str": "m",
        "kind": "dimension",
        "p0": [bx0, by0, z0 + sz], "p1": [bx0, by0, dom_z],
        "offset_dir": [-1, 0, 0], "offset": extend,
    })

    if p.shelf_thickness > 0.0:
        a.append({
            "param": "shelf_thickness", "label": "shelf_thickness", "value": p.shelf_thickness, "unit_str": "m",
            "kind": "dimension",
            "p0": [bx0 + p.unit, by0 + p.unit, z0],
            "p1": [bx0 + p.unit, by0 + p.unit, z0 + p.shelf_thickness],
            "offset_dir": [1, 1, 0], "offset": extend * 0.6,
        })
    if p.tier_gap > 0.0 and p.nz > 1:
        a.append({
            "param": "tier_gap", "label": "tier_gap (box top → next shelf)", "value": p.tier_gap, "unit_str": "m",
            "kind": "dimension",
            "p0": [bx0 + p.unit, by0 + p.unit, box_z1],
            "p1": [bx0 + p.unit, by0 + p.unit, box_z1 + p.tier_gap],
            "offset_dir": [1, 1, 0], "offset": extend * 0.6,
        })

    # --- HIGHLIGHT BOXES (Tier-2) -----------------------------------------
    pitch_x = p.unit + p.flue
    pitch_y = p.unit + p.flue
    pitch_z = p.tier_pitch()

    def _box(i: int, j: int, k: int) -> dict:
        sx_ = bx0 + i * pitch_x
        sy_ = by0 + j * pitch_y
        sz_ = z0 + k * pitch_z + p.shelf_thickness
        return {"min": [sx_, sy_, sz_],
                "max": [sx_ + p.unit, sy_ + p.unit, sz_ + p.unit]}

    a.append({
        "param": "nx", "label": "nx (columns)", "value": p.nx, "unit_str": "",
        "kind": "highlight_boxes",
        "boxes": [_box(i, 0, 0) for i in range(p.nx)],
    })
    a.append({
        "param": "ny", "label": "ny (rows)", "value": p.ny, "unit_str": "",
        "kind": "highlight_boxes",
        "boxes": [_box(0, j, 0) for j in range(p.ny)],
    })
    a.append({
        "param": "nz", "label": "nz (tiers)", "value": p.nz, "unit_str": "",
        "kind": "highlight_boxes",
        "boxes": [_box(0, 0, k) for k in range(p.nz)],
    })

    return a


def _classify_surfaces(
    dom_x: float, dom_y: float, dom_z: float
) -> tuple[list[int], list[int], list[int], list[int]]:
    TOL = 1e-3
    floor, ceiling, atm, stack_faces = [], [], [], []
    for _, stag in gmsh.model.getEntities(2):
        xmin, ymin, zmin, xmax, ymax, zmax = gmsh.model.getBoundingBox(2, stag)
        dx, dy, dz = xmax - xmin, ymax - ymin, zmax - zmin
        if dz < TOL:
            if abs(zmin) < TOL:
                floor.append(stag)
            elif abs(zmin - dom_z) < TOL:
                ceiling.append(stag)
            else:
                stack_faces.append(stag)
        elif dx < TOL:
            if abs(xmin) < TOL or abs(xmin - dom_x) < TOL:
                atm.append(stag)
            else:
                stack_faces.append(stag)
        elif dy < TOL:
            if abs(ymin) < TOL or abs(ymin - dom_y) < TOL:
                atm.append(stag)
            else:
                stack_faces.append(stag)
        else:
            stack_faces.append(stag)
    return floor, ceiling, atm, stack_faces


def _refine_near_stack(
    params: RackParams,
    x0: float,
    y0: float,
    z0: float,
    sx: float,
    sy: float,
    sz: float,
) -> None:
    fld = gmsh.model.mesh.field.add("Box")
    gmsh.model.mesh.field.setNumber(fld, "VIn", params.mesh_size_in)
    gmsh.model.mesh.field.setNumber(fld, "VOut", params.mesh_size_out)
    gmsh.model.mesh.field.setNumber(fld, "XMin", x0 - 0.5)
    gmsh.model.mesh.field.setNumber(fld, "XMax", x0 + sx + 0.5)
    gmsh.model.mesh.field.setNumber(fld, "YMin", y0 - 0.5)
    gmsh.model.mesh.field.setNumber(fld, "YMax", y0 + sy + 0.5)
    gmsh.model.mesh.field.setNumber(fld, "ZMin", 0.0)
    gmsh.model.mesh.field.setNumber(fld, "ZMax", z0 + sz + 0.5)
    gmsh.model.mesh.field.setAsBackgroundMesh(fld)


def _params_from_args() -> tuple[RackParams, Path]:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--case", required=True, help="output case directory")
    p.add_argument("--config", help="JSON file with RackParams overrides")
    for name, default in RackParams().__dict__.items():
        p.add_argument(f"--{name}", type=type(default), default=None)
    args = p.parse_args()

    overrides: dict = {}
    if args.config:
        overrides.update(json.loads(Path(args.config).read_text()))
    for name in RackParams().__dict__:
        v = getattr(args, name)
        if v is not None:
            overrides[name] = v
    return RackParams(**overrides), Path(args.case)


def _main() -> int:
    params, case = _params_from_args()
    result = build(params, case)
    json.dump(asdict(result), sys.stdout, indent=2)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
