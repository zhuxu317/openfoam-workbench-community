#!/usr/bin/env python3
"""Index configured tutorials as data, without running any OpenFOAM programs."""

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from core.tutorial_evidence import build_index, configured_roots, publish_reference_cache


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="Optional machine-local index JSON, never a Case input")
    parser.add_argument("--root-id", action="append", help="Restrict to an ID printed by --list-roots")
    parser.add_argument("--list-roots", action="store_true")
    parser.add_argument("--publish-dir", type=Path, help="Publish bounded reference shards for PREPFOAM_TUTORIAL_EVIDENCE_DIR")
    args = parser.parse_args()
    roots = configured_roots()
    if args.list_roots:
        print(json.dumps([{"root_id": root.root_id, "path": str(root.path),
                           "distribution": root.distribution, "version": root.version} for root in roots], indent=2))
        return 0
    if args.root_id:
        unknown = set(args.root_id) - {root.root_id for root in roots}
        if unknown:
            parser.error(f"Unknown configured root IDs: {sorted(unknown)}")
        roots = [root for root in roots if root.root_id in args.root_id]
    previous = None
    if args.output and any(args.output.resolve().is_relative_to(root.path.resolve()) for root in roots):
        parser.error("Index output must not be inside a tutorial source root")
    if args.output and args.output.exists():
        if args.output.is_symlink():
            parser.error("Output may not be a symlink")
        previous = json.loads(args.output.read_text())
    result = build_index(roots, previous)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        descriptor, name = tempfile.mkstemp(prefix=".tutorial-index-", dir=args.output.parent)
        try:
            with os.fdopen(descriptor, "w") as stream:
                json.dump(result, stream, sort_keys=True, indent=2)
                stream.write("\n")
            os.replace(name, args.output)
        finally:
            Path(name).unlink(missing_ok=True)
    publication = publish_reference_cache(result, args.publish_dir) if args.publish_dir else None
    print(json.dumps({"tutorial_count": len(result["tutorials"]), "roots": result["roots"], "publication": publication,
                      "refresh": result["refresh"], "runtime_verification": "not_run"}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
