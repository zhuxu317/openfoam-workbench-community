# OpenFOAM Workbench

Describe a study, adjust its geometry and review the inputs before running OpenFOAM.
Start with **Project → Start a plan**. Compare three recorded channel runs or
change the heat load on a Ventola heat sink. You can also adjust a NACA 0012
section or compare two Rotor 37 blade designs in the browser.
Codex and the VS Code integration are optional.

[Try the first example](TUTORIAL.md) · [中文入门](docs/START_ZH.md) · [What works](docs/SUPPORT.md) · [v0.12.8 · Release notes](docs/RELEASE_NOTES.md) · [Contributing](CONTRIBUTING.md)

## Try the preview in a minute

[Download all seven demos in one HTML file](https://github.com/zhuxu317/openfoam-workbench-community/releases/download/v0.12.8-preview/Workbench-Demos-0.12.8.html). Open it in your
browser, select **Channel flow** and move the inlet speed from 0.020 to
0.025 m/s. The calculated flow changes from 0.48 to 0.60 L/min.
The page works offline and leaves your files alone.

## From a plan to a case

1. Open **Channel flow** in the interactive plans. Try 0.60 L/min through a 40 × 10 mm section.
2. Review the plan and confirm a version. **Prepare Case** shows the settings and the equivalent 0.025 m/s inlet speed.
3. Create an independent copy, open it and accept the parameters into its draft.
   Review the file changes separately. Your original plan remains available.

[Walk through a study](docs/PROJECT_FIRST.md) · [Recorded trial data](frontend/src/lib/verified-trials.json) · [Optional teaching host](docs/engineering/PROJECT_TRIAL_HOST.md)

## Installation

[Download the 0.12.8 preview source](https://github.com/zhuxu317/openfoam-workbench-community/releases/download/v0.12.8-preview/openfoam-workbench-0.12.8-preview.zip) and extract it.
Open a terminal at the project root on macOS, Linux
or inside WSL. Use a fresh directory with a simple ASCII path without spaces.
Install Python 3.11 or 3.12 and Node.js 22 or newer with npm.

```sh
python3 scripts/quickstart.py --install
```

The first run downloads the web dependencies, builds the UI and prints a
verified local URL. Open that URL. Stop both services with Ctrl+C.
If a download fails, fix the connection and repeat the same command.
Next time run `python3 scripts/quickstart.py`. Keep the checkout and its
`data/` directory if you have saved cases.
[Manual setup and optional tools](docs/DEPLOYMENT_LINUX.md)

### Install with a coding assistant

Copy this prompt into a session with terminal access on the machine where Workbench will run.

```text
Please install OpenFOAM Workbench from tag v0.12.8-preview of
https://github.com/zhuxu317/openfoam-workbench-community.

Check the host OS and available tools, then follow docs/CODEX_DEPLOYMENT_PROMPT.md.
Start the web app, verify it in the browser, and give me the URL.
Preserve existing files and services. Ask me before installing system tools or OpenFOAM.
```

On first launch, select **Configure environment** to check the compute host and installed OpenFOAM tools. Choose **Browse only** to explore tutorials, geometry and mesh estimates without an installation. [Verify a preview installation](docs/engineering/PREVIEW_VERIFICATION.md)

## Open in Codex

[Download the optional plugin](https://github.com/zhuxu317/openfoam-workbench-community/releases/download/v0.12.8-preview/openfoam-workbench-plugin-0.12.8-preview.zip) and follow the [installation guide](docs/CODEX_PLUGIN_CLIENT_INSTALL.md). Then
send **`/openfoam`** to open Workbench in the right panel. If the composer
shows a menu, choose **OpenFOAM** and send. Add an exact case name to open
a paired project, for example `/openfoam channel_flow_study`.

## Seven interactive demos

Open **Templates → Interactive demos** in the web app, or open [frontend/public/demos.html](frontend/public/demos.html) from a local checkout. The gallery runs offline in English and Chinese. You can try it without installing OpenFOAM. A prompt copies text for a separate Codex session. Nothing in the gallery starts a desktop program, writes to a Case or submits a job.

| [Place sprinklers and point monitors](docs/showcase/carton-layout.png) | [Build a Rotor 37 passage with FreeCAD](scripts/rotor37/README.md#stop-after-cad-import) |
| --- | --- |
| ![Two views of four carton envelopes with editable XYZ marker coordinates](docs/showcase/carton-layout.png) | ![Seven reconstructed blade sections in the offline preview](docs/showcase/rotor37-sections.png) |
| Switch between front and plan views, select positions and export a layout for review with Codex. | Rotate the profiles here. In a separate local session Codex can run the FreeCAD macro, export STEP and verify the imported geometry. |

| Demo | What to try | Where to stop |
| --- | --- | --- |
| [FM carton fire](docs/showcase/README.md#carton-layout) | Add and move sprinklers and point monitors in metres. | Save the draft JSON. Historical FM inputs stay unchanged. |
| [Rotor 37](scripts/rotor37/README.md#stop-after-cad-import) | Follow the five FreeCAD features on a prepared Mac. | Verify STEP volume, faces and revision before meshing. |
| [Francis-99](docs/showcase/README.md#francis-99) | Import your own native turbine case. Inspect runner patches and interfaces. | Review mesh findings and restart fields before debugging a solve. |
| [Channel flow](docs/engineering/TUTORIAL_REVIEW_0122.md) | Change inlet speed and check flow conversion. | Try the short 576-cell starter with stock v2206. |
| [Fluid–solid thermal verification](docs/engineering/TUTORIAL_REVIEW_0122.md) | Compare a two-region v2306 run with the analytical heat flux. | Check both sides of the interface. |
| [Parameter study](docs/engineering/PARAMETER_STUDIES.md#channel-flow-acceptance) | Vary the minimum flow and rank three recorded points. | Reproduce the separate 60 s runs before drawing conclusions. |
| [Electronics cooling](examples/tutorial-projects/electronics-cooling-ventola/case/README.md) | Inspect a heat sink and the energy balance of a single-grid pilot. | Review the reconstruction assumptions before rerunning. |

For **Ansys Fluent Meshing**, open **Rotor 37 → Ansys Fluent Meshing** to see a separate channel example. Workbench can review exported legacy ASCII meshes. [External tool setup](docs/engineering/EXTERNAL_CAD_HOSTS.md) explains the host and licence requirements. Automatic Fluent launch remains unverified.

[Demo notes](docs/showcase/README.md) · [Documentation](docs/README.md) · [Release notes](docs/RELEASE_NOTES.md)

## License

Original Workbench code is available under the [MIT License](LICENSE),
including for commercial use. Read [third-party notices](THIRD_PARTY_NOTICES.md)
for separately licensed solver code, examples, data and assets.
