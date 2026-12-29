"""Export a reviewed, NOT runnable, configuration-v2 acceptance example.

Numbers reference Ren et al., Fire Safety Journal 91 (2017), 695-704,
DOI 10.1016/j.firesaf.2017.04.008. No tutorial or paper content is copied.
"""
import argparse
import json
from pathlib import Path

SOURCE = 'Ren et al. (2017), DOI:10.1016/j.firesaf.2017.04.008'


def parameter(value=None, unit=None, status='unknown', page=None, note=''):
    return {'value': value, 'unit': unit, 'status': status, 'page': page,
            'source': SOURCE if status in ('paper', 'derived') else None, 'note': note}


def configuration():
    edge, pallet_height, pitch = 1.05, 0.126, 1.532
    boxes = []
    for row in range(2):
        for column in range(6):
            for tier in range(3):
                x = round(-3.525 + column * 1.2, 6)
                y = round(-1.125 + row * 1.2, 6)
                z = round(tier * pitch, 6)
                suffix = f'{row+1}_{column+1}_{tier+1}'
                boxes.append({'name': f'Pallet_{suffix}', 'position_m': [x,y,z], 'size_m': [edge,edge,pallet_height], 'purpose':'combustible'})
                boxes.append({'name': f'Cardboard_{suffix}', 'position_m': [x,y,round(z+pallet_height,6)], 'size_m': [edge]*3, 'purpose':'combustible'})
    return {'schema_version': 2, 'solver_profile': 'fm-firefoam-v2306',
        'geometry': {'units':'m', 'boxes': boxes, 'domain_min_m':[-8.94,-6.5,0], 'domain_max_m':[8.94,6.5,7.62]},
        'geometry_groups': [
            {'group_id': 'CardboardBodies', 'name': 'Cardboard', 'semantic_role': 'commodity',
             'member_ids': [box['name'] for box in boxes if box['name'].startswith('Cardboard_')]},
            {'group_id': 'PalletBodies', 'name': 'Pallets', 'semantic_role': 'commodity',
             'member_ids': [box['name'] for box in boxes if box['name'].startswith('Pallet_')]},
        ],
        'parameters': {
            'rack_layout': parameter([2,6,3], 'count', 'paper', 'Fig. 1, p. 698'),
            'box_edge_prose': parameter(1.07, 'm', 'paper', 'p. 695', 'Conflicts with the dimension annotated in Fig. 1; unresolved.'),
            'box_edge_figure': parameter(1.05, 'm', 'paper', 'Fig. 1, p. 698', 'Figure observation, not a resolution of the prose discrepancy.'),
            'preview_edge': parameter(edge, 'm', 'example', note='Explicit preview assumption: select figure 1.05 m, not a validated paper reproduction.'),
            'flue': parameter(.15, 'm', 'paper', 'Fig. 1, p. 698'),
            'pallet_height': parameter(pallet_height,'m','paper','Fig. 1, p. 698'),
            'tier_pitch': parameter(pitch,'m','example',note='Align simplified slab pallets/boxes to approximately 4.24 m total array height. Detailed pallet voids/shelves absent.'),
            'domain': parameter([17.88,13,7.62],'m','example',note='Illustrative domain combines numerical-plan extents with suppression-ceiling height; not a verified mesh specification.'),
            'paper_file_sha256': parameter(None, None),
        },
        'materials': [
            {'name':'cardboard', 'target':'group:CardboardBodies', 'parameters': {
                'combustible':parameter(True,None,'paper','pp. 697-698'),
                'virgin_conductivity':parameter(.42,'W/(m K)','paper','Table 1, p. 697'),
                'pyrolysate_heat_of_combustion':parameter(14.2e6,'J/kg','paper','Table 1, p. 697'),
                'layer_thickness':parameter(None,'m'), 'pyrolysis_model_parameters':parameter()}},
            {'name':'wood_pallet', 'target':'group:PalletBodies', 'parameters': {
                'combustible':parameter(True,None,'paper','pp. 697-698'),
                'virgin_conductivity':parameter(.26,'W/(m K)','paper','Table 1, p. 697'),
                'pyrolysate_heat_of_combustion':parameter(8.3e6,'J/kg','paper','Table 1, p. 697'),
                'resolved_pallet_voids':parameter(False,None,'example',note='Solid slab for preview only; blockage/burning area is not validated.'),
                'pyrolysis_model_parameters':parameter()}},
        ],
        'ignitors': [{'name':f'pilot_{i+1}', 'target':None, 'parameters': {
            'delivery_mode':parameter('surface_fuel_inlet',None,'user'),
            'target_hrr':parameter(None,'W'), 'duration':parameter(None,'s'),
            'position':parameter(None,'m'), 'fuel_species':parameter()}} for i in range(4)],
        'sprinklers': [{'name':f'sprinkler_{i+1}', 'parameters': {
            'position':parameter([x,y,7.315],'m','example',note='Illustrative 3x3 arrangement at 3.05 m spacing; confirm complete layout with source before use.'),
            'rti':parameter(112,'(m s)^0.5','paper','Section 2.3, p. 697'),
            'thermal_link_C':parameter(.57,'(m/s)^0.5','paper','Section 2.3, p. 697','Thermal-link conduction loss coefficient, NOT solid conductivity.'),
            'activation_temperature':parameter(342,'K','paper','Section 2.3, p. 697'),
            'activation_time':parameter(None,'s',note='No illustrative 30 s inherited from a demo Harness.'),
            'mass_flow':parameter(None,'kg/s'), 'droplet_distribution':parameter(),
        }} for i,(x,y) in enumerate((x,y) for x in (-3.05,0,3.05) for y in (-3.05,0,3.05))],
        'surface_film': {'name':'commodity_film', 'target':'cardboard_and_wood', 'parameters': {
            'enabled_intent':parameter(True,None,'paper','Section 2.3, p. 697'),
            'region_mapping':parameter(), 'numerical_extrusion_thickness':parameter(None,'m')}},
        'monitors': [{'name':'central_temperature', 'parameters': {'field':parameter('T',None,'user'),
            'position':parameter([0,0,4.5],'m','example')}}],
        'notes': ['Geometry preview and parameter provenance only. No mesh, solid regions, film or solver preparation.',
                  'Paper includes both cardboard and wood combustion. Do not select a display-only pallet Harness.',
                  'No metal liners/shelves or detailed pallet voids in this preview. Ignitor geometry and pyrolysis kinetics remain incomplete.']}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    with args.output.open('x') as stream:
        json.dump(configuration(), stream, indent=2, allow_nan=False)
        stream.write('\n')
