"""Read optional, complete traces from the fixed local teaching trial logs."""
from __future__ import annotations

import math
from pathlib import Path
import re

_SOURCES = {'rotor': 'postProcessing/velocity_samples/0/U', 'ventola': 'log.chtMultiRegionSimpleFoam'}
_VECTOR = r'\(\s*([^\s()]+)\s+([^\s()]+)\s+([^\s()]+)\s*\)'
_PAIR = re.compile(r'(\S+)\s+' + _VECTOR + r'\s+' + _VECTOR)


def _probes(text: str) -> list | None:
    positions, samples = [], []
    for line in map(str.strip, text.splitlines()):
        if line.startswith('# Probe '):
            positions.append(' '.join(line.split()))
        if not line or line.startswith('#'):
            continue
        row = _PAIR.fullmatch(line)
        if not row:
            return None
        values = tuple(map(float, row.groups()))
        if not all(map(math.isfinite, values)) or not math.isclose(values[0], (len(samples) + 1) * .002):
            return None
        samples.append([values[0], values[2], values[5]])
    if len(samples) == 25 and positions == ['# Probe 0 (0.03 0 0)', '# Probe 1 (0.042 0 0)']:
        return samples
    return None


def _aluminium(text: str) -> list | None:
    if not text.rstrip().endswith('\nEnd') or 'FOAM FATAL' in text:
        return None
    # The solver logs both regions. The independent function-object max(T)
    # at iteration 10 has different support and must never enter this trace.
    samples, step, solid = [], 0, False
    for line in map(str.strip, text.splitlines()):
        if line.startswith('Time = '):
            if step != len(samples) or line != f'Time = {step + 1}':
                return None
            step += 1
            solid = False
        elif line.startswith('Solving for '):
            solid = line == 'Solving for solid region aluminium'
        elif solid and line.startswith('Min/max T:'):
            lo, hi = map(float, line.split(':', 1)[1].split())
            if step != len(samples) + 1 or not (0 < lo <= hi < math.inf):
                return None
            samples.append([step, lo, hi])
    return samples if step == len(samples) == 10 else None


def series(directory: Path, kind: str) -> dict | None:
    source = _SOURCES.get(kind)
    if not source:
        return None
    path = directory
    try:
        for part in Path(source).parts:
            path = path / part
            if path.is_symlink():
                return None
        if not path.is_file() or path.stat().st_size > 256_000:
            return None
        text = path.read_text(encoding='utf-8')
        rows = _probes(text) if kind == 'rotor' else _aluminium(text)
    except (OSError, ValueError):
        return None
    return {'kind': kind, 'source': source, 'samples': rows} if rows else None
