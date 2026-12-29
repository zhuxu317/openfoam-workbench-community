"""Optional browser IDE discovery for an authorized Case."""
from __future__ import annotations

import os
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from core import plugin_workspace as workspace


def editor_status(case_id: str) -> dict:
    case = workspace.resolve_case(case_id)
    raw_port = os.environ.get('PREPFOAM_CODE_SERVER_PORT', '').strip()
    if not raw_port:
        return {'case_id': case_id, 'case_name': case.name, 'case_path': str(case),
                'status': 'not_configured', 'reason': 'code-server is optional and has no configured loopback port'}
    try:
        port = int(raw_port)
        if not 1 <= port <= 65535:
            raise ValueError
    except ValueError:
        return {'case_id': case_id, 'case_name': case.name, 'case_path': str(case),
                'status': 'configuration_invalid', 'reason': 'PREPFOAM_CODE_SERVER_PORT must be a TCP port'}
    try:
        health_path = os.environ.get('PREPFOAM_CODE_SERVER_HEALTH_PATH', '/healthz')
        with urlopen(Request(f'http://127.0.0.1:{port}{health_path}', method='GET'), timeout=1) as response:
            reachable = response.status == 200
    except (OSError, ValueError, TimeoutError):
        reachable = False
    browser_origin = os.environ.get('PREPFOAM_CODE_SERVER_BROWSER_ORIGIN', '').strip()
    try:
        parsed = urlsplit(browser_origin)
        if browser_origin and (parsed.port == 0 or parsed.username or parsed.password or parsed.path not in ('', '/', '/editor/') or parsed.query or parsed.fragment or
                not parsed.hostname or (parsed.scheme != 'https' and not (parsed.scheme == 'http' and parsed.hostname in ('127.0.0.1', 'localhost', '::1')))):
            browser_origin = ''
    except ValueError:
        browser_origin = ''
    return {'case_id': case_id, 'case_name': case.name, 'case_path': str(case),
            'status': 'service_reachable' if reachable else 'service_unavailable',
            'reason': 'IDE login and WebSocket readiness require browser verification' if reachable else 'code-server did not answer on its configured loopback port',
            'remote_port': port, 'browser_origin': browser_origin or None}
