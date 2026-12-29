"""Serve the local evidence viewer alongside a restricted instance of the real Workbench."""

from pathlib import Path
import argparse
import json
import time
from urllib.parse import urlencode

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from exchange import HERE, REPO, NAME, isolate

FRONT = REPO / "frontend"
THREE = FRONT / "node_modules/three"
ALLOWED = {
    "demo.js": HERE / "demo.js",
    "demo.css": HERE / "demo.css",
    "three.module.js": THREE / "build/three.module.js",
    "OrbitControls.js": THREE / "examples/jsm/controls/OrbitControls.js",
    "STLLoader.js": THREE / "examples/jsm/loaders/STLLoader.js",
}


def create(root):
    if not (root / "status.json").is_file():
        raise ValueError("Select a Rotor37 run directory")
    (root / "cases").mkdir(exist_ok=True)
    isolate(root)
    from main import app as workbench

    case = root / "cases" / NAME
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])

    @app.middleware("http")
    async def preview_only(request: Request, call_next):
        path = request.url.path
        block = JSONResponse(status_code=403, content={"detail": "Rotor 37 local preview only"})
        if (
            request.headers.get("sec-fetch-site") == "cross-site"
            and request.headers.get("sec-fetch-mode") != "navigate"
        ):
            return block
        if request.headers.get("x-prepfoam-case-root") or request.headers.get(
            "x-prepfoam-workspace-trusted"
        ):
            return block
        if request.method not in ("GET", "HEAD"):
            if request.method != "POST":
                return block
            if path in (
                "/api/case/load",
                "/api/results/mesh_preview_cache",
                "/api/results/state",
                "/api/results/vtk",
            ):
                payload = await request.json()
                if (
                    not isinstance(payload, dict)
                    or payload.get("case_path") != str(case)
                    or payload.get("force")
                ):
                    return block
                if path == "/api/results/vtk" and (
                    payload.get("region", "region0") != "region0"
                    or not (case / "VTK/Rotor37.vtm.series").is_file()
                ):
                    return JSONResponse(
                        status_code=409, content={"detail": "Wait for the pilot VTK export."}
                    )
                if (
                    path == "/api/results/mesh_preview_cache"
                    and not (case / "meshVTK/Rotor37_0/internal.vtu").is_file()
                ):
                    return JSONResponse(status_code=409, content={"detail": "Wait for the mesh export."})
            elif path not in (
                "/api/codex-bridge/ui/register",
                "/api/codex-bridge/ui/poll",
                "/api/codex-bridge/ui/select",
                "/api/codex-bridge/ui/ack",
            ):
                return block
        response = await call_next(request)
        if path.startswith("/rotor37"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/rotor37/")
    def index():
        return FileResponse(HERE / "index.html")

    @app.get("/rotor37/workspace")
    def workspace(view: str = "Geometry"):
        if view not in ("Geometry", "Mesh", "Results"):
            raise HTTPException(404)
        query = urlencode(dict(workspace="foam-generic", case_path=str(case)))
        return RedirectResponse("/?" + query + "#cell=" + view)

    @app.get("/rotor37/data")
    def data():
        def read(path):
            return json.loads(path.read_text()) if path.exists() else None

        info = {
            key: read(root / (key + ".json"))
            for key in ("status", "exchange", "mesh", "quality", "history", "residuals")
        }
        status = info["status"]
        if status["stage"] == "solve" and time.time() - status["updated"] > 60:
            status["stage"] = "interrupted"
        info.update(
            pilot=read(case / "pilot.json"),
            cad=read(root / "cad/cad.json"),
            version=workbench.version,
            case=NAME,
        )
        return info

    @app.get("/rotor37/{file}")
    def artifact(file: str):
        if file in ALLOWED:
            path = ALLOWED[file]
        elif file in (
            "Loft.stl",
            "Blade.stl",
            "Passage.stl",
            "Fluid.stl",
            "Fluid.step",
            "Rotor37.FCStd",
        ):
            path = root / "cad" / file
        elif file in (
            "surface.json",
            "section.json",
            "mesh.json",
            "exchange.json",
            "quality.json",
            "history.json",
            "residuals.json",
            "mesh.log",
        ):
            path = root / file
        elif file in ("log.checkMesh", "log.rhoPimpleFoam", "pilot.json"):
            path = case / file
        elif file in ("MRFProperties", "thermophysicalProperties", "turbulenceProperties"):
            path = case / "constant" / file
        elif file == "boundary":
            path = case / "constant/polyMesh/boundary"
        elif file in ("p", "U", "T", "omega", "k"):
            path = case / "0" / file
        elif file in ("controlDict", "fvSchemes", "fvSolution", "fvOptions"):
            path = case / "system" / file
        elif file.startswith("cad_entity_") and file.endswith(".stl"):
            path = case / ".prepfoam/freecad/faces" / file
        else:
            raise HTTPException(404)
        if not path.is_file() or (file not in ALLOWED and not path.resolve().is_relative_to(root)):
            raise HTTPException(404)
        if file not in ALLOWED and path.suffix.lower() not in (".json", ".step", ".fcstd", ".stl"):
            return FileResponse(path, media_type="text/plain")
        return FileResponse(path)

    app.mount("/api", workbench)
    app.mount("/", StaticFiles(directory=FRONT / "dist", html=True))
    return app


if __name__ == "__main__":
    import uvicorn

    parser = argparse.ArgumentParser()
    parser.add_argument("directory", type=Path)
    parser.add_argument("--port", type=int, default=18337)
    args = parser.parse_args()
    uvicorn.run(create(args.directory.resolve()), host="127.0.0.1", port=args.port, access_log=False)
