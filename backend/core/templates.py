"""Pre-defined geometry templates surfaced as Viewport gallery cards.

Single source of truth — `scripts/seed_templates.py` imports the same list to
pre-render thumbnails, and `api/geometry.py` reads it for the `/templates`
endpoint. Keep this lightweight (no FastAPI / pydantic deps) so the seed
script can import it from the `viz311` env without needing extra packages.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Template:
    key: str
    name: str
    caption: str
    params: dict = field(default_factory=dict)
    # Discriminates the geometry pipeline the UI should drive when this
    # card is clicked. `parametric_rack` (default) calls /geometry/generate
    # with `params`; `ai_freeform` opens the multimodal OpenSCAD workspace
    # and the params block is unused.
    kind: str = "parametric_rack"
    example_prompt: str = ""


TEMPLATES: list[Template] = [
    Template(
        key="ai_freeform",
        name="AI Freeform",
        caption=(
            "Combine text, images, PDFs, and presentations, or start by "
            "pasting OpenSCAD directly → preview → mesh."
        ),
        kind="ai_freeform",
    ),
]


def template_thumbnail_url(key: str) -> str:
    """URL the frontend should hit (after prepending `/api`) for a template thumbnail."""
    return f"/results/static/_tpl_{key}/preview/preview_three_quarter.png"
