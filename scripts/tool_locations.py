"""Resolve explicit tool locations for standalone scripts without loading a user's .env."""
import os
from pathlib import Path

_UNSET = Path(__file__).resolve().parents[1] / ".workbench-unconfigured"


def openfoam_root():
    return Path(os.environ.get("PREPFOAM_OPENFOAM_ROOT") or _UNSET / "openfoam_root")


def openfoam_bashrc():
    return Path(os.environ.get("PREPFOAM_OPENFOAM_BASHRC") or openfoam_root() / "etc/bashrc")


def viz_python():
    return Path(os.environ.get("PREPFOAM_VIZ_PYTHON") or _UNSET / "viz_python")
