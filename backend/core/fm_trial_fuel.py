"""Source-backed C2H4 pilot conversion for the FM v2306 single-fuel trial."""

from __future__ import annotations

import math
import re
import subprocess
from pathlib import Path


_STOICH = {"C2H4": 1, "O2": 3, "CO2": -2, "H2O": -2}
_T_STANDARD = 298.15
_R_MOLAR = 8.31446261815324


def _entry(path: Path, key: str, foam_dictionary: str) -> str:
    result = subprocess.run(
        [foam_dictionary, str(path), "-entry", key, "-value"],
        capture_output=True, text=True, check=False, timeout=20,
    )
    if result.returncode:
        raise ValueError(f"foamDictionary could not read {key}: {result.stderr[-1000:]}")
    return result.stdout.strip()


def _low_coefficients(text: str) -> tuple[float, ...]:
    match = re.fullmatch(r"\(\s*([^()]*)\s*\)", text)
    if not match:
        raise ValueError("expected seven NASA low-temperature coefficients")
    values = tuple(float(part) for part in match.group(1).split())
    if len(values) != 7 or not all(math.isfinite(v) for v in values):
        raise ValueError("expected seven finite NASA coefficients")
    return values


def _molar_enthalpy(coefficients: tuple[float, ...], temperature: float) -> float:
    a = coefficients
    return _R_MOLAR * (
        a[0] * temperature + a[1] * temperature**2 / 2
        + a[2] * temperature**3 / 3 + a[3] * temperature**4 / 4
        + a[4] * temperature**5 / 5 + a[5]
    )


def c2h4_heat_of_combustion(
    thermo_file: Path, reactions_file: Path, foam_dictionary: str = "foamDictionary"
) -> float:
    """Match singleStepReactingMixture's 298.15 K heat-of-combustion basis."""
    reaction = _entry(reactions_file, "reactions", foam_dictionary)
    if not re.search(r"C2H4\s*\+\s*3O2\s*\+\s*11\.28N2\s*=\s*2CO2\s*\+\s*2H2O\s*\+\s*11\.28N2", reaction):
        raise ValueError("expected FM burningBoxesSuppression C2H4 reaction")
    molar = {}
    for species in _STOICH:
        coeffs = _low_coefficients(_entry(thermo_file, f"{species}.thermodynamics.lowCpCoeffs", foam_dictionary))
        molar[species] = _molar_enthalpy(coeffs, _T_STANDARD)
    mol_weight = float(_entry(thermo_file, "C2H4.specie.molWeight", foam_dictionary))
    if not math.isfinite(mol_weight) or mol_weight <= 0:
        raise ValueError("invalid C2H4 molWeight")
    heat = sum(_STOICH[species] * molar[species] for species in _STOICH) / (mol_weight / 1000)
    if not math.isfinite(heat) or heat <= 0:
        raise ValueError("invalid derived C2H4 heat of combustion")
    return heat


def pilot_mass_rate(power_w: float, heat_j_kg: float) -> float:
    if not math.isfinite(power_w) or power_w <= 0 or not math.isfinite(heat_j_kg) or heat_j_kg <= 0:
        raise ValueError("positive finite power and heat of combustion required")
    return power_w / heat_j_kg


def c2h4_sensible_enthalpy(
    thermo_file: Path, temperature_k: float, foam_dictionary: str = "foamDictionary"
) -> float:
    """Fuel Hs(T) on FM janafThermo's 298.15 K sensibleEnthalpy basis."""
    if not math.isfinite(temperature_k) or not 200 <= temperature_k <= 6000:
        raise ValueError("C2H4 temperature outside FM JANAF range")
    common = float(_entry(thermo_file, "C2H4.thermodynamics.Tcommon", foam_dictionary))
    mol_weight = float(_entry(thermo_file, "C2H4.specie.molWeight", foam_dictionary))
    if not math.isfinite(mol_weight) or mol_weight <= 0:
        raise ValueError("invalid C2H4 molWeight")
    low = _low_coefficients(_entry(thermo_file, "C2H4.thermodynamics.lowCpCoeffs", foam_dictionary))
    high = _low_coefficients(_entry(thermo_file, "C2H4.thermodynamics.highCpCoeffs", foam_dictionary))
    current = low if temperature_k < common else high
    result = (_molar_enthalpy(current, temperature_k) - _molar_enthalpy(low, _T_STANDARD)) / (mol_weight / 1000)
    if not math.isfinite(result):
        raise ValueError("invalid C2H4 sensible enthalpy")
    return result
