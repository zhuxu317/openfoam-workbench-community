"""Single-operation directory publication. Never unlink an existing destination."""
import ctypes
import errno
import os
import sys


def publish_directory(source, destination, *, exchange):
    libc = ctypes.CDLL(None, use_errno=True)
    if sys.platform == 'darwin':
        rename = getattr(libc, 'renamex_np', None)
        signature = (ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint)
        args = (os.fsencode(source), os.fsencode(destination), 2 if exchange else 4)  # SWAP / EXCL
    elif sys.platform == 'linux':
        rename = getattr(libc, 'renameat2', None)
        signature = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint)
        args = (-100, os.fsencode(source), -100, os.fsencode(destination), 2 if exchange else 1)
    else:
        rename = None
    if rename is None:
        raise OSError(errno.ENOTSUP, 'Atomic directory publication is unavailable')
    rename.argtypes, rename.restype = signature, ctypes.c_int
    if rename(*args):
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code))
