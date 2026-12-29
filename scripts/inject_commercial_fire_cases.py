#!/usr/bin/env python3
"""Inject high-value commercial fire benchmark scenarios into the registry."""

from __future__ import annotations

import argparse
import datetime as dt
import json
from pathlib import Path
from typing import Any


PROJECT_ROOT = Path(__file__).resolve().parents[1]
REGISTRY_PATH = PROJECT_ROOT / "backend/core/fire_validation_registry.json"


COMMERCIAL_CASES: list[dict[str, Any]] = [
    {
        "case_id": "commercial_urban_fire_spread",
        "title": "城市群风场与火灾蔓延 (Urban Fire Spread)",
        "category": "Commercial",
        "case_type": "commercial_benchmark",
        "description": (
            "大尺度城市地形下的火灾蔓延模拟，面向工业园区、仓储群、港区和 "
            "wildland-urban interface 风险评估。场景重点是大气边界层 (ABL)、"
            "建筑群尾流、复杂地形粗糙度和高温火羽流的耦合。"
        ),
        "experimental_setup": {
            "fuel": [
                "urban combustible load",
                "warehouse contents",
                "vegetation or facade fuel packages",
            ],
            "burner_size": "multi-source urban fire domain larger than 500 m",
            "heat_release_rate_kW": [50000, 250000],
            "geometry_scale_m": {
                "minimum_domain_length": 500,
                "typical_domain_length": "500-2000",
                "building_height_range": "5-150",
            },
            "mesh_requirements": {
                "generator": "snappyHexMesh",
                "expected_cells": "50M-300M+ for production-scale studies",
                "features": [
                    "terrain STL",
                    "building massing",
                    "local refinement around ignition zones and plume cores",
                ],
            },
            "physics": [
                "atmospheric boundary layer inlet",
                "wind-driven flame spread",
                "building wake recirculation",
                "thermal plume rise",
                "radiative heat transfer to exposed assets",
            ],
            "validation_targets": [
                "wind-speed amplification between buildings",
                "plume impingement height",
                "downwind heat flux footprint",
                "fire spread arrival time",
            ],
            "prepfoam_capability": [
                "large STL cleanup and meshing",
                "ABL boundary condition setup",
                "multi-source HRR scheduling",
                "GPU/browser inspection of city-scale results",
            ],
        },
        "assets": {
            "schematic_image": None,
            "images": [],
            "reference": "prepFOAM commercial benchmark definition for FM Global demonstration",
            "source_repository": None,
            "source_commit": None,
            "source_path": "Commercial/Urban_Fire_Spread",
            "source_url": None,
            "readme_paths": [],
        },
        "tags": ["commercial", "urban fire", "ABL", "snappyHexMesh", "large scale"],
    },
    {
        "case_id": "commercial_multi_room_compartment_fire",
        "title": "高层/多房间复杂建筑火灾 (Multi-room Compartment Fire)",
        "category": "Commercial",
        "case_type": "commercial_benchmark",
        "description": (
            "真实建筑内部的火灾演化模拟，用于预测烟气蔓延路径、通风控制燃烧、"
            "轰燃 (Flashover) 阈值以及机械排烟系统的有效性。场景强调复杂内墙、"
            "门窗洞口、竖井和 HVAC 路径对火灾发展的影响。"
        ),
        "experimental_setup": {
            "fuel": [
                "furnishing fuel package",
                "polyurethane foam",
                "wood/plastic office contents",
            ],
            "burner_size": "multi-room building floor plate with many ventilation openings",
            "heat_release_rate_kW": [1000, 10000],
            "geometry_scale_m": {
                "floor_plate": "50-150 m",
                "room_count": "10-100+",
                "vertical_shafts": "stairs, atria, elevator shafts, smoke exhaust ducts",
            },
            "ventilation_control": {
                "openings": "doors, windows, leakage paths, smoke dampers",
                "regime": "ventilation-controlled to fuel-controlled transition",
            },
            "physics": [
                "multi-compartment smoke transport",
                "flashover threshold prediction",
                "radiation feedback to room contents",
                "mechanical exhaust and makeup air interaction",
                "layered smoke and tenability metrics",
            ],
            "validation_targets": [
                "upper-layer temperature",
                "smoke layer height",
                "doorway mass flow",
                "flashover timing",
                "exhaust capture efficiency",
            ],
            "prepfoam_capability": [
                "complex internal CAD meshing",
                "ventilation boundary condition authoring",
                "room and corridor monitor placement",
                "scenario comparison for smoke-control design",
            ],
        },
        "assets": {
            "schematic_image": None,
            "images": [],
            "reference": "prepFOAM commercial benchmark definition for FM Global demonstration",
            "source_repository": None,
            "source_commit": None,
            "source_path": "Commercial/Multi_Room_Compartment_Fire",
            "source_url": None,
            "readme_paths": [],
        },
        "tags": ["commercial", "compartment fire", "flashover", "smoke control"],
    },
    {
        "case_id": "commercial_data_center_thermal_runaway",
        "title": "数据中心热失控与火灾 (Data Center Thermal Runaway)",
        "category": "Commercial",
        "case_type": "commercial_benchmark",
        "description": (
            "高密度算力中心在 HVAC 失效、机柜过载或电池热失控条件下的极速升温"
            "与火灾预警模拟。场景面向数据中心风险评估，关注阵列机柜热羽流、"
            "冷/热通道短路、UPS 或储能电池热失控传播以及早期报警阈值。"
        ),
        "experimental_setup": {
            "fuel": [
                "server rack polymer/electrical load",
                "lithium-ion UPS battery modules",
                "cable insulation",
            ],
            "burner_size": "high-density rack array with distributed heat sources",
            "heat_release_rate_kW": [100, 5000],
            "geometry_scale_m": {
                "data_hall": "20-100 m",
                "rack_count": "50-1000+",
                "rack_heat_load_kW": "10-80 per rack",
            },
            "thermal_sources": {
                "normal_it_load": "distributed rack heat release",
                "failure_modes": [
                    "HVAC loss",
                    "fan failure",
                    "battery thermal runaway",
                    "localized electrical fire",
                ],
            },
            "physics": [
                "conjugate heat transfer",
                "forced convection through rack arrays",
                "buoyant hot-aisle plume formation",
                "thermal runaway propagation",
                "smoke transport under HVAC transients",
            ],
            "validation_targets": [
                "rack inlet temperature exceedance",
                "hot aisle recirculation",
                "detector activation time",
                "battery module propagation threshold",
                "suppression airflow interference",
            ],
            "prepfoam_capability": [
                "dense array geometry authoring",
                "distributed source scheduling",
                "HVAC boundary condition sweeps",
                "thermal alarm monitor generation",
            ],
        },
        "assets": {
            "schematic_image": None,
            "images": [],
            "reference": "prepFOAM commercial benchmark definition for FM Global demonstration",
            "source_repository": None,
            "source_commit": None,
            "source_path": "Commercial/Data_Center_Thermal_Runaway",
            "source_url": None,
            "readme_paths": [],
        },
        "tags": ["commercial", "data center", "thermal runaway", "CHT", "HVAC"],
    },
]


def load_registry(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def update_counts(registry: dict[str, Any]) -> None:
    cases = registry.get("cases", [])
    commercial = [
        case
        for case in cases
        if case.get("category") == "Commercial"
        or case.get("case_type") == "commercial_benchmark"
    ]
    registry["case_count"] = len(cases)
    registry["commercial_case_count"] = len(commercial)
    registry["basic_case_count"] = len(cases) - len(commercial)


def inject_cases(registry: dict[str, Any]) -> dict[str, Any]:
    commercial_ids = {case["case_id"] for case in COMMERCIAL_CASES}
    existing = [
        case
        for case in registry.get("cases", [])
        if case.get("case_id") not in commercial_ids
    ]
    registry["cases"] = COMMERCIAL_CASES + existing
    registry["commercial_source"] = {
        "name": "prepFOAM commercial fire benchmark scenarios",
        "count": len(COMMERCIAL_CASES),
    }
    registry["commercial_injected_at"] = (
        dt.datetime.now(dt.timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )
    update_counts(registry)
    return registry


def write_registry(path: Path, registry: dict[str, Any]) -> None:
    path.write_text(json.dumps(registry, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--registry", type=Path, default=REGISTRY_PATH)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    registry = inject_cases(load_registry(args.registry))
    write_registry(args.registry, registry)
    print(
        f"Injected {registry['commercial_case_count']} commercial cases; "
        f"{registry['basic_case_count']} MaCFP cases remain."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
