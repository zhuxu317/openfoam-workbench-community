"""Reopen a completed local demo without writing any native inputs or starting a solver."""

import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from urllib.request import build_opener, ProxyHandler
from urllib.error import URLError

from pilot import HERE, visible_cad


def start(root, port):
    expected = json.loads((root / "exchange.json").read_text())
    url = f"http://127.0.0.1:{port}/rotor37/"
    opener = build_opener(ProxyHandler({}))

    def same_demo():
        try:
            with opener.open(url + "data", timeout=3) as response:
                data = json.load(response)
        except URLError as error:
            if isinstance(error.reason, ConnectionRefusedError):
                return False
            raise
        if data.get("exchange") != expected or data["status"]["stage"] != "complete":
            raise ValueError("This port is occupied by a different run")
        return True

    if same_demo():
        return url
    with (root.parent / f"preview{port}.log").open("a") as out:
        proc = subprocess.Popen(
            [sys.executable, "-B", HERE / "serve.py", root, "--port", str(port)],
            stdin=subprocess.DEVNULL,
            stdout=out,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        for _ in range(60):
            time.sleep(0.5)
            if proc.poll() is not None:
                break
            if same_demo():
                return url
    raise RuntimeError(f"See preview{port}.log")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("directory", type=Path)
    p.add_argument("--port", type=int, default=18337)
    p.add_argument(
        "--check", action="store_true", help="Ensure the server is up without opening windows"
    )
    p.add_argument("--browser-only", action="store_true")
    args = p.parse_args()
    root = args.directory.resolve()
    url = start(root, args.port)
    print(url, flush=True)
    if not args.check:
        if not args.browser_only:
            print("正在新建 FreeCAD 文档。完成五步演示后将打开已保存的试算。", flush=True)
            with tempfile.TemporaryDirectory(prefix="rotor37-replay-") as tmp:
                visible_cad(Path(tmp), replay=True)
                volume = float((Path(tmp) / "ready").read_text())
                previous = json.loads((root / "cad/cad.json").read_text())["fluid_mm3"]
                if abs(volume / previous - 1) > 1e-5:
                    raise ValueError("Unexpected replay volume. Review the new document.")
        subprocess.run(["open", url + ("#import" if not args.browser_only else "")], check=True)
