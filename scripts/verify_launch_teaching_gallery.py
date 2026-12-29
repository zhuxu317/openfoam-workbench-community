"""Opt-in live check of all seven gallery clone inputs against a local dev server."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import urllib.parse
import urllib.request

from register_launch_teaching_cases import CASES, LESSONS


def call(base: str, path: str, payload: dict | None = None) -> dict:
    body = json.dumps(payload).encode() if payload is not None else None
    request = urllib.request.Request(base + path, body, headers={
        "X-Workbench-UI": "1", "Content-Type": "application/json",
    })
    with urllib.request.urlopen(request, timeout=90) as response:
        return json.load(response)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default="http://127.0.0.1:8017")
    args = parser.parse_args()
    for index, lesson in enumerate(LESSONS, start=1):
        source = CASES / lesson[0]
        query = urllib.parse.urlencode({"case_path": str(source)})
        before = call(args.base, f"/codex-bridge/binding?{query}")
        name = f"launchqa_{index}_{source.name[:39]}"
        payload = {"name": name, "preset": "clone-inputs", "include_mesh": True,
                   "source_case_id": before["case_id"], "source_revision": before["revision"],
                   "request_id": f"launch-qa-copy-{index}-20260930"}
        result = call(args.base, "/codex-bridge/cases", payload)
        if result.get("status") != "applied":
            raise RuntimeError(f"{source.name}: {result}")
        after = call(args.base, f"/codex-bridge/binding?{query}")
        target = Path(result["path"])
        if (before["revision"] != after["revision"] or before["case_id"] == result["case_id"]
                or result["copy_policy"]["results"] != "excluded"
                or result["copy_policy"]["runtime_validation"] != "not_inherited"
                or not (target / "system/controlDict").is_file()):
            raise AssertionError(f"Source/copy contract failed for {source.name}")
        license_file = source / "LICENSES/OpenFOAM-v2206-COPYING"
        if license_file.is_file() and (target / "LICENSES/OpenFOAM-v2206-COPYING").read_bytes() != license_file.read_bytes():
            raise AssertionError(f"Copied tutorial license differs: {source.name}")
        print(json.dumps({"source": source.name, "source_case_id": before["case_id"],
                          "source_revision": before["revision"], "copy_case_id": result["case_id"],
                          "copy_path": str(target), "copy_revision": result["revision"],
                          "has_results": call(args.base, f"/codex-bridge/binding?{urllib.parse.urlencode({'case_path': str(target)})}").get("has_results")},
                         sort_keys=True))


if __name__ == "__main__":
    main()
