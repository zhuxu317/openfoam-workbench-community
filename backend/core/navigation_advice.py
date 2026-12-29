"""Optional Codex recommendations for the Simulation Tree."""
from __future__ import annotations

import json
import os
import socket
from threading import Lock

DECISIONS = frozenset({'none', 'review_regions', 'review_interfaces'})
_cache: dict[str, str] = {}
_lock = Lock()


def advisor_enabled() -> bool:
    return bool(os.environ.get('PREPFOAM_NAVIGATION_ADVISOR_SOCKET'))


def section_advice(evidence: dict) -> dict:
    path = os.environ.get('PREPFOAM_NAVIGATION_ADVISOR_SOCKET')
    facts = evidence['facts']
    if not path or evidence['required'] or not facts['application']:
        return {'status': 'unavailable'}
    request = json.dumps(facts, sort_keys=True, separators=(',', ':'))
    if not _lock.acquire(timeout=4):
        return {'status': 'unavailable'}
    try:
        if request in _cache:
            return {'status': 'ready', 'decision': _cache[request]}
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
            client.settimeout(35)
            client.connect(path)
            client.sendall(request.encode() + b'\n')
            with client.makefile('rb') as response:
                decision = json.loads(response.readline(256)).get('decision')
        if decision not in DECISIONS:
            return {'status': 'unavailable'}
        if len(_cache) >= 128:
            _cache.pop(next(iter(_cache)))
        _cache[request] = decision
        return {'status': 'ready', 'decision': decision}
    except (OSError, ValueError, AttributeError, TypeError):
        return {'status': 'unavailable'}
    finally:
        _lock.release()
