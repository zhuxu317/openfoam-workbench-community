"""Saved project locations and compute intent. No file transfer or execution."""
from __future__ import annotations

import socket
from pathlib import Path
from typing import Generic, Literal, TypeVar
from urllib.parse import urlsplit

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from core.case_access import case_lock
from core.case_documents import document_revision, read_bytes, write_bytes
from core.plugin_workspace import workspace

DOCUMENT = '.prepfoam/deployment.json'


class DeploymentSettings(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)


def _browser_address(value: str, paths: tuple[str, ...]) -> str:
    if not value:
        return ''
    message = 'Use HTTPS or loopback HTTP with a supported path and no credentials, query, or fragment.'
    if any(char.isspace() for char in value) or any(char in value for char in '\\?#'):
        raise ValueError(message)
    try:
        url = urlsplit(value)
        port, host = url.port, url.hostname
    except ValueError as error:
        raise ValueError(message) from error
    loopback = host in ('localhost', '127.0.0.1', '::1')
    if (not host or url.username is not None or url.password is not None
            or url.path not in paths or port == 0
            or not (url.scheme == 'https' or (url.scheme == 'http' and loopback))):
        raise ValueError(message)
    hostname = f'[{host}]' if ':' in host else host
    port_suffix = f':{port}' if port and (url.scheme, port) not in (('https', 443), ('http', 80)) else ''
    return f'{url.scheme}://{hostname}{port_suffix}{"/editor/" if url.path.startswith("/editor") else ""}'


class WorkbenchLocation(DeploymentSettings):
    name: str = Field('', max_length=120)
    browser_url: str = Field('', max_length=500)

    @field_validator('browser_url')
    @classmethod
    def browser_origin(cls, value: str) -> str:
        return _browser_address(value, ('', '/'))


class FileLocation(DeploymentSettings):
    mode: Literal['workbench', 'local', 'shared', 'remote'] = 'workbench'
    host: str = Field('', max_length=255)
    case_directory: str = Field('', max_length=1024)
    results_directory: str = Field('', max_length=1024)
    editor_url: str = Field('', max_length=500)

    @field_validator('editor_url')
    @classmethod
    def editor_address(cls, value: str) -> str:
        return _browser_address(value, ('', '/', '/editor', '/editor/'))


class ComputeLocation(DeploymentSettings):
    mode: Literal['workbench', 'direct', 'slurm'] = 'workbench'
    host: str = Field('', max_length=255)
    partition: str = Field('', max_length=120)
    account: str = Field('', max_length=120)
    qos: str = Field('', max_length=120)
    ntasks: int | None = Field(None, strict=True, gt=0, le=1_000_000)
    wall_time: str = Field('', max_length=40)
    memory: str = Field('', max_length=40)
    scratch_directory: str = Field('', max_length=1024)
    runtime_setup: str = Field('', max_length=2000)
    instructions: str = Field('', max_length=8000)


class DeploymentProfile(DeploymentSettings):
    profile_name: str = Field('', max_length=60)
    workbench: WorkbenchLocation = Field(default_factory=WorkbenchLocation)
    files: FileLocation = Field(default_factory=FileLocation)
    compute: ComputeLocation = Field(default_factory=ComputeLocation)


Location = TypeVar('Location', FileLocation, ComputeLocation)


class SavedLocation(DeploymentSettings, Generic[Location]):
    name: str = Field('', max_length=60)
    settings: Location


class LocationProfiles(DeploymentSettings, Generic[Location]):
    active: str = Field('', max_length=60)
    saved: list[SavedLocation[Location]] = Field(default_factory=list, max_length=15)

    @model_validator(mode='after')
    def unique_profiles(self):
        names = [self.active, *(profile.name for profile in self.saved)]
        if len(set(names)) != len(names):
            raise ValueError('Environment profiles must have distinct names.')
        return self


class EnvironmentProfiles(DeploymentSettings):
    files: LocationProfiles[FileLocation] = Field(default_factory=LocationProfiles[FileLocation])
    compute: LocationProfiles[ComputeLocation] = Field(default_factory=LocationProfiles[ComputeLocation])


class DeploymentDocument(DeploymentSettings):
    schema_version: Literal[1] = 1
    workbench: WorkbenchLocation = Field(default_factory=WorkbenchLocation)
    files: FileLocation = Field(default_factory=FileLocation)
    compute: ComputeLocation = Field(default_factory=ComputeLocation)
    profiles: EnvironmentProfiles = Field(default_factory=EnvironmentProfiles)

    @model_validator(mode='before')
    @classmethod
    def migrate_combined_profiles(cls, value):
        if not isinstance(value, dict):
            return value
        document = value.copy()
        name = document.pop('profile_name', '')
        legacy = document.pop('saved_profiles', [])
        if 'profiles' not in document and (name or legacy):
            if not isinstance(legacy, list):
                raise ValueError('Saved environment profiles must be a list.')
            rows = [DeploymentProfile.model_validate(row) for row in legacy]
            document['profiles'] = {
                section: {'active': name, 'saved': [
                    {'name': row.profile_name, 'settings': getattr(row, section)} for row in rows
                ]} for section in ('files', 'compute')
            }
        return document


class SaveDeploymentRequest(DeploymentSettings):
    case_path: str
    expected_revision: str = Field(pattern=r'^[a-f0-9]{64}$')
    document: DeploymentDocument


def _decode(raw: bytes) -> DeploymentDocument:
    if not raw:
        return DeploymentDocument()
    try:
        return DeploymentDocument.model_validate_json(raw)
    except ValueError as error:
        raise HTTPException(422, 'Saved project environment is invalid. Review or export it before replacing it.') from error


def _observed(case: Path) -> dict:
    return {'host': socket.gethostname(), 'case_directory': str(case), 'workspace_id': workspace()['workspace_id']}


def _response(revision: str, document: DeploymentDocument, observed: dict) -> dict:
    return {'revision': revision, 'document': document.model_dump(), 'observed': observed}


def read_deployment(case: Path) -> dict:
    raw = read_bytes(case, DOCUMENT)
    return _response(document_revision(raw), _decode(raw), _observed(case))


def read_editor_url(case: Path) -> str:
    return _decode(read_bytes(case, DOCUMENT)).files.editor_url


def recommendation_revisions(case: Path) -> dict:
    from core.project_environment import FILE

    return {'deployment_revision': document_revision(read_bytes(case, DOCUMENT)),
            'environment_revision': document_revision(read_bytes(case, FILE))}


def recommendation_context(case: Path, section: str) -> dict:
    from core import project_environment

    deployment = read_deployment(case)
    document = deployment['document']
    runtime = project_environment.get(case, include_inventory=section == 'runtime')
    record = runtime['record'] or {}
    context = {
        'section': section, 'deployment_revision': deployment['revision'],
        'environment_revision': runtime['revision'], 'observed': deployment['observed'],
        'saved_service_name': document['workbench']['name'],
        'files': {key: document['files'][key] for key in ('mode', 'host', 'case_directory', 'results_directory')},
        'compute': {key: document['compute'][key] for key in ('mode', 'host', 'partition', 'ntasks', 'wall_time')},
        'profiles': {key: {'active': group['active'], 'saved': [row['name'] for row in group['saved']]}
                     for key, group in document['profiles'].items()},
        'application': runtime['application'], 'binding_status': runtime['status'],
        'bound_runtime': {key: record.get('binding', {}).get(key) for key in ('id', 'version', 'release_channel')} if record else None,
        'selection': record.get('selection'),
    }
    if section == 'runtime':
        version, source = project_environment.recorded_case_version(case)
        context['recorded_version'] = {'version': version, 'source': source}
        context['runtime_requirements'] = runtime.get('requirements')
        context['runtime_setup'] = runtime.get('setup')
        context['runtime_inventory'] = [
            {key: row[key] for key in ('id', 'version', 'release_channel', 'configured', 'execution_verified')}
            for row in runtime['inventory']['runtimes'] if row['version'] in runtime['catalog']['versions']
        ]
    return context


def save_deployment(case: Path, document: DeploymentDocument, expected_revision: str) -> dict:
    observed = _observed(case)
    with case_lock(case):
        previous = _decode(read_bytes(case, DOCUMENT))
        if 'profiles' not in document.model_fields_set:
            document = document.model_copy(update={'profiles': previous.profiles})
        payload = (document.model_dump_json(indent=2) + '\n').encode()
        revision = write_bytes(case, DOCUMENT, payload, expected_revision)
    return _response(revision, document, observed)
