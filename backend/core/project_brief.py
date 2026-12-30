"""Tab-owned proposals, bounded progress events and owner-confirmed Plan versions."""
import threading
import time
from typing import Annotated, Literal
from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator

Key = Annotated[str, Field(pattern=r'^[a-zA-Z][a-zA-Z_0-9-]{0,47}$')]
Text = Annotated[str, Field(min_length=1, max_length=240)]
Number = Annotated[float, Field(strict=True, ge=-1e12, le=1e12)]


class Strict(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False, str_strip_whitespace=True)


class Parameter(Strict):
    id: Key
    label: Text
    value: Number | None
    unit: str = Field(max_length=24)
    group: Literal['geometry', 'flow', 'material', 'other']


class Section(Strict):
    label: Text
    length: Key
    points: list[tuple[Number, Number]] = Field(min_length=3, max_length=512)
    speed: Key | None = None
    direction_deg: Key | None = None


class Item(Strict):
    id: Key
    label: Text
    detail: Text


class Proposal(Strict):
    title: Text
    dimension: Literal['2D', '3D', 'unknown']
    parameters: list[Parameter] = Field(max_length=48)
    section: Section | None = None
    boundaries: list[Item] = Field(max_length=48)
    targets: list[Item] = Field(max_length=32)
    questions: list[Text] = Field(max_length=24)
    next_step: Text

    @model_validator(mode='after')
    def validate_links(self):
        for rows in (self.parameters, self.boundaries, self.targets):
            if len({row.id for row in rows}) != len(rows):
                raise ValueError('Use distinct stable IDs in each collection.')
        section = self.section
        if section:
            by_id = {p.id: p for p in self.parameters}
            length = by_id.get(section.length)
            if not length or length.value is None or length.value <= 0 or length.unit not in ('m', 'mm', 'cm'):
                raise ValueError('Section needs a positive length in m, cm or mm.')
            if section.speed and section.speed not in by_id:
                raise ValueError('Unknown speed parameter.')
            if section.direction_deg:
                angle = by_id.get(section.direction_deg)
                if not angle or angle.unit not in ('°', 'deg'):
                    raise ValueError('Specify a flow direction in degrees.')
            if (len(set(section.points)) < 3 or any(abs(x) > 10 or abs(y) > 10 for x, y in section.points)):
                raise ValueError('Use normalized section coordinates.')
        return self


class Address(Strict):
    workspace_id: UUID
    page_id: UUID


class Version(Address):
    revision: UUID


class Share(Version):
    previous: UUID | None = None
    brief: str = Field(min_length=1, max_length=2000)
    plan: Proposal | None = None


class Progress(Version):
    message: str = Field(min_length=1, max_length=160)
    state: Literal['working', 'needs_input', 'blocked'] = 'working'


class Answer(Version):
    plan: Proposal


class Exchanges:
    ttl = 1800
    limit = 64

    def __init__(self):
        self.pages = {}
        self.lock = threading.Lock()

    @staticmethod
    def record(entry, kind, message=''):
        events = entry['events']
        if events and (events[-1]['kind'], events[-1]['message']) == (kind, message):
            return
        events.append(dict(kind=kind, message=message, at=int(time.time()*1000)))
        if len(events) > 48:
            del events[2]

    def process(self, action, request, workspace):
        if str(request.workspace_id) != workspace:
            raise HTTPException(403, 'Wrong Workbench workspace.')
        key = (workspace, request.page_id)
        with self.lock:
            now = time.monotonic()
            self.pages = {k: v for k, v in self.pages.items() if v['expires'] > now}
            entry = self.pages.get(key)
            if action == 'share':
                if (entry and entry['draft'].revision != request.previous) or request.revision == request.previous:
                    raise HTTPException(409, 'The browser draft has changed. Request a new reference.')
                if not entry and len(self.pages) >= self.limit:
                    raise HTTPException(429, 'Too many active previews.')
                self.pages[key] = dict(draft=request, expires=now+self.ttl, answer=None, connected=False, events=[])
                self.record(self.pages[key], 'shared')
                return {'status': 'waiting', 'revision': request.revision}
            if not entry:
                raise HTTPException(410, 'This link is no longer active. Share the brief again.')
            current = entry['draft']
            if action == 'read':
                if not entry['connected']:
                    self.record(entry, 'read')
                entry['connected'] = True
                return {'brief': current.brief, 'page_id': request.page_id, 'revision': current.revision,
                        'plan': entry['answer'] or current.plan, 'pending_review': bool(entry['answer'])}
            if current.revision != request.revision:
                raise HTTPException(409, 'Draft revision changed. Read the current draft again.')
            if action == 'progress':
                if entry['answer'] or not entry['connected']:
                    raise HTTPException(409, 'Read the current draft and wait for any outstanding review.')
                self.record(entry, request.state, request.message)
                return {'status': 'reported', 'revision': current.revision}
            if action == 'stage':
                if entry['answer']:
                    raise HTTPException(409, 'An earlier suggestion is awaiting review.')
                self.record(entry, 'received')
                entry.update(answer=request.plan, connected=True)
                return {'status': 'awaiting_review', 'revision': current.revision}
            if action == 'close':
                del self.pages[key]
                return {'status': 'closed'}
            if action != 'poll':
                raise ValueError('Unknown preview operation')
            return {'revision': current.revision, 'connected': entry['connected'], 'plan': entry['answer'],
                    'events': list(entry['events']), 'now': int(time.time()*1000)}


exchange = Exchanges()


class Library(Strict):
    workspace_id: UUID


class Document(Library):
    plan_id: UUID


class Confirmation(Document):
    expected_version: int = Field(strict=True, ge=0)
    request_id: UUID
    brief: str = Field(min_length=1, max_length=2000)
    plan: Proposal


def versions(req: Library, workspace: str):
    from core import plugin_workspace as store

    if str(req.workspace_id) != workspace:
        raise HTTPException(403, 'Wrong Workbench workspace.')
    with store.db() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS project_plan_versions (
            workspace TEXT NOT NULL, document TEXT NOT NULL, version INTEGER NOT NULL,
            request TEXT NOT NULL, saved_at INTEGER NOT NULL, title TEXT NOT NULL,
            brief TEXT NOT NULL, plan TEXT NOT NULL, PRIMARY KEY(workspace, document, version),
            UNIQUE(workspace, document, request))""")
        if not isinstance(req, Document):
            rows = db.execute("""SELECT document AS plan_id, title, saved_at, version FROM project_plan_versions v
                WHERE workspace=? AND version=(SELECT MAX(version) FROM project_plan_versions h
                WHERE h.workspace=v.workspace AND h.document=v.document) ORDER BY saved_at DESC""", (workspace,))
            return {'plans': [dict(row) for row in rows]}
        key = workspace, str(req.plan_id)
        if isinstance(req, Confirmation):
            latest = db.execute("""SELECT * FROM project_plan_versions WHERE workspace=? AND document=?
                                 ORDER BY version DESC LIMIT 1""", key).fetchone()
            current = latest['version'] if latest else 0
            payload = req.plan.model_dump_json()
            duplicate = db.execute("""SELECT * FROM project_plan_versions WHERE workspace=? AND document=?
                                    AND request=?""", (*key, str(req.request_id))).fetchone()
            if duplicate:
                if (duplicate['brief'] != req.brief or duplicate['plan'] != payload
                        or duplicate['version'] != req.expected_version+1):
                    raise HTTPException(409, 'The confirmation request has changed.')
                return {'version': duplicate['version'], 'latest': current}
            if req.expected_version != current:
                raise HTTPException(409, 'A newer Plan exists. Compare it with your draft before confirming.')
            if latest and (latest['brief'], latest['plan']) == (req.brief, payload):
                return {'version': current, 'latest': current}
            db.execute("""INSERT INTO project_plan_versions
                       (workspace, document, version, request, saved_at, title, brief, plan)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                       (*key, current+1, str(req.request_id), int(time.time()*1000), req.plan.title, req.brief, payload))
            return {'version': current+1, 'latest': current+1}
        rows = db.execute("""SELECT version, saved_at, brief, plan FROM project_plan_versions
                          WHERE workspace=? AND document=? ORDER BY version DESC""", key)
        return {'plan_id': req.plan_id, 'versions': [
            {**dict(row), 'plan': Proposal.model_validate_json(row['plan'])} for row in rows]}
