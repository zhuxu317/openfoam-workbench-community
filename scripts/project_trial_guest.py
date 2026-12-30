"""Fixed two-stage runner for a disposable, operator-reviewed Lima guest."""
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import resource
import shutil
import signal
import subprocess
import sys
import time

TOOLS = {'blockMesh', 'checkMesh', 'splitMeshRegions', 'pimpleFoam', 'chtMultiRegionSimpleFoam'}
SOLVE_FILES = {
    'channel': ['log.pimpleFoam'] + [f'postProcessing/{k}/0/surfaceFieldValue.dat'
                                    for k in ('inletQ', 'outletQ', 'inletP', 'outletP')],
    'rotor': ['log.pimpleFoam', 'postProcessing/velocity_samples/0/U', 'postProcessing/velocity_samples/0/p'],
    'ventola': ['log.chtMultiRegionSimpleFoam', 'postProcessing/air/inlet_mass/0/surfaceFieldValue.dat',
                'postProcessing/air/outlet_mass/0/surfaceFieldValue.dat',
                'postProcessing/aluminium/ofw_plan_max_T/0/volFieldValue.dat',
                'postProcessing/aluminium/ofw_plan_max_T/0/surfaceFieldValue.dat']
}


def send(**data):
    print(json.dumps(data), flush=True)


def check(ok, message):
    if not ok:
        raise ValueError(message)


def fingerprint(root):
    digest = hashlib.sha256()
    for f in sorted(root.rglob('*')):
        check(not f.is_symlink(), 'Unexpected link in the trial.')
        if f.is_file():
            digest.update(str(f.relative_to(root)).encode()+b'\0')
            with f.open('rb') as handle:
                content = hashlib.sha256()
                while chunk := handle.read(1024*1024):
                    content.update(chunk)
                digest.update(content.digest())
    return digest.hexdigest()


def environment(home):
    check(os.geteuid() != 0 and not Path('/Users').exists(), 'Use an unprivileged guest without host mounts.')
    env = dict(HOME=str(home), PATH='/usr/bin:/bin', LC_ALL='C', USER='trial')
    output = subprocess.check_output(['/bin/bash', '--noprofile', '--norc', '-c',
        'source /usr/lib/openfoam/openfoam2306/etc/bashrc >/dev/null || :; /usr/bin/env -0'], env=env, cwd='/tmp')
    env = dict(item.split('=', 1) for item in output.decode().split('\0') if '=' in item)
    check(env.get('WM_PROJECT_VERSION') == 'v2306', 'Stock OpenCFD v2306 is required.')
    env['OMP_NUM_THREADS'] = '1'
    hashes = {}
    for tool in sorted(TOOLS):
        binary = Path(shutil.which(tool, path=env['PATH']) or '/missing').resolve()
        check(binary.is_relative_to('/usr/lib/openfoam/openfoam2306') and binary.stat().st_uid == 0,
              'Review the stock runtime binaries.')
        hashes[tool] = hashlib.sha256(binary.read_bytes()).hexdigest()
    return env, hashes


def run(cwd, env, commands, stop, kind):
    resource.setrlimit(resource.RLIMIT_CPU, (450, 455))
    resource.setrlimit(resource.RLIMIT_AS, (4_000_000_000, 4_000_000_000))
    resource.setrlimit(resource.RLIMIT_FSIZE, (300_000_000, 300_000_000))
    deadline = time.monotonic()+480
    for args in commands:
        check(not stop.exists(), 'Cancelled.')
        check(args[0] in TOOLS, 'Unknown command.')
        send(current=args[0])
        log_path = cwd/('log.'+args[0])
        with log_path.open('xb') as log:
            with subprocess.Popen(args, env=env, cwd=cwd, stdin=subprocess.DEVNULL,
                                  stdout=log, stderr=subprocess.STDOUT, start_new_session=True) as job:
                last = None
                while job.poll() is None:
                    if args[0] in ('pimpleFoam', 'chtMultiRegionSimpleFoam'):
                        with log_path.open('rb') as current:
                            current.seek(max(0, log_path.stat().st_size-32768))
                            times = re.findall(rb'(?m)^Time = ([0-9.eE+-]{1,20})$', current.read())
                        if times and times[-1] != last:
                            last = times[-1]
                            total = {'channel': ' / 0.04 s', 'ventola': ' / 10', 'rotor': ' / 0.05 s'}[kind]
                            send(current=args[0]+' · '+last.decode()+total)
                    if stop.exists() or time.monotonic() > deadline:
                        os.killpg(job.pid, signal.SIGKILL)
                        raise ValueError('Cancelled.' if stop.exists() else 'Time limit exceeded.')
                    time.sleep(.25)
                check(job.returncode == 0, args[0]+' failed. Check the trial inputs.')


def main():
    os.umask(0o077)
    req = json.load(sys.stdin)
    stage = req['stage']
    if stage == 'inspect':
        send(hashes=environment(Path('/nonexistent'))[1])
        return
    check(re.fullmatch('[a-f0-9]{32}', req['id']), 'Invalid trial ID.')
    work = Path('/tmp') / ('ofw-project-'+req['id'])
    if stage == 'mesh':
        check(not work.exists(), 'Review the trial ID.')
        check(shutil.disk_usage('/tmp').free > 1_500_000_000, 'Not enough free trial storage.')
        work.mkdir(mode=0o700)
        (work/'input').mkdir()
        (work/'home').mkdir()
    check(not work.is_symlink() and work.stat().st_uid == os.getuid(), 'Staged mesh is unavailable.')
    stop = work/'stop'
    if stage == 'cancel':
        stop.touch()
        return
    env, hashes = environment(work/'home')
    check(hashes == req['hashes'], 'Runtime changed. Review the guest again.')
    root = work/'input'
    cwd = root
    keep = False
    try:
        if stage == 'mesh':
            for name, data in req['files'].items():
                check(not Path(name).is_absolute() and '..' not in Path(name).parts, 'Invalid input path.')
                path = root/name
                path.parent.mkdir(exist_ok=True, parents=True)
                path.write_bytes(base64.b64decode(data, validate=True))
            if req['kind'] == 'ventola':
                cwd = root/'mesh'
        else:
            check(stage == 'solve' and req['mesh_hash'] == fingerprint(root), 'Mesh files changed. Review again.')
        run(cwd, env, req['commands'], stop, req['kind'])
        if stage == 'mesh' and req['kind'] == 'ventola':
            for name in ('air', 'aluminium'):
                folder = Path('constant')/name/'polyMesh'
                (cwd/folder).rename(root/folder)
        names = (['log.' + cmd[0] for cmd in req['commands']] if stage == 'mesh'
                 else SOLVE_FILES[req['kind']])
        evidence = {}
        for name in names:
            f = cwd/name
            if f.is_file():
                check(not f.is_symlink() and f.stat().st_size < 4_000_000, 'Unexpected evidence.')
                evidence[name] = base64.b64encode(f.read_bytes()).decode()
        if stage == 'solve' and req['kind'] in ('ventola', 'rotor'):
            # The reviewed reader is bundled with this runner by the host.
            surface = ventola_surface(root) if req['kind']=='ventola' else rotor_surface(root)
            encoded = json.dumps(surface, separators=(',', ':'), allow_nan=False).encode()
            check(len(encoded) < 4_000_000, 'Unexpected surface size.')
            evidence['surface.json'] = base64.b64encode(encoded).decode()
        send(files=evidence, mesh_hash=fingerprint(root) if stage == 'mesh' else '')
        keep = stage == 'mesh'
    finally:
        if not keep:
            shutil.rmtree(work)


if __name__ == '__main__':
    try:
        main()
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        send(error=str(exc)[:220])
        sys.exit(1)
