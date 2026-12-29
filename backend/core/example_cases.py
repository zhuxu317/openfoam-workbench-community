from __future__ import annotations

import hashlib
import json
import os
import tempfile
import threading
from pathlib import Path

from core.config import PROJECT_ROOT


SCHEMA_VERSION = 1
REGISTRY_PATH = PROJECT_ROOT / "data" / ".prepfoam-cache" / "gallery" / "example-cases.json"
COVERS_ROOT = REGISTRY_PATH.parent / "covers"
_REGISTRY_LOCK = threading.RLock()


def _empty_state() -> dict:
    return {
        "schema_version": SCHEMA_VERSION,
        "entries": {},
        "favorites": [],
        "hidden_builtin": [],
    }


def load_example_case_state(path: Path | None = None) -> dict:
    registry = path or REGISTRY_PATH
    try:
        raw = json.loads(registry.read_text())
    except (OSError, json.JSONDecodeError, TypeError):
        return _empty_state()
    if not isinstance(raw, dict):
        return _empty_state()
    state = _empty_state()
    if raw.get("schema_version") == SCHEMA_VERSION:
        entries = raw.get("entries", {})
        favorites = raw.get("favorites", [])
        hidden_builtin = raw.get("hidden_builtin", [])
        state["entries"] = {
            str(key): value
            for key, value in (entries.items() if isinstance(entries, dict) else [])
            if isinstance(value, dict)
        }
        state["favorites"] = sorted({
            str(key) for key in favorites if isinstance(key, str)
        }) if isinstance(favorites, list) else []
        state["hidden_builtin"] = sorted({
            str(key) for key in hidden_builtin if isinstance(key, str)
        }) if isinstance(hidden_builtin, list) else []
    return state


def _write_state(state: dict, path: Path | None = None) -> None:
    registry = path or REGISTRY_PATH
    registry.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(state, indent=2, sort_keys=True) + "\n"
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{registry.name}.",
        dir=registry.parent,
        text=True,
    )
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "w") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        temporary.replace(registry)
    finally:
        temporary.unlink(missing_ok=True)


def example_case_key(_source_type: str, source_path: str) -> str:
    identity = str(Path(source_path).expanduser().resolve())
    digest = hashlib.sha256(identity.encode()).hexdigest()[:16]
    return f"user_case_{digest}"


def upsert_example_case(entry: dict, path: Path | None = None) -> dict:
    source_type = str(entry.get("source_type") or "case")
    source_path = str(entry.get("case_path") or "")
    key = str(entry.get("key") or example_case_key(source_type, source_path))
    stored = {
        **entry,
        "key": key,
        "origin": "user",
        "removable": True,
    }
    with _REGISTRY_LOCK:
        state = load_example_case_state(path)
        state["entries"][key] = stored
        state["hidden_builtin"] = [item for item in state["hidden_builtin"] if item != key]
        _write_state(state, path)
    return stored


def set_example_case_favorite(
    key: str,
    favorite: bool,
    path: Path | None = None,
    *,
    builtin: bool = False,
) -> dict:
    with _REGISTRY_LOCK:
        state = load_example_case_state(path)
        if key not in state["entries"] and not builtin:
            return {"key": key, "favorite": favorite, "found": False}
        favorites = set(state["favorites"])
        if favorite:
            favorites.add(key)
        else:
            favorites.discard(key)
        state["favorites"] = sorted(favorites)
        _write_state(state, path)
    return {"key": key, "favorite": favorite, "found": True}


def remove_example_case(
    key: str,
    path: Path | None = None,
    *,
    builtin: bool = False,
) -> dict:
    with _REGISTRY_LOCK:
        state = load_example_case_state(path)
        removed_user_entry = state["entries"].pop(key, None) is not None
        if not removed_user_entry and not builtin:
            return {
                "key": key,
                "found": False,
                "removed_user_entry": False,
                "hidden_builtin": False,
                "deleted_from_disk": False,
            }
        state["favorites"] = [item for item in state["favorites"] if item != key]
        if not removed_user_entry:
            state["hidden_builtin"] = sorted({*state["hidden_builtin"], key})
        _write_state(state, path)
    return {
        "key": key,
        "found": True,
        "removed_user_entry": removed_user_entry,
        "hidden_builtin": not removed_user_entry,
        "deleted_from_disk": False,
    }


def restore_builtin_example_case(key: str, path: Path | None = None) -> dict:
    with _REGISTRY_LOCK:
        state = load_example_case_state(path)
        state["hidden_builtin"] = [item for item in state["hidden_builtin"] if item != key]
        _write_state(state, path)
    return {"key": key, "hidden": False}


def merge_example_case_cards(cards: list[dict], path: Path | None = None) -> tuple[list[dict], list[str]]:
    state = load_example_case_state(path)
    hidden = set(state["hidden_builtin"])
    favorites = set(state["favorites"])
    merged = []
    for card in cards:
        key = str(card.get("key") or "")
        if key in hidden:
            continue
        merged.append({
            **card,
            "favorite": key in favorites,
            "origin": card.get("origin") or "builtin",
            "removable": bool(card.get("removable", True)),
        })
    for key, entry in state["entries"].items():
        merged.append({**entry, "favorite": key in favorites})
    merged.sort(key=lambda card: (not card.get("favorite", False), str(card.get("name", "")).lower()))
    return merged, sorted(hidden)
