# Rotor 37 single-passage demonstration

This local development demo combines a FreeCAD document, Workbench CAD revision, Gmsh volume mesh, OpenFOAM v2606 run and a read-only evidence viewer. It does not enable a managed Rotor 37 solver in the distributed plugin. It never contacts a remote profile.

## Stop after CAD import

The browser gallery rotates seven reconstructed sections offline. To see the
actual handoff use a local Codex terminal in this checkout, on a Mac with
FreeCAD in Applications and the Python environment described below. Ask Codex
to check the paths and use a **new** directory outside your existing Cases.
This mode needs no OpenFOAM installation. The viewer needs the frontend build.

```sh
RUN="$(mktemp -d)/passage"
python -B scripts/rotor37/pilot.py "$RUN" --visible --guided --cad-only
python -B scripts/rotor37/serve.py "$RUN" --port 18338
```

In FreeCAD follow Sections, Loft, Passage, Blade and Fluid. Confirm export
in the macro, then type `next` in the terminal to import. Inspect
`cad/Fluid.step`, `exchange.json` and the [imported faces](http://127.0.0.1:18338/rotor37/#import).
An `imported` status follows comparison of the STEP digest, solid volume and
face count. The reconstructed example has nine faces. The eight mesh patches
belong to a later meshing step. Stop the local viewer with Ctrl+C.
Only start the viewer after a successful import and on a free port.
The visible review sequence still needs foreground acceptance on the target Mac.

## Present an existing run

On the Mac that prepared the evidence, ask Codex to “演示 Rotor 37，先在 FreeCAD 逐步建模，再打开已有试算”. For a prepared directory, use the same Python environment that produced it.

```sh
python scripts/rotor37/show.py "$RUN"
```

This opens a new FreeCAD document, reconstructs the five features, checks the fluid volume and opens the archived CAD handoff at [the local viewer](http://127.0.0.1:18337/rotor37/#import). The existing STEP and trial fields remain unchanged. Use `--browser-only` to skip FreeCAD or `--check` to start or verify the server without opening any windows. The viewer verifies the run identity before reuse. The FreeCAD macro is native application scripting and uses no mouse input.

The viewer exposes [mesh evidence](http://127.0.0.1:18337/rotor37/#mesh), [iteration history](http://127.0.0.1:18337/rotor37/#solve) and [the cylindrical section](http://127.0.0.1:18337/rotor37/#results). For the three-dimensional field, open [Workbench Results](http://127.0.0.1:18337/rotor37/workspace?view=Results) and choose `MaRel`. Workbench displays the local iteration number as a time label. The generic native-input and CAD preparation indicators are independent of this external run. Use the attached logs for the actual checks. This preview instance blocks case edits and execution. Keep it on loopback.

## Create an independent run

Tested on Apple Silicon with FreeCAD 1.1.3 in Applications, Python 3.12, Node with the repository lockfile, and [OpenCFD v2606 for macOS](https://github.com/gerlero/openfoam-app/releases/tag/v2.3.0). Use a new environment and checkout. The Workbench frontend must be built. All output goes into a new directory chosen by the operator.

```sh
python -m pip install -r backend/requirements-ci.txt numpy==1.26.4 scipy==1.17.1 gmsh==4.15.0 pyvista==0.48.0 vtk==9.6.2 trimesh meshio
npm ci --prefix frontend
npm run build --prefix frontend
```

In a Bash session with the Python environment active, set `FOAM_BASHRC` to the verified installation's `etc/bashrc`. Source it only in the simulation shell. Do not mix OpenFOAM's private macOS C++ libraries into the viewer.

```sh
source "$FOAM_BASHRC"
python -B scripts/rotor37/pilot.py "$RUN" --visible --solve --iterations 1500
```

Omit `--visible` for the headless FreeCAD interpreter. Omit `--solve` for mesh and check only. The visible option starts a separate FreeCAD process and waits for that document's export. A failed import, unmatched face, invalid cell, periodic mismatch, failed check or incomplete run prevents the next stage. A short 10-step run tests the pipeline. Reuse of an existing output directory is rejected.

### Review a new run one step at a time

When the user is ready, run the following in an interactive terminal with
an unused output directory and the same v2606 environment.

```sh
python -B scripts/rotor37/pilot.py "$RUN" --visible --guided
```

The macro asks before leaving each of five features, including the final
STEP export. No is the default. In the launching terminal enter `next`
to approve the indicated handoff or `stop` to end the trial and keep its
files. Input ending also stops. The handoffs are import, generate and check
the mesh, and, only with a separately requested `--solve`, start the solver.
Changing reviewed inputs during a prompt stops the run. The mesh must have
inlet triangles on X = −30 mm pointing toward −X and outlet triangles on
X = 85 mm pointing toward +X. These checks precede the native mesh checks.

The read-only viewer shows the individual imported CAD faces before a mesh
exists. Patch colors wait for the mapping. Follow progress tracks the latest
available stage. Interacting with the page suspends that tracking. This
does not interrupt running processes. The viewer cannot confirm prompts,
run jobs or receive general Workbench control commands. The separate
[Follow Codex workflow](../../plugins/openfoam-workbench/skills/workbench/references/workbench-workflows.md#supervised-display)
requires a normal, authorized Workbench workspace. A replay of an existing
run cannot gain these execution checkpoints.

### View a run

From a second shell with the Python environment active, launch the viewer once `status.json` exists. Use a free port when verifying another run. The page polls progress and the monitoring tab reads completed iterations only.

```sh
python -B scripts/rotor37/serve.py "$RUN" --port 18338
```

Open [the second viewer](http://127.0.0.1:18338/rotor37/). Never expose this developer service as a public deployment. The CAD import uses the Workbench FreeCAD router in-process. The original STEP stays in the case revision. The nine face IDs map to eight named boundaries by surface area and centroid. The mesh script uses that imported STEP directly. The scripts run checkMesh and the solver as local subprocesses. Native VTK export uses the last iteration.

## Geometry and operating point

* [NASA TP-1337, Reid and Moore, 1978](https://ntrs.nasa.gov/citations/19780025165), figure 1 and Appendix C, printed pages 44–47. NASA lists the report as public use permitted. The digitized subset in `profiles.py` is a reconstruction of seven radial sections. The report's L, HP, HS and stacking coordinates in inches are converted with 25.4 mm/in. The pressure and suction curves share an approximate leading and trailing point. End caps, blend radii and annulus interpolation are approximate. This is not an official manufactured or running-surface CAD file.
* Air travels along +X. Cylindrical coordinates use Y = r cos θ and Z = r sin θ. The blade turns toward decreasing θ downstream, with a right-handed +X shaft. One of 36 passages spans 10°. The axial extent −30 to 85 mm, the swept periodic cuts and the outlet static pressure of 120 kPa are demonstration choices. [Design speed and tip clearance](https://onlinelibrary.wiley.com/doi/10.1155/2021/6611300) are 17,188.7 rpm and 0.356 mm. The radial clearance is applied to the interpolated casing. Nearest mesh node spacing also depends on casing slope and triangulation.
* [Inlet reference conditions](https://onlinelibrary.wiley.com/doi/full/10.1155/2023/1477251) are 101325 Pa total pressure and 288.15 K total temperature, axial inflow. The initial speed of 155 m/s and turbulence initialization are pilot choices. All cells participate in one MRF zone. The hub, tip and blade rotate, the casing is stationary. Pitch boundaries are conformal rotational cyclic pairs.
* The pilot uses a perfect gas, constant heat capacity and viscosity, k–ω SST wall functions and local Euler stepping in rhoPimpleFoam. The turbulence treatment and first-order scheme are for a screening calculation. No prism layer, wall-resolution study, mesh refinement study, matched experimental station comparison or validation of shock position has been performed.
* Each completed write provides one-passage net mass flow from signed face fluxes. Reverse flow is recorded separately. The monitor computes absolute stagnation pressure at each boundary face using p(1 + 0.2 M²)^3.5 and forward mass-flux weighting. The ratio is outlet over inlet. The mismatch is |ṁin − ṁout| / |ṁin|. The log plot takes the first initial linear residual per variable per iteration. Temperature and pressure limit events are counted. A normal exit does not establish convergence.
* The 218 mm cylindrical cut uses the linearly interpolated nodal radius and cell-centred |U − Ω × r| / √(γRT), with γ = 1.4. The three-dimensional VTK export includes MaRel, U, p and T. Boundary values there use face velocities and temperatures. The cut and surface extrema can differ.

## Verify

```sh
ROTOR37_RUN="$RUN" python -B scripts/rotor37/test_demo.py
node scripts/rotor37/review.cjs 18337 "$SCREENSHOTS"
```

The browser check needs Playwright Chromium, a completed pilot and an empty screenshot destination. It changes only browser selection. The Python checks cover source hashes, mesh volume, periodic matching, actual wall motion, flux weighting, residual extraction and the section. Run the Python tests without ROTOR37_RUN for helper tests only.
