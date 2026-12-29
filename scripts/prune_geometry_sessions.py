"""Preview or explicitly remove closed Geometry Studio drafts older than seven days."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import shutil
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))
from core.case_access import case_lock
from core.case_paths import validate_case_path
from core.geometry_studio import session_catalog, session_dir


def prune(case: Path, *, confirm: bool = False, now: float | None = None):
    with case_lock(case):
        cutoff = (time.time() if now is None else now) - 7 * 86400
        rows = [row for row in session_catalog(case) if row['status'] == 'closed' and row['updated_at'] < cutoff]
        for row in rows:
            path = session_dir(case, row['session_id'])
            if not path.resolve().is_relative_to((case / 'geometry/sessions').resolve()):
                raise ValueError('Session directory leaves the selected Case')
            if confirm:
                shutil.rmtree(path)
        return {'mode': 'removed' if confirm else 'preview', 'sessions': rows,
                'bytes': sum(row['bytes'] for row in rows), 'open_drafts_and_revisions': 'retained'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--case-path', required=True)
    parser.add_argument('--confirm', action='store_true', help='Remove only the reported closed drafts older than seven days')
    args = parser.parse_args()
    case = validate_case_path(args.case_path, require_openfoam_case=True)
    print(json.dumps(prune(case, confirm=args.confirm), indent=2))


if __name__ == '__main__':
    main()
