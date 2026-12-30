#!/usr/bin/env python3
"""Build a portable ZIP and optional Git-marketplace tree, without installing."""
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import shutil
import subprocess
import zipfile

DELIVERY_DOCS = (
    'LICENSE', 'THIRD_PARTY_NOTICES.md', 'harness/common/backward_step_COPYING',
    'TUTORIAL.md', 'docs/PROJECT_FIRST.md', 'docs/engineering/PROJECT_TRIAL_HOST.md', 'docs/START_ZH.md', 'docs/SUPPORT.md', 'docs/showcase/README.md',
    'docs/engineering/PREVIEW_VERIFICATION.md',
    'docs/engineering/TUTORIAL_REVIEW_0122.md',
    'docs/engineering/GROUP_HELP_20261113.md',
    'docs/engineering/PARAMETER_STUDIES.md',
    'docs/engineering/SOLVER_WORKFLOWS_20261111.md',
    'docs/engineering/EXTERNAL_CAD_HOSTS.md',
    'docs/engineering/POST_PROCESSING_OBJECTS_20261102.md',
    'docs/CODEX_PLUGIN_CLIENT_INSTALL.md',
    'docs/engineering/PROJECT_ENVIRONMENT_PACKS_20261102.md',
    'docs/engineering/CUSTOM_SYSTEMS_0119.md',
    'docs/engineering/PROJECT_DIAGRAMS_0118.md',
    'docs/RELEASE_NOTES.md',
    'docs/engineering/EXAMPLE_CASES_LAUNCH.md',
    'docs/engineering/FM_REN2017_NATIVE_TRIAL.md',
    'docs/engineering/CODEX_DAILY_WORKFLOW.md',
    'docs/engineering/CODEX_CONFIGURATION_V4.md',
    'docs/engineering/CODEX_CONTINUOUS_LINK.md',
    'docs/engineering/CODEX_DEVELOPMENT_HANDOFF.md',
    'docs/engineering/CODEX_STABLE_CONNECTION.md',
    'docs/engineering/CODE_SERVER_WORKSPACE.md',
    'docs/engineering/ENGINEERING_BASELINE.md',
    'docs/AI_SETTINGS_SUGGESTIONS.md',
    'docs/engineering/TUTORIAL_EVIDENCE_WORKFLOW.md',
    'docs/engineering/CASE_GUIDE_20261029.md',
    'docs/engineering/KONVA_ANNOTATIONS.md',
)
HANDOFF_REFERENCE = 'plugins/openfoam-workbench/skills/workbench/references/development-handoff.md'


VERSION_MIRRORS = (
    'frontend/package.json', 'frontend/package-lock.json',
    'plugins/openfoam-workbench/package.json',
    'plugins/openfoam-workbench/package-lock.json',
    'plugins/openfoam-workbench/plugin.json',
    'plugins/openfoam-workbench/.codex-plugin/plugin.json',
)

INSTALL_GUIDES = ('README.md', 'docs/CODEX_PLUGIN_CLIENT_INSTALL.md', 'plugins/openfoam-workbench/README.md')
ENTRY_POINTS = ('server.cjs', 'configure.cjs', 'gateway.cjs')


def checked_release(root):
    release = json.loads((root / 'release.json').read_text(encoding='utf-8'))
    version = release['version']
    for name in VERSION_MIRRORS:
        manifest = json.loads((root / name).read_text(encoding='utf-8'))
        versions = [manifest.get('version')]
        if name.endswith('package-lock.json'):
            versions.append(manifest.get('packages', {}).get('', {}).get('version'))
        if any(value != version for value in versions):
            raise ValueError(f'Release version mismatch: {name} != release.json ({version})')
    return version


def bump_patch(root):
    old = checked_release(root)
    base, patch = old.rsplit('.', 1)
    new = f'{base}.{int(patch) + 1}'
    changes = {}
    for name in ('release.json', *VERSION_MIRRORS, *INSTALL_GUIDES):
        path = root / name
        source = path.read_text(encoding='utf-8')
        if name in INSTALL_GUIDES:
            if old not in source:
                raise ValueError(f'Expected {old} in {name}')
            changes[path] = source.replace(old, new)
            continue
        manifest = json.loads(source)
        manifest['version'] = new
        if name.endswith('package-lock.json'):
            manifest['packages']['']['version'] = new
        # Preserve lockfile formatting and dependencies with the same version number.
        changes[path] = source.replace(f'"{old}"', f'"{new}"', 2 if name.endswith('package-lock.json') else 1)
        if json.loads(changes[path]) != manifest:
            raise ValueError(f'Unexpected version layout in {name}')
    for path, content in changes.items():
        path.write_text(content, encoding='utf-8')
    return checked_release(root)


def _write_member(archive, name, data):
    info = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
    info.compress_type = zipfile.ZIP_DEFLATED
    info.external_attr = 0o644 << 16
    archive.writestr(info, data)


def _tracked(root, *paths):
    names = subprocess.check_output(
        ['git', 'ls-files', '-z', '--cached', '--', *paths], cwd=root, text=True)
    return names.rstrip('\0').split('\0') if names else []


def server_bundle(root, output):
    candidates = _tracked(root, 'backend', 'frontend/src', 'frontend/public', 'harness', 'scripts',
                          'examples/geometry-studio', 'examples/tutorial-projects', 'examples/system-plugins',
                          ':(exclude)scripts/rotor37', ':(exclude)scripts/package_demos.py',
                          ':(exclude)scripts/package_codex_plugin.py')
    allowed = {'.py', '.js', '.ts', '.vue', '.css', '.json', '.md', '.txt', '.yaml', '.yml', '.png', '.jpg', '.jpeg', '.webp', '.svg', '.scad', '.html', '.ico'}
    files = {name for name in candidates if (Path(name).suffix in allowed or name.startswith('examples/tutorial-projects/')) and not any(part in {'evidence', '__pycache__', 'node_modules', 'dist', 'legacy'} for part in Path(name).parts)}
    files.update(['frontend/package.json', 'frontend/package-lock.json', 'frontend/index.html', 'frontend/vite.config.js',
                  'frontend/viteDemoAuth.js', 'frontend/tsconfig.app.json',
                  'frontend/postcss.config.js', 'frontend/tailwind.config.js', '.env.example', 'README.md',
                  'release.json',
                  'tools/requirements-geometry-studio.txt', 'scripts/workbench_local_editor.mjs',
                  'frontend/public/yacv/YACV-LICENSE',
                  'docs/DEPLOYMENT_LINUX.md', 'docs/CODEX_ONBOARDING.md', 'CONTRIBUTING.md', 'docs/CODEX_DEPLOYMENT_PROMPT.md',
                  *DELIVERY_DOCS, HANDOFF_REFERENCE])
    with zipfile.ZipFile(output, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
        for name in sorted(files):
            source = root / name
            if not source.is_file() or source.is_symlink():
                continue
            if source.stat().st_size > 8_000_000:
                raise ValueError(f'Review oversized server asset: {name}')
            _write_member(archive, name, source.read_bytes())
        _write_member(archive, 'WORKBENCH_PLUGIN_RELEASE', checked_release(root) + '\n')


def marketplace_members(root):
    plugin = root / "plugins/openfoam-workbench"
    skills = _tracked(root, 'plugins/openfoam-workbench/skills')
    skill_files = [root / name for name in skills if name.endswith(('/SKILL.md', '/agents/openai.yaml'))
                   or ('/references/' in name and name.endswith('.md'))]
    files = [plugin / ".codex-plugin/plugin.json", plugin / "plugin.json", plugin / "mcp.json", plugin / "README.md", plugin / 'LICENSE',
             *skill_files, *(plugin / "dist" / name for name in ENTRY_POINTS),
             plugin / "dist/THIRD_PARTY_NOTICES.txt", plugin / 'dist/setup-host.py', plugin / 'dist/workbench-server.zip']
    marketplace = '.agents/plugins/marketplace.json'
    members = {marketplace: (root / marketplace).read_bytes(),
               "README.md": (plugin / "README.md").read_text(encoding='utf-8').replace("(../../docs/", "(docs/").encode()}
    members['release.json'] = (root / 'release.json').read_bytes()
    members.update({name: (root / name).read_bytes() for name in DELIVERY_DOCS})
    for file in files:
        if any(part.is_symlink() for part in (file, *file.parents)):
            raise ValueError(f'Review symlink in plugin delivery: {file.relative_to(plugin)}')
        members['plugins/openfoam-workbench/' + file.relative_to(plugin).as_posix()] = file.read_bytes()
    return members


def write_marketplace(output, members):
    for name in members:
        path = PurePosixPath(name)
        if path.is_absolute() or '..' in path.parts or '\\' in name or ':' in name:
            raise ValueError(f'Invalid marketplace member: {name}')
    output.mkdir(parents=True, exist_ok=False)
    for name, data in sorted(members.items()):
        target = output / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)


def write_archive(output, members):
    output.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output, "x", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, data in sorted(members.items()):
            _write_member(archive, 'openfoam-workbench-plugin/' + name, data)


def main():
    root = Path(__file__).resolve().parents[1]
    plugin = root / 'plugins/openfoam-workbench'
    version = checked_release(root)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path)
    parser.add_argument('--bump-patch', action='store_true', help='Only update release, package versions and installation guides.')
    parser.add_argument('--marketplace-output', type=Path,
                        help='Also export a NEW directory for reviewed Git marketplace publication; no git/install/push.')
    args = parser.parse_args()
    if args.bump_patch:
        if args.output or args.marketplace_output:
            parser.error('Bump the version separately from packaging.')
        print(f'Updated {version} to {bump_patch(root)}')
        return
    args.output = args.output or root / f'data/exports/openfoam-workbench-plugin-{version}-preview.zip'
    for output in (args.output, args.marketplace_output):
        if output is not None and (output.exists() or output.is_symlink()):
            parser.error(f'Output already exists: {output}; existing files/directories are never overwritten.')
    if args.marketplace_output and (args.output.resolve().is_relative_to(args.marketplace_output.resolve())
                                   or args.marketplace_output.resolve().is_relative_to(args.output.resolve())):
        parser.error('ZIP and marketplace directory must be separate outputs.')
    node = shutil.which('node')
    if not node or not (plugin / 'node_modules/esbuild').is_dir():
        parser.error("Node >=20 and the plugin's npm ci dependencies are required to build; see its README.")
    subprocess.run([node, 'scripts/build.mjs'], cwd=plugin, check=True)
    server_bundle(root, plugin / 'dist/workbench-server.zip')
    members = marketplace_members(root)
    write_archive(args.output, members)
    if args.marketplace_output:
        write_marketplace(args.marketplace_output, members)
        print(f'Marketplace review tree: {args.marketplace_output} (not published or installed)')
    print(f'Archive: {args.output}')
    print(f'SHA-256: {hashlib.sha256(args.output.read_bytes()).hexdigest()}')


if __name__ == "__main__":
    main()
