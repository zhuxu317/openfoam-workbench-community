from __future__ import annotations

import array
import json
import tempfile
import unittest
from pathlib import Path

from scripts.regularize_restart_mass_fractions import (
    parse_scalar_field,
    regularize_restart,
    regularized_columns,
)


def field_payload(name: str, values: list[float], binary: bool) -> bytes:
    field_format = "binary" if binary else "ascii"
    header = f"""FoamFile
{{
    version 2.0;
    format {field_format};
    arch \"LSB;label=32;scalar=64\";
    class volScalarField;
    object {name};
}}
dimensions [0 0 0 0 0 0 0];
internalField nonuniform List<scalar>
{len(values)}
(""".encode()
    if binary:
        packed = array.array("d", values).tobytes()
        body = b"\n" + packed
    else:
        body = ("\n" + "\n".join(map(str, values)) + "\n").encode()
    return header + body + b"\n);\nboundaryField {}\n"


class RestartMassFractionRegularizationTests(unittest.TestCase):
    def test_regularization_floors_and_normalizes_each_cell(self) -> None:
        output, stats = regularized_columns(
            [[0.0, 0.5], [0.0, 0.25], [1.0, 0.25]], 1e-12
        )
        for values in zip(*output):
            self.assertAlmostEqual(sum(values), 1.0, places=15)
            self.assertTrue(all(value >= 1e-12 / (1 + 2e-12) for value in values))
        self.assertEqual(stats["changed_cells"], 1)
        self.assertLessEqual(stats["max_absolute_delta"], 2.1e-12)

    def test_ascii_and_binary_round_trip(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for binary in (False, True):
                path = root / f"field-{binary}"
                path.write_bytes(field_payload(path.name, [0.0, 0.25, 1.0], binary))
                parsed = parse_scalar_field(path)
                self.assertEqual(parsed.values, [0.0, 0.25, 1.0])
                path.write_bytes(parsed.rendered([1e-12, 0.25, 1 - 1e-12]))
                self.assertEqual(
                    parse_scalar_field(path).values,
                    [1e-12, 0.25, 1 - 1e-12],
                )

    def test_case_operation_writes_hash_manifest_and_preserves_backup(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            case = Path(temporary) / "case"
            (case / "system").mkdir(parents=True)
            (case / "system" / "controlDict").write_text("application fireFoam;\n")
            fields = case / "12.5" / "solid"
            fields.mkdir(parents=True)
            for name, values in {
                "A": [0.0, 0.5],
                "B": [0.0, 0.5],
                "C": [1.0, 0.0],
            }.items():
                (fields / name).write_bytes(field_payload(name, values, True))
            backup = case / "results" / "backup"
            manifest = case / "results" / "regularization.json"
            payload = regularize_restart(
                case, "12.5", "solid", ["A", "B", "C"], 1e-12, backup, manifest
            )
            self.assertEqual(payload["classification"], "numerical restart regularization; not calibration")
            self.assertEqual(json.loads(manifest.read_text())["statistics"]["cell_count"], 2)
            self.assertEqual(parse_scalar_field(backup / "A").values, [0.0, 0.5])
            self.assertNotEqual(
                payload["files_before"]["A"]["sha256"],
                payload["files_after"]["A"]["sha256"],
            )

    def test_rejects_negative_or_zero_sum_columns(self) -> None:
        with self.assertRaisesRegex(ValueError, "non-negative"):
            regularized_columns([[1.1], [-0.1]], 1e-12)
        with self.assertRaisesRegex(ValueError, "non-positive sum"):
            regularized_columns([[0.0], [0.0]], 1e-12)


if __name__ == "__main__":
    unittest.main()
