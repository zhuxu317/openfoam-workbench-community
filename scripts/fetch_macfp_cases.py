#!/usr/bin/env python3
"""Build the fire validation registry from the MaCFP fire database."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_REPO_DIR = Path("/tmp/macfp-db")
MACFP_URL = "https://github.com/MaCFP/macfp-db.git"
REGISTRY_PATH = PROJECT_ROOT / "backend/core/fire_validation_registry.json"
ASSET_ROOT = PROJECT_ROOT / "data/cases/Validation/Fire"
IMAGE_EXTS = {".png", ".jpg", ".jpeg"}
IGNORED_TOP_LEVEL = {".git", ".github", "Documents", "Utilities"}
README_PARTS = {
    "README.md",
    "Documentation/README.md",
    "Experimental_Data/README.md",
    "Experimental_data/README.md",
    "Scripts/README.md",
}


CASE_SPECS: list[dict[str, Any]] = [
    {
        "case_id": "macfp_sandia_flames",
        "title": "Sandia FLAME 1 m Gaseous Pool Fires",
        "category": "Gaseous Pool Fires",
        "source_path": "Gaseous_Pool_Fires/Sandia_Flames",
        "doc_paths": [
            "Documentation/README.md",
            "Experimental_Data/README.md",
        ],
        "image_preference": ["overview", "elevation", "plan"],
        "reference": (
            "Tieszen et al. (2002, 2004); MaCFP "
            "Gaseous_Pool_Fires/Sandia_Flames"
        ),
        "fallback_setup": {
            "fuel": ["CH4", "H2"],
            "burner_size": "1 m diameter source in the Sandia FLAME facility",
            "heat_release_rate_kW": [1590, 2070, 2610, 2120],
        },
        "tags": ["gaseous pool fire", "PIV", "plume"],
    },
    {
        "case_id": "macfp_mccaffrey_flames",
        "title": "McCaffrey Natural Gas Centerline Plume Correlations",
        "category": "Gaseous Pool Fires",
        "source_path": "Gaseous_Pool_Fires/McCaffrey_Flames",
        "doc_paths": [
            "Documentation/README.md",
            "Scripts/README.md",
        ],
        "image_preference": ["velocity", "temperature", "correlation"],
        "reference": (
            "McCaffrey (1979, 1981); Baum and McCaffrey (1989); "
            "MaCFP Gaseous_Pool_Fires/McCaffrey_Flames"
        ),
        "fallback_setup": {
            "fuel": "natural gas",
            "burner_size": "0.3 m square porous refractory burner",
            "heat_release_rate_kW": [14.4, 21.7, 33.0, 44.9, 57.5],
        },
        "tags": ["centerline plume", "correlation", "natural gas"],
    },
    {
        "case_id": "macfp_fm_burner_extinction",
        "title": "FM Burner Oxygen-Reduced Extinction Flames",
        "category": "Extinction",
        "source_path": "Extinction/FM_Burner",
        "doc_paths": [
            "Documentation/README.md",
            "Scripts/README.md",
        ],
        "image_preference": ["design", "front", "side", "photo"],
        "reference": (
            "Zeng et al. (2019), Ren et al. (2019), Xiong et al. "
            "(2023-2025); MaCFP Extinction/FM_Burner"
        ),
        "fallback_setup": {
            "fuel": ["ethylene", "methane", "propylene", "propane"],
            "burner_size": "13.7 cm inner diameter, 15.2 cm outer diameter",
            "heat_release_rate_kW": [15, 10],
        },
        "tags": ["extinction", "reduced oxygen", "soot radiation"],
    },
    {
        "case_id": "macfp_umd_line_burner_extinction",
        "title": "University of Maryland Turbulent Line Burner",
        "category": "Extinction",
        "source_path": "Extinction/UMD_Line_Burner",
        "doc_paths": [
            "Documentation/README.md",
            "Experimental_Data/README.md",
        ],
        "image_preference": ["plan", "line_burner"],
        "reference": (
            "White et al. (2015, 2017); White Ph.D. thesis (2016); "
            "MaCFP Extinction/UMD_Line_Burner"
        ),
        "fallback_setup": {
            "fuel": ["methane", "propane"],
            "burner_size": "5 cm wide by 50 cm long slot burner",
            "heat_release_rate_kW": 50,
        },
        "tags": ["line fire", "extinction", "suppression"],
    },
    {
        "case_id": "macfp_nist_pool_fires",
        "title": "NIST Medium-Scale Pool Fire Series",
        "category": "Liquid and Gaseous Pool Fires",
        "source_path": "Liquid_Pool_Fires/NIST_Pool_Fires",
        "doc_paths": [
            "Documentation/README.md",
            "Experimental_Data/README.md",
        ],
        "image_preference": ["image4", "image1", "image2", "image3"],
        "reference": (
            "Sung et al. (2024) and NIST literature compilation; "
            "MaCFP Liquid_Pool_Fires/NIST_Pool_Fires"
        ),
        "fallback_setup": {
            "fuel": [
                "methanol",
                "ethanol",
                "acetone",
                "heptane",
                "methane",
                "propane",
            ],
            "burner_size": "30.1 cm, 37 cm, and 100.6 cm diameter burners",
            "heat_release_rate_kW": [
                19.2,
                31.0,
                38.1,
                116.0,
                34.5,
                20.7,
                34.4,
                50.1,
            ],
        },
        "tags": ["pool fire", "NIST", "global measurements"],
    },
]

CURATED_BY_SOURCE = {spec["source_path"]: spec for spec in CASE_SPECS}

FUEL_PATTERNS: list[tuple[str, str]] = [
    ("methane", r"\bmethane\b|\bCH4\b"),
    ("propane", r"\bpropane\b|\bC3H8\b"),
    ("propylene", r"\bpropylene\b|\bC3H6\b"),
    ("ethylene", r"\beth(?:yl)?ene\b|\bC2H4\b"),
    ("ethane", r"\bethane\b|\bC2H6\b"),
    ("hydrogen", r"\bhydrogen\b|\bH2\b"),
    ("helium", r"\bhelium\b|\bHe\b"),
    ("natural gas", r"\bnatural gas\b"),
    ("methanol", r"\bmethanol\b"),
    ("ethanol", r"\bethanol\b"),
    ("acetone", r"\bacetone\b"),
    ("heptane", r"\bheptane\b"),
    ("PMMA", r"\bPMMA\b|poly\(methyl methacrylate\)|polymethyl methacrylate"),
]


def run(cmd: list[str]) -> None:
    subprocess.run(cmd, check=True)


def ensure_repo(repo_dir: Path, refresh: bool) -> Path:
    if refresh and repo_dir.exists():
        shutil.rmtree(repo_dir)

    if (repo_dir / ".git").is_dir():
        return repo_dir

    if repo_dir.exists():
        raise RuntimeError(
            f"{repo_dir} exists but is not a git repository; pass a different "
            "--repo-dir or remove it manually."
        )

    run(["git", "clone", "--depth", "1", MACFP_URL, str(repo_dir)])
    return repo_dir


def git_commit(repo_dir: Path) -> str:
    try:
        result = subprocess.run(
            ["git", "-C", str(repo_dir), "rev-parse", "--short", "HEAD"],
            check=True,
            capture_output=True,
            text=True,
        )
        return result.stdout.strip()
    except Exception:
        return "unknown"


def read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return path.read_text(encoding="latin-1")
    except FileNotFoundError:
        return ""


def markdown_to_text(value: str) -> str:
    value = re.sub(r"<img[^>]*>", " ", value)
    value = re.sub(r"<[^>]+>", " ", value)
    value = re.sub(r"!\[[^\]]*\]\([^)]+\)", " ", value)
    value = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", value)
    value = value.replace("**", "").replace("__", "").replace("`", "")
    value = re.sub(r"\s+", " ", value)
    return value.strip()


def clean_cell(value: str) -> str:
    value = markdown_to_text(value)
    value = value.replace("\\", "")
    return value.strip()


def paragraphs(markdown: str) -> list[str]:
    blocks = re.split(r"\n\s*\n", markdown)
    out: list[str] = []
    for block in blocks:
        lines = [line.strip() for line in block.splitlines()]
        if not lines:
            continue
        if all(
            not line
            or line.startswith("#")
            or line.startswith("|")
            or line.startswith("<img")
            or line.startswith("![")
            for line in lines
        ):
            continue
        text = markdown_to_text(" ".join(lines))
        if len(text) >= 80:
            out.append(text)
    return out


def extract_description(markdown: str, fallback: str) -> str:
    intro_match = re.search(
        r"#{2,6}\s*Introduction(?P<body>.*?)(?:\n#{2,6}\s+|\Z)",
        markdown,
        flags=re.IGNORECASE | re.DOTALL,
    )
    candidates = paragraphs(intro_match.group("body")) if intro_match else []
    if not candidates:
        candidates = paragraphs(markdown)
    if not candidates:
        return fallback

    sentences = re.split(r"(?<=[.!?])\s+", candidates[0])
    summary = " ".join(sentences[:3]).strip()
    if len(summary) > 520:
        summary = summary[:517].rstrip() + "..."
    return summary


def parse_markdown_tables(markdown: str) -> list[list[list[str]]]:
    tables: list[list[list[str]]] = []
    current: list[list[str]] = []

    for raw_line in markdown.splitlines():
        line = raw_line.strip()
        if line.startswith("|") and "|" in line[1:]:
            cells = [clean_cell(cell) for cell in line.strip("|").split("|")]
            if cells and all(re.fullmatch(r":?-{2,}:?", cell.strip()) for cell in cells):
                continue
            current.append(cells)
        else:
            if current:
                tables.append(current)
                current = []

    if current:
        tables.append(current)
    return tables


def number_from_cell(value: str) -> float | None:
    if re.search(r"\b(?:na|n/a)\b", value, flags=re.IGNORECASE):
        return None
    match = re.search(r"[-+]?\d+(?:\.\d+)?", value.replace(",", ""))
    if not match:
        return None
    return float(match.group(0))


def numbers_from_cells(cells: list[str], scale: float = 1.0) -> list[float]:
    values: list[float] = []
    for cell in cells:
        number = number_from_cell(cell)
        if number is not None:
            values.append(round(number * scale, 3))
    return values


def unique(values: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for value in values:
        key = value.lower()
        if key not in seen:
            seen.add(key)
            out.append(value)
    return out


def row_by_label(tables: list[list[list[str]]], pattern: str) -> list[str] | None:
    regex = re.compile(pattern, flags=re.IGNORECASE)
    for table in tables:
        for row in table:
            if row and regex.search(row[0]):
                return row
    return None


def parse_sandia_setup(markdown: str, setup: dict[str, Any]) -> None:
    tables = parse_markdown_tables(markdown)
    test_numbers = row_by_label(tables, r"test\s+no")
    fuels = row_by_label(tables, r"fuel\b")
    hrr = row_by_label(tables, r"heat\s+release\s+rate")
    pressure = row_by_label(tables, r"ambient\s+pressure")

    if fuels:
        setup["fuel"] = unique([clean_cell(cell) for cell in fuels[1:] if clean_cell(cell)])
    if hrr:
        setup["heat_release_rate_kW"] = numbers_from_cells(hrr[1:], scale=1000.0)
    if pressure:
        setup["ambient_pressure_kPa"] = numbers_from_cells(pressure[1:])

    if test_numbers and fuels and hrr:
        matrix: list[dict[str, Any]] = []
        test_values = [clean_cell(cell) for cell in test_numbers[1:]]
        fuel_values = [clean_cell(cell) for cell in fuels[1:]]
        hrr_values = numbers_from_cells(hrr[1:], scale=1000.0)
        for index, test_no in enumerate(test_values):
            matrix.append(
                {
                    "test_no": test_no,
                    "fuel": fuel_values[index] if index < len(fuel_values) else None,
                    "heat_release_rate_kW": hrr_values[index]
                    if index < len(hrr_values)
                    else None,
                }
            )
        setup["test_matrix"] = matrix

    setup["burner_size"] = "1 m diameter source in the Sandia FLAME facility"


def parse_mccaffrey_setup(markdown: str, setup: dict[str, Any]) -> None:
    tables = parse_markdown_tables(markdown)
    for table in tables:
        if not table:
            continue
        header = [cell.lower() for cell in table[0]]
        if any("q (kw" in cell or "q kw" in cell for cell in header):
            q_values = []
            hrrpua_values = []
            for row in table[1:]:
                if len(row) < 4:
                    continue
                q = number_from_cell(row[0])
                hrrpua = number_from_cell(row[3])
                if q is not None:
                    q_values.append(q)
                if hrrpua is not None:
                    hrrpua_values.append(hrrpua)
            if q_values:
                setup["heat_release_rate_kW"] = q_values
            if hrrpua_values:
                setup["hrrpua_kW_m2"] = hrrpua_values
            break

    burner_match = re.search(r"burner.*?0\.3\s*m\s+square", markdown, re.I | re.S)
    if burner_match:
        setup["burner_size"] = "0.3 m square porous refractory burner"
    setup["fuel"] = "natural gas"


def parse_fm_setup(markdown: str, setup: dict[str, Any]) -> None:
    inner = re.search(r"inner diameter of\s+([\d.]+)\s*cm", markdown, re.I)
    outer = re.search(r"outer diameter of\s+([\d.]+)\s*cm", markdown, re.I)
    if inner and outer:
        setup["burner_size"] = (
            f"{inner.group(1)} cm inner diameter, {outer.group(1)} cm outer diameter"
        )

    hrr_values = numbers_from_cells(
        re.findall(r"heat release rate(?: of all test conditions is maintained at)?\s+of\s+([\d.]+)\s*kW", markdown, re.I)
    )
    if not hrr_values:
        hrr_values = numbers_from_cells(
            re.findall(r"maintained at\s+([\d.]+)\s*kW", markdown, re.I)
        )
    if hrr_values:
        setup["heat_release_rate_kW"] = unique_numbers(hrr_values)

    fuels = []
    for fuel in ["ethylene", "methane", "propylene", "propane"]:
        if re.search(rf"\b{fuel}\b", markdown, re.I):
            fuels.append(fuel)
    if fuels:
        setup["fuel"] = fuels
    oxygen = re.findall(r"(\d{1,2}\.\d)\s*% oxygen", markdown, re.I)
    if oxygen:
        setup["oxygen_concentration_vol_percent"] = [float(value) for value in oxygen]


def parse_umd_setup(markdown: str, setup: dict[str, Any]) -> None:
    slot = re.search(
        r"measuring\s+([\d.]+)\s*cm\s+wide\s+by\s+([\d.]+)\s*cm\s+long",
        markdown,
        re.I,
    )
    if slot:
        setup["burner_size"] = (
            f"{slot.group(1)} cm wide by {slot.group(2)} cm long slot burner"
        )

    fuels = []
    for fuel in ["methane", "propane"]:
        if re.search(rf"\b{fuel}\b", markdown, re.I):
            fuels.append(fuel)
    if fuels:
        setup["fuel"] = fuels

    hrr = re.search(r"heat-release rate is roughly\s+([\d.]+)\s*kW", markdown, re.I)
    if hrr:
        setup["heat_release_rate_kW"] = number_from_cell(hrr.group(1))
    setup["suppression_modes"] = ["nitrogen dilution", "water mist"]


def parse_nist_setup(markdown: str, setup: dict[str, Any]) -> None:
    tables = parse_markdown_tables(markdown)
    test_points: list[dict[str, Any]] = []
    global_points: list[dict[str, Any]] = []
    for table in tables:
        if not table:
            continue
        header = [cell.lower() for cell in table[0]]
        if not any("fuel" in cell for cell in header):
            continue
        q_index = next(
            (
                index
                for index, cell in enumerate(header)
                if ("kw" in cell and ("q" in cell or "dot" in cell))
            ),
            None,
        )
        fuel_index = next(
            (index for index, cell in enumerate(header) if "fuel" in cell),
            None,
        )
        diameter_index = next(
            (
                index
                for index, cell in enumerate(header)
                if "d (cm" in cell or "id (cm" in cell or cell.strip() == "id"
            ),
            0,
        )
        if fuel_index is None:
            continue

        if q_index is None:
            for row in table[1:]:
                if len(row) <= fuel_index:
                    continue
                diameter = number_from_cell(row[diameter_index]) if row else None
                fuel = clean_cell(row[fuel_index])
                if diameter is None or not fuel or fuel.lower() in {"-", "fuel"}:
                    continue
                global_points.append({"fuel": fuel, "diameter_cm": diameter})
            continue

        for row in table[1:]:
            if len(row) <= max(q_index, fuel_index):
                continue
            hrr = number_from_cell(row[q_index])
            diameter = number_from_cell(row[diameter_index]) if row else None
            fuel = clean_cell(row[fuel_index])
            if hrr is None or not fuel or fuel.lower() in {"-", "fuel"}:
                continue
            test_points.append(
                {
                    "fuel": fuel,
                    "diameter_cm": diameter,
                    "heat_release_rate_kW": hrr,
                }
            )

    for point in global_points:
        exists = any(
            row.get("fuel") == point.get("fuel")
            and row.get("diameter_cm") == point.get("diameter_cm")
            for row in test_points
        )
        if not exists:
            test_points.append(
                {
                    "fuel": point["fuel"],
                    "diameter_cm": point["diameter_cm"],
                    "heat_release_rate_kW": None,
                }
            )

    if test_points:
        setup["test_matrix"] = test_points
        setup["fuel"] = unique([row["fuel"] for row in test_points if row["fuel"]])
        setup["heat_release_rate_kW"] = [
            row["heat_release_rate_kW"]
            for row in test_points
            if row.get("heat_release_rate_kW") is not None
        ]
        diameters = [
            row["diameter_cm"] for row in test_points if row.get("diameter_cm") is not None
        ]
        if diameters:
            setup["burner_size"] = (
                "circular burners with diameters "
                + ", ".join(f"{value:g} cm" for value in unique_numbers(diameters))
            )


def parse_sandia_helium_setup(markdown: str, setup: dict[str, Any]) -> None:
    setup["fuel"] = "helium"
    setup["burner_size"] = "1 m diameter plume source with a 0.5 m steel ground plane"
    velocities: list[float] = []
    for table in parse_markdown_tables(markdown):
        if not table:
            continue
        header = [cell.lower() for cell in table[0]]
        if not any("helium inlet velocity" in cell for cell in header):
            continue
        velocity_index = next(
            index for index, cell in enumerate(header) if "helium inlet velocity" in cell
        )
        for row in table[1:]:
            if len(row) <= velocity_index:
                continue
            if not row or number_from_cell(row[0]) is None:
                continue
            value = number_from_cell(row[velocity_index])
            if value is not None:
                velocities.append(value)
    if velocities:
        setup["helium_inlet_velocity_m_s"] = {
            "min": round(min(velocities), 3),
            "max": round(max(velocities), 3),
        }


def parse_nist_parallel_panel_setup(markdown: str, setup: dict[str, Any]) -> None:
    setup["fuel"] = ["PMMA", "propane"]
    setup["burner_size"] = (
        "two 2.44 m tall by 0.61 m wide by 5.8 mm thick PMMA slabs in a "
        "parallel panel configuration, ignited by a rectangular propane burner"
    )
    setup["heat_release_rate_kW"] = [60.0, 63.0]
    setup["sample_mass_kg"] = 20.75
    setup["burner_duration_s"] = 120


def parse_umd_sbi_setup(markdown: str, setup: dict[str, Any]) -> None:
    setup["fuel"] = ["PMMA", "propane"]
    setup["burner_size"] = (
        "two 50 cm wide, 0.58 cm thick, 146 cm high PMMA corner panels "
        "ignited by a triangular propane sandbox burner with 25 cm side length"
    )
    setup["heat_release_rate_kW"] = 30.0
    setup["fire_growth_cutoff_kW"] = 300.0


def parse_waterloo_methanol_setup(markdown: str, setup: dict[str, Any]) -> None:
    setup["fuel"] = "methanol"
    setup["burner_size"] = (
        "30.5 cm outer diameter overflow pan burner, 0.15 cm wall thickness, "
        "6.0 cm deep, operated at 1 cm rim height"
    )
    setup["heat_release_rate_kW"] = 21.3
    setup["fuel_feed_rate_cm3_s"] = 1.35


def parse_waterloo_acetone_setup(markdown: str, setup: dict[str, Any]) -> None:
    setup["fuel"] = "acetone"
    setup.setdefault("burner_size", "Waterloo liquid pool burner geometry not repeated in the acetone README")


def parse_fm_vertical_wall_setup(markdown: str, setup: dict[str, Any]) -> None:
    setup["fuel"] = ["methane", "ethane", "ethylene", "propylene"]
    setup["burner_size"] = (
        "array of 132 mm high by 380 mm wide water-cooled porous wall burner "
        "panels with a 660 mm high segmented heat-transfer plate"
    )
    setup["fuel_mass_flux_g_m2_s"] = {
        "minimum_luminous": 4.0,
        "documented_range": "4.41-62.18",
    }


def parse_jis_facade_setup(markdown: str, setup: dict[str, Any]) -> None:
    setup.setdefault("fuel", "gaseous facade calibration burner")
    setup["burner_size"] = "full-scale JIS A 1310 facade calibration apparatus"
    hrr_values = extract_hrr_values(markdown, None)
    if hrr_values:
        setup["heat_release_rate_kW"] = hrr_values


def unique_numbers(values: list[float]) -> list[float]:
    out: list[float] = []
    for value in values:
        if value not in out:
            out.append(value)
    return out


def slugify(value: str) -> str:
    value = value.lower()
    value = re.sub(r"[^a-z0-9]+", "_", value)
    return re.sub(r"_+", "_", value).strip("_")


def title_case(value: str) -> str:
    acronyms = {"fm", "umd", "nist", "jis", "sbi", "pmma"}
    words = re.split(r"[_\s]+", value)
    return " ".join(word.upper() if word.lower() in acronyms else word.capitalize() for word in words)


def first_heading(markdown: str) -> str | None:
    for line in markdown.splitlines():
        match = re.match(r"\s*#{1,3}\s+(.+?)\s*$", line)
        if not match:
            continue
        heading = markdown_to_text(match.group(1))
        if heading.lower() in {"experimental data", "scripts", "references"}:
            continue
        return heading
    return None


def sentence_candidates(markdown: str) -> list[str]:
    text = markdown_to_text(markdown)
    return [
        sentence.strip()
        for sentence in re.split(r"(?<=[.!?])\s+", text)
        if sentence.strip()
    ]


def extract_fuels(text: str) -> list[str]:
    fuels = []
    for fuel, pattern in FUEL_PATTERNS:
        if re.search(pattern, text, flags=re.IGNORECASE):
            fuels.append(fuel)
    return unique(fuels)


def extract_hrr_values(markdown: str, case_dir: Path | None) -> list[float]:
    values: list[float] = []
    for sentence in sentence_candidates(markdown):
        if not re.search(r"\b(?:HRR|heat[- ]release|fire size|heat release)\b", sentence, re.I):
            continue
        for amount, unit in re.findall(r"(\d+(?:\.\d+)?)\s*(MW|kW)\b", sentence, re.I):
            value = float(amount)
            if unit.lower() == "mw":
                value *= 1000
            values.append(round(value, 3))

    if case_dir:
        for csv_path in case_dir.rglob("*.csv"):
            for token in re.findall(r"(?<![A-Za-z0-9])(\d+(?:p\d+)?(?:\.\d+)?)_?kW\b", csv_path.name, re.I):
                values.append(float(token.replace("p", ".")))

    return unique_numbers(values)


def extract_size_sentence(markdown: str) -> str | None:
    keywords = re.compile(
        r"\b(?:burner|source|panel|facade|façade|wall|slot|pan|plume|opening|chamber|hood)\b",
        re.I,
    )
    dimensions = re.compile(
        r"\d+(?:\.\d+)?\s*(?:m|cm|mm|ft|in\.?)\b|"
        r"\d+(?:\.\d+)?\s*(?:m|cm|mm)\s*(?:diameter|wide|long|tall|high|thick|deep|square)",
        re.I,
    )
    for sentence in sentence_candidates(markdown):
        if keywords.search(sentence) and dimensions.search(sentence):
            return sentence[:420]
    return None


def extract_measurement_targets(markdown: str) -> list[str]:
    targets: list[str] = []
    patterns = [
        ("temperature", r"\btemperature|thermocouple\b"),
        ("velocity", r"\bvelocity|PIV\b"),
        ("heat flux", r"\bheat flux|radiative flux|radiation heat\b"),
        ("heat release rate", r"\bHRR|heat[- ]release rate\b"),
        ("flame height", r"\bflame height\b"),
        ("soot", r"\bsoot\b"),
        ("species", r"\bspecies|CO2|CO\b"),
        ("oxygen", r"\boxygen|O2\b"),
        ("radiance", r"\bradiance|radiometer\b"),
        ("flame probability", r"\bflame probability\b"),
    ]
    for target, pattern in patterns:
        if re.search(pattern, markdown, flags=re.IGNORECASE):
            targets.append(target)
    return targets


def extract_generic_tables(markdown: str, setup: dict[str, Any]) -> None:
    tables = parse_markdown_tables(markdown)
    for table in tables:
        if not table:
            continue
        header = [cell.lower() for cell in table[0]]
        if any("fuel" in cell for cell in header):
            fuel_index = next((i for i, cell in enumerate(header) if "fuel" in cell), None)
            if fuel_index is not None:
                fuels = []
                for row in table[1:]:
                    if len(row) > fuel_index:
                        fuel = clean_cell(row[fuel_index])
                        if fuel and fuel.lower() not in {"fuel", "-"}:
                            fuels.append(fuel)
                if fuels and "fuel" not in setup:
                    setup["fuel"] = unique(fuels)

        hrr_index = next(
            (
                i
                for i, cell in enumerate(header)
                if "kw" in cell and ("hrr" in cell or "heat" in cell or "q" in cell)
            ),
            None,
        )
        if hrr_index is not None:
            values = []
            for row in table[1:]:
                if len(row) > hrr_index:
                    value = number_from_cell(row[hrr_index])
                    if value is not None:
                        values.append(value)
            if values and "heat_release_rate_kW" not in setup:
                setup["heat_release_rate_kW"] = unique_numbers(values)


def extract_generic_setup(
    markdown: str,
    case_dir: Path | None = None,
    source_path: str = "",
) -> dict[str, Any]:
    path_text = source_path.replace("_", " ") + " " + (first_heading(markdown) or "")
    path_fuels = extract_fuels(path_text)
    text_for_fuels = markdown
    if case_dir:
        text_for_fuels += " " + " ".join(path.name for path in case_dir.rglob("*") if path.is_file())
    text_for_fuels += " " + path_text

    setup: dict[str, Any] = {}
    fuels = path_fuels or extract_fuels(text_for_fuels)
    if fuels:
        setup["fuel"] = fuels[0] if len(fuels) == 1 else fuels

    burner_size = extract_size_sentence(markdown)
    if burner_size:
        setup["burner_size"] = burner_size

    hrr_values = extract_hrr_values(markdown, case_dir)
    if hrr_values:
        setup["heat_release_rate_kW"] = hrr_values[0] if len(hrr_values) == 1 else hrr_values

    measurement_targets = extract_measurement_targets(markdown)
    if measurement_targets:
        setup["measurement_targets"] = measurement_targets

    extract_generic_tables(markdown, setup)
    return setup


def has_physical_parameters(setup: dict[str, Any]) -> bool:
    physical_keys = {
        "fuel",
        "burner_size",
        "heat_release_rate_kW",
        "test_matrix",
        "ambient_pressure_kPa",
        "oxygen_concentration_vol_percent",
        "hrrpua_kW_m2",
        "suppression_modes",
        "measurement_targets",
    }
    return any(key in setup and setup[key] not in (None, [], "") for key in physical_keys)


def extract_setup(
    case_id: str,
    markdown: str,
    fallback: dict[str, Any] | None = None,
    case_dir: Path | None = None,
    source_path: str = "",
) -> dict[str, Any]:
    setup = extract_generic_setup(markdown, case_dir=case_dir, source_path=source_path)
    for key, value in (fallback or {}).items():
        setup.setdefault(key, json.loads(json.dumps(value)))
    try:
        if case_id == "macfp_sandia_flames":
            parse_sandia_setup(markdown, setup)
        elif case_id == "macfp_mccaffrey_flames":
            parse_mccaffrey_setup(markdown, setup)
        elif case_id == "macfp_fm_burner_extinction":
            parse_fm_setup(markdown, setup)
        elif case_id == "macfp_umd_line_burner_extinction":
            parse_umd_setup(markdown, setup)
        elif case_id == "macfp_nist_pool_fires":
            parse_nist_setup(markdown, setup)
        elif case_id == "macfp_buoyant_plumes_sandia_helium_plume":
            parse_sandia_helium_setup(markdown, setup)
        elif case_id == "macfp_fire_growth_nist_parallel_panel":
            parse_nist_parallel_panel_setup(markdown, setup)
        elif case_id == "macfp_fire_growth_umd_sbi":
            parse_umd_sbi_setup(markdown, setup)
        elif case_id == "macfp_liquid_pool_fires_waterloo_methanol":
            parse_waterloo_methanol_setup(markdown, setup)
        elif case_id == "macfp_liquid_pool_fires_waterloo_acetone":
            parse_waterloo_acetone_setup(markdown, setup)
        elif case_id == "macfp_wall_fires_fm_vertical_wall_flames":
            parse_fm_vertical_wall_setup(markdown, setup)
        elif case_id == "macfp_wall_fires_jis_facade":
            parse_jis_facade_setup(markdown, setup)
    except Exception as exc:
        setup["extraction_warning"] = f"Fell back after parser error: {exc}"
    return setup


def list_case_doc_paths(case_dir: Path) -> list[str]:
    paths = []
    for relative in sorted(README_PARTS):
        path = case_dir / relative
        if path.is_file():
            paths.append(relative)

    for path in sorted(case_dir.rglob("README.md")):
        relative = path.relative_to(case_dir).as_posix()
        if relative in paths:
            continue
        if len(Path(relative).parts) > 2:
            continue
        if relative.startswith(("Computational_Results/", "Plots/")):
            continue
        paths.append(relative)
    return paths


def discover_case_dirs(repo_dir: Path) -> list[Path]:
    case_roots: dict[str, Path] = {}
    for readme in repo_dir.rglob("README.md"):
        try:
            relative = readme.relative_to(repo_dir)
        except ValueError:
            continue
        parts = relative.parts
        if len(parts) < 3 or parts[0] in IGNORED_TOP_LEVEL:
            continue
        case_root = repo_dir / parts[0] / parts[1]
        case_roots[case_root.relative_to(repo_dir).as_posix()] = case_root
    return [case_roots[key] for key in sorted(case_roots)]


def case_spec_from_dir(case_dir: Path, repo_dir: Path) -> tuple[dict[str, Any] | None, str | None]:
    source_path = case_dir.relative_to(repo_dir).as_posix()
    if source_path in CURATED_BY_SOURCE:
        return CURATED_BY_SOURCE[source_path], None

    doc_paths = list_case_doc_paths(case_dir)
    texts = [read_text(case_dir / relative) for relative in doc_paths]
    markdown = "\n\n".join(text for text in texts if text)
    if not markdown.strip():
        return None, f"{source_path}: no readable README metadata"

    title = first_heading(markdown) or title_case(Path(source_path).name)
    description = extract_description(markdown, title)
    setup = extract_generic_setup(markdown, case_dir=case_dir, source_path=source_path)
    if len(description) < 60:
        return None, f"{source_path}: description too short for validation gallery"
    if not has_physical_parameters(setup):
        return None, f"{source_path}: no usable physical parameters extracted"

    category = title_case(source_path.split("/")[0])
    return (
        {
            "case_id": f"macfp_{slugify(source_path)}",
            "title": title,
            "category": category,
            "source_path": source_path,
            "doc_paths": doc_paths,
            "image_preference": ["schematic", "geometry", "setup", "plan", "elevation"],
            "reference": f"MaCFP {source_path}",
            "fallback_setup": setup,
            "tags": [category.lower(), "macfp", "auto-discovered"],
        },
        None,
    )


def discover_case_specs(repo_dir: Path) -> tuple[list[dict[str, Any]], list[str]]:
    specs: list[dict[str, Any]] = []
    skipped: list[str] = []
    seen: set[str] = set()
    for case_dir in discover_case_dirs(repo_dir):
        spec, skip_reason = case_spec_from_dir(case_dir, repo_dir)
        if skip_reason:
            skipped.append(skip_reason)
            continue
        if spec and spec["source_path"] not in seen:
            specs.append(spec)
            seen.add(spec["source_path"])
    return specs, skipped


def image_score(path: Path, preferences: list[str]) -> tuple[int, str]:
    name = path.name.lower()
    for index, preference in enumerate(preferences):
        if preference.lower() in name:
            return index, name
    for index, token in enumerate(["schematic", "design", "plan", "elevation", "overview"]):
        if token in name:
            return 50 + index, name
    return 100, name


def project_relative(path: Path) -> str:
    return path.relative_to(PROJECT_ROOT).as_posix()


def copy_images(case_dir: Path, case_id: str, preferences: list[str]) -> list[str]:
    documentation_dir = case_dir / "Documentation"
    search_root = documentation_dir if documentation_dir.is_dir() else case_dir
    images = [
        path
        for path in search_root.rglob("*")
        if path.is_file() and path.suffix.lower() in IMAGE_EXTS
    ]
    images = sorted(images, key=lambda path: image_score(path, preferences))

    output_dir = ASSET_ROOT / case_id
    output_dir.mkdir(parents=True, exist_ok=True)

    copied: list[str] = []
    for image in images[:4]:
        destination = output_dir / image.name
        try:
            shutil.copy2(image, destination)
            copied.append(project_relative(destination))
        except Exception as exc:
            print(f"warning: could not copy {image}: {exc}", file=sys.stderr)
    return copied


def source_url(commit: str, source_path: str) -> str:
    ref = commit if commit != "unknown" else "master"
    return f"https://github.com/MaCFP/macfp-db/tree/{ref}/{source_path}"


def build_case(spec: dict[str, Any], repo_dir: Path, commit: str) -> dict[str, Any]:
    case_dir = repo_dir / spec["source_path"]
    if not case_dir.is_dir():
        raise FileNotFoundError(f"Missing MaCFP case directory: {case_dir}")

    texts = []
    readme_paths = []
    for relative_doc in spec["doc_paths"]:
        doc_path = case_dir / relative_doc
        text = read_text(doc_path)
        if text:
            texts.append(text)
            readme_paths.append(f"{spec['source_path']}/{relative_doc}")

    markdown = "\n\n".join(texts)
    description = extract_description(markdown, spec["title"])
    setup = extract_setup(
        spec["case_id"],
        markdown,
        spec.get("fallback_setup", {}),
        case_dir=case_dir,
        source_path=spec["source_path"],
    )
    images = copy_images(case_dir, spec["case_id"], spec["image_preference"])

    return {
        "case_id": spec["case_id"],
        "title": spec["title"],
        "category": spec["category"],
        "description": description,
        "experimental_setup": setup,
        "assets": {
            "schematic_image": images[0] if images else None,
            "images": images,
            "reference": spec["reference"],
            "source_repository": MACFP_URL,
            "source_commit": commit,
            "source_path": spec["source_path"],
            "source_url": source_url(commit, spec["source_path"]),
            "readme_paths": readme_paths,
        },
        "tags": spec["tags"],
    }


def build_registry(repo_dir: Path, max_cases: int | None = None) -> dict[str, Any]:
    commit = git_commit(repo_dir)
    cases = []
    warnings = []
    specs, skipped = discover_case_specs(repo_dir)
    if max_cases is not None:
        specs = specs[:max_cases]

    for spec in specs:
        try:
            cases.append(build_case(spec, repo_dir, commit))
        except Exception as exc:
            warning = f"{spec['case_id']}: {exc}"
            warnings.append(warning)
            print(f"warning: {warning}", file=sys.stderr)

    return {
        "schema_version": 1,
        "schema": {
            "case_id": "Unique stable identifier.",
            "title": "Human-readable experiment name.",
            "description": "Short description of the experiment objective and physics.",
            "category": "Scientific category or Commercial for injected benchmarks.",
            "experimental_setup": {
                "fuel": "Fuel or fuels used by the experiment.",
                "burner_size": "Burner/source size and geometry.",
                "heat_release_rate_kW": "Nominal heat release rate or test matrix values in kW.",
            },
            "assets": {
                "schematic_image": "Project-relative path to the primary copied diagram.",
                "reference": "Literature or source citation.",
            },
        },
        "source": {
            "name": "MaCFP Measurement and Computation of Fire Phenomena Database",
            "repository": MACFP_URL,
            "commit": commit,
            "repo_dir": str(repo_dir),
        },
        "generated_at": dt.datetime.now(dt.timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z"),
        "case_count": len(cases),
        "basic_case_count": len(cases),
        "commercial_case_count": 0,
        "warnings": warnings,
        "skipped_sources": skipped,
        "cases": cases,
    }


def write_registry(registry: dict[str, Any], output: Path) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(registry, indent=2) + "\n", encoding="utf-8")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo-dir", type=Path, default=DEFAULT_REPO_DIR)
    parser.add_argument("--output", type=Path, default=REGISTRY_PATH)
    parser.add_argument(
        "--max-cases",
        type=int,
        default=None,
        help="Optional debug limit; omitted means crawl every discoverable MaCFP case.",
    )
    parser.add_argument(
        "--refresh",
        action="store_true",
        help="Delete and re-clone the temporary MaCFP repository first.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    repo_dir = ensure_repo(args.repo_dir, args.refresh)
    registry = build_registry(repo_dir, max_cases=args.max_cases)
    write_registry(registry, args.output)
    print(f"Wrote {registry['case_count']} MaCFP cases to {args.output}")
    print(f"Copied assets under {ASSET_ROOT}")
    if registry["warnings"]:
        print("Warnings:")
        for warning in registry["warnings"]:
            print(f"- {warning}")
    if registry.get("skipped_sources"):
        print("Skipped sources:")
        for skipped in registry["skipped_sources"]:
            print(f"- {skipped}")
    return 0 if registry["case_count"] > 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
