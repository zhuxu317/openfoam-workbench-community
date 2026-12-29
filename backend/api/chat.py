"""AI Co-Pilot endpoints.

Core endpoints:

  POST /chat   — free-text conversational mode (legacy). Wraps the LLM and
                 returns a single reply string.

  POST /copilot/plan
               — agent mode. Returns a structured `actions[]` list the
                 frontend dispatcher executes against the live workflow.
                 Same `emit('update', …)` plumbing the user hits manually,
                 so the AI's reach equals exactly what the UI can do.

  POST /copilot/continue
               — outcome check after a successful action batch. Returns
                 complete=true or the next executable action batch.

Both use the user's local Codex CLI through `core.llm_providers`.
The plugin's deterministic static inspection does not call these AI endpoints.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path

from fastapi import APIRouter, File, Form, Header, HTTPException, UploadFile
from pydantic import BaseModel, Field, ValidationError

from core.actions import ACTION_CATALOG, ACTION_GUIDE, Action, resolve_action_support
from core.case_check import build_case_check, format_case_check
from core.case_paths import current_workspace_trusted, validate_case_path
from core.codex_bridge import (
    CodexBridgeError,
    CodexThreadBusy,
    get_codex_bridge,
)
from core.config import settings
from core.copilot_context import grounded_system_prompt
from core.copilot_references import list_references, reference_context, store_references
from core.freecad_geometry import FREECAD_CAPABILITIES, FREECAD_CAPABILITY_PROFILE
from core.harness_context import compile_harness_stage, stage_prompt
from core.learning_tutorial import learning_prompt
from core.llm_providers import ChatMessage, available_providers, get_provider
from core.solvers import get_solver

router = APIRouter(prefix="", tags=["chat"])


@router.post("/copilot/references")
async def upload_copilot_references(case_path: str = Form(...), files: list[UploadFile] = File(...)):
    return await store_references(case_path, files)


@router.get("/copilot/references")
def get_copilot_references(case_path: str):
    return list_references(case_path)


def _workflow_json_for_prompt(workflow: dict | None, limit: int) -> str:
    current = workflow if isinstance(workflow, dict) else {}
    suppression = current.get("suppression") or {}
    monitors = current.get("monitors") or {}
    geometry = current.get("geometry") or {}
    params = geometry.get("params") if isinstance(geometry, dict) else {}
    modules = params.get("modules", []) if isinstance(params, dict) else []
    mount_surfaces = [
        {
            "name": module.get("name"),
            "bbox_min": module.get("bbox_min"),
            "bbox_max": module.get("bbox_max"),
        }
        for module in modules
        if isinstance(module, dict)
        and any(token in str(module.get("name", "")).lower() for token in ("ceiling", "roof"))
    ]
    devices = {
        "sprinklers": [
            {
                "name": head.get("name"),
                "enabled": head.get("enabled", True),
                "position": head.get("position"),
                "direction": head.get("direction"),
            }
            for head in suppression.get("sprinklers", [])
            if isinstance(head, dict) and head.get("name")
        ] if isinstance(suppression, dict) else [],
        "probes": [
            {
                "name": probe.get("name"),
                "position": probe.get("position"),
                "fields": probe.get("fields"),
            }
            for probe in monitors.get("probes", [])
            if isinstance(probe, dict) and probe.get("name")
        ] if isinstance(monitors, dict) else [],
        "mount_surfaces": mount_surfaces,
    }
    prompt_state = {
        "authoritative_devices": devices,
        **current,
    }
    harness = params.get("harness") if isinstance(params, dict) else None
    if isinstance(harness, dict):
        # The stage compiler supplies policy; omit the full pinned snapshot here.
        prompt_state["geometry"] = {**geometry, "params": {
            **params, "harness": {key: harness[key] for key in
                ("harness_id", "version", "definition_hash", "active_stage", "selection_status") if key in harness},
        }}
    return json.dumps(prompt_state, indent=2, ensure_ascii=False)[:limit]


def _workflow_harness_prompt(workflow: dict | None) -> str:
    if not isinstance(workflow, dict):
        return ""
    geometry = workflow.get("geometry") or {}
    params = geometry.get("params") if isinstance(geometry, dict) else {}
    harness = params.get("harness") if isinstance(params, dict) else {}
    harness_id = harness.get("harness_id") if isinstance(harness, dict) else None
    node = str(workflow.get("currentNode") or "")
    if node.startswith("mesh"):
        stage = "mesh"
    elif node.startswith(("solver", "bc_", "initial", "materials", "ignition", "suppression")):
        stage = "physics"
    elif node.startswith(("monitor", "result")):
        stage = "acceptance"
    else:
        stage = "geometry"
    case_path = geometry.get("case_path") or workflow.get("case_path")
    lesson = params.get("learning_lesson") if isinstance(params, dict) else None
    case = validate_case_path(case_path) if case_path and (harness_id or lesson) else None
    return stage_prompt(compile_harness_stage(harness_id, stage, case=case)) + (learning_prompt(case) if case and lesson else "")


class Message(BaseModel):
    role: str = Field(..., description="'user' or 'assistant'")
    content: str


class WorkflowContext(BaseModel):
    case_name: str | None = None
    case_path: str | None = None
    step: int | None = None
    geometry: dict | None = None
    labels: list[dict] | None = None
    job_id: str | None = None


class ChatRequest(BaseModel):
    reference_ids: list[str] = Field(default_factory=list, max_length=3)
    messages: list[Message]
    workflow: WorkflowContext | None = None


class ChatResponse(BaseModel):
    model: str
    answer: str
    session: dict | None = None


class CaseCheckRequest(BaseModel):
    reference_ids: list[str] = Field(default_factory=list, max_length=3)
    case_path: str
    workflow: dict | None = None
    messages: list[Message] = Field(default_factory=list)


class CaseCheckResponse(BaseModel):
    provider: str
    answer: str
    audit: dict
    session: dict | None = None


SYSTEM_PROMPT = (
    "You are answering a conversational turn as prepFoam Co-Pilot. Be concise "
    "(3-6 sentences), use the current workflow state when available, and give "
    "the next concrete UI action when the user asks about an unavailable "
    "downstream stage. This endpoint is advisory and cannot mutate the case."
)


def _workflow_case_path(workflow: dict | None) -> Path | None:
    if not isinstance(workflow, dict):
        return None
    raw = workflow.get("case_path")
    if not raw:
        geometry = workflow.get("geometry") or {}
        raw = geometry.get("case_path") if isinstance(geometry, dict) else None
    if not raw:
        return None
    try:
        return validate_case_path(raw, require_openfoam_case=True)
    except HTTPException:
        return None


def _complete_provider(
    provider,
    *,
    system: str,
    history: list[ChatMessage],
    workflow: dict | None,
    timeout: int,
    model: str | None,
    reasoning_effort: str | None,
    fast_mode: bool,
    reference_ids: list[str] | None = None,
) -> tuple[str, str, dict | None]:
    reference_text, image_paths = reference_context(workflow, reference_ids or [])
    if image_paths:
        if not getattr(provider, "supports_image_references", False):
            raise HTTPException(422, {"stage": "copilot-reference", "code": "unsupported_provider",
                                      "provider": getattr(provider, "name", "unknown"),
                                      "message": "Selected provider has no declared image-reference support; select Codex."})
        # The persistent bridge currently sends text only. Use the existing image-capable
        # CLI path explicitly, rather than silently losing images in a shared session.
        history = [*history, ChatMessage(role="user", content=reference_text)]
        raw = provider.complete(system, history, timeout=timeout, model=model,
                                reasoning_effort=reasoning_effort, fast_mode=fast_mode,
                                image_paths=image_paths)
        return raw, provider.label_with_model, {"mode": "ephemeral", "shared": False,
                                                "reference_ids": reference_ids,
                                                "visual_count": len(image_paths),
                                                "reason": "image_reference_turn"}
    case = _workflow_case_path(workflow)
    provider_name = getattr(provider, "name", "")
    if provider_name == "codex" and current_workspace_trusted() and case is not None:
        selected_model, selected_effort, selected_fast = provider.resolve_options(
            model, reasoning_effort, fast_mode
        )
        latest = history[-1].content if history else ""
        try:
            result = get_codex_bridge().complete(
                case,
                system,
                latest,
                model=selected_model,
                reasoning_effort=selected_effort,
                fast_mode=selected_fast,
            )
            return (
                result.answer,
                f"Codex App Server · {selected_model}",
                {
                    "mode": "persistent",
                    "shared": True,
                    "status": result.status,
                    "recovered": result.recovered,
                },
            )
        except CodexThreadBusy as exc:
            raise HTTPException(409, str(exc)) from exc
        except CodexBridgeError as exc:
            fallback_reason = str(exc)
        except (OSError, TimeoutError) as exc:
            fallback_reason = str(exc)
        raw = provider.complete(
            system,
            history,
            timeout=timeout,
            model=model,
            reasoning_effort=reasoning_effort,
            fast_mode=fast_mode,
        )
        return raw, provider.label_with_model, {
            "mode": "ephemeral",
            "shared": False,
            "fallback_reason": fallback_reason[:500],
        }
    raw = provider.complete(
        system,
        history,
        timeout=timeout,
        model=model,
        reasoning_effort=reasoning_effort,
        fast_mode=fast_mode,
    )
    return raw, provider.label_with_model, (
        {"mode": "ephemeral", "shared": False}
        if provider_name == "codex"
        else None
    )


@router.post("/chat", response_model=ChatResponse)
def chat(req: ChatRequest,
         x_llm_provider: str | None = Header(default=None),
         x_llm_model: str | None = Header(default=None),
         x_llm_reasoning: str | None = Header(default=None),
         x_llm_fast: bool = Header(default=False)) -> ChatResponse:
    """Conversational mode — single string reply. No side effects."""
    if not req.messages:
        raise HTTPException(400, "messages must not be empty")

    task_prompt = SYSTEM_PROMPT
    if req.workflow is not None:
        ctx = req.workflow.model_dump(exclude_none=True)
        if ctx:
            task_prompt += (
                "\n\nCurrent workflow state (JSON):\n"
                + json.dumps(ctx, indent=2, ensure_ascii=False)
            )
    system = grounded_system_prompt(task_prompt + _workflow_harness_prompt(ctx if req.workflow else None))

    provider = get_provider(x_llm_provider)
    history = [ChatMessage(role=m.role, content=m.content) for m in req.messages]
    try:
        answer, provider_label, session = _complete_provider(
            provider,
            system=system,
            history=history,
            workflow=req.workflow.model_dump(exclude_none=True) if req.workflow else None,
            timeout=120,
            model=x_llm_model,
            reasoning_effort=x_llm_reasoning,
            fast_mode=x_llm_fast,
            reference_ids=req.reference_ids,
        )
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(502, f"LLM upstream error: {exc}") from exc
    return ChatResponse(
        model=provider_label, answer=answer or "", session=session
    )


@router.post("/copilot/check", response_model=CaseCheckResponse)
def check_case(
    req: CaseCheckRequest,
    x_llm_provider: str | None = Header(default=None),
    x_llm_model: str | None = Header(default=None),
    x_llm_reasoning: str | None = Header(default=None),
    x_llm_fast: bool = Header(default=False),
) -> CaseCheckResponse:
    case = validate_case_path(req.case_path, require_openfoam_case=False)
    audit = build_case_check(case, req.workflow)
    deterministic = format_case_check(audit)
    provider = get_provider(x_llm_provider)
    recent = [message.model_dump() for message in req.messages[-8:]]
    task = """You are reviewing a prepFoam/OpenFOAM case from a deterministic read-only audit.
The final user message is the current /check command. If that command does not explicitly request
another language, respond entirely in English regardless of the earlier conversation language.
Only follow another language when the current /check command explicitly names it.
Use five compact sections: Overall assessment, Confirmed facts, Blocking or missing inputs,
Physics/numerics recommendations, Next UI actions. Clearly distinguish errors from optional
recommendations. Do not invent values, do not claim checkMesh or a solver ran when their evidence
is absent, and do not call a fluid-only case incomplete merely because it has no solid materials,
pyrolysis, sprinklers, ignition, or results. For fire cases, request authoritative provenance for
predictive material/suppression inputs. Follow setup_guide.stage: for geometry or mesh preparation,
explain the engineering questions shown in setup_guide and do not lead with missing OpenFOAM file
paths. Only mention Prepare & Validate as the executable gate after mesh and physics setup exist."""
    prompt = (
        f"Recent conversation:\n{json.dumps(recent, ensure_ascii=False)}\n\n"
        f"Deterministic case audit:\n{json.dumps(audit, indent=2, ensure_ascii=False)}"
    )
    try:
        answer, provider_label, session = _complete_provider(
            provider,
            system=grounded_system_prompt(task),
            history=[ChatMessage(role="user", content=prompt)],
            workflow={"case_path": str(case)},
            timeout=180,
            model=x_llm_model,
            reasoning_effort=x_llm_reasoning,
            fast_mode=x_llm_fast,
            reference_ids=req.reference_ids,
        )
        return CaseCheckResponse(
            provider=provider_label,
            answer=answer or deterministic,
            audit=audit,
            session=session,
        )
    except HTTPException:
        raise
    except Exception as exc:
        return CaseCheckResponse(
            provider="deterministic fallback",
            answer=f"{deterministic}\n\nAI recommendations unavailable: {exc}",
            audit=audit,
        )


# ============================================================================
# Agent mode — /copilot/plan
# ============================================================================

class PlanRequest(BaseModel):
    reference_ids: list[str] = Field(default_factory=list, max_length=3)
    messages: list[Message]
    workflow: dict | None = None    # full workflow snapshot from the frontend


class PlanResponse(BaseModel):
    provider: str
    narration: str = ""             # human-readable explanation of the plan
    actions: list[dict] = []        # validated actions (dicts so frontend can dispatch directly)
    action_errors: list[dict] = Field(default_factory=list)
    raw: str = ""                   # debug — the LLM's raw text response
    session: dict | None = None


class ContinueRequest(BaseModel):
    reference_ids: list[str] = Field(default_factory=list, max_length=3)
    messages: list[Message]
    workflow: dict | None = None
    original_goal: str
    completed_actions: list[dict] = Field(default_factory=list)
    iteration: int = 1


class ContinueResponse(PlanResponse):
    complete: bool = False
    blocked: bool = False


_PLANNER_PROMPT = """\
You are prepFoam Co-Pilot, an AI agent that drives a CFD pre-processing
GUI by emitting structured actions.

The user types a goal in natural language. You respond with a JSON object:

  {{
    "narration": "<one short paragraph in the user's language explaining what you'll do>",
    "actions": [<action>, <action>, ...]
  }}

CRITICAL ACTION FORMAT
Each action is a FLAT JSON object. The discriminator is the `kind` field.
ALL other fields live AT THE TOP LEVEL of the action — NEVER nested under
a `fields` key. Example:

  ✓ {{"kind": "set_geometry_param", "param": "pad_y", "value": 2.5}}
  ✗ {{"kind": "set_geometry_param", "fields": {{"param": "pad_y", "value": 2.5}}}}

Optional fields on every action:
  - "narration": short string shown to the user while this step runs
                 (omit or set to "" if the step is purely mechanical)

ACTIONS YOU MAY EMIT
(each entry shows a complete, valid example — copy this shape exactly)

{action_guide}

RULES
1. Output **only** the outer JSON object. No prose before or after. No
   markdown code fences.
2. Actions execute sequentially. Order them so dependencies are satisfied:
   set geometry parameters BEFORE generate_geometry; set_solver BEFORE
   set_controldict; etc.
3. Every field MUST be present at the top level of the action, not nested.
   When unsure of a numeric value, omit the action unless the active harness
   supplies a named device profile. Harness-filled fields must retain
   parameter_status=illustrative_default, profile_id and profile_provenance.
4. Long-running actions (generate_geometry, run_solver) block the queue;
   no need to add wait actions around them.
5. If the user just wants to chat (no UI action), use only `narrate`
   actions, or leave `actions` empty and put the reply in `narration`.
6. Plan for the user's requested OUTCOME, not merely its first sub-step.
   Include every currently executable dependent action in one sequential
   plan. Do not stop after selecting a stage just to ask for optional values.
7. `set_solver` selects an exact versioned profile and applies that profile's
   catalog defaults for end time, deltaT, write interval, maxCo, maxDi and
   maxDeltaT. For a general
   request such as "set up the solver", this is a real configuration step;
   do not claim those values remain unset unless the user requested custom
   values. Only emit `set_controldict` for explicit overrides.
8. A sprinkler has a visual Geometry overlay and a physical suppression
   object. OpenSCAD geometry alone NEVER configures water injection. For N
   requested heads, emit N `add_sprinkler` actions; use `update_sprinkler` or
   `remove_sprinkler` for existing heads, copying each exact name from
   workflow.suppression.sprinklers. If the active harness supplies a sprinkler
   device profile, use it for omitted operating values and retain its
   illustrative status, profile id and provenance. Screenshot marks still
   determine position and direction. Always keep droplet_min_diameter <=
   droplet_mean_diameter <= droplet_max_diameter.
   The compact `authoritative_devices.sprinklers` list is always complete for
   names and positions even when the larger Geometry state is truncated. For a
   request affecting all heads, emit one update action for every listed name.
   A ceiling-alignment request changes only position[2], preserving each
   head's authoritative x/y coordinates and all operating parameters. Use the
   listed `mount_surfaces` bounds for the ceiling/roof elevation when present.
9. Probe add/update/remove uses the exact names in
   `authoritative_devices.probes`; emit one action per affected probe. Never
   represent a deleted monitor by hiding CAD geometry.
10. For an OpenSCAD case, inspect
   workflow.geometry.params.geometry_parameters. When the user requests a
   change covered by those editable controls, emit one
   `set_openscad_parameters` action. Use only names present in that list, copy
   their spelling exactly, and include dependent controls requested by the
   user in the same values object. When a requested OpenSCAD layout, boolean,
   connectivity or shape edit is not exposed as a numeric control, emit
   `edit_openscad_geometry` with a precise instruction that preserves
   unaffected modules and dimensions. Do not claim the edit is unavailable or
   redirect the user to Screenshot + AI. Use `remove_openscad_module` instead
   when the request is exactly a whole-module deletion.
11. For an openfoam-blockmesh case, inspect
    workflow.geometry.params.blockmesh_summary.editable_dimensions. When the
    requested change has an exact exposed key, emit `set_blockmesh_dimensions`.
    Relative requests such as "half" must be calculated from that row's current
    value. If the user also explicitly requests a rebuilt formal mesh, follow it
    with `generate_blockmesh`. Never claim arbitrary dictionary editing or invent
    dimensions absent from the workflow.
12. Material-library entries and target hints are supplied under
    CURRENT WORKFLOW STATE.materials.catalog. For "set all materials", emit
    `auto_assign_materials` rather than asking for ids or baseline thicknesses;
    the backend fills registered defaults. If the user also requests pyrolysis
    setup and a current polyMesh exists, follow it with
    `build_material_regions`. Steel/concrete are inert thermal solids and must
    not receive fabricated pyrolysis reactions.
13. For a general rack surface-film request, use the active harness
    `surface_film` device profile and emit `prepare_surface_film` with
    `use_harness_profile=true`, its exact profile_id and an empty patches list;
    this schedules film inside the next Generate/Regenerate Mesh job, whose
    progress panel includes film build and check logs. Rack-conformal
    axis-aligned receivers use a connected top-and-side blockMesh shell with
    zero edge-seam omissions. For
    an explicit user-selected receiver, inspect workflow.geometry.patches and
    copy its exact name; never invent a top/side alias. Use the default 0.001 m
    numerical extrusion unless the user specifies another value; the backend
    validates wall type and film mesh safety. To keep physical upward
    and outward faces of a closed solid while omitting its downward faces, use
    meshing_strategy `axis_split_no_downward`. This non-conformal fallback validates top, +X,
    -X, +Y and -Y independently and then combines them as separate faceZones
    with controlled one-sided dry seams at sharp direction junctions. Report
    the resulting coverage instead of claiming every non-downward face is wet.
    Do not use a single-zone exclude-normal retry for this request;
    carrier-wall normals point into the solid and averaging them across sharp
    top/side edges can fold the extruded cells.
14. A physical gaseous ignition source is a temporary resolved fuel-inlet
    patch, not a volumetric fuel/heat source and not a CH4 initial-condition
    sphere. Use `add_burner_source` with `delivery_mode=surface_patch`, an exact
    existing `patch_name`, or a `patch_creation` selection on an exact current
    wall patch. Preserve user- or source-backed start time, duration, fuel,
    heat of combustion, HRR/mass flow, temperature and inlet geometry. If the
    active harness contains an ignitor device profile, use it for omitted
    operating values and preserve its illustrative status and provenance;
    never borrow tutorial values. Screenshot marks must still ground the
    parent patch, center and direction. Use `delivery_mode=volume` only when the
    user explicitly requests a non-equivalent sensitivity surrogate. Creating
    a patch from existing wall faces changes boundary topology and therefore
    requires fresh decomposition, but does not refine the volume mesh.

CURRENT WORKFLOW STATE
{workflow_json}

USER MESSAGES (most recent last)
"""


def _build_planner_system() -> str:
    return _PLANNER_PROMPT.format(
        action_guide=json.dumps(ACTION_GUIDE, indent=2, ensure_ascii=False),
        workflow_json="{workflow_json}",   # placeholder filled per request
    )


_CONTINUE_PROMPT = """\
You are prepFoam Co-Pilot checking whether an agentic CFD task is complete.
The GUI has just executed a batch of structured actions. Compare the user's
ORIGINAL GOAL with the CURRENT WORKFLOW STATE and return exactly one JSON object:

  {{
    "complete": true | false,
    "blocked": true | false,
    "narration": "<brief progress or completion summary in the user's language>",
    "actions": [<next action>, ...]
  }}

ACTIONS YOU MAY EMIT
{action_guide}

RULES
1. The current workflow state is authoritative; do not repeat an action whose
   effect is already visible there.
2. Mark complete=true only when the user's requested outcome is satisfied.
3. If work remains and the available actions can do it, mark complete=false
   and emit ALL currently executable next actions, in dependency order.
4. Do not stop after a first sub-step or request optional values. Use the
   application's existing/catalog defaults unless the user explicitly asked
   for custom values.
5. `set_solver` also applies the selected versioned profile's controlDict
   defaults. Do not emit redundant controlDict overrides for a generic solver
   setup request.
6. Verify sprinkler goals against `workflow.suppression.sprinklers`, never
   against OpenSCAD modules. Add, update, or remove heads with the matching
   structured action and exact existing names; maintain min <= mean <= max
   droplet diameter ordering.
7. For editable OpenSCAD controls listed under
   workflow.geometry.params.geometry_parameters, use
   `set_openscad_parameters`; never claim those listed controls are
   unavailable and never invent an unlisted parameter name. For a requested
   OpenSCAD relationship, boolean, layout or shape change with no listed
   numeric control, use `edit_openscad_geometry`; do not require Screenshot +
   AI. Whole-module deletion still uses `remove_openscad_module`.
8. If a genuinely required value cannot be inferred safely, return
   complete=false, blocked=true, no actions, and state the exact question.
9. Output JSON only. Use the flat action format; never nest fields.
10. Do not ask the user for registered material ids, default thicknesses or
    baseline kinetics when CURRENT WORKFLOW STATE.materials.catalog is present.
    Use `auto_assign_materials` for all recognized targets, followed by
    `build_material_regions` when pyrolysis regions were requested and the
    current mesh is available.
11. `prepare_surface_film` records
    workflow.suppression.surface_film=true for the next Mesh job; it does not
    prove that filmRegion already exists. Do not repeat the scheduling action
    when that intent is already true. Completion requires the Mesh job's film
    build/check stages and refreshed surface-film readiness.
12. Treat a physical gaseous ignitor as a finite-duration
    `delivery_mode=surface_patch` fuel source. Never replace it with an IC fuel
    sphere or a volume source unless the user explicitly requests a sensitivity
    surrogate. If inlet patch geometry or source-backed fuel/flow/timing data
    are missing, report that exact blocker instead of guessing. Ignitors appear
    under Geometry beside Sprinklers. Before a requested patch exists,
    `patch_creation.normal` declares its expected inward jet direction; after
    creation, the actual mesh patch inward normal controls the flow direction.
13. New fire and rack work selects `fm-firefoam-v2306`. A charring rack with
    suppression selects the atomic `fm-charring-rack` bundle; never mix its FF
    boundaries or reactingOneDimFF dictionaries into the v2206 profile. Keep an
    existing v2206 Case on `openfoam-firefoam-v2206` unless the user explicitly
    requests a complete migration. Tutorial qExtra, burner, material, spray and
    timestep values are regression evidence and must not be inferred as new
    Case inputs.

ORIGINAL GOAL
{original_goal}

ACTIONS ALREADY COMPLETED
{completed_actions_json}

CURRENT WORKFLOW STATE
{workflow_json}
"""


def _extract_json_object(text: str) -> dict | None:
    """Pull the first top-level `{...}` from the LLM's reply.

    The system prompt asks for raw JSON, but defensive parsing handles
    accidental markdown fences and chatty preambles.
    """
    # Strip markdown code fences if present
    text = re.sub(r"^```(?:json)?\s*", "", text.strip(), flags=re.MULTILINE)
    text = re.sub(r"\s*```\s*$", "", text)
    # Find the first {...} block
    depth = 0
    start = -1
    for i, ch in enumerate(text):
        if ch == "{":
            if depth == 0:
                start = i
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0 and start >= 0:
                try:
                    return json.loads(text[start:i + 1])
                except json.JSONDecodeError:
                    start = -1
    return None


def _validated_actions(
    items: object,
    workflow: dict | None = None,
) -> tuple[list[dict], list[dict]]:
    from pydantic import TypeAdapter

    adapter = TypeAdapter(Action)
    validated: list[dict] = []
    invalid: list[dict] = []
    solver_config = (
        workflow.get("solverConfig")
        if isinstance(workflow, dict) and isinstance(workflow.get("solverConfig"), dict)
        else {}
    )
    profile_id = solver_config.get("profile") or solver_config.get("solver_profile")
    profile = get_solver(profile_id) if profile_id else None
    capabilities = profile.capabilities if profile else ()
    geometry = workflow.get("geometry") if isinstance(workflow, dict) else {}
    geometry_params = geometry.get("params") if isinstance(geometry, dict) else {}
    freecad_active = isinstance(geometry_params, dict) and geometry_params.get("source") == "freecad"
    geometry_profile_id = FREECAD_CAPABILITY_PROFILE if freecad_active else None
    geometry_capabilities = FREECAD_CAPABILITIES if freecad_active else ()
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict):
            continue
        action_type = item.get("kind")
        if action_type not in ACTION_CATALOG:
            invalid.append(resolve_action_support(
                str(action_type or ""),
                profile_id=profile_id,
                profile_capabilities=capabilities,
            ).as_dict())
            continue
        try:
            action = adapter.validate_python(item)
        except ValidationError as exc:
            invalid.append({
                "code": "invalid_action",
                "action_type": action_type,
                "profile_id": profile_id,
                "required_capabilities": list(
                    ACTION_CATALOG[action_type].required_capabilities
                ),
                "action": item,
                "errors": str(exc)[:400],
            })
            continue
        if action_type == "set_solver":
            requested = action.solver_profile or action.application
            profile = get_solver(requested)
            profile_id = profile.key if profile else action.solver_profile
            capabilities = profile.capabilities if profile else ()
        definition = ACTION_CATALOG[action_type]
        support = resolve_action_support(
            action_type,
            profile_id=geometry_profile_id if definition.capability_domain == "geometry" else profile_id,
            profile_capabilities=geometry_capabilities if definition.capability_domain == "geometry" else capabilities,
        )
        if not support.supported:
            invalid.append(support.as_dict())
            continue
        validated.append(action.model_dump())
    return validated, invalid


def _action_error_text(error: dict) -> str:
    return str(error.get("errors") or json.dumps(error, ensure_ascii=False))[:500]


@router.post("/copilot/plan", response_model=PlanResponse)
def plan(req: PlanRequest,
         x_llm_provider: str | None = Header(default=None),
         x_llm_model: str | None = Header(default=None),
         x_llm_reasoning: str | None = Header(default=None),
         x_llm_fast: bool = Header(default=False)) -> PlanResponse:
    """Turn a user goal into an executable action plan."""
    if not req.messages:
        raise HTTPException(400, "messages must not be empty")

    system = grounded_system_prompt(
        _build_planner_system().replace(
            "{workflow_json}",
            _workflow_json_for_prompt(req.workflow, 16000),
        ) + _workflow_harness_prompt(req.workflow)
    )
    history = [ChatMessage(role=m.role, content=m.content) for m in req.messages]

    provider = get_provider(x_llm_provider)
    try:
        raw, provider_label, session = _complete_provider(
            provider,
            system=system,
            history=history,
            workflow=req.workflow,
            timeout=180,
            model=x_llm_model,
            reasoning_effort=x_llm_reasoning,
            fast_mode=x_llm_fast,
            reference_ids=req.reference_ids,
        )
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(502, f"LLM upstream error: {exc}") from exc

    obj = _extract_json_object(raw)
    if not obj or "actions" not in obj:
        # Fall back to a single narration so the user still sees something
        return PlanResponse(
            provider=provider_label, raw=raw,
            narration=raw[:2000], actions=[], session=session,
        )

    narration = obj.get("narration", "") or ""
    validated, invalid = _validated_actions(obj.get("actions", []), req.workflow)

    if invalid and not validated:
        # All actions rejected — surface why for debugging
        return PlanResponse(provider=provider_label, raw=raw,
                            narration=f"{narration}\n\n(All {len(invalid)} action(s) failed validation: {_action_error_text(invalid[0])})",
                            actions=[], action_errors=invalid, session=session)
    return PlanResponse(provider=provider_label, raw=raw,
                        narration=narration, actions=validated,
                        action_errors=invalid, session=session)


@router.post("/copilot/continue", response_model=ContinueResponse)
def continue_plan(req: ContinueRequest,
                  x_llm_provider: str | None = Header(default=None),
                  x_llm_model: str | None = Header(default=None),
                  x_llm_reasoning: str | None = Header(default=None),
                  x_llm_fast: bool = Header(default=False)) -> ContinueResponse:
    """Verify the original outcome and produce the next executable batch."""
    if not req.messages:
        raise HTTPException(400, "messages must not be empty")

    system = grounded_system_prompt(
        _CONTINUE_PROMPT.format(
            action_guide=json.dumps(ACTION_GUIDE, indent=2, ensure_ascii=False),
            original_goal=req.original_goal[:4000],
            completed_actions_json=json.dumps(
                req.completed_actions, indent=2, ensure_ascii=False,
            )[:8000],
            workflow_json=_workflow_json_for_prompt(req.workflow, 18000),
        ) + _workflow_harness_prompt(req.workflow)
    )
    history = [ChatMessage(role=m.role, content=m.content) for m in req.messages]
    provider = get_provider(x_llm_provider)
    try:
        raw, provider_label, session = _complete_provider(
            provider,
            system=system,
            history=history,
            workflow=req.workflow,
            timeout=180,
            model=x_llm_model,
            reasoning_effort=x_llm_reasoning,
            fast_mode=x_llm_fast,
            reference_ids=req.reference_ids,
        )
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(502, f"LLM upstream error: {exc}") from exc

    obj = _extract_json_object(raw)
    if not obj:
        return ContinueResponse(
            provider=provider_label, raw=raw, complete=False, blocked=True,
            narration=raw[:2000] or "Unable to verify the remaining work.",
            actions=[], session=session,
        )

    narration = str(obj.get("narration", "") or "")
    actions, invalid = _validated_actions(obj.get("actions", []), req.workflow)
    complete = bool(obj.get("complete", False))
    blocked = bool(obj.get("blocked", False))
    if invalid and not actions and not complete:
        return ContinueResponse(
            provider=provider_label, raw=raw, complete=False, blocked=True,
            narration=(
                f"{narration}\n\nContinuation stopped because all "
                f"{len(invalid)} proposed action(s) were invalid: "
                f"{_action_error_text(invalid[0])}"
            ),
            actions=[], action_errors=invalid, session=session,
        )
    if not complete and not actions:
        blocked = True
    return ContinueResponse(
        provider=provider_label, raw=raw, complete=complete, blocked=blocked,
        narration=narration, actions=[] if complete else actions,
        action_errors=invalid, session=session,
    )


@router.get("/copilot/providers")
def list_providers() -> dict:
    selected = get_provider()
    return {"providers": available_providers(),
            "selected_default": selected.name}


def _latest_codex_usage() -> dict | None:
    codex_home = Path(os.environ.get("CODEX_HOME", Path.home() / ".codex")).expanduser()
    sessions = codex_home / "sessions"
    if not sessions.exists():
        return None
    try:
        candidates = sorted(
            sessions.rglob("*.jsonl"), key=lambda path: path.stat().st_mtime, reverse=True,
        )[:12]
    except OSError:
        return None
    for path in candidates:
        try:
            with path.open("rb") as handle:
                handle.seek(0, 2)
                size = handle.tell()
                handle.seek(max(0, size - 2_000_000))
                lines = handle.read().decode("utf-8", errors="ignore").splitlines()
        except OSError:
            continue
        for line in reversed(lines):
            if '"type":"token_count"' not in line:
                continue
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            payload = event.get("payload", {})
            return {
                "observed_at": event.get("timestamp"),
                "token_usage": payload.get("info", {}),
                "rate_limits": payload.get("rate_limits", {}),
            }
    return None


@router.get("/copilot/status")
def copilot_status() -> dict:
    providers = available_providers()
    codex = next((provider for provider in providers if provider["name"] == "codex"), None)
    login = "unavailable"
    version = ""
    if codex:
        try:
            version = subprocess.run(
                ["codex", "--version"], capture_output=True, text=True, timeout=5,
            ).stdout.strip()
            login_proc = subprocess.run(
                ["codex", "login", "status"], capture_output=True, text=True, timeout=5,
            )
            login = (login_proc.stdout or login_proc.stderr).strip()
        except (OSError, subprocess.TimeoutExpired):
            login = "status check failed"
    return {
        "providers": providers,
        "codex": {
            "available": bool(codex),
            "version": version,
            "login": login,
            "catalog_model_count": len(codex.get("models", [])) if codex else 0,
        },
        "usage": _latest_codex_usage(),
    }


# ============================================================================
# Recovery mode — /copilot/replan
# ============================================================================

class ReplanRequest(BaseModel):
    """Failure context the dispatcher sends when an action throws or
    times out. The LLM is asked to diagnose from the log tail and propose
    a recovery plan that replaces whatever was left in the queue."""
    reference_ids: list[str] = Field(default_factory=list, max_length=3)
    messages: list[Message]
    workflow: dict | None = None
    failed_action: dict
    error: str
    log_tail: dict | None = None        # { which, log_file, text, size_bytes, ... }
    remaining_actions: list[dict] = []
    attempt: int = 1                    # which retry this is (1, 2, 3)
    max_attempts: int = 3


_REPLAN_PROMPT = """\
You are prepFoam Co-Pilot in RECOVERY mode. An action in your previous
plan failed. The user did NOT touch anything — only the simulation
pipeline reported the error.

Diagnose from the error message and the log tail below, then return a
new action sequence to replace whatever was left in the queue.

YOU MAY:
  - Retry the failed action with adjusted parameters
    (e.g. reduce mesh resolution, lower deltaT, switch mesh_method).
  - Skip the failed action entirely and continue with the original
    remaining plan if the failure is non-fatal.
  - Insert a diagnostic step (e.g. `narrate` with an explanation, then
    a smaller-scope retry).
  - Bail out by returning `"actions": []` and an honest narration when
    the failure is not auto-recoverable (corrupted state, hardware,
    OOM, etc.).

YOU MUST:
  - Output ONLY the same JSON shape as the plan endpoint:
    `{{"narration": "...", "actions": [...]}}`
  - Use the FLAT action format (no nested `fields` key).
  - Keep recoveries small — 1 to 4 actions is ideal. The dispatcher will
    call you again if the recovery itself fails.
  - Treat sprinkler errors as physical `add_sprinkler`, `update_sprinkler`, or
    `remove_sprinkler` actions; never repair them by changing only OpenSCAD
    solids. Maintain droplet min <= mean <= max.

RECOVERY ATTEMPT
  attempt {attempt} of {max_attempts}
  (if attempt == max_attempts, prefer skip/bail over yet-another retry)

ACTIONS YOU MAY EMIT
{action_guide}

FAILED ACTION
{failed_action_json}

ERROR MESSAGE
{error_str}

LOG TAIL ({log_which}, last lines from {log_file})
{log_text}

REMAINING QUEUE (will be replaced by your output)
{remaining_json}

CURRENT WORKFLOW STATE
{workflow_json}

USER GOAL (for context — most recent message last)
"""


@router.post("/copilot/replan", response_model=PlanResponse)
def replan(req: ReplanRequest,
           x_llm_provider: str | None = Header(default=None),
           x_llm_model: str | None = Header(default=None),
           x_llm_reasoning: str | None = Header(default=None),
           x_llm_fast: bool = Header(default=False)) -> PlanResponse:
    """Recovery: diagnose a failed action from its log and propose a new
    action sequence to replace the remaining queue."""
    log = req.log_tail or {}
    log_text = (log.get("text") or "")[-6000:]   # cap context
    system = grounded_system_prompt(
        _REPLAN_PROMPT.format(
            action_guide=json.dumps(ACTION_GUIDE, indent=2, ensure_ascii=False),
            failed_action_json=json.dumps(req.failed_action, indent=2, ensure_ascii=False),
            error_str=req.error[:2000],
            log_which=log.get("which", "?"),
            log_file=log.get("log_file") or "(no log)",
            log_text=log_text or "(empty)",
            remaining_json=json.dumps(req.remaining_actions, indent=2, ensure_ascii=False)[:3000],
            workflow_json=_workflow_json_for_prompt(req.workflow, 12000),
            attempt=req.attempt,
            max_attempts=req.max_attempts,
        ) + _workflow_harness_prompt(req.workflow)
    )
    history = [ChatMessage(role=m.role, content=m.content) for m in req.messages]

    provider = get_provider(x_llm_provider)
    try:
        raw, provider_label, session = _complete_provider(
            provider,
            system=system,
            history=history,
            workflow=req.workflow,
            timeout=180,
            model=x_llm_model,
            reasoning_effort=x_llm_reasoning,
            fast_mode=x_llm_fast,
            reference_ids=req.reference_ids,
        )
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(502, f"LLM upstream error: {exc}") from exc

    obj = _extract_json_object(raw)
    if not obj or "actions" not in obj:
        return PlanResponse(
            provider=provider_label, raw=raw,
            narration=raw[:2000] or "(no recovery plan)",
            actions=[], session=session,
        )

    narration = obj.get("narration", "") or ""
    validated, invalid = _validated_actions(obj.get("actions", []), req.workflow)

    if invalid and not validated:
        return PlanResponse(provider=provider_label, raw=raw,
                            narration=f"{narration}\n\n(Recovery plan {len(invalid)} action(s) failed validation: {_action_error_text(invalid[0])})",
                            actions=[], action_errors=invalid, session=session)
    return PlanResponse(provider=provider_label, raw=raw,
                        narration=narration, actions=validated,
                        action_errors=invalid, session=session)
