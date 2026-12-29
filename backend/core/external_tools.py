"""Registered CAD and meshing tools on the user's Workbench installation."""
from pathlib import Path
import os
import platform
import plistlib
import shutil
import socket
from typing import Literal
from uuid import uuid4

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

from core import case_access, case_paths
from core.case_documents import document_revision, read_bytes, write_bytes

REGISTRY = '.prepfoam/external-tools.json'
PRODUCTS = {'freecad': 'FreeCAD', 'fluent': 'Fluent Meshing'}


class Registration(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    product: Literal['freecad', 'fluent']
    location: Literal['workbench', 'external']
    host: str = Field(default='', max_length=100)
    version: str = Field(default='', max_length=60)


class Profile(Registration):
    id: str = Field(pattern=r'^tool_[a-f0-9]{16}$')


class Registry(BaseModel):
    model_config = ConfigDict(extra='forbid')
    profiles: list[Profile] = Field(default_factory=list, max_length=32)


def local_host() -> str:
    return socket.gethostname()[:100]


def discover() -> dict:
    freecad = shutil.which('FreeCAD') or shutil.which('freecad') or shutil.which('FreeCADCmd') or shutil.which('freecadcmd')
    fluent = shutil.which('fluent')
    version = ''
    bundle = Path('/Applications/FreeCAD.app/Contents')
    if platform.system() == 'Darwin' and os.access(bundle / 'MacOS/FreeCAD', os.X_OK):
        freecad = freecad or str(bundle / 'MacOS/FreeCAD')
        try:
            with (bundle / 'Info.plist').open('rb') as stream:
                version = str(plistlib.load(stream).get('CFBundleShortVersionString', ''))[:60]
        except (OSError, ValueError):
            pass
    return {product: {'version': version if product == 'freecad' else ''}
            for product, executable in [('freecad', freecad), ('fluent', fluent)] if executable}


def _load():
    root = case_paths.DEFAULT_CASES_ROOT
    raw = read_bytes(root, REGISTRY)
    try:
        return Registry.model_validate_json(raw) if raw else Registry(), document_revision(raw)
    except ValueError as error:
        raise HTTPException(409, 'The saved external tool registry is invalid.') from error


def _describe(profile: Profile, detected: dict) -> dict:
    installed = profile.location == 'workbench' and profile.product in detected
    return {**profile.model_dump(), 'name': PRODUCTS[profile.product],
            'status': 'detected' if installed else 'file_exchange'}


def inventory() -> dict:
    registered, revision = _load()
    detected = discover()
    return {'revision': revision, 'host': local_host(),
            'detected': [{'product': product, 'name': PRODUCTS[product], **data}
                         for product, data in detected.items()],
            'profiles': [_describe(profile, detected) for profile in registered.profiles]}


def profile_by_id(profile_id: str) -> dict | None:
    registry, _ = _load()
    row = next((profile for profile in registry.profiles if profile.id == profile_id), None)
    return _describe(row, discover()) if row else None


def register(registration: Registration, expected_revision: str, *, preview: bool = False) -> dict:
    root = case_paths.DEFAULT_CASES_ROOT
    with case_access.case_lock(root):
        registry, revision = _load()
        if expected_revision != revision:
            raise HTTPException(409, 'External tools changed. Refresh the list before registering.')
        detected = discover()
        if registration.location == 'workbench':
            if registration.product not in detected:
                raise HTTPException(422, 'This tool was not detected on the Workbench host.')
            registration = registration.model_copy(update={'host': local_host(),
                'version': detected[registration.product]['version'] or registration.version})
        elif not registration.host:
            raise HTTPException(422, 'Give the computer with the installed software a name.')
        existing = next((profile for profile in registry.profiles if
                         profile.product == registration.product and profile.location == registration.location and
                         (profile.location == 'workbench' or profile.host.casefold() == registration.host.casefold())), None)
        if not existing and len(registry.profiles) >= 32:
            raise HTTPException(422, 'This Workbench supports up to 32 external tool profiles.')
        row = Profile(id=existing.id if existing else 'tool_' + uuid4().hex[:16], **registration.model_dump())
        if preview:
            return {'status': 'validated', 'profile': _describe(row, detected), 'revision': revision}
        if existing != row:
            registry.profiles = [profile for profile in registry.profiles if profile.id != row.id] + [row]
            write_bytes(root, REGISTRY, (registry.model_dump_json(indent=2) + '\n').encode(), revision)
        return inventory()


class RegisterRequest(Registration):
    expected_revision: str = Field(pattern=r'^[a-f0-9]{64}$')
