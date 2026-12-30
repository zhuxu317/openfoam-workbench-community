"""Independently authored, mesh-only unit cube. Not a combustion tutorial."""
from pathlib import Path

from openfoam_dict import format_generated_foam

CONTROL = '''FoamFile { version 2.0; format ascii; class dictionary; object controlDict; }
application simpleFoam;
startFrom startTime;
startTime 0;
stopAt endTime;
endTime 1;
deltaT 0.01;
writeControl timeStep;
writeInterval 1;
writeFormat ascii;
'''
BLOCK = '''FoamFile { version 2.0; format ascii; class dictionary; object blockMeshDict; }
scale 1;
vertices ((0 0 0) (1 0 0) (1 1 0) (0 1 0) (0 0 1) (1 0 1) (1 1 1) (0 1 1));
blocks (hex (0 1 2 3 4 5 6 7) (4 4 4) simpleGrading (1 1 1));
edges ();
boundary (
inlet {type patch; faces ((0 4 7 3));}
outlet {type patch; faces ((1 2 6 5));}
walls {type wall; faces ((0 1 5 4) (3 7 6 2) (0 3 2 1) (4 5 6 7));}
);
mergePatchPairs ();
'''


def create_mesh_smoke(case: Path):
    case.mkdir()
    (case / 'system').mkdir()
    (case / 'constant').mkdir()

    def write(name, text):
        (case / 'system' / name).write_text(format_generated_foam(text))

    write('controlDict', CONTROL)
    write('blockMeshDict', BLOCK)
    write('fvSchemes', '''FoamFile { version 2.0; format ascii; class dictionary; object fvSchemes; }
ddtSchemes { default steadyState; }
gradSchemes { default Gauss linear; }
divSchemes { default none; }
laplacianSchemes { default Gauss linear orthogonal; }
interpolationSchemes { default linear; }
snGradSchemes { default orthogonal; }
''')
    write('fvSolution', 'FoamFile { version 2.0; format ascii; class dictionary; object fvSolution; }\nsolvers {}\n')
