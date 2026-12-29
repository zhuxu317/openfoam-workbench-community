"""Pure controlDict mutation used by the solver pause endpoint."""
from __future__ import annotations

import re
from typing import Literal

PauseMode = Literal['writeNow', 'nextWrite']


def update_stop_at(text: str, mode: PauseMode) -> str:
    """Return controlDict text with exactly one requested stopAt mode.

    The API layer owns file validation and persistence. Keeping this text
    transformation here makes pause semantics deterministic and independently
    testable without starting an OpenFOAM process.
    """
    updated, replaced = re.subn(r"stopAt\s+\w+\s*;", f"stopAt {mode};", text, count=1)
    if replaced:
        return updated
    return text.rstrip() + f"\n\nstopAt {mode};\n"
