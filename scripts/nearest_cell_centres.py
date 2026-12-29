#!/usr/bin/env python3

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

import numpy as np
from scipy.spatial import cKDTree


def read_internal_vectors(path: Path) -> np.ndarray:
    text = path.read_text(errors="strict")
    match = re.search(
        r"internalField\s+nonuniform\s+List<vector>\s+(\d+)\s*\((.*?)\)\s*;",
        text,
        re.DOTALL,
    )
    if not match:
        raise ValueError(f"cannot parse ASCII internal vector field: {path}")
    expected = int(match.group(1))
    values = np.fromstring(match.group(2).replace("(", " ").replace(")", " "), sep=" ")
    if values.size != expected * 3:
        raise ValueError(
            f"cell-centre field declares {expected} vectors but contains {values.size // 3}"
        )
    return values.reshape((-1, 3))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--centres", type=Path, required=True)
    parser.add_argument("--request", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    points = np.asarray(json.loads(args.request.read_text())["points"], dtype=float)
    if points.ndim != 2 or points.shape[1] != 3:
        raise ValueError("request points must be an N x 3 array")
    centres = read_internal_vectors(args.centres)
    distances, indices = cKDTree(centres).query(points, k=1, workers=1)
    payload = {
        "cell_count": int(centres.shape[0]),
        "nearest": [
            {
                "cell_index": int(index),
                "position": [float(value) for value in centres[index]],
                "distance": float(distance),
            }
            for index, distance in zip(indices, distances)
        ],
    }
    args.output.write_text(json.dumps(payload, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
