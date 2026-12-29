"""Inspect or launch a local, explicitly reviewed Ventola mesh-only service.

Run with the installed backend Python and current stock-2306 PREPFOAM_OPENFOAM_CHT_ROOT settings.
Review the complete --inspect output on this host. Never compute and pass
the approval digest automatically. No persisted grant; stop to revoke.
"""
import argparse
import json
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--case', action='append', required=True, dest='cases')
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--inspect', action='store_true')
    mode.add_argument('--review-sha256')
    parser.add_argument('--port', type=int)
    args = parser.parse_args()
    from core import ventola_job
    if args.inspect:
        print(json.dumps(ventola_job.inspect(args.cases), indent=2))
        return
    if not args.port or not 1024 <= args.port <= 65535:
        parser.error('Choose an explicit non-privileged loopback backend port')
    ventola_job.install(ventola_job.Review(tuple(args.cases), args.review_sha256))
    os.environ.update(PREPFOAM_INSTANCE_LOCK='1', PREPFOAM_BACKEND_PORT=str(args.port))
    import uvicorn
    from main import app
    uvicorn.run(app, host='127.0.0.1', port=args.port, workers=1, proxy_headers=False)


if __name__ == '__main__':
    main()
