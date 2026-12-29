import os

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from api.case import install_known_tutorial_registry, router as case_router
from api.surface_regions import router as surface_regions_router
from api.study import router as study_router
from api.systems import router as systems_router
from api.agent import router as agent_router
from api.chat import router as chat_router
from api.codex_bridge import router as codex_bridge_router
from api.airflow import router as airflow_router
from api.blockmesh import router as blockmesh_router
from api.geometry import router as geometry_router
from api.geometry_studio import router as geometry_studio_router
from api.initial import router as initial_router
from api.materials import router as materials_router
from api.monitor import router as monitor_router
from api.openscad import router as openscad_router
from api.paper import router as paper_router
from api.results import router as results_router
from api.solver import router as solver_router
from api.vision import router as vision_router
from core.case_paths import (
    DEFAULT_CASES_ROOT,
    WORKSPACE_ROOT_HEADER,
    WORKSPACE_TRUST_HEADER,
    activate_workspace_case_root,
    reset_workspace_case_root,
)
from core import runtime_identity
from core.plugin_workspace import VERSION

CASES_ROOT = DEFAULT_CASES_ROOT

app = FastAPI(title="prepFoam Backend", version=VERSION)


@app.on_event("startup")
def register_installed_tutorials() -> None:
    if os.environ.get('PREPFOAM_INSTANCE_LOCK') == '1':
        runtime_identity.acquire_workspace_lock(CASES_ROOT)
    install_known_tutorial_registry()


@app.on_event("shutdown")
def release_instance_lock() -> None:
    from core import channel_verification, ventola_job
    channel_verification.shutdown()
    ventola_job.shutdown()
    runtime_identity.release_workspace_lock()

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "https://yeicor-3d.github.io",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["ETag", "Content-Disposition"],
)


@app.middleware("http")
async def workspace_case_context(request: Request, call_next):
    raw_root = request.headers.get(WORKSPACE_ROOT_HEADER)
    token = None
    if raw_root:
        try:
            token = activate_workspace_case_root(
                raw_root,
                request.client.host if request.client else None,
                request.headers.get(WORKSPACE_TRUST_HEADER, "").lower() == "true",
            )
        except HTTPException as error:
            return JSONResponse(status_code=error.status_code, content={"detail": error.detail})
    try:
        return await call_next(request)
    finally:
        if token is not None:
            reset_workspace_case_root(token)

app.include_router(geometry_router)
app.include_router(geometry_studio_router)
app.include_router(blockmesh_router)
app.include_router(airflow_router)
app.include_router(openscad_router)
app.include_router(paper_router)
app.include_router(vision_router)
app.include_router(initial_router)
app.include_router(materials_router)
app.include_router(solver_router)
app.include_router(monitor_router)
app.include_router(results_router)
app.include_router(chat_router)
app.include_router(codex_bridge_router)
app.include_router(case_router)
app.include_router(surface_regions_router)
app.include_router(study_router)
app.include_router(systems_router)
app.include_router(agent_router)

# Serve each case's VTK/ folder under /results/static/<case_name>/...
# The CASES_ROOT root is intentionally only mounted as far as VTK output —
# callers ask for `/results/static/<case_name>/<file>` and StaticFiles handles
# the path traversal protection.
if CASES_ROOT.exists():
    app.mount(
        "/results/static",
        StaticFiles(directory=str(CASES_ROOT), check_dir=False, html=False),
        name="results-static",
    )


@app.get("/ready")
def readiness():
    report = runtime_identity.readiness()
    return JSONResponse(report, status_code=200 if report['ready'] else 503)


@app.get("/health")
def health():
    return {
        "status": "prepFoam Backend is alive",
        "stages": ["geometry", "vision", "initial", "solver", "monitor", "results", "chat"],
        "runtime": runtime_identity.identity(),
    }


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
