# Workbench YACV build

Workbench vendors YACV 0.12.1 at commit
`5d2c0cd5fec8c94f0f5c245bfe18863cde4746c6`. The runtime is built from
upstream source plus `workbench.patch`; do not edit the generated chunks.

Download these pinned inputs outside the repository:

| Input | URL | SHA-256 |
| --- | --- | --- |
| YACV source ZIP | https://codeload.github.com/yeicor-3d/yet-another-cad-viewer/zip/5d2c0cd5fec8c94f0f5c245bfe18863cde4746c6 | `6a9daf96a4b47857f3370947f4d12c127889ffb0262dc37ed7d684df50e8005f` |
| Gizmo source archive | https://codeload.github.com/jrj2211/three-orientation-gizmo/tar.gz/000281f0559c316f72cdd23a1885d63ae6901095 | `477fa37684a1225c8ee69f747ee0b9e016fdac2b1bfaaf3deb3804b3cb960363` |

The pinned gizmo source has identical file contents to the archive selected by the
upstream lockfile. Only its archive root prefix differs. The patch replaces that
moving GitHub archive URL with the checked local archive; other dependency
versions remain frozen. The source ZIP checksum is the qualified v0.12.1 archive;
GitHub may use a different archive root for commit URLs. Obtain the original via
`https://codeload.github.com/yeicor-3d/yet-another-cad-viewer/zip/refs/tags/v0.12.1`
if its checksum differs. The builder checks both checksum and ZIP commit comment.

Run in a separate fresh directory with Python, Git, Node and npm available:

```sh
python tools/yacv/build.py prepare --workdir /tmp/yacv-build \
  --source-archive /tmp/yacv-v0.12.1.zip --gizmo-archive /tmp/gizmo-pinned.tar.gz
python tools/yacv/build.py build --workdir /tmp/yacv-build
python tools/yacv/build.py export --workdir /tmp/yacv-build --output /tmp/yacv-export
```

The qualified build used Node 24.22.0 and Yarn 1.22.22 through npm exec. It runs
the upstream license generator, type check and Vite build, with no source maps.
`YACV_SMALL_BUILD` removes the browser Python Sandbox and its Monaco/Pyodide
imports. Modeling remains in the separately configured server build123d worker.
The shipped viewer is about 2.56 MB uncompressed, previously about 5.5 MiB.
This measures viewer assets only, not the complete Workbench or CAD environment.

Canonical GLB coordinates remain metres. The patch adds validated `lengthUnit`
and `lengthScale` settings for the native dimension labels. Workbench supplies
`m/1`, `cm/100` or `mm/1000`, and disables the standalone Sandbox entry. The
upstream default stays `mm/1` for its normal use. Small engineering dimensions
are formatted with significant digits instead of being hidden by a fixed
0.05-unit threshold. Six native browser scenarios qualify CAD display, face
selection, real screenshots/Konva, stale selection rejection, shared Workbench
identity, and metre/centimetre/millimetre dimensions including a 0.02 m body.

Export copies the owned public-API `workbench-bridge.js`, upstream license and
generated third-party licenses. `build.json` records source, patch, prepared
source and final artifact hashes. Validate it before replacing the vendored
directory. Updating the bridge also requires a fresh export/manifest. Keep
temporary source, build dependencies and backups outside the repository. Never
install viewer build dependencies into the application's shared node_modules.

The Workbench patch also preserves parent transforms when YACV creates back-face
meshes and computes camera/measurement bounds using glTF column-major matrices
and all eight box corners. A centered rounded 60x20x5mm plate checks these bounds;
this avoids ghost back faces and inflated measurements for located CAD faces.
