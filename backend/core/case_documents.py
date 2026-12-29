"""Small Case-owned JSON documents with independent compare-and-swap revisions."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
from uuid import uuid4

from fastapi import HTTPException

from core.case_access import case_lock
from core.case_paths import safe_case_file

LIMIT = 512_000


def document_path(case: Path, name: str) -> Path:
    relative=Path(name)
    if relative.is_absolute() or '..' in relative.parts:
        raise HTTPException(400,'Document path must remain inside its Case')
    target=case
    for part in relative.parts:
        target=target/part
        if target.is_symlink():
            raise HTTPException(403,'Document paths cannot contain symbolic links')
    return safe_case_file(case,name)


def read_bytes(case: Path, name: str) -> bytes:
    target = document_path(case, name)
    if not target.is_file():
        return b''
    if target.stat().st_size > LIMIT:
        raise HTTPException(413, 'Document exceeds the bounded size limit')
    return target.read_bytes()


def document_revision(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def write_bytes(case: Path, name: str, data: bytes, expected: str) -> str:
    if len(data) > LIMIT:
        raise HTTPException(413, 'Document exceeds the bounded size limit')
    with case_lock(case):
        if document_revision(read_bytes(case, name)) != expected:
            raise HTTPException(409, 'Document changed elsewhere. Export or compare the local draft before loading the saved version.')
        target = document_path(case, name)
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = safe_case_file(case, str(Path(name).parent / f'.document-{uuid4().hex}.tmp'))
        try:
            with temporary.open('xb') as handle:
                handle.write(data); handle.flush(); os.fsync(handle.fileno())
            if document_revision(read_bytes(case, name)) != expected:
                raise HTTPException(409, 'Document changed during save; the local draft is retained.')
            document_path(case,name)
            os.replace(temporary, target)
        finally:
            temporary.unlink(missing_ok=True)
        return document_revision(data)
