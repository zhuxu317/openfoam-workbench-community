"""Bounded native table receipts. Only the job registry is authoritative."""
from __future__ import annotations

import hashlib
from pathlib import Path
from fastapi import HTTPException
from core.case_documents import document_path

MAX_BYTES = 64 * 1024 * 1024


def fingerprint(path: Path, limit=MAX_BYTES):
    before = path.stat()
    if not path.is_file() or before.st_size > limit:
        return None
    digest = hashlib.sha256()
    remaining = before.st_size
    with path.open('rb') as stream:
        while remaining:
            chunk = stream.read(min(remaining, 1024 * 1024))
            if not chunk:
                return None
            remaining -= len(chunk)
            digest.update(chunk)
    if signature(path.stat()) != signature(before):
        return None
    return {'size': before.st_size, 'sha256': digest.hexdigest()}


def signature(stat):
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_ctime_ns, stat.st_mtime_ns


def capture_tables(root: Path):
    # Missing, oversized, unreadable and late-created tables remain unverified.
    from core.post_processing import children
    pending = [('postProcessing', 0)]
    receipts = {}
    remaining = MAX_BYTES
    visited = 0
    while pending and visited < 1024:
        relative, depth = pending.pop(0)
        try:
            entries, _ = children(root, relative, 256)
        except (HTTPException, OSError):
            continue
        for path in entries:
            visited += 1
            if visited > 1024 or len(receipts) >= 150:
                return receipts
            name = path.relative_to(root).as_posix()
            try:
                path = document_path(root, name)
                if path.is_dir() and depth < 5:
                    pending.append((name, depth + 1))
                elif path.is_file() and path.suffix.lower() not in ('.vtk', '.vtp', '.vtu', '.vtm', '.stl', '.obj'):
                    receipt = fingerprint(path, remaining)
                    if receipt:
                        receipts[name] = receipt
                        remaining -= receipt['size']
            except (HTTPException, OSError):
                continue
    return receipts
