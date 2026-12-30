"""Create a self-contained, offline copy of the seven Workbench demonstrations."""

import argparse
import base64
import json
from pathlib import Path

from rotor37.profiles import SECTIONS, profile

ROOT = Path(__file__).resolve().parents[1]
PUBLIC = ROOT / 'frontend/public'


def build():
    source = PUBLIC / 'demos'
    page = (PUBLIC / 'demos.html').read_text(encoding='utf-8')
    css = (source / 'style.css').read_text(encoding='utf-8')
    page = page.replace('<link rel="stylesheet" href="demos/style.css">', f'<style>{css}</style>')
    scripts = []
    sections = []
    for section in SECTIONS:
        pressure, suction = profile(section)
        sections.append([[round(v, 3) for v in point] for point in pressure + suction[-2:0:-1]])
    for name in ('sections', 'gallery'):
        script = (source / f'{name}.js').read_text(encoding='utf-8')
        if name == 'sections' and json.loads(script.split('const sections = ')[1]) != sections:
            raise ValueError('Update the preview to match Rotor 37 profiles')
        for image, original in (
            ('francis', ROOT / 'frontend/src/assets/template-covers/francis99.svg'),
            ('cooling', ROOT / 'frontend/src/assets/template-covers/electronics-cooling-ventola.svg'),
        ):
            relative = f'demos/{image}.svg'
            if relative in script:
                content = (PUBLIC / relative).read_bytes()
                if content != original.read_bytes():
                    raise ValueError(f'Preview changed for {image}')
                script = script.replace(relative, 'data:image/svg+xml;base64,' + base64.b64encode(content).decode())
        page = page.replace(f'<script defer src="demos/{name}.js"></script>', '')
        scripts.append(f'<script>{script}</script>')
    license_text = (ROOT / 'LICENSE').read_text(encoding='utf-8')
    credit = f'''<!--
{license_text}
Rotor 37 sections reconstructed from NASA TP-1337 (US government work).
Carton dimensions from FM Global burningBoxesSuppression, converted to metres.
Heat sink reconstructed from Luigi Ventola et al., Energies 9, 608 (2016),
https://doi.org/10.3390/en9080608 under https://creativecommons.org/licenses/by/4.0/
Source, authors and separate licenses:
https://github.com/zhuxu317/openfoam-workbench-community/blob/v0.12.8-preview/THIRD_PARTY_NOTICES.md
-->'''
    return page.replace('</body>', '\n'.join([*scripts, credit, '</body>']))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('destination', type=Path)
    args = parser.parse_args()
    content = build()
    with args.destination.open('x', encoding='utf-8') as output:
        output.write(content)
