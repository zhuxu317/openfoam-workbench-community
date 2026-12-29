"""Discover complex OpenFOAM tutorials and append them to the registry."""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
from pathlib import Path
from typing import Iterable

if __package__:
    from . import tool_locations
else:
    import tool_locations


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_FOAM_TUTORIALS = Path(
    os.environ.get("FOAM_TUTORIALS") or tool_locations.openfoam_root() / "tutorials"
)
DEFAULT_REGISTRY = PROJECT_ROOT / "backend" / "core" / "tutorial_registry.json"

ADVANCED_SOLVERS = {
    "buoyantPimpleFoam",
    "chtMultiRegionFoam",
    "compressibleInterFoam",
    "compressibleMultiphaseInterFoam",
    "fireFoam",
    "interFoam",
    "multiphaseEulerFoam",
    "overInterDyMFoam",
    "reactingFoam",
    "reactingParcelFoam",
    "rhoReactingFoam",
    "twoPhaseEulerFoam",
}

RUN_SEQUENCE_COMMANDS = [
    "restore0Dir",
    "ansysToFoam",
    "fluentMeshToFoam",
    "gmshToFoam",
    "ideasUnvToFoam",
    "star4ToFoam",
    "blockMesh",
    "surfaceFeatureExtract",
    "snappyHexMesh",
    "extrudeMesh",
    "extrudeToRegionMesh",
    "refineMesh",
    "topoSet",
    "createPatch",
    "createBaffles",
    "splitMeshRegions",
    "changeDictionary",
    "setFields",
    "decomposePar",
    "reconstructParMesh",
    "reconstructPar",
]

UTILITY_TUTORIAL_ROOTS = {"IO", "financial", "resources"}

SOURCE_CATEGORY_MAP = {
    "basic": "Basic",
    "combustion": "Combustion",
    "compressible": "Compressible",
    "discreteMethods": "Discrete Methods",
    "electromagnetics": "Electromagnetics",
    "financial": "Financial",
    "heatTransfer": "Heat Transfer",
    "incompressible": "Incompressible",
    "lagrangian": "Lagrangian",
    "mesh": "Mesh Generation",
    "multiphase": "Multiphase",
    "resources": "Resources",
    "stressAnalysis": "Stress Analysis",
}


def main() -> int:
    args = parse_args()
    tutorials_root = args.tutorial_root.resolve()
    registry_path = args.registry.resolve()

    registry = load_registry(registry_path)
    existing_sources = {
        normalize_source_path(entry.get("source_path", ""))
        for entry in registry.get("templates", [])
    }

    discovered: list[dict] = []
    for case_dir in iter_case_dirs(tutorials_root, include_utility=args.include_utility):
        source_path = normalize_source_path(case_dir.relative_to(tutorials_root).as_posix())
        if source_path in existing_sources:
            continue

        solver = read_solver(case_dir / "system" / "controlDict")
        if not solver:
            continue
        if not has_standalone_setup(case_dir):
            continue

        reasons = complexity_reasons(case_dir, solver)
        if not reasons:
            continue

        discovered.append(build_registry_entry(case_dir, tutorials_root, solver, reasons))
        existing_sources.add(source_path)
        if args.limit and len(discovered) >= args.limit:
            break

    if args.dry_run:
        print(json.dumps(discovered, indent=2))
        print(f"[dry-run] discovered {len(discovered)} new complex tutorials")
        return 0

    registry["templates"].extend(discovered)
    registry["templates"].sort(key=lambda row: row["source_path"])
    write_registry(registry_path, registry)
    print(f"[ok] appended {len(discovered)} tutorials to {registry_path}")
    return 0


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Append complex OpenFOAM tutorial cases to backend/core/tutorial_registry.json."
    )
    parser.add_argument("--tutorial-root", type=Path, default=DEFAULT_FOAM_TUTORIALS)
    parser.add_argument("--registry", type=Path, default=DEFAULT_REGISTRY)
    parser.add_argument("--limit", type=int, default=0, help="Maximum new entries to append.")
    parser.add_argument("--dry-run", action="store_true", help="Print discovered entries without writing.")
    parser.add_argument(
        "--include-utility",
        action="store_true",
        help="Include non-visual utility tutorial roots such as IO/ and financial/.",
    )
    return parser.parse_args()


def load_registry(path: Path) -> dict:
    if not path.exists():
        return {"schema_version": 1, "templates": []}
    data = json.loads(path.read_text())
    if not isinstance(data, dict):
        raise ValueError(f"{path} must contain a JSON object")
    templates = data.setdefault("templates", [])
    if not isinstance(templates, list):
        raise ValueError(f"{path}: templates must be a list")
    data.setdefault("schema_version", 1)
    return data


def write_registry(path: Path, registry: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(registry, indent=2) + "\n")


def iter_case_dirs(tutorials_root: Path, *, include_utility: bool) -> Iterable[Path]:
    for control_dict in sorted(tutorials_root.rglob("system/controlDict")):
        case_dir = control_dict.parent.parent
        rel_parts = case_dir.relative_to(tutorials_root).parts
        parts = set(rel_parts)
        if {"processor0", "VTK", "postProcessing"} & parts:
            continue
        if not include_utility and rel_parts and rel_parts[0] in UTILITY_TUTORIAL_ROOTS:
            continue
        yield case_dir


def read_solver(control_dict: Path) -> str:
    text = strip_foam_comments(control_dict.read_text(errors="ignore"))
    match = re.search(r"\bapplication\s+([^;\s]+)\s*;", text)
    return match.group(1).strip('"') if match else ""


def strip_foam_comments(text: str) -> str:
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.DOTALL)
    return re.sub(r"//.*", "", text)


def complexity_reasons(case_dir: Path, solver: str) -> list[str]:
    reasons: list[str] = []
    system_dir = case_dir / "system"
    if (system_dir / "snappyHexMeshDict").exists():
        reasons.append("snappyHexMesh")
    if solver in ADVANCED_SOLVERS or advanced_solver_name(solver):
        reasons.append(f"advanced solver: {solver}")
    if (system_dir / "setFieldsDict").exists():
        reasons.append("setFields")
    if (system_dir / "decomposeParDict").exists():
        reasons.append("decomposePar")
    return reasons


def has_standalone_setup(case_dir: Path) -> bool:
    system_dir = case_dir / "system"
    if (case_dir / "Allrun").exists():
        return True
    return any(
        (system_dir / name).exists()
        for name in (
            "blockMeshDict",
            "snappyHexMeshDict",
            "setFieldsDict",
            "surfaceFeatureExtractDict",
        )
    )


def advanced_solver_name(solver: str) -> bool:
    lowered = solver.lower()
    return any(
        marker in lowered
        for marker in ("fire", "reacting", "interfoam", "multiphase", "twophase", "buoyantpimple")
    )


def build_registry_entry(case_dir: Path, tutorials_root: Path, solver: str, reasons: list[str]) -> dict:
    source_path = normalize_source_path(case_dir.relative_to(tutorials_root).as_posix())
    category = infer_category(source_path, solver)
    sequence = infer_run_sequence(case_dir, solver)
    primary_field = infer_primary_field(solver, category)
    return {
        "key": unique_key(source_path),
        "title": human_title(source_path, solver),
        "source_path": source_path,
        "solver": solver,
        "category": category,
        "description": fallback_description(source_path, solver, reasons),
        "run_sequence": sequence,
        "geometry_editable": False,
        "geometry_control_mode": "readonly",
        "primary_field": primary_field,
        "skills": infer_skills(solver, category, sequence, reasons),
        "patches": {},
        "seed_policy": {
            "enabled": True,
            "timeout_seconds": 1200,
            "skip_on_failure": True,
        },
    }


def infer_run_sequence(case_dir: Path, solver: str) -> list[str]:
    allrun_sequence = parse_allrun_sequence(case_dir, solver)
    if allrun_sequence:
        return finalize_sequence(allrun_sequence, solver)

    sequence: list[str] = []
    system_dir = case_dir / "system"
    if (case_dir / "0.orig").exists():
        sequence.append("restore0Dir")
    if (system_dir / "blockMeshDict").exists():
        sequence.append("blockMesh")
    if (system_dir / "surfaceFeatureExtractDict").exists():
        sequence.append("surfaceFeatureExtract")
    if (system_dir / "snappyHexMeshDict").exists():
        sequence.append("snappyHexMesh")
    if (system_dir / "topoSetDict").exists():
        sequence.append("topoSet")
    if (system_dir / "createPatchDict").exists():
        sequence.append("createPatch")
    if (system_dir / "setFieldsDict").exists():
        sequence.append("setFields")
    if (system_dir / "decomposeParDict").exists():
        sequence.append("decomposePar")
    sequence.append(solver)
    if (system_dir / "decomposeParDict").exists():
        sequence.append("reconstructPar")
    return finalize_sequence(sequence, solver)


def parse_allrun_sequence(case_dir: Path, solver: str) -> list[str]:
    return parse_script_sequence(case_dir / "Allrun", solver, seen=set())


def parse_script_sequence(script: Path, solver: str, seen: set[Path]) -> list[str]:
    if not script.exists() or script in seen:
        return []
    seen.add(script)

    sequence: list[str] = []
    text = strip_shell_comments(script.read_text(errors="ignore"))
    text = re.sub(r"\\\s*\n\s*", " ", text)
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith(". ") or line.startswith("#"):
            continue
        if "restore0Dir" in line:
            append_unique(sequence, "restore0Dir")
        runner = re.search(r"\brun(?:Application|Parallel)\s+(.+)$", line)
        if runner:
            append_allrun_command(sequence, runner.group(1), script.parent, solver, seen)
        else:
            for command in RUN_SEQUENCE_COMMANDS:
                if re.search(rf"(^|[\s;&|]){re.escape(command)}($|[\s;&|])", line):
                    append_unique(sequence, command)
        if re.search(r"\b(getApplication|\$application|\$\{application\})\b", line):
            append_unique(sequence, solver)

    return sequence


def append_allrun_command(
    sequence: list[str],
    value: str,
    script_dir: Path,
    solver: str,
    seen: set[Path],
) -> None:
    try:
        tokens = shlex.split(value)
    except ValueError:
        return
    while tokens and tokens[0].startswith("-"):
        option = tokens.pop(0)
        if option == "-s" and tokens:
            tokens.pop(0)
    if not tokens:
        return
    if tokens[0] in {"$(getApplication)", "$application", "${application}"}:
        tokens[0] = solver
    if tokens[0].startswith("./"):
        for nested in parse_script_sequence(script_dir / tokens[0][2:], solver, seen):
            append_unique(sequence, nested)
        return
    append_unique(sequence, " ".join(shlex.quote(token) for token in tokens))


def strip_shell_comments(text: str) -> str:
    lines = []
    for line in text.splitlines():
        stripped = line.lstrip()
        if stripped.startswith("#") and not stripped.startswith("#!"):
            lines.append("")
            continue
        lines.append(re.sub(r"\s+#.*", "", line))
    return "\n".join(lines)


def append_unique(sequence: list[str], command: str) -> None:
    if command and command not in sequence:
        sequence.append(command)


def finalize_sequence(sequence: list[str], solver: str) -> list[str]:
    cleaned: list[str] = []
    allowed = set(RUN_SEQUENCE_COMMANDS) | {solver, "foamToVTK"}
    for command in sequence:
        if command.split()[0] in allowed:
            append_unique(cleaned, command)
    if solver and not any(command.split()[0] == solver for command in cleaned):
        append_unique(cleaned, solver)
    decomposed = [command for command in cleaned if command.split()[0] == "decomposePar"]
    reconstructed = [command for command in cleaned if command.split()[0] == "reconstructPar"]
    if decomposed and solver:
        missing = []
        if not any("-region" not in shlex.split(command) for command in reconstructed):
            missing.append("reconstructPar")
        reconstructed_regions = {
            tokens[tokens.index("-region") + 1]
            for command in reconstructed
            for tokens in [shlex.split(command)]
            if "-region" in tokens and tokens.index("-region") + 1 < len(tokens)
        }
        for command in decomposed:
            tokens = shlex.split(command)
            if "-region" not in tokens or tokens.index("-region") + 1 >= len(tokens):
                continue
            region = tokens[tokens.index("-region") + 1]
            if region not in reconstructed_regions:
                missing.append(f"reconstructPar -region {shlex.quote(region)}")
                reconstructed_regions.add(region)
        solver_index = next(
            index for index, command in enumerate(cleaned) if command.split()[0] == solver
        )
        cleaned[solver_index + 1:solver_index + 1] = missing
    if not any(command.split()[0] == "foamToVTK" for command in cleaned):
        append_unique(cleaned, "foamToVTK")
    return cleaned


def canonicalize_sequence(sequence: list[str], solver: str) -> list[str]:
    if "foamToVTK" in sequence:
        sequence = [step for step in sequence if step != "foamToVTK"] + ["foamToVTK"]
    if "restore0Dir" in sequence:
        sequence = ["restore0Dir"] + [step for step in sequence if step != "restore0Dir"]
    if "decomposePar" in sequence and solver in sequence:
        sequence = move_before(sequence, "decomposePar", solver)
    if "reconstructPar" in sequence and solver in sequence:
        sequence = move_after(sequence, "reconstructPar", solver)
    return sequence


def move_before(sequence: list[str], item: str, anchor: str) -> list[str]:
    if item == anchor:
        return sequence
    without = [step for step in sequence if step != item]
    if anchor not in without:
        return sequence
    anchor_idx = without.index(anchor)
    return without[:anchor_idx] + [item] + without[anchor_idx:]


def move_after(sequence: list[str], item: str, anchor: str) -> list[str]:
    if item == anchor:
        return sequence
    without = [step for step in sequence if step != item]
    if anchor not in without:
        return sequence
    anchor_idx = without.index(anchor)
    return without[: anchor_idx + 1] + [item] + without[anchor_idx + 1 :]


def infer_category(source_path: str, solver: str) -> str:
    top_level = source_path.split("/", 1)[0]
    if solver in {"fireFoam", "reactingFoam", "rhoReactingFoam", "reactingParcelFoam"}:
        return "Combustion"
    if solver == "chtMultiRegionFoam":
        return "Heat Transfer"
    if solver in {"interFoam", "compressibleInterFoam", "twoPhaseEulerFoam", "multiphaseEulerFoam"}:
        return "Multiphase"
    if solver == "buoyantPimpleFoam":
        return "Heat Transfer"
    return SOURCE_CATEGORY_MAP.get(top_level, human_words(top_level))


def infer_primary_field(solver: str, category: str) -> str:
    lowered = f"{solver} {category}".lower()
    if "interfoam" in lowered or "multiphase" in lowered or "twophase" in lowered:
        return "alpha.water"
    if "fire" in lowered or "reacting" in lowered or "combustion" in lowered:
        return "T"
    if "buoyant" in lowered or "heat transfer" in lowered or "laplacian" in lowered:
        return "T"
    if "solid" in lowered or "stress" in lowered:
        return "D"
    return "U"


def infer_skills(solver: str, category: str, sequence: list[str], reasons: list[str]) -> list[str]:
    skills = [solver, category]
    for step in ("snappyHexMesh", "setFields", "decomposePar", "topoSet"):
        if step in sequence:
            skills.append(step)
    if any("advanced solver" in reason for reason in reasons):
        skills.append("advanced solver")
    return list(dict.fromkeys(skills))[:5]


def fallback_description(source_path: str, solver: str, reasons: list[str]) -> str:
    case_name = human_words(Path(source_path).name)
    reason_text = ", ".join(reasons)
    return (
        f"{case_name} OpenFOAM tutorial using {solver}. "
        f"Auto-discovered as a complex case because it uses {reason_text}."
    )


def human_title(source_path: str, solver: str) -> str:
    case_label = human_words(Path(source_path).name)
    if case_label.lower().startswith(solver.lower()):
        return case_label
    return f"{solver} {case_label}".strip()


def human_words(value: str) -> str:
    value = re.sub(r"[_-]+", " ", value)
    value = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", value)
    return " ".join(value.split()).title()


def unique_key(source_path: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", source_path.lower()).strip("_")


def normalize_source_path(value: str) -> str:
    return value.strip().strip("/").replace("\\", "/")


if __name__ == "__main__":
    raise SystemExit(main())
