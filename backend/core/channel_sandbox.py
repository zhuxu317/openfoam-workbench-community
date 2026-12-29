"""One Linux child per fixed teaching stage. No Case data is used as a command.

Run only as a separate, isolated interpreter. All changes to the process below
are irreversible and local to the child. Failure at any step prevents exec.
"""
from __future__ import annotations

import ctypes as C
import errno
import os
from pathlib import Path
import signal
import sys

BUILD = 'platforms/linux64GccDPInt32Opt'
COMMANDS = (('blockMesh',), ('checkMesh', '-allGeometry', '-allTopology'), ('pimpleFoam',))
LIBDIR = Path('/usr/lib/x86_64-linux-gnu')
LIMITS = dict(ranks=1, cells=576, steps=8, end_s=0.04, wall_seconds=120,
              address_space_mib=1024, output_bytes=32 * 1024**2)
VENTOLA_COMMANDS = (('blockMesh',), ('splitMeshRegions', '-cellZones', '-overwrite'),
                    ('checkMesh', '-allRegions', '-allTopology', '-allGeometry'),
                    ('foamToVTK', '-allRegions', '-constant', '-time', 'constant', '-no-fields',
                     '-no-internal', '-name', 'previewVTK', '-overwrite', '-ascii'))
VENTOLA_LIMITS = dict(ranks=1, cells=1440814, wall_seconds=360, cpu_seconds=180, file_mib=300,
                      address_space_mib=4096, output_bytes=1536 * 1024**2)


def checked(code):
    if code < 0:
        number = C.get_errno()
        raise OSError(number, os.strerror(number))
    return code


def landlock_version():
    # x86_64 Linux landlock_create_ruleset(NULL, 0, LANDLOCK_CREATE_RULESET_VERSION).
    return checked(C.CDLL(None, use_errno=True).syscall(444, 0, 0, 1))


def filesystem(libc, root, executable):
    # Landlock ABI 3 includes REFER and TRUNCATE. Do not silently drop either.
    if landlock_version() < 3:
        raise RuntimeError('Landlock ABI 3 required')
    execute, read, listdir = 1, 4, 8
    access = C.c_uint64((1 << 15) - 1)
    rules = checked(libc.syscall(444, C.byref(access), C.sizeof(access), 0))

    class Beneath(C.Structure):
        _pack_ = 1
        _fields_ = [('access', C.c_uint64), ('parent', C.c_int32)]

    def allow(path, mask):
        fd = os.open(path, os.O_PATH | os.O_CLOEXEC)
        try:
            checked(libc.syscall(445, rules, 1, C.byref(Beneath(mask, fd)), 0))
        finally:
            os.close(fd)

    try:
        # Only the new private scratch tree is writable. No devices, fifos,
        # socket files, symlinks, executable files or cross-directory links.
        allow('.', read | listdir | 2 | 16 | 32 | 128 | 256 | 16384)
        allow(root / BUILD / 'lib', read | listdir)
        allow(root / 'etc', read | listdir)
        allow(executable, execute | read)
        allow(LIBDIR, read | listdir)
        allow(LIBDIR / 'ld-linux-x86-64.so.2', execute | read)
        for path in ('/etc/ld.so.cache', '/etc/passwd', '/dev/urandom', '/dev/null'):
            allow(path, read)
        checked(libc.syscall(446, rules, 0))
    finally:
        os.close(rules)


def single_process():
    """Allow serial file/compute syscalls only. No children, sockets or signalling."""
    sec = C.CDLL(str(LIBDIR / 'libseccomp.so.2'))
    sec.seccomp_init.restype = C.c_void_p
    context = C.c_void_p(sec.seccomp_init(0x00050000 | errno.EPERM))
    if not context:
        raise RuntimeError('Seccomp filter unavailable')
    try:
        names = """
            read write readv writev pread64 pwrite64 close lseek fstat newfstatat stat
            statx lstat statfs fstatfs access faccessat faccessat2 open openat fcntl dup
            dup2 dup3 ioctl getcwd getdents getdents64 readlink readlinkat chdir fchdir
            mkdir mkdirat unlink unlinkat rmdir rename renameat renameat2 ftruncate
            fsync fdatasync umask brk mmap mprotect madvise mremap munmap arch_prctl
            set_tid_address set_robust_list rseq rt_sigprocmask rt_sigaction rt_sigreturn
            sigaltstack clock_gettime clock_getres gettimeofday time times getrusage
            geteuid getegid getuid getgid getpid gettid getppid getgroups getrandom
            uname sysinfo sched_getaffinity getcpu futex prlimit64 getrlimit
            execve exit exit_group
        """
        for name in names.split():
            number = sec.seccomp_syscall_resolve_name(name.encode())
            if number < 0 or sec.seccomp_rule_add(context, 0x7fff0000, number, 0):
                raise RuntimeError('Required seccomp rule unavailable')
        if sec.seccomp_load(context):
            raise RuntimeError('Seccomp could not be installed')
    finally:
        sec.seccomp_release(context)


def main():
    import resource
    ventola = sys.argv[1:2] == ['--ventola']
    root, stage, parent, cpu = sys.argv[2:] if ventola else sys.argv[1:]
    version, commands, limits = ('v2306', VENTOLA_COMMANDS, VENTOLA_LIMITS) if ventola else ('v2206', COMMANDS, LIMITS)
    root = Path(root)
    command = next(cmd for cmd in commands if cmd[0] == stage)
    executable = root / BUILD / 'bin' / stage
    library = root / BUILD / 'lib'
    libc = C.CDLL(None, use_errno=True)
    checked(libc.prctl(1, signal.SIGKILL, 0, 0, 0))  # PR_SET_PDEATHSIG
    if not os.getuid() or os.getppid() != int(parent):
        raise RuntimeError('Unexpected supervisor')
    checked(libc.prctl(38, 1, 0, 0, 0))  # PR_SET_NO_NEW_PRIVS
    os.sched_setaffinity(0, {int(cpu)})
    for kind, value in ((resource.RLIMIT_AS, limits['address_space_mib'] * 1024**2),
                        (resource.RLIMIT_CPU, limits.get('cpu_seconds', 30)), (resource.RLIMIT_CORE, 0),
                        (resource.RLIMIT_FSIZE, limits.get('file_mib', 4) * 1024**2), (resource.RLIMIT_NOFILE, 96)):
        resource.setrlimit(kind, (value, value))
    os.umask(0o077)
    cwd = os.getcwd()
    env = dict(HOME=cwd, PWD=cwd, TMPDIR=cwd, LANG='C', PATH='/nonexistent',
               WM_PROJECT_DIR=str(root), WM_PROJECT_VERSION=version, WM_PROJECT='OpenFOAM',
               FOAM_ETC=str(root / 'etc'), FOAM_LIBBIN=str(library), FOAM_FILEHANDLER='uncollated',
               LD_LIBRARY_PATH=f'{library}/dummy:{library}', OMP_NUM_THREADS='1')
    filesystem(libc, root, executable)
    single_process()
    os.execve(executable, command, env)


if __name__ == '__main__':
    main()
