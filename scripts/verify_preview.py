"""Read-only loopback check for an installed Workbench preview."""
import argparse
import hashlib
import json
from pathlib import Path
import urllib.request


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def verify(port, source, cases=None, backend_port=None):
    origin = f'http://127.0.0.1:{port}'
    http = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    dist = source / 'frontend/dist'
    version = json.loads((source / 'release.json').read_text())['version']

    def get(path):
        with http.open(origin + path, timeout=12) as response:
            return response.read(32 * 1024 * 1024)

    def require(condition, label):
        if not condition:
            raise ValueError(f'Preview verification failed for {label}')

    for address in ('/', '/index.html'):
        require(get(address) == (dist / 'index.html').read_bytes(), address)
    manifest = (dist / '.vite/manifest.json').read_bytes()
    entry = json.loads(manifest)['index.html']['file']
    require(entry.startswith('assets/') and '..' not in entry, 'manifest path')
    require(get('/' + entry) == (dist / entry).read_bytes(), entry)
    ready = json.loads(get('/api/ready'))
    require(ready['ready'], 'readiness')
    runtime = ready['runtime']
    require(runtime['server_version'] == version, 'backend version')
    require(runtime['frontend_build']['build_sha256'] == hashlib.sha256(manifest).hexdigest(), 'frontend version')
    require(runtime['frontend_port'] == port, 'frontend port')
    if backend_port is not None:
        require(runtime['backend_port'] == backend_port, 'backend port')
    if cases is not None:
        require(Path(runtime['case_root']).resolve() == cases.resolve(), 'case root')
    listed = json.loads(get('/api/case/list'))['cases']
    require(all(Path(c['path']).parent == Path(runtime['case_root']) for c in listed), 'case paths')
    bridge = json.loads(get('/api/codex-bridge/info'))
    require(bridge['version'] == version and bridge['workspace_id'], 'bridge identity')
    return {'origin': origin, 'checks': ready['checks'], 'runtime': runtime, 'entry': entry,
            'workspace_id': bridge['workspace_id'], 'cases': sorted(c['name'] for c in listed)}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, required=True)
    parser.add_argument('--backend-port', type=int)
    parser.add_argument('--cases', type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.port, Path(__file__).resolve().parents[1], args.cases, args.backend_port), indent=2))
