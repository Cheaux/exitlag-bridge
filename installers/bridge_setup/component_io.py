"""Private component files shared by both Wine launchers.
SPDX-License-Identifier: GPL-3.0-only
"""
import os
from pathlib import Path
import stat
import tempfile


def read_file(path, private=False, asset=False, limit=16 * 1024 * 1024):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        info = os.fstat(fd)
        owners = (0, os.getuid()) if asset else (os.getuid(),)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid not in owners or info.st_nlink != 1 or
                info.st_size > limit or (private and info.st_mode & 0o077)):
            raise ValueError('Unexpected compatibility file')
        data = os.read(fd, info.st_size + 1)
        if len(data) != info.st_size:
            raise ValueError('Compatibility file changed while reading')
        return data
    finally:
        os.close(fd)


def atomic_file(path, data, mode):
    fd, temporary = tempfile.mkstemp(prefix='.compat-', dir=path.parent)
    try:
        os.fchmod(fd, mode)
        with os.fdopen(fd, 'wb') as output:
            fd = -1
            output.write(data)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, path)
    finally:
        if fd >= 0:
            os.close(fd)
        Path(temporary).unlink(missing_ok=True)


def private_directory(path):
    if path.is_symlink():
        raise ValueError('Linked compatibility directory')
    path.mkdir(mode=0o700, exist_ok=True)
    info = path.stat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ValueError('Compatibility directory is not private')
