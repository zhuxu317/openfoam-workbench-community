"""Shared failure contract for generated and annotated scene drafts, not defaults."""

from pydantic import ValidationError


def scene_validation_detail(rejections: list[dict[str, object]]) -> dict:
    return {
        "stage": "scene_validation",
        "status": "rejected",
        "msg": "Generated geometry and device changes were not accepted. Correct the scene inputs and retry; the previous draft is unchanged.",
        "scene_rejections": rejections,
    }


def scene_validation_issues(error: ValidationError) -> list[dict]:
    # Raw input and exception contexts can contain huge or non-JSON model output.
    return [{"path": list(issue["loc"]), "code": issue["type"],
             "message": issue["msg"][:240]}
            for issue in error.errors(include_input=False, include_context=False)]
