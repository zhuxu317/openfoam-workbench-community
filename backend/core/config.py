from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]


UNCONFIGURED = PROJECT_ROOT / ".workbench-unconfigured"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    openfoam_source_cmd: str = ""
    prepfoam_viz_python: str = str(UNCONFIGURED / "viz_python")
    prepfoam_openscad_cmd: str = str(PROJECT_ROOT / "tools/OpenSCAD-2021.01-x86_64.AppImage")
    prepfoam_openfoam_root: str = str(UNCONFIGURED / "openfoam_root")
    prepfoam_openfoam_cht_root: str = ""
    prepfoam_openfoam_roots: dict[str, str] = {}
    prepfoam_fm_firefoam_root: str = str(UNCONFIGURED / "fm_firefoam_root")
    prepfoam_freecad_cmd: str = str(
        PROJECT_ROOT / "tools" / "freecad-1.1.3" / "usr" / "bin" / "freecadcmd"
    )
    prepfoam_freecad_gui_cmd: str = str(
        PROJECT_ROOT / "tools" / "freecad-1.1.3" / "usr" / "bin" / "freecad"
    )
    prepfoam_allow_local_freecad_gui: bool = False
    prepfoam_build123d_python: str = str(PROJECT_ROOT / ".workbench-unconfigured" / "build123d_python")
    prepfoam_geometry_mesh_bashrc: str = ''
    prepfoam_tutorial_roots: str = str(UNCONFIGURED / "openfoam_root" / "tutorials")
    prepfoam_tutorial_evidence_dir: str = ""
    prepfoam_case_destination_roots: str = ""
    prepfoam_cad_import_roots: str = str(PROJECT_ROOT / "data")


settings = Settings()
