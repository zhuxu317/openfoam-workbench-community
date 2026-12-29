"""Write a fresh, serial v2606 screening case from the paired tetrahedra."""

from pathlib import Path
import math
import json
import sys
import numpy as np
from profiles import RPM, PITCH

WALL = ("blade", "tip", "hub", "casing")
PAIR = ("periodicLow", "periodicHigh")
NAMES = ("inlet", "outlet", *WALL, *PAIR)


def write(path, kind, data):
    path.parent.mkdir(exist_ok=True, parents=True)
    header = f"FoamFile\n{{ version 2.0; format ascii; class {kind}; object {path.name}; }}\n"
    path.write_text(header + data + "\n")


def listing(values):
    return str(len(values)) + "\n(\n" + "\n".join(values) + "\n)\n"


def polymesh(m, folder):
    folder.mkdir(parents=True, exist_ok=False)
    xyz, cells = m["points"] / 1000.0, m["cells"]
    faces = cells[:, [[0, 2, 1], [0, 1, 3], [0, 3, 2], [1, 2, 3]]].reshape(-1, 3)
    _, first, idx, count = np.unique(
        np.sort(faces, axis=1), axis=0, return_index=True, return_inverse=True, return_counts=True
    )
    idx = idx.ravel()
    last = np.zeros_like(first)
    np.maximum.at(last, idx, np.arange(len(faces)))
    internal = np.flatnonzero(count == 2)
    internal = internal[np.lexsort((last[internal] // 4, first[internal] // 4))]
    if np.any(count > 2) or (first[internal] // 4 == last[internal] // 4).any():
        raise ValueError("Invalid internal connectivity")
    outer = {tuple(sorted(faces[first[i]])): i for i in np.flatnonzero(count == 1)}
    blocks = [internal]
    patch_info = []
    total = len(internal)
    for name in NAMES:
        ids = np.array([outer.pop(tuple(sorted(row))) for row in m[name]])
        blocks.append(ids)
        if name in PAIR:
            other = PAIR[1 - PAIR.index(name)]
            kind = f"cyclic; neighbourPatch {other}; transform rotational; rotationAxis (1 0 0); rotationCentre (0 0 0)"
        else:
            kind = "wall" if name in WALL else "patch"
        patch_info.append(f"{name}\n{{ type {kind}; nFaces {len(ids)}; startFace {total}; }}")
        total += len(ids)
    if outer:
        raise ValueError("Unassigned faces")
    order = first[np.concatenate(blocks)]
    # A cyclic pair needs the same starting vertex and opposite traversal.
    low, high = (faces[first[ids]] for ids in blocks[-2:])
    angle = math.radians(PITCH)
    c, s = math.cos(angle), math.sin(angle)
    rotated = xyz[low[:, [0, 2, 1]]] @ np.array([[1, 0, 0], [0, c, s], [0, -s, c]])
    start = np.linalg.norm(rotated[:, :1] - xyz[high], axis=2).argmin(1)
    high = np.take_along_axis(high, (start[:, None] + np.arange(3)) % 3, axis=1)
    if np.max(np.abs(rotated - xyz[high])) > 1e-7:
        raise ValueError("Periodic vertex correspondence failed")
    faces[first[blocks[-1]]] = high
    write(folder / "points", "vectorField", listing(["(%.14g %.14g %.14g)" % tuple(row) for row in xyz]))
    write(folder / "faces", "faceList", listing(["3(%d %d %d)" % tuple(row) for row in faces[order]]))
    write(folder / "owner", "labelList", listing(list(map(str, order // 4))))
    write(folder / "neighbour", "labelList", listing(list(map(str, last[internal] // 4))))
    write(folder / "boundary", "polyBoundaryMesh", listing(patch_info))
    write(
        folder / "cellZones",
        "regIOobject",
        listing(
            [
                "rotor\n{ type cellZone; cellLabels List<label>\n"
                + listing(list(map(str, range(len(cells)))))
                + "; }"
            ]
        ),
    )


def inputs(case, iterations=60, fraction=1.0, outlet=120000):
    if not 0 < fraction <= 1 or not 1 <= iterations <= 2000 or not 50000 <= outlet <= 220000:
        raise ValueError("Outside pilot limits")
    speed = RPM * fraction * math.pi / 30
    control = case / "system"
    constant = case / "constant"
    write(
        control / "controlDict",
        "dictionary",
        f"""
application rhoPimpleFoam;
startFrom startTime;
startTime 0;
stopAt endTime;
endTime {iterations};
deltaT 1;
writeControl timeStep;
writeInterval {math.gcd(50 if iterations >= 500 else 10, iterations)};
writeFormat ascii;
writePrecision 10;
writeCompression off;
runTimeModifiable false;
""",
    )
    write(
        constant / "MRFProperties",
        "dictionary",
        f"""
rotorFrame
{{
    cellZone rotor;
    active yes;
    nonRotatingPatches (inlet outlet casing);
    origin (0 0 0);
    axis (1 0 0);
    omega {speed:.12g};
}}
""",
    )
    write(
        constant / "thermophysicalProperties",
        "dictionary",
        """
thermoType
{
    type hePsiThermo;
    mixture pureMixture;
    transport const;
    thermo hConst;
    equationOfState perfectGas;
    specie specie;
    energy sensibleEnthalpy;
}
mixture
{
    specie { molWeight 28.965; }
    thermodynamics { Cp 1005; Hf 0; }
    transport { mu 1.81e-5; Pr 0.71; }
}
""",
    )
    write(
        constant / "turbulenceProperties",
        "dictionary",
        """
simulationType RAS;
RAS { RASModel kOmegaSST; turbulence on; printCoeffs on; }
""",
    )
    write(
        control / "fvSchemes",
        "dictionary",
        """
ddtSchemes { default localEuler; }
gradSchemes { default cellLimited Gauss linear 1; }
divSchemes
{
    default none;
    div(phi,U) Gauss upwind;
    div(phi,h) Gauss upwind;
    div(phi,K) Gauss upwind;
    div(phi,k) Gauss upwind;
    div(phi,omega) Gauss upwind;
    div(phid,p) Gauss upwind;
    div(phiMRF,p) Gauss limitedLinear 1;
    div(((rho*nuEff)*dev2(T(grad(U))))) Gauss linear;
}
laplacianSchemes { default Gauss linear limited 0.5; }
interpolationSchemes { default linear; }
snGradSchemes { default limited 0.5; }
wallDist { method meshWave; }
""",
    )
    write(
        control / "fvOptions",
        "dictionary",
        """
limitT { type limitTemperature; min 120; max 800; selectionMode all; }
""",
    )
    write(
        control / "fvSolution",
        "dictionary",
        """
solvers
{
    "(rho|rhoFinal)" { solver diagonal; }
    "(p|pFinal)" { solver PBiCGStab; preconditioner DILU; tolerance 1e-9; relTol 0.005; }
    "(U|h|k|omega|UFinal|hFinal|kFinal|omegaFinal)" { solver PBiCGStab; preconditioner DILU; tolerance 1e-9; relTol 0.02; }
}
PIMPLE
{
    nOuterCorrectors 1;
    nCorrectors 2;
    nNonOrthogonalCorrectors 0;
    maxCo 0.45;
    maxDeltaT 0.000003;
    rDeltaTSmoothingCoeff 0.1;
    rDeltaTDampingCoeff 0.3;
    transonic yes;
    momentumPredictor yes;
    pMin 20000;
    pMax 400000;
}
""",
    )
    fields = {
        "p": (
            "1 -1 -2 0 0 0 0",
            "95000",
            "totalPressure; p0 uniform 101325; psi thermo:psi; gamma 1.4",
            f"fixedValue; value uniform {outlet}",
            "zeroGradient",
        ),
        "U": (
            "0 1 -1 0 0 0 0",
            "(155 0 0)",
            "pressureDirectedInletVelocity; inletDirection uniform (1 0 0)",
            "zeroGradient",
            "fixedValue; value uniform (0 0 0)",
        ),
        "T": (
            "0 0 0 1 0 0 0",
            "285",
            "totalTemperature; T0 uniform 288.15; gamma 1.4; psi thermo:psi",
            "zeroGradient",
            "zeroGradient",
        ),
        "k": ("0 2 -2 0 0 0 0", "4", "fixedValue", "zeroGradient", "kqRWallFunction"),
        "omega": ("0 0 -1 0 0 0 0", "900", "fixedValue", "zeroGradient", "omegaWallFunction"),
        "nut": ("0 2 -1 0 0 0 0", "1e-5", "calculated", "calculated", "nutkWallFunction"),
        "alphat": (
            "1 -1 -1 0 0 0 0",
            "1e-5",
            "calculated",
            "calculated",
            "compressible::alphatWallFunction",
        ),
    }
    for field, (dim, initial, inlet, exit_bc, wall) in fields.items():
        data = f"dimensions [{dim}];\ninternalField uniform {initial};\nboundaryField\n{{\n"
        for name, bc in zip(NAMES, [inlet, exit_bc, *([wall] * 4), "cyclic", "cyclic"]):
            if "value uniform" not in bc and bc not in ("zeroGradient", "cyclic"):
                bc += "; value uniform " + initial
            data += f"    {name} {{ type {bc}; }}\n"
        write(case / "0" / field, "volVectorField" if field == "U" else "volScalarField", data + "}")
    (case / "pilot.json").write_text(
        json.dumps(
            dict(
                rpm=RPM * fraction,
                omega=speed,
                iterations=iterations,
                outlet_Pa=outlet,
                inlet_Pt_Pa=101325,
                inlet_Tt_K=288.15,
            ),
            indent=2,
        )
    )


if __name__ == "__main__":
    folder = Path(sys.argv[2])
    if any((folder / name).exists() for name in ("system", "0", "constant")):
        raise SystemExit("Choose a new demonstration Case")
    with np.load(sys.argv[1]) as m:
        polymesh(m, folder / "constant/polyMesh")
    inputs(folder)
