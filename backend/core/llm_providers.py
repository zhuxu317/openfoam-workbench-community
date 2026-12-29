"""Codex CLI integration, model discovery and cancellation."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol, runtime_checkable

from fastapi import HTTPException


@dataclass
class ChatMessage:
    role: str        # "system" | "user" | "assistant"
    content: str


@runtime_checkable
class LLMProvider(Protocol):
    """All providers share this interface."""
    name: str
    label: str       # short label shown in the UI

    def complete(self, system: str, history: list[ChatMessage],
                 timeout: int = 180, cancel_key: str | None = None,
                 model: str | None = None,
                 reasoning_effort: str | None = None,
                 fast_mode: bool = False,
                 image_paths: list[str] | None = None) -> str:
        """Take a system prompt + chat history, return assistant text.

        `cancel_key`, when set, registers the underlying subprocess/request
        so an out-of-band `cancel_active(key)` call can terminate Codex.
        """
        ...


# ---------------------------------------------------------------------------
# Cross-provider cancellation — keyed process registry.
# Reference generation (and any long-running LLM call) can pass a key
# (typically the case_name) so the frontend can hit /openscad/cancel_generate
# and terminate the still-running subprocess without racing GC.
# ---------------------------------------------------------------------------
_active_procs_lock = threading.Lock()
_active_procs: dict[str, subprocess.Popen] = {}


def _register_proc(key: str, proc: subprocess.Popen) -> None:
    with _active_procs_lock:
        # If a stale entry exists (previous cancel), replace it.
        _active_procs[key] = proc


def _unregister_proc(key: str, proc: subprocess.Popen | None = None) -> None:
    with _active_procs_lock:
        cur = _active_procs.get(key)
        if proc is None or cur is proc:
            _active_procs.pop(key, None)


def cancel_active(key: str) -> bool:
    """Terminate any active subprocess registered under `key`. Returns
    True if a process was found (whether or not the kill succeeded)."""
    with _active_procs_lock:
        proc = _active_procs.pop(key, None)
    if proc is None:
        return False
    try:
        proc.terminate()
        try:
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=2)
    except Exception:
        pass
    return True


# ---- Local Codex CLI ------------------------------------------------------

class CodexProvider:
    """Subprocess shell-out to OpenAI Codex CLI.

    Usage: `codex exec -` with the prompt supplied on stdin.
    Plain text output on stdout; the user's Codex subscription covers it.
    """

    name = "codex"
    supports_image_references = True
    label = "Codex (local)"

    def __init__(self, binary: str) -> None:
        self._binary = binary

    @property
    def label_with_model(self) -> str:
        return f"Codex · {self.default_model}"

    @property
    def models(self) -> list[dict]:
        return _codex_model_catalog()

    @property
    def default_model(self) -> str:
        configured = _codex_config().get("model")
        available = {entry["id"] for entry in self.models}
        if configured in available:
            return configured
        return self.models[0]["id"] if self.models else ""

    @property
    def default_reasoning_effort(self) -> str:
        selected = next((entry for entry in self.models if entry["id"] == self.default_model), None)
        if not selected:
            return "xhigh"
        supported = selected.get("reasoning_efforts", [])
        return "xhigh" if "xhigh" in supported else selected.get("default_reasoning_effort", "medium")

    def complete(self, system: str, history: list[ChatMessage],
                 timeout: int = 180, cancel_key: str | None = None,
                 model: str | None = None,
                 reasoning_effort: str | None = None,
                 fast_mode: bool = False,
                 image_paths: list[str] | None = None) -> str:
        parts = [f"<SYSTEM_PROMPT>\n{system}\n</SYSTEM_PROMPT>", ""]
        for m in history:
            tag = m.role.upper()
            parts.append(f"<{tag}>")
            parts.append(m.content)
            parts.append(f"</{tag}>")
        prompt = "\n".join(parts)

        selected_model, selected_effort, selected_fast = self.resolve_options(
            model, reasoning_effort, fast_mode,
        )
        def run_once() -> tuple[str, str, int]:
            command = [self._binary, "exec", "--ephemeral"]
            if selected_model:
                command.extend(["--model", selected_model])
            if selected_effort:
                command.extend(["-c", f'model_reasoning_effort="{selected_effort}"'])
            if selected_fast:
                command.extend(["-c", 'service_tier="fast"'])
            for image_path in image_paths or []:
                command.extend(["--image", str(Path(image_path).resolve())])
            command.append("-")
            proc = subprocess.Popen(
                command,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            )
            if cancel_key:
                _register_proc(cancel_key, proc)
            try:
                try:
                    output, errors = proc.communicate(input=prompt, timeout=timeout)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.communicate()
                    raise RuntimeError(f"Codex timeout after {timeout}s")
            finally:
                if cancel_key:
                    _unregister_proc(cancel_key, proc)
            return output, errors, proc.returncode

        stdout, stderr, returncode = run_once()
        if returncode is not None and (returncode < 0 or returncode in (130, 137, 143)):
            raise RuntimeError(f"Codex cancelled (exit {returncode})")
        if returncode != 0 and _is_model_availability_error(f"{stderr}\n{stdout}", selected_model):
            _codex_model_catalog()
            stdout, stderr, returncode = run_once()
        if returncode is not None and (returncode < 0 or returncode in (130, 137, 143)):
            raise RuntimeError(f"Codex cancelled (exit {returncode})")
        if returncode != 0:
            if _is_model_availability_error(f"{stderr}\n{stdout}", selected_model):
                current = [
                    entry["id"] for entry in _codex_model_catalog()
                    if entry.get("currently_listed", True)
                ]
                raise RuntimeError(
                    f"Selected Codex model {selected_model!r} is unavailable after one retry. "
                    f"The model was not changed automatically; choose one of the currently "
                    f"listed models: {current}. Codex: {stderr[-300:]}"
                )
            raise RuntimeError(f"Codex exited {returncode}: {stderr[-500:]}")
        return stdout.strip()

    def resolve_options(self, model: str | None, reasoning_effort: str | None,
                        fast_mode: bool = False) -> tuple[str, str, bool]:
        entries = {entry["id"]: entry for entry in self.models}
        selected_model = model or self.default_model
        if selected_model not in entries:
            if not model:
                raise RuntimeError(f"Codex model catalog is empty; configured model={selected_model!r}")
            configured_effort = _codex_config().get("model_reasoning_effort")
            return selected_model, reasoning_effort or configured_effort or "medium", bool(fast_mode)
        entry = entries[selected_model]
        supported = entry.get("reasoning_efforts", [])
        selected_effort = reasoning_effort or (
            self.default_reasoning_effort if selected_model == self.default_model
            else entry.get("default_reasoning_effort", "medium")
        )
        if supported and selected_effort not in supported:
            raise RuntimeError(
                f"Reasoning effort '{selected_effort}' is not available for {selected_model}"
            )
        return selected_model, selected_effort, bool(fast_mode and entry.get("supports_fast"))


# ---- Registry / auto-detection -------------------------------------------

_CODEX_PATHS = ["codex", "/usr/local/bin/codex"]
_codex_catalog_lock = threading.Lock()
_codex_last_known_models: dict[str, dict[str, dict]] = {}


def _codex_home() -> Path:
    return Path(os.environ.get("CODEX_HOME", Path.home() / ".codex")).expanduser()


def _codex_config() -> dict:
    path = _codex_home() / "config.toml"
    try:
        with path.open("rb") as handle:
            return tomllib.load(handle)
    except (OSError, tomllib.TOMLDecodeError):
        return {}


def _codex_model_catalog() -> list[dict]:
    path = _codex_home() / "models_cache.json"
    try:
        payload = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        payload = {"models": []}
    models = []
    for entry in payload.get("models", []):
        if entry.get("visibility") != "list" or not entry.get("slug"):
            continue
        efforts = [
            item.get("effort") for item in entry.get("supported_reasoning_levels", [])
            if item.get("effort")
        ]
        models.append({
            "id": entry["slug"],
            "label": entry.get("display_name") or entry["slug"],
            "description": entry.get("description", ""),
            "reasoning_efforts": efforts,
            "default_reasoning_effort": entry.get("default_reasoning_level") or (
                "medium" if "medium" in efforts else (efforts[0] if efforts else "")
            ),
            "supports_fast": "fast" in entry.get("additional_speed_tiers", []),
            "priority": int(entry.get("priority", 999)),
            "currently_listed": True,
        })
    home_key = str(_codex_home().resolve())
    with _codex_catalog_lock:
        remembered = _codex_last_known_models.setdefault(home_key, {})
        for item in remembered.values():
            item["currently_listed"] = False
        for item in models:
            remembered[item["id"]] = item
        catalog = [dict(item) for item in remembered.values()]
    return sorted(catalog, key=lambda item: item["priority"])


def _is_model_availability_error(stderr: str, model: str) -> bool:
    message = (stderr or "").lower()
    return bool(model and model.lower() in message and any(fragment in message for fragment in (
        "not available", "unavailable", "not supported", "unknown model", "does not exist",
    )))


def _first_binary_on_path(candidates: list[str]) -> str | None:
    for c in candidates:
        path = shutil.which(c) if "/" not in c else (c if shutil.os.path.exists(c) else None)
        if path:
            return path
    return None


_REGISTRY: dict[str, LLMProvider] = {}


def _discover() -> None:
    """Populate the registry once on first use."""
    if _REGISTRY:
        return
    cx = _first_binary_on_path(_CODEX_PATHS)
    if cx:
        _REGISTRY["codex"] = CodexProvider(cx)


def available_providers() -> list[dict]:
    """Expose installed Codex model choices to the frontend."""
    _discover()
    result = []
    for provider in _REGISTRY.values():
        if isinstance(provider, CodexProvider):
            result.append({
                "name": provider.name,
                "label": provider.label,
                "label_with_model": provider.label_with_model,
                "models": provider.models,
                "default_model": provider.default_model,
                "default_reasoning_effort": provider.default_reasoning_effort,
                "default_fast": next(
                    (
                        entry.get("supports_fast", False)
                        for entry in provider.models
                        if entry["id"] == provider.default_model
                    ),
                    False,
                ),
            })
    return result


def get_provider(name: str | None = None) -> CodexProvider:
    if name not in (None, "", "codex"):
        raise HTTPException(422, {"code": "unsupported_provider", "message": "This release supports Codex only."})
    _discover()
    if "codex" not in _REGISTRY:
        raise HTTPException(503, {"code": "codex_unavailable", "message": "Install and sign in to Codex CLI on the Workbench server."})
    return _REGISTRY["codex"]
