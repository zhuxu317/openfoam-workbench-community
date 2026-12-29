#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from core.actions import action_catalog_document  # noqa: E402


OUTPUT = ROOT / "frontend/src/generated/actionCatalog.json"


def rendered_catalog() -> str:
    return json.dumps(
        action_catalog_document(),
        ensure_ascii=False,
        indent=2,
        sort_keys=True,
    ) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="Export frontend Action Catalog metadata")
    parser.add_argument(
        "--check",
        action="store_true",
        help="fail if the tracked generated catalog is stale; never write",
    )
    args = parser.parse_args()
    expected = rendered_catalog()
    if args.check:
        actual = OUTPUT.read_text() if OUTPUT.is_file() else None
        if actual != expected:
            print(
                "frontend/src/generated/actionCatalog.json is stale; "
                "run python scripts/export_action_catalog.py",
                file=sys.stderr,
            )
            return 1
        return 0
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(expected)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
