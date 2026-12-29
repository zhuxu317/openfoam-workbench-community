#!/usr/bin/env python3
"""Read-only validation of installed, reviewable engineering data."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from core.device_presets import load_device_presets
from core.harness_context import HarnessError, available_harnesses, configuration_harness_inventory, harness_inventory
from core.case_preparation import profile_data


def main() -> int:
    rows, diagnostics = harness_inventory()
    configuration_packs, rule_diagnostics = configuration_harness_inventory()
    diagnostics.extend(rule_diagnostics)
    try:
        preparation = profile_data()
    except (OSError, ValueError) as exc:
        preparation = None
        diagnostics.append({'code': 'invalid_preparation_profiles', 'message': str(exc)})
    try:
        presets = load_device_presets()
    except HarnessError as exc:
        presets = {}
        diagnostics.append(exc.detail)
    print(json.dumps({"harnesses": [{key: row[key] for key in ("harness_id", "version", "definition_hash")}
                                    for row in available_harnesses(rows)],
                      "device_preset_count": len(presets.get("presets", [])),
                      "configuration_rule_count": sum(len(pack["rules"]) for pack in configuration_packs),
                      "preparation_profile_count": len(preparation.profiles) if preparation else 0,
                      "diagnostics": diagnostics}, indent=2))
    return 1 if diagnostics else 0


if __name__ == "__main__":
    raise SystemExit(main())
