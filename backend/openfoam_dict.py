from __future__ import annotations

import re
from dataclasses import dataclass


OPENFOAM_BANNER = r"""/*--------------------------------*- C++ -*----------------------------------*\
| =========                 |                                                 |
| \\      /  F ield         | OpenFOAM: The Open Source CFD Toolbox           |
|  \\    /   O peration     | Version:  v2206                                 |
|   \\  /    A nd           | Website:  www.openfoam.com                      |
|    \\/     M anipulation  |                                                 |
\*---------------------------------------------------------------------------*/"""

OPENFOAM_SEPARATOR = "// * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * //"
OPENFOAM_FOOTER = "// ************************************************************************* //"
HEADER_ORDER = ("version", "format", "class", "location", "object")


def _foamfile_span(text: str) -> tuple[int, int]:
    match = re.search(r"\bFoamFile\b", text)
    if not match:
        raise ValueError("OpenFOAM dictionary has no FoamFile header")
    opening = text.find("{", match.end())
    if opening < 0:
        raise ValueError("FoamFile header has no opening brace")
    depth = 0
    for index in range(opening, len(text)):
        if text[index] == "{":
            depth += 1
        elif text[index] == "}":
            depth -= 1
            if depth == 0:
                return match.start(), index + 1
    raise ValueError("FoamFile header has no closing brace")


def _header_entries(header: str) -> list[tuple[str, str]]:
    opening = header.find("{")
    closing = header.rfind("}")
    if opening < 0 or closing <= opening:
        raise ValueError("FoamFile header has invalid braces")

    entries: dict[str, str] = {}
    for statement in header[opening + 1:closing].split(";"):
        statement = statement.strip()
        if not statement:
            continue
        parts = statement.split(None, 1)
        if len(parts) != 2:
            raise ValueError(f"Invalid FoamFile header entry: {statement!r}")
        key, value = parts
        entries[key] = " ".join(value.split())
    if not {"version", "format", "class", "object"}.issubset(entries):
        raise ValueError("FoamFile header is missing required entries")
    ordered = [(key, entries.pop(key)) for key in HEADER_ORDER if key in entries]
    ordered.extend(entries.items())
    return ordered


def format_openfoam_dictionary(text: str) -> str:
    start, end = _foamfile_span(text)
    entries = _header_entries(text[start:end])
    header_lines = ["FoamFile", "{"]
    header_lines.extend(f"    {key:<12}{value};" for key, value in entries)
    header_lines.append("}")

    body_lines = text[end:].strip().splitlines()
    while body_lines and re.fullmatch(r"//(?: \*)+ //", body_lines[0].strip()):
        body_lines.pop(0)
    while body_lines and body_lines[-1].strip() == OPENFOAM_FOOTER:
        body_lines.pop()
    body = "\n".join(body_lines).strip()
    header = "\n".join(header_lines)
    result = f"{OPENFOAM_BANNER}\n{header}\n{OPENFOAM_SEPARATOR}\n"
    if body:
        result += f"\n{body}\n"
    return f"{result}\n{OPENFOAM_FOOTER}\n"


def format_generated_foam(text: str) -> str:
    """Lay out Workbench's literal dictionaries. Never rewrite arbitrary imported sources."""
    if any(marker in text for marker in ("//", "/*", "#", "$", "\x00")):
        return text
    lines, stack, pending = [], [], []
    mesh_lists = {"vertices", "blocks", "boundary", "faces"}
    inline_depth = 0

    def emit(row):
        if row in ("}", ");") and lines and lines[-1] == "":
            lines.pop()
        if not stack and row in (*mesh_lists, "functions", "boundaryField") and lines and lines[-1]:
            lines.append("")
        lines.append("    " * len(stack) + row)

    def flush():
        row = "".join(pending).strip()
        pending.clear()
        if row:
            emit(row)

    # Keep scheme names, vectors, units, quoted selectors and table values intact.
    # Only named mesh lists and brace-delimited dictionaries span multiple lines.
    tokens = re.compile(r'"(?:\\.|[^"\\])*"|[{}();\n]|[^{}();\n"]+')
    cursor = 0
    for token in tokens.finditer(text):
        if token.start() != cursor:
            return text
        cursor = token.end()
        part = token.group()
        if part == "{":
            flush()
            emit("{")
            stack.append("}")
        elif part == "}":
            flush()
            if not stack or stack.pop() != "}":
                return text
            emit("}")
            lines.append("")
        elif part == "(" and "".join(pending).strip() in mesh_lists:
            flush()
            emit("(")
            stack.append(")")
        elif part == ")" and not inline_depth and stack and stack[-1] == ")":
            flush()
            stack.pop()
            pending[:] = [")"]
        elif part == ";":
            pending.append(";")
            flush()
        elif part == "\n":
            if "".join(pending).strip() not in mesh_lists:
                flush()
        else:
            pending.append(part)
            if part == "(":
                inline_depth += 1
            elif part == ")":
                inline_depth -= 1
                if not inline_depth and stack and stack[-1] == ")" and "".join(pending).strip().startswith("("):
                    flush()
    if cursor != len(text) or stack or inline_depth:
        return text
    flush()
    return "\n".join(lines).rstrip() + "\n"


@dataclass(frozen=True)
class _EvidenceToken:
    text: str
    start: int
    end: int
    line: int


def dictionary_evidence(text: str, *, block_spans: bool = False) -> dict:
    """Observe literal entries without evaluating OpenFOAM function entries.

    This bounded lexer is not a substitute for native dictionary validation.
    Includes/macros remain unresolved, even if their target happens to exist.
    """
    tokens, issues, entries, blocks = [], [], [], []
    offset, line = 0, 1
    while offset < len(text):
        start, start_line = offset, line
        char = text[offset]
        if char.isspace():
            line += char == "\n"
            offset += 1
            continue
        if text.startswith("//", offset):
            end = text.find("\n", offset)
            offset = len(text) if end < 0 else end
            continue
        if text.startswith("/*", offset):
            end = text.find("*/", offset + 2)
            if end < 0:
                issues.append({"code": "unterminated_comment", "line": line})
                break
            offset = end + 2
            line += text[start:offset].count("\n")
            continue
        if char == "#":
            if text.startswith("#{", offset):
                end = text.find("#}", offset + 2)
                offset = len(text) if end < 0 else end + 2
                code = "dynamic_code" if end >= 0 else "unterminated_code"
            else:
                end = text.find("\n", offset)
                offset = len(text) if end < 0 else end
                code = "function_entry"
            issues.append({"code": code, "line": line, "expression": text[start:offset][:512]})
            line += text[start:offset].count("\n")
            tokens.append(_EvidenceToken("#unresolved", start, offset, start_line))
            continue
        if char == '"':
            offset += 1
            while offset < len(text):
                if text[offset] == "\\":
                    offset += 2
                elif text[offset] == '"':
                    offset += 1
                    break
                else:
                    offset += 1
            if offset > len(text) or text[offset - 1:offset] != '"':
                issues.append({"code": "unterminated_string", "line": start_line})
            offset = min(offset, len(text))
        elif char in "{};()[]":
            offset += 1
        else:
            offset += 1
            while offset < len(text) and not text[offset].isspace() and text[offset] not in '{};()[]"':
                if text.startswith(("//", "/*"), offset):
                    break
                offset += 1
        raw = text[start:offset]
        if "$" in raw:
            issues.append({"code": "macro", "line": start_line, "expression": raw[:512]})
        tokens.append(_EvidenceToken(raw, start, offset, start_line))
        line += raw.count("\n")
        if len(tokens) > 100_000:
            issues.append({"code": "token_limit", "line": line})
            break

    def consume(index: int, path: list[str], depth: int) -> int:
        if depth > 64:
            issues.append({"code": "nesting_limit", "line": tokens[index].line})
            return len(tokens)
        keys = set()
        while index < len(tokens):
            token = tokens[index]
            if token.text == "}":
                if depth == 0:
                    issues.append({"code": "unexpected_close", "line": token.line})
                return index + 1
            if token.text in {";", "#unresolved"}:
                index += 1
                continue
            key = token.text.strip('"')
            index += 1
            # Scheme keys such as div(phi,U) have no intervening whitespace.
            while index < len(tokens) and tokens[index - 1].end == tokens[index].start and tokens[index].text not in "{};":
                key += tokens[index].text
                index += 1
            if key in keys:
                issues.append({"code": "duplicate_entry", "line": token.line, "path": path + [key]})
            keys.add(key)
            if index < len(tokens) and tokens[index].text == "{":
                block = {"path": path + [key], "line": token.line}
                blocks.append(block)
                opening = tokens[index]
                index = consume(index + 1, path + [key], depth + 1)
                if block_spans and tokens[index - 1].text == "}":
                    closing = tokens[index - 1]
                    block.update(start=token.start, body_start=opening.end, body_end=closing.start, end=closing.end,
                                 quoted=token.text.startswith('"'))
                continue
            values, stack = [], []
            while index < len(tokens):
                value = tokens[index]
                if value.text == ";" and not stack:
                    index += 1
                    break
                if value.text == "}" and not stack:
                    issues.append({"code": "missing_semicolon", "line": token.line, "path": path + [key]})
                    break
                if value.text in {"(", "[", "{"}:
                    stack.append(value.text)
                elif value.text in {")", "]", "}"}:
                    if not stack or stack[-1] != {")": "(", "]": "[", "}": "{"}[value.text]:
                        issues.append({"code": "unbalanced_value", "line": value.line})
                    else:
                        stack.pop()
                values.append(value)
                index += 1
            else:
                issues.append({"code": "missing_semicolon", "line": token.line, "path": path + [key]})
            if stack:
                issues.append({"code": "unbalanced_value", "line": token.line})
            if values:
                entries.append({
                    "path": path + [key], "line": token.line,
                    "value": " ".join(value.text for value in values),
                    "literal": not any("$" in value.text or value.text == "#unresolved" for value in values),
                })
        if depth:
            issues.append({"code": "unclosed_dictionary", "path": path})
        return index

    consume(0, [], 0)
    return {"entries": entries, "blocks": blocks, "unresolved": issues,
            "status": "partial" if issues else "literal_entries_observed",
            "native_validation": "not_checked"}
