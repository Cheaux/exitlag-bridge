"""Prepare a single WoW Forever launch. Runs only at the game user's request.
SPDX-License-Identifier: GPL-3.0-only
"""
import fcntl
import os
from pathlib import Path
import re
import stat
import subprocess
import sys

GAME = Path('/Applications/World of Warcraft/_forever_')
EXECUTABLE = GAME / 'World of Warcraft.app/Contents/MacOS/World of Warcraft'
CONFIG = GAME / 'WTF/Config.wtf'
STATE = Path.home() / 'Library/Application Support/ExitLag Mac Bridge'
MAX_BYTES = 1024 * 1024
SETTING = b'SET useTCP "1"'
RUNNING = 'Close WoW Forever before changing the next launch.'
PREPARED = 'TCP requested for the next launch. Open WoW Forever in Battle.net.'
UNDONE = 'Removed the pending TCP preference.'
NO_CHANGE = 'No matching change to undo. WoW may have removed the setting already.'
EXISTING = 'WoW already has a useTCP setting. It was left unchanged.'


def game_running():
    # Include all users of this shared installation. A failed scan must not
    # be interpreted as a closed game.
    names = subprocess.check_output(['/bin/ps', '-ww', '-axo', 'comm='], timeout=3,
                                    stderr=subprocess.DEVNULL).splitlines()
    if not names:
        raise OSError('Process scan unavailable')
    return any(name.strip() == os.fsencode(EXECUTABLE) for name in names)


def suffix(data):
    newline = b'\r\n' if b'\r\n' in data else b'\n'
    return (b'' if data.endswith(b'\n') else newline) + SETTING + newline


def change(*, undo=False):
    return change_for(CONFIG, EXECUTABLE, STATE, game_running, undo=undo)


def change_for(config, executable, state, running, *, undo=False):
    """Apply the same reversible one-launch preference on either platform."""
    from bridge_setup.component_io import atomic_file, private_directory, read_file

    if os.geteuid() == 0 or os.getuid() != os.geteuid():
        raise ValueError('Run as the game user')
    if running():
        return RUNNING
    if config.resolve(strict=True) != config or not executable.is_file():
        raise ValueError('Expected the standard Forever installation')
    fd = os.open(config, os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or info.st_nlink != 1 or not 0 < info.st_size <= MAX_BYTES):
            raise ValueError('Unexpected game configuration')
        before = os.pread(fd, info.st_size + 1, 0)
        if (len(before) != info.st_size or b'\0' in before or
                not re.search(rb'(?im)^[ \t]*SET[ \t]+', before.removeprefix(b'\xef\xbb\xbf'))):
            raise ValueError('Unexpected game configuration')
        backup = state / 'forever-tcp' / 'before.wtf'
        private_directory(state)
        private_directory(backup.parent)
        if undo:
            try:
                original = read_file(backup, private=True, limit=MAX_BYTES)
            except FileNotFoundError:
                return NO_CHANGE
            # Never restore a stale copy over settings saved after launch.
            if not original or before != original + suffix(original):
                return NO_CHANGE
            after = original
        else:
            if re.search(rb'(?i)\buseTCP\b', before):
                return EXISTING
            after = before + suffix(before)
            if len(after) > MAX_BYTES:
                raise ValueError('Configuration too large')
            atomic_file(backup, before, 0o600)
            if read_file(backup, private=True, limit=MAX_BYTES) != before:
                raise OSError('Could not verify configuration backup')
        if running():
            return RUNNING
        current = config.lstat()
        if (not os.path.samestat(current, info) or current.st_nlink != 1
                or current.st_uid != os.getuid() or current.st_mtime_ns != info.st_mtime_ns
                or os.pread(fd, len(before) + 1, 0) != before):
            raise OSError('Game configuration changed')
        # Preserve the original inode, permissions, extended attributes and
        # every other byte. Only touch the suffix this tool owns.
        if undo:
            os.ftruncate(fd, len(after))
        else:
            extra = after[len(before):]
            written = os.pwrite(fd, extra, len(before))
            if written != len(extra):
                if os.pread(fd, len(after) + 1, 0) == before + extra[:written]:
                    os.ftruncate(fd, len(before))
                raise OSError('Incomplete preference write')
        os.fsync(fd)
        if os.pread(fd, len(after) + 1, 0) != after or not os.path.samestat(config.lstat(), info):
            raise OSError('Configuration changed during update')
        return UNDONE if undo else PREPARED
    finally:
        os.close(fd)


def main():
    if sys.platform != 'darwin' or os.geteuid() == 0 or sys.argv[1:] not in ([], ['--undo']):
        raise SystemExit('Run forever_tcp.py [--undo] as the Mac game user')
    here = Path(__file__).resolve().parent
    sys.path.insert(0, str(here if (here / 'bridge_setup').is_dir() else here.parent / 'installers'))
    try:
        print(change(undo=bool(sys.argv[1:])))
    except (OSError, ValueError, subprocess.SubprocessError):
        raise SystemExit('Could not verify the WoW Forever installation, settings or backup.')


if __name__ == '__main__':
    main()
