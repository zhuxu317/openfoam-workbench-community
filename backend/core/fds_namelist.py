from __future__ import annotations

import re
from typing import Any


def parse_namelists(source: str) -> list[tuple[str, dict[str, Any]]]:
    cleaned = "\n".join(strip_comment(line) for line in source.splitlines())
    records: list[tuple[str, dict[str, Any]]] = []
    for match in re.finditer(r"&([A-Za-z0-9_]+)\b(.*?)/", cleaned, re.DOTALL):
        name = match.group(1).upper()
        body = match.group(2)
        keys = list(
            re.finditer(
                r"([A-Za-z][A-Za-z0-9_]*(?:\(\d+\))?)\s*=",
                body,
            )
        )
        values: dict[str, Any] = {}
        for index, key_match in enumerate(keys):
            start = key_match.end()
            end = keys[index + 1].start() if index + 1 < len(keys) else len(body)
            raw = body[start:end].strip().rstrip(",").strip()
            values[key_match.group(1).upper()] = parse_value(raw)
        records.append((name, values))
    return records


def strip_comment(line: str) -> str:
    quote = None
    for index, character in enumerate(line):
        if character in {"'", '"'}:
            quote = None if quote == character else character if quote is None else quote
        elif character == "!" and quote is None:
            return line[:index]
    return line


def parse_value(raw: str) -> Any:
    parts = [part.strip() for part in raw.split(",") if part.strip()]
    parsed = [parse_atom(part) for part in parts]
    return parsed[0] if len(parsed) == 1 else parsed


def parse_atom(value: str) -> Any:
    if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
        return value[1:-1]
    if value.upper() in {".TRUE.", ".FALSE."}:
        return value.upper() == ".TRUE."
    try:
        return float(value.replace("D", "E").replace("d", "e"))
    except ValueError:
        return value


def number(value: Any, field: str) -> float:
    if isinstance(value, (int, float)):
        return float(value)
    raise ValueError(f"FDS {field} must be numeric")


def optional_number(value: Any, field: str) -> float | None:
    return None if value is None else number(value, field)


def numeric_tuple(value: Any, size: int, field: str) -> tuple[float, ...]:
    values = value if isinstance(value, list) else [value]
    if len(values) != size:
        raise ValueError(f"FDS {field} requires {size} values")
    return tuple(number(item, field) for item in values)


def optional_numeric_tuple(
    value: Any,
    size: int,
    field: str,
) -> tuple[float, ...] | None:
    return None if value is None else numeric_tuple(value, size, field)
