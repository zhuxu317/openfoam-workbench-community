#!/usr/bin/env python3
"""Install the web-only preview on request and supervise both loopback services."""
import argparse
from contextlib import ExitStack
import os
from pathlib import Path
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time

if __package__:
    from . import verify_preview, workbench
else:
    import verify_preview
    import workbench


ROOT = workbench.ROOT
FRONTEND = ROOT / "frontend"
PYTHON = ROOT / ".venv/bin/python"
CONFIG = workbench.DEFAULT_CONFIG


def prerequisites():
    if os.name != "posix":
        raise ValueError("Use a Linux shell in WSL, Linux or macOS for the local web app.")
    if sys.version_info < (3, 11):
        raise ValueError("Run this command with Python 3.11 or 3.12.")
    if not shutil.which("node") or not shutil.which("npm"):
        raise ValueError("Install Node.js 22 or newer including npm, then reopen your terminal.")
    if int(subprocess.check_output(["node", "-p", "process.versions.node.split('.')[0]"])) < 22:
        raise ValueError("Select Node.js 22 or newer and retry.")


def install():
    if CONFIG.is_symlink():
        raise ValueError("Use a fresh checkout or start your existing configuration without --install.")
    if CONFIG.exists():
        print("Keeping the configured installation.", flush=True)
        return
    workbench.normalized_path(str(PYTHON))
    venv = PYTHON.parent.parent
    marker = ROOT / ".workbench-web-installing"
    targets = (venv, FRONTEND / "node_modules", FRONTEND / "dist")
    for path in (marker, FRONTEND, *targets):
        if path.is_symlink():
            raise ValueError(f"Cannot install over a symlink: {path}")
    if marker.exists():
        if marker.read_text() != str(ROOT):
            raise ValueError("The interrupted setup belongs to another folder. Start from a fresh copy.")
    else:
        existing = [p.name for p in targets if p.exists()]
        if existing:
            raise ValueError(f"Found {', '.join(existing)}. Use a fresh folder or follow docs/DEPLOYMENT_LINUX.md.")
        with marker.open("x") as handle:
            handle.write(str(ROOT))
    print("[1/3] Installing the web API in .venv", flush=True)
    subprocess.run([sys.executable, "-m", "venv", str(venv)], check=True)
    subprocess.run([str(PYTHON), "-m", "pip", "install", "--disable-pip-version-check",
                    "-r", str(ROOT / "backend/requirements.txt")], check=True)
    print("[2/3] Building the workspace", flush=True)
    subprocess.run(["npm", "ci", "--no-audit", "--no-fund"], cwd=FRONTEND, check=True)
    subprocess.run(["npm", "run", "build"], cwd=FRONTEND, check=True)
    print("[3/3] Creating local settings", flush=True)
    subprocess.run([str(PYTHON), str(ROOT / "scripts/workbench.py"), "init",
                    "--backend-python", str(PYTHON)], check=True, stdout=subprocess.DEVNULL)
    marker.unlink()


def ports():
    with socket.socket() as web, socket.socket() as api:
        for sock, port in ((web, 5173), (api, 8000)):
            try:
                sock.bind(("127.0.0.1", port))
            except OSError:
                sock.bind(("127.0.0.1", 0))
        return web.getsockname()[1], api.getsockname()[1]


def stop(process):
    # npm launches Vite as a child. Terminate only our own process group.
    try:
        os.killpg(process.pid, signal.SIGTERM)
        try:
            process.wait(timeout=8)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait()
    except ProcessLookupError:
        process.wait()


def serve():
    if not CONFIG.is_file() or not (FRONTEND / "dist/.vite/manifest.json").is_file():
        raise ValueError("Run python3 scripts/quickstart.py --install in a fresh checkout first. "
                         "For an existing installation, see docs/DEPLOYMENT_LINUX.md.")
    python = workbench.load_config(CONFIG)["tools"]["backend_python"]
    if not python or not Path(python).is_file():
        raise ValueError("Check backend_python in .workbench-machine.json.")
    web, api = ports()
    env = dict(os.environ, PREPFOAM_FRONTEND_MODE="preview", PREPFOAM_FRONTEND_PORT=str(web),
               PREPFOAM_BACKEND_PORT=str(api), PREPFOAM_BACKEND_URL=f"http://127.0.0.1:{api}")
    print("Checking local services…", flush=True)
    with ExitStack() as stack:
        log = stack.enter_context(tempfile.NamedTemporaryFile(prefix="workbench-", suffix=".log", delete=False))
        tasks = []
        print(f"Service log: {log.name}", flush=True)
        for name, port in (("backend", api), ("web", web)):
            task = subprocess.Popen([python, str(ROOT / "scripts/workbench.py"), "run", name,
                                     "--port", str(port)], cwd=ROOT, env=env,
                                    start_new_session=True, stdout=log, stderr=subprocess.STDOUT)
            tasks.append(task)
            stack.callback(stop, task)
        ready = False
        deadline = time.monotonic() + 90
        while all(t.poll() is None for t in tasks):
            if not ready:
                try:
                    with socket.create_connection(("127.0.0.1", api), timeout=1):
                        report = verify_preview.verify(web, ROOT, backend_port=api)
                except (OSError, ValueError, KeyError) as error:
                    if time.monotonic() >= deadline:
                        raise ValueError(f"Could not verify startup: {error}. See {log.name}") from error
                else:
                    ready = True
                    print(f"Open Workbench: {report['origin']}/\nPress Ctrl+C here to stop both services.", flush=True)
            time.sleep(.5)
        raise ValueError(f"A service stopped. Check {log.name} for the cause.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--install", action="store_true", help="Install checkout-local web dependencies on first use")
    args = parser.parse_args()
    try:
        prerequisites()
        if args.install:
            install()
        signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
        serve()
    except KeyboardInterrupt:
        return 0
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        if isinstance(error, subprocess.CalledProcessError) and args.install:
            print("Check the error above. After fixing the issue, retry python3 scripts/quickstart.py --install in this folder.", file=sys.stderr)
        print(f"Workbench: {error}\nOffline demos: {(FRONTEND / 'public/demos.html').as_uri()}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
