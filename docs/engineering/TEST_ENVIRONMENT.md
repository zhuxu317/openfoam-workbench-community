# Python test environment

prepFoam separates the lightweight FastAPI process from geometry and rendering
tools. Install dependencies into the environment that owns each responsibility
instead of adding every scientific package to the backend runtime.

## Backend runtime

The `visioncfd` environment runs FastAPI. Install its production dependencies
from:

```bash
micromamba run -n visioncfd python -m pip install -r backend/requirements.txt
```

`numpy` and `psutil` are not direct FastAPI runtime imports and therefore do not
belong in `backend/requirements.txt`.

## Backend tests

The default unittest discovery includes numerical comparison and VTK pipeline
tests. These use NumPy and PyVista. Patch temperature reports also use Matplotlib. It also imports the
external-process resource monitor, which directly imports psutil. Install the
runtime and test layers together with:

```bash
micromamba run -n visioncfd python -m pip install -r backend/requirements-test.txt
```

Then run the complete default suite:

```bash
PYTHONDONTWRITEBYTECODE=1 micromamba run -n visioncfd \
  python -m unittest discover -s tests -p 'test_*.py' -v
```

Installed OpenFOAM and FM tutorial audits remain explicit integrations. Use a prepared,
trusted runtime only for integration checks. Layered writer tests copy three
small temporary dictionaries and make no claim about native execution.

## Visualization subprocesses

Geometry, VTK, and rendering scripts run under the separate `viz311` Python,
not the FastAPI interpreter. The currently validated core versions are NumPy
1.26, PyVista 0.48, Gmsh 4.15, and meshio 5.3. Install compatible ranges with:

```bash
export PREPFOAM_VIZ_PYTHON=/path/to/viz311/bin/python
"$PREPFOAM_VIZ_PYTHON" -m pip install -r tools/requirements-viz.txt
```

Benchmark process monitoring is optional tooling in this environment and uses
psutil when enabled:

```bash
"$PREPFOAM_VIZ_PYTHON" -m pip install 'psutil>=5.9,<8'
```

Do not install Gmsh, meshio, or the complete visualization stack into the
backend runtime merely to satisfy subprocess features.

## New-account alternative

Micromamba environment names are not required. From the repository root:

```bash
python3.11 -m venv .venv-test
.venv-test/bin/python -m pip install -r backend/requirements-test.txt
PYTHONDONTWRITEBYTECODE=1 .venv-test/bin/python -m unittest discover -s tests -p 'test_*.py' -v
```

## Offline versus reference-data tests

Default discovery does not require the unshipped `database/` FDS/seed inputs or
historical `benchmark_runs/` physics templates. Thirteen exact reference-data
assertions (two airflow, three FDS source, eight seed-import tests) are explicit
integrations, disabled unless opted in:

```bash
PREPFOAM_RUN_REFERENCE_DATA_TESTS=1 PYTHONDONTWRITEBYTECODE=1 \
  micromamba run -n visioncfd python -m unittest \
  tests.test_airflow tests.test_fds_sources tests.test_benchmark_seed_import -v
```

First provision the reviewed eight seed datasets and their referenced FDS inputs
under this checkout's `database/`. Opting in with missing/corrupt inputs fails;
tests do not silently downgrade to skips or download/guess scientific data.
This is separate from `PREPFOAM_RUN_INSTALLED_TUTORIAL_TESTS=1`.

Offline tests use independently written, inline synthetic FDS ramps, fan/screen
records, seed documents and temporary copy-contract inputs. Builder tests patch
both historical physics and installed chemistry template roots; their synthetic
text is not a runnable CFD case or evidence of physical model correctness.
Original corpus assertions remain intact behind the explicit opt-in.

The shared writer tests mock only the external dictionary validator/runtime;
they exercise real temporary file writes, lock/revision failures and UI/plugin
adapters. They do not execute OpenFOAM. For scope and current results see
[architecture cleanup](ARCHITECTURE_CLEANUP.md).
