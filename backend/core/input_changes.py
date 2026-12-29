"""Observe the same saved Case revisions from the browser and Codex."""
from __future__ import annotations

from contextlib import contextmanager
from difflib import unified_diff
import hashlib
import logging
from pathlib import Path
import re
import sqlite3
import time

from fastapi import HTTPException

from core import case_access, plugin_workspace as store
from core.case_documents import document_path

RECORD = 'case_input_changes'
HISTORY_LIMIT = 6
FILE_LIMIT = 60
TEXT_LIMIT = 24_000
CASE_TEXT_LIMIT = 128_000
DIFF_LIMIT = 7_000
log = logging.getLogger(__name__)


def _text(case: Path, name: str, digest: str, limit: int) -> str | None:
    from core.case_configuration import editable

    if not editable(name) or name == 'freeform.scad':
        return None
    try:
        path = document_path(case, name)
        with path.open('rb') as handle:
            raw = handle.read(limit + 1)
    except (OSError, HTTPException):
        return None
    if len(raw) > limit or b'\0' in raw or raw.count(b'\n') > 1500 or hashlib.sha256(raw).hexdigest() != digest:
        return None
    # Text history is for native dictionaries. Other Case files retain hashes only.
    if not re.search(rb'\bFoamFile\s*\{', raw[:4096]) or re.search(rb'\bformat\s+binary\s*;', raw[:4096]):
        return None
    try:
        return raw.decode('utf-8')
    except UnicodeDecodeError:
        return None


def _snapshot(case, hashes, previous):
    texts = {}
    budget = CASE_TEXT_LIMIT
    for name, digest in sorted(hashes.items(), key=lambda item: (
            not item[0].startswith('system/'), not item[0].startswith(('0/', '0.orig/')), item[0])):
        if budget <= 0:
            break
        if digest == previous.get('hashes', {}).get(name) and name in previous.get('texts', {}):
            value = previous['texts'][name]
        else:
            value = _text(case, name, digest, min(TEXT_LIMIT, budget))
        if value is None or len(value.encode()) > budget:
            continue
        texts[name] = value
        budget -= len(value.encode())
    return texts


def _file_rows(before, hashes, texts, origin, paths):
    old = before['hashes']
    changed = sorted(name for name in old.keys() | hashes.keys() if old.get(name) != hashes.get(name))
    names = sorted({name.removesuffix('@stat') for name in changed}, key=lambda name: (name.startswith('.'), name))
    files = []
    for name in names[:FILE_LIMIT]:
        previous = old.get(name, old.get(name + '@stat'))
        current = hashes.get(name, hashes.get(name + '@stat'))
        old_text, new_text = before['texts'].get(name), texts.get(name)
        file_origin = origin if paths is None or name in paths else ('metadata' if name.startswith('.') else 'external')
        diff = None
        if (old_text is not None or previous is None) and (new_text is not None or current is None):
            if old_text is not None or new_text is not None:
                diff = ''.join(unified_diff((old_text or '').splitlines(keepends=True),
                                            (new_text or '').splitlines(keepends=True),
                                            fromfile='a/' + name, tofile='b/' + name))
        files.append({'path': name, 'status': 'added' if previous is None else 'removed' if current is None else 'modified',
                      'origin': file_origin,
                      'before_hash': previous, 'after_hash': current,
                      'diff': diff[:DIFF_LIMIT] if diff else None, 'truncated': bool(diff and len(diff) > DIFF_LIMIT)})
    return files, len(names) - len(files)


def observe_inputs(case: Path, *, origin='external', paths=None) -> dict:
    case = case.resolve()
    key = str(case)
    with case_access.case_lock(case):
        revision, hashes = case_access.revision_manifest(case)
        with store.db() as db:
            previous = store.get(db, RECORD, key) or {}
        if previous.get('revision') == revision:
            return {'revision': revision, 'events': previous['events']}
        texts = _snapshot(case, hashes, previous)
        observed, _ = case_access.revision_manifest(case)
        if observed != revision:
            raise HTTPException(409, 'Case files changed during inspection. Refresh the change list.')
        events = previous.get('events', [])
        if previous:
            files, omitted = _file_rows(previous, hashes, texts, origin, paths)
            events = [{'before_revision': previous['revision'], 'revision': revision, 'at': time.time(),
                       'files': files, 'omitted': omitted}, *events[:HISTORY_LIMIT - 1]]
        with store.db() as db:
            store.put(db, RECORD, key, {'revision': revision, 'hashes': hashes, 'texts': texts, 'events': events})
        return {'revision': revision, 'events': events}


def read_inputs(case: Path) -> dict | None:
    try:
        return observe_inputs(case)
    except (OSError, sqlite3.Error, HTTPException):
        log.warning('Unable to observe saved Case inputs', exc_info=True)
        return None


@contextmanager
def record_write(case: Path, origin: str, *, paths=None):
    """Capture changes around a real write under the existing Case lock."""
    with case_access.case_lock(case):
        baseline = read_inputs(case)
        try:
            yield
        finally:
            if baseline:
                try:
                    observe_inputs(case, origin=origin, paths=paths)
                except (OSError, sqlite3.Error, HTTPException):
                    log.warning('Saved Case input receipt could not be recorded', exc_info=True)
