# Vendored binaries

These are downloaded on demand and gitignored — keeps the repo small.

## OpenSCAD (used by the AI Freeform template)

Backend module `backend/api/openscad.py` shells out to OpenSCAD to
compile LLM-generated SCAD into STL. We pin the **2021.01 stable
AppImage** on the original workstation. New hosts may need FUSE, extraction,
or a distribution-provided executable and a headless display wrapper.

```bash
cd tools/
curl -L -o OpenSCAD-2021.01-x86_64.AppImage \
  https://files.openscad.org/OpenSCAD-2021.01-x86_64.AppImage
printf '%s  %s\n' f758528f2cd213f773c7a105fb63bf3b45bf754b0f586fbb7c9cd653ffcd0882 OpenSCAD-2021.01-x86_64.AppImage | sha256sum -c -
chmod +x OpenSCAD-2021.01-x86_64.AppImage
./OpenSCAD-2021.01-x86_64.AppImage --version    # should print "OpenSCAD version 2021.01"
```

Before redistributing tool binaries, review their release-specific licenses,
bundled dependencies and notices. Executing a separate process does not remove
distribution obligations. The installer is not part of web-only quick start.

Set `tools.openscad` in `.workbench-machine.json` and use the Workbench launcher;
direct launches can set `PREPFOAM_OPENSCAD_CMD`. Do not edit source for local paths.
After moving or removing an old checkout, recheck this path with
`python3 scripts/workbench.py doctor`; the AppImage is gitignored and is not
carried to a new checkout automatically.
See [Linux deployment](../docs/DEPLOYMENT_LINUX.md). The visualization Python
environment has separate dependencies in `tools/requirements-viz.txt`.

## FreeCAD 1.1.3 (experimental CAD import)

FreeCAD runs as a separate headless geometry process. It is not installed into
the lightweight backend Python environment and does not replace OpenSCAD.

```bash
tools/install_freecad_runtime.sh
export PREPFOAM_FREECAD_CMD="$PWD/tools/freecad-1.1.3/usr/bin/freecadcmd"
```

The installer verifies the official release SHA-256 before extracting the
AppImage. The archive and extracted runtime are gitignored. On a workstation
where `viz311` is the heavy geometry environment, an optional convenience link
can expose the same pinned command without installing or resolving packages:

```bash
ln -s "$PWD/tools/freecad-1.1.3/usr/bin/freecadcmd" \
  "$CONDA_PREFIX/bin/FreeCADCmd"
```

The Workbench executes this command as a subprocess. Do not install FreeCAD's
Python packages into the lightweight backend environment or mix its solver
dependencies into an established gmsh/VTK environment. Supported imports are
FCStd, STEP, IGES and BREP files containing closed solids; derived geometry is
converted from FreeCAD's internal millimetres to OpenFOAM metres.

FreeCAD source and binaries remain LGPL-2.0-or-later. Generated user geometry
and exported STL files are not relicensed by this integration.
