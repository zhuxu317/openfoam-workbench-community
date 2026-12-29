"""Route modules for prepFoam's 4-stage Agentic Web UI.

Stages:
- geometry : parametric rack builder        (geometry.py)
- vision   : VLM-driven semantic labelling  (vision.py)
- solver   : background fireFoam runs       (solver.py)
- results  : foamToVTK + browser delivery   (planned: results.py)
"""
