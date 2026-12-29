import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
from urllib.error import URLError
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('workbench_setup', ROOT / 'scripts/workbench.py')
setup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(setup)
sys.path.insert(0, str(ROOT / 'scripts'))
service_spec = importlib.util.spec_from_file_location('workbench_service', ROOT / 'scripts/install_workbench_user_service.py')
service_setup = importlib.util.module_from_spec(service_spec)
service_spec.loader.exec_module(service_setup)


class WorkbenchSetupTests(unittest.TestCase):
    def test_systemd_units_bind_localhost_and_do_not_embed_secrets(self):
        files = service_setup.units('/tmp/venv/bin/python', '/usr/bin/npm', 8017, 5177)
        self.assertEqual(2, len(files))
        self.assertIn('127.0.0.1', files['openfoam-workbench-web.service'])
        self.assertIn('run backend --port 8017', files['openfoam-workbench-api.service'])
        self.assertIn('run web --port 5177', files['openfoam-workbench-web.service'])
        self.assertNotIn('0.0.0.0', ''.join(files.values()))
        with self.assertRaises(ValueError):
            service_setup.units('/tmp/python', '/usr/bin/npm', 8000, 8000)

    def config(self):
        return {'schema_version': setup.CONFIG_SCHEMA, 'tools': {key: None for key in setup.TOOLS}}

    def test_v1_config_migrates_without_assuming_a_cad_environment(self):
        legacy = {'schema_version': 1, 'tools': {key: None for key in setup.TOOLS if key != 'build123d_python'}}
        migrated = setup.validate_config(legacy)
        self.assertEqual(migrated['schema_version'], 2)
        self.assertIsNone(migrated['tools']['build123d_python'])
        self.assertNotIn('build123d_python', legacy['tools'])

    def test_geometry_meshing_environment_is_explicit_and_separate_from_solver_root(self):
        with patch.dict(os.environ, {'PREPFOAM_GEOMETRY_MESH_BASHRC': '/opt/stock2306/etc/bashrc'}):
            env = setup.environment(self.config())
        self.assertEqual(env['PREPFOAM_GEOMETRY_MESH_BASHRC'], '/opt/stock2306/etc/bashrc')
        self.assertIn('.workbench-unconfigured', env['PREPFOAM_OPENFOAM_ROOT'])

    def test_init_never_overwrites_config_or_env(self):
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory) / 'machine.json'
            secret = Path(directory) / '.env'
            secret.write_text('sentinel')
            with patch.object(sys, 'argv', ['workbench', '--config', str(config), 'init']), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(setup.main(), 0)
                before = config.read_bytes()
                with contextlib.redirect_stderr(io.StringIO()):
                    self.assertEqual(setup.main(), 2)
            self.assertEqual(before, config.read_bytes())
            self.assertEqual(secret.read_text(), 'sentinel')

    def test_invalid_paths_and_unknown_fields_rejected(self):
        for value in ['/tmp/a b', '/tmp/x;touch-bad', '/tmp/$(bad)', '/tmp/a\nb', '', 3]:
            with self.assertRaises(ValueError):
                setup.normalized_path(value)
        data = self.config()
        data['tools']['arbitrary_python'] = 'bad'
        with self.assertRaises(ValueError):
            setup.validate_config(data)

    def test_unconfigured_tools_do_not_inherit_workstation_paths(self):
        env = setup.environment(self.config())
        self.assertIn('.workbench-unconfigured', env['PREPFOAM_OPENFOAM_ROOT'])
        self.assertIn('.workbench-unconfigured', env['PREPFOAM_VIZ_PYTHON'])
        self.assertIn('.workbench-unconfigured', env['PREPFOAM_BUILD123D_PYTHON'])

    def test_doctor_without_probe_does_not_execute_any_tools(self):
        with patch.object(setup, 'checked_command') as command:
            report = setup.doctor(self.config())
        command.assert_not_called()
        self.assertFalse(report['dependency_readiness']['stock_mesh_dependencies'])
        self.assertFalse(report['dependency_readiness']['openscad_geometry_dependencies'])
        self.assertIn('backend_python', report['errors'])

    def test_probe_failure_is_not_reported_as_readiness(self):
        data = self.config()
        data['tools']['backend_python'] = sys.executable
        with patch.object(setup, 'checked_command', return_value={'ok': False, 'returncode': 1}):
            report = setup.doctor(data, probe=True)
        self.assertIn('backend_python', report['errors'])
        self.assertFalse(report['dependency_readiness']['web_dependencies'])

    def test_relocated_paths_reach_profiles_and_http_adapters(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            data = self.config()
            data['tools'].update(openfoam_root=str(root / 'stock'), fm_firefoam_root=str(root / 'fm'),
                                 viz_python=str(root / 'viz/bin/python'), openscad=str(root / 'bin/openscad'))
            env = setup.environment(data)
            env.update(PYTHONPATH=str(ROOT / 'backend'), PYTHONDONTWRITEBYTECODE='1',
                       PREPFOAM_CASES_ROOT=str(root / 'cases'), PREPFOAM_JOB_DB=str(root / 'jobs.sqlite'))
            command = '''
import json
from core import solvers
from core.blockmesh_import import PITZDAILY_SOURCE
from api import openscad, geometry, results, blockmesh, case, monitor, vision, solver, materials
print(json.dumps(dict(stock=solvers.V2206_BASHRC, fm=solvers.FM_V2306_BASHRC,
 pitz=str(PITZDAILY_SOURCE), viz=[str(x) for x in (openscad.VIZ_PYTHON,geometry.GMSH_PYTHON,
 results.VIZ_PYTHON,blockmesh.VIZ_PYTHON,case.VIZ_PYTHON,monitor.VIZ_PYTHON,vision.GMSH_PYTHON)],
 scad=str(openscad.OPENSCAD_BIN), tutorial=str(solver.DEFAULT_TUTORIAL), material=str(materials.INERT_SOLID_TUTORIAL))))
'''
            result = subprocess.run([sys.executable, '-c', command], env=env, capture_output=True, text=True, timeout=60)
            self.assertEqual(result.returncode, 0, result.stderr)
            observed = json.loads(result.stdout.splitlines()[-1])
            self.assertEqual(observed['stock'], str(root / 'stock/etc/bashrc'))
            self.assertEqual(observed['fm'], str(root / 'fm/OpenFOAM-v2306/etc/bashrc'))
            self.assertTrue(all(value == str(root / 'viz/bin/python') for value in observed['viz']))
            self.assertEqual(observed['scad'], str(root / 'bin/openscad'))
            for key in ('pitz', 'tutorial', 'material'):
                self.assertTrue(observed[key].startswith(str(root / 'stock/tutorials/')))

    def test_launcher_serves_health_with_isolated_case_storage(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            data = self.config()
            data['tools']['backend_python'] = sys.executable
            config = root / 'machine.json'
            config.write_text(json.dumps(data))
            with socket.socket() as sock:
                sock.bind(('127.0.0.1', 0))
                port = sock.getsockname()[1]
            env = os.environ.copy()
            env.update(PYTHONDONTWRITEBYTECODE='1', PREPFOAM_CASES_ROOT=str(root / 'cases'),
                       PREPFOAM_JOB_DB=str(root / 'jobs.sqlite'))
            process = subprocess.Popen(
                [sys.executable, str(ROOT / 'scripts/workbench.py'), '--config', str(config),
                 'run', 'backend', '--port', str(port)],
                env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            try:
                for _ in range(100):
                    if process.poll() is not None:
                        self.fail(process.communicate()[0])
                    try:
                        with urlopen(f'http://127.0.0.1:{port}/health', timeout=1) as response:
                            self.assertIn('alive', json.load(response)['status'])
                            break
                    except (URLError, TimeoutError):
                        time.sleep(0.1)
                else:
                    self.fail('Isolated backend did not become healthy')
            finally:
                # Only terminate this test-owned launcher, never an existing server.
                process.terminate()
                try:
                    process.communicate(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.communicate()


if __name__ == '__main__':
    unittest.main()
