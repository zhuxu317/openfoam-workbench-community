"""Extract measurements only from complete ASCII writes of this specific pilot case."""

import json
from pathlib import Path
import re
import sys

import numpy as np

from native import NAMES, PAIR, write

GAMMA, R = 1.4, 8314.462618 / 28.965
RADIUS_MM = 218


def read_values(data, key="internalField"):
    start = re.search(
        r"(?m)^\s*" + key + r"\s+(nonuniform\s+List<(\w+)>\s+(\d+)\s*\(|uniform\s+([^;]+);)", data
    )
    if not start:
        raise ValueError(f"Missing {key}")
    if start[4]:
        if start[4].startswith("("):
            return np.fromstring(start[4].strip("()"), sep=" ").reshape(1, 3)
        return np.array(float(start[4]))
    stream = data[start.end() : data.index("\n)", start.end())]
    if start[2] == "vector":
        stream = stream.replace("(", " ").replace(")", " ")
    nums = np.fromstring(stream, sep=" ")
    if not np.isfinite(nums).all():
        raise ValueError("Non-finite solver output")
    return nums.reshape((int(start[3]), 3) if start[2] == "vector" else (int(start[3]),))


def boundary(data, name, owner):
    block = re.search(r"(?ms)^\s*" + name + r"\s*\{(.*?)\}", data)[1]
    if re.search(r"\btype\s+zeroGradient;", block):
        return read_values(data)[owner]
    value = read_values(block, "value")
    if value.shape == (1, 3):
        return np.broadcast_to(value, (len(owner), 3))
    if value.ndim and len(value) != len(owner):
        raise ValueError("Face count mismatch")
    return np.broadcast_to(value, len(owner)) if not value.ndim else value


def addressing(case, names=("inlet", "outlet")):
    path = case / "constant/polyMesh"
    text = (path / "owner").read_text()
    owner = np.fromstring(text.split("\n(\n")[1].split("\n)")[0], sep=" ", dtype=int)
    faces = (path / "boundary").read_text()
    patches = {}
    for name in names:
        count, start = map(
            int, re.search(name + r"\s*\{[^}]*nFaces (\d+); startFace (\d+);", faces).groups()
        )
        patches[name] = owner[start : start + count]
    return patches


def station(fields, name, owner):
    velocity, p, t, phi = (boundary(fields[key], name, owner) for key in ("U", "p", "T", "phi"))
    if np.min(t) <= 0 or np.min(p) <= 0:
        raise ValueError("Nonpositive boundary p or T")
    m2 = (velocity**2).sum(1) / (GAMMA * R * t)
    total = p * (1 + (GAMMA - 1) / 2 * m2) ** (GAMMA / (GAMMA - 1))
    flux = -phi if name == "inlet" else phi
    weights = flux.clip(min=0)
    return dict(
        mass=float(flux.sum()),
        reverse=float((-flux).clip(min=0).sum()),
        pt=float(np.average(total, weights=weights)) if weights.sum() > 0 else None,
    )


def measure(directory, patches):
    fields = {key: (directory / key).read_text() for key in ("U", "p", "T", "phi")}
    inlet, outlet = (station(fields, name, patches[name]) for name in ("inlet", "outlet"))
    ratio = outlet["pt"] / inlet["pt"] if inlet["pt"] and outlet["pt"] else None
    return dict(
        step=int(directory.name),
        inlet=inlet,
        outlet=outlet,
        ratio=ratio,
        imbalance=abs(inlet["mass"] - outlet["mass"]) / abs(inlet["mass"]) if inlet["mass"] else None,
    )


def residuals(log):
    steps = {}
    for step, text in re.findall(r"(?ms)^Time = (\d+)\s*\n(.*?)^ExecutionTime = ", log):
        values = {}
        for field, value in re.findall(
            r"Solving for (Ux|Uy|Uz|p|h|k|omega), Initial residual = ([\deE.+-]+)", text
        ):
            values.setdefault(field, float(value))
        steps[int(step)] = values
    return steps


def relative_mach(velocity, temp, xyz_mm, omega):
    relative = velocity - np.cross([omega, 0, 0], xyz_mm * 0.001)
    return np.linalg.norm(relative, axis=1) / np.sqrt(GAMMA * R * temp)


def write_mach(directory, m, omega):
    u, t = ((directory / name).read_text() for name in ("U", "T"))
    xyz = m["points"]
    owners = addressing(directory.parent, NAMES)

    def field(v):
        if not np.isfinite(v).all():
            raise ValueError("Non-finite Mach number")
        return "nonuniform List<scalar>\n%d\n(\n%s\n);" % (len(v), "\n".join("%.10g" % x for x in v))

    mach = relative_mach(read_values(u), read_values(t), xyz[m["cells"]].mean(1), omega)
    data = "dimensions [0 0 0 0 0 0 0];\ninternalField " + field(mach) + "\nboundaryField\n{\n"
    for name, owner in owners.items():
        spec = "type cyclic;"
        if name not in PAIR:
            values = relative_mach(
                boundary(u, name, owner), boundary(t, name, owner), xyz[m[name]].mean(1), omega
            )
            spec = "type calculated;\nvalue " + field(values)
        data += name + "\n{\n" + spec + "\n}\n"
    if (directory / "MaRel").exists():
        raise FileExistsError("Refusing to replace MaRel")
    write(directory / "MaRel", "volScalarField", data + "}")


def section(directory, m, omega):
    # Intersect the linear interpolant of nodal radius with a cylinder.
    coords = m["points"]
    cells = m["cells"]
    velocity = read_values((directory / "U").read_text())
    temp = read_values((directory / "T").read_text())
    if len(cells) != len(velocity) or len(temp) != len(cells) or np.min(temp) <= 0:
        raise ValueError("Fields do not match the passage")
    mach = relative_mach(velocity, temp, coords[cells].mean(axis=1), omega)
    d = np.hypot(coords[:, 1], coords[:, 2]) - RADIUS_MM
    mask = (d[cells].min(1) < 0) & (d[cells].max(1) >= 0)
    selected = cells[mask]
    polys = []
    for ids, value in zip(selected, mach[mask]):
        pos, neg = ids[d[ids] >= 0], ids[d[ids] < 0]
        xy = []
        for a in pos:
            for b in neg:
                x, y, z = coords[a] + (coords[b] - coords[a]) * d[a] / (d[a] - d[b])
                xy.append([x, RADIUS_MM * np.arctan2(z, y)])
        xy = np.array(xy)
        u, v = (xy - xy.mean(0)).T
        polys.append(
            [round(float(value), 5), *xy[np.argsort(np.arctan2(v, u))].round(4).ravel().tolist()]
        )
    if not polys:
        raise ValueError("Empty section")
    return dict(
        step=int(directory.name),
        radius=RADIUS_MM,
        polygons=polys,
        maximum=float(mach[mask].max()),
        minimum=float(mach[mask].min()),
        temperature=[float(temp.min()), float(temp.max())],
    )


def save(path, data):
    temp = path.with_suffix(".part")
    temp.write_text(json.dumps(data, allow_nan=False, separators=(",", ":")))
    temp.replace(path)


def extract(case, mesh, output):
    patches = addressing(case)
    pilot = json.loads((case / "pilot.json").read_text())
    log = (case / "log.rhoPimpleFoam").read_text()
    steps = residuals(log)
    if not log.strip().endswith("End") or max(steps, default=0) != pilot["iterations"]:
        raise ValueError("Pilot run is incomplete")
    history = [measure(case / str(i), patches) for i in steps if (case / str(i)).is_dir()]
    with np.load(mesh) as m:
        save(output / "section.json", section(case / str(pilot["iterations"]), m, pilot["omega"]))
    save(output / "history.json", history)
    print(history[-1])


if __name__ == "__main__":
    extract(*map(Path, sys.argv[1:4]))
