"""Export the shared builtin System contract for the frontend."""
import argparse,json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--check',action='store_true');args=parser.parse_args()
    for source,target_name in [('system_catalog.json','systemCatalog.json'),('parameter_study_system.json','parameterStudySystem.json')]:
        text=json.dumps(json.loads((ROOT/'backend/core'/source).read_text()),indent=2,ensure_ascii=False)+'\n'
        target=ROOT/'frontend/src/generated'/target_name
        if args.check:
            if not target.is_file() or target.read_text()!=text:raise SystemExit('Run scripts/export_system_catalog.py')
        else:target.write_text(text,encoding='utf-8')
