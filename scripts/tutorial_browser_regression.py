#!/usr/bin/env python3
"""Run the starter Tutorial browser matrix in a copied source and empty Case root."""

import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
from urllib.error import URLError
from urllib.request import build_opener, ProxyHandler


ROOT = Path(__file__).resolve().parents[1]


def snapshot_source(destination):
    for folder in ('backend', 'harness', 'examples', 'openfoam', 'scripts', 'frontend/src', 'frontend/public'):
        shutil.copytree(
            ROOT / folder, destination / folder,
            ignore=shutil.ignore_patterns('__pycache__', '.DS_Store', '.env', '.env.*'),
        )
    for name in ('release.json', 'frontend/index.html', 'frontend/package.json',
                 'frontend/vite.config.js', 'frontend/viteDemoAuth.js',
                 'frontend/postcss.config.js', 'frontend/tailwind.config.js'):
        shutil.copyfile(ROOT / name, destination / name)
    dependencies = ROOT / 'frontend/node_modules'
    if not (dependencies / '@playwright/test').is_dir():
        raise RuntimeError('Install the existing frontend dependencies with npm ci --prefix frontend.')
    (destination / 'frontend/node_modules').symlink_to(dependencies, target_is_directory=True)


def free_port():
    while True:
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            port = sock.getsockname()[1]
        if port not in {18120, 18121}:
            return port


def wait_for_backend(process, port, cases, version):
    client = build_opener(ProxyHandler({}))
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline and process.poll() is None:
        try:
            with client.open(f'http://127.0.0.1:{port}/health', timeout=1) as response:
                identity = json.load(response)['runtime']
            if identity['case_root'] != str(cases) or identity['server_version'] != version:
                raise RuntimeError('The loopback service does not own the new Tutorial fixture.')
            return identity
        except (URLError, TimeoutError):
            time.sleep(0.2)
    raise RuntimeError('The isolated backend did not become ready. See backend.log.')


def finish_report(run, returncode):
    path = run / 'report.json'
    report = json.loads(path.read_text()) if path.exists() else {
        'schema_version': 1, 'cases': [], 'fatal': 'Browser terminated before producing a report.',
    }
    database = run / 'jobs.sqlite3'
    if not database.is_file():
        raise RuntimeError('The isolated service produced no job registry.')
    with closing(sqlite3.connect(database)) as db:
        counts = {
            'jobs': db.execute('SELECT COUNT(*) FROM jobs').fetchone()[0],
            'native_executions': db.execute('SELECT COUNT(*) FROM native_executions').fetchone()[0],
        }
    report['execution_registry'] = counts
    path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + '\n')
    return returncode or int(any(counts.values()))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--parent', type=Path, help='Existing directory for the new run artifacts.')
    args = parser.parse_args()
    run = Path(tempfile.mkdtemp(prefix='ofw-tutorial-', dir=args.parent)).resolve()
    print(f'Tutorial regression artifacts: {run}', flush=True)
    source, cases = run / 'source', run / 'cases'
    cases.mkdir()
    (run / 'tutorial-sources').mkdir()
    snapshot_source(source)
    version = json.loads((source / 'release.json').read_text())['version']
    backend_port, frontend_port = free_port(), free_port()
    while frontend_port == backend_port:
        frontend_port = free_port()
    env = {key: value for key, value in os.environ.items()
           if key in {'PATH', 'LANG', 'HOME', 'LC_ALL', 'CHROME_PATH', 'PLAYWRIGHT_BROWSERS_PATH'}}
    env.update(
        PYTHONDONTWRITEBYTECODE='1',
        PREPFOAM_CASES_ROOT=str(cases),
        PREPFOAM_JOB_DB=str(run / 'jobs.sqlite3'),
        PREPFOAM_PLUGIN_DB=str(run / 'plugin.sqlite3'),
        PREPFOAM_INSTANCE_LOCK='1',
        PREPFOAM_BACKEND_PORT=str(backend_port),
        PREPFOAM_FRONTEND_PORT=str(frontend_port),
        PREPFOAM_FRONTEND_MODE='dev',
        PREPFOAM_BACKEND_URL=f'http://127.0.0.1:{backend_port}',
        PREPFOAM_OPENFOAM_ROOT=str(run / 'unavailable-openfoam'),
        PREPFOAM_OPENFOAM_CHT_ROOT=str(run / 'unavailable-cht'),
        PREPFOAM_FM_FIREFOAM_ROOT=str(run / 'unavailable-fm'),
        PREPFOAM_OPENFOAM_BASHRC=str(run / 'unavailable-openfoam/etc/bashrc'),
        PREPFOAM_TUTORIAL_ROOTS=str(run / 'tutorial-sources'),
        PREPFOAM_CASE_DESTINATION_ROOTS=str(cases),
    )
    with (run / 'backend.log').open('w') as log:
        backend = subprocess.Popen(
            [sys.executable, '-m', 'uvicorn', 'main:app', '--host', '127.0.0.1',
             '--port', str(backend_port)],
            cwd=source / 'backend', env=env, stdout=log, stderr=subprocess.STDOUT,
        )
        try:
            identity = wait_for_backend(backend, backend_port, cases, version)
            (run / 'identity.json').write_text(json.dumps(identity, indent=2) + '\n')
            with (run / 'browser.log').open('w') as browser_log:
                result = subprocess.run(
                    ['node', str(ROOT / 'frontend/tests/tutorial-browser-regression.mjs'),
                     str(run), str(frontend_port)],
                    cwd=run, env=env, stdout=browser_log, stderr=subprocess.STDOUT,
                )
        finally:
            backend.terminate()
            try:
                backend.wait(timeout=5)
            except subprocess.TimeoutExpired:
                backend.kill()
                backend.wait()
    status = finish_report(run, result.returncode)
    print(f'Regression exit {status}. See {run / "report.json"} and browser.log.')
    return status


if __name__ == '__main__':
    sys.exit(main())
