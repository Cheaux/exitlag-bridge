"""Apply the verified Wine components for one known Windows client build.
SPDX-License-Identifier: GPL-3.0-only
"""
import hashlib
import json
import os
from pathlib import Path
import stat

from .component_io import atomic_file, private_directory, read_file

PROFILE = 'client-5.25.0'
CLIENT_SIZE = 27134160
CLIENT_SHA = 'fae78b8b0cefce21843442ef5855ef40ddafd00d0b6a2f586ec7009703f5f217'
WINE_COMMIT = '36b6a2cf679fb395f668a917b76537190e212d9c'
RECORD = '.client-5.25.0.json'
BACKUPS = '.client-compat-backups'
WINE_MODULES = ('iphlpapi.dll', 'powrprof.dll')
# Pinned Mac and Linux Wine 11.17, the pre-update bridge and the 5.25.0 vendor files.
ORIGINALS = {
    'iphlpapi.dll': {'5fbd89b27e11fe4d30c39f49d6b901a6f66642f7fd368b66d84f3836e2f9d333',
                     '490f6f99eeb44925dcb90223877356853463f23495197e1f07a32e832264ac23'},
    'powrprof.dll': {'f6404b5db3dee1bd9af25188347f2004b3681bae95279197f3c31ea9832f3b0b',
                     '7ba9e74a9fc7fe1313db5903f5e361b7d2d350a0b1f504228f630ed9c70d7515'},
    'nfapi.dll': {'3fb4888bcc9b84ccbdd38ed3e542a1c265ba2610685958cf9aea8a5c2ed03b19',
                  'e74dc24f06d44b0791c4d800e72f8547cb3f4700a484bc2cc2996b9ef3b54c52'},
    'nfextlag.sys': {'a0d0796b0f85e1e88116fb3da24f300a023bdacd1efd9363fee978724bd933a5',
                     '4b79881dc353378a571cf177ce0590173b5641dbc20cac9d0f75ecc6efa6cfcf'},
}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def check_parents(state, path):
    parent = state
    for part in path.relative_to(state).parts[:-1]:
        parent /= part
        info = parent.lstat()
        if part == '..' or not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid():
            raise ValueError('Unexpected private Wine directory')


def record(path):
    try:
        data = json.loads(read_file(path, private=True, limit=65536))
    except FileNotFoundError:
        return {}
    if not isinstance(data, dict) or data.get('project') != 'exitlag-bridge' or data.get('schema') != 1:
        raise ValueError('Unrecognized bridge component record')
    return data


def encoded(value):
    return (json.dumps(value, sort_keys=True) + '\n').encode()


def originals_for_prefix(state, previous):
    """Recover the first version of each Wine DLL, including older receipts."""
    saved = previous.get('prefix_originals', {})
    if not isinstance(saved, dict):
        raise ValueError('Unexpected original component record')
    originals = {}
    for name in WINE_MODULES:
        if name in saved:
            if not isinstance(saved[name], str) or saved[name] not in ORIGINALS[name]:
                raise ValueError('Unrecognized original Wine component')
            originals[name] = saved[name]
        elif previous and 'prefix_originals' not in previous:
            # Old records used the same backup names but omitted this mapping.
            matches = [key for key in ORIGINALS[name] if (state / BACKUPS / key).is_file()]
            if len(matches) == 1:
                originals[name] = matches[0]
    return originals


def restore_client_compat(state):
    """Restore only verified profile files in the retained user prefix."""
    if os.geteuid() == 0:
        raise ValueError('Client compatibility requires the game user')
    state = Path(state)
    private_directory(state)
    previous = record(state / RECORD)
    if not previous:
        return
    if previous.get('client') != CLIENT_SHA or not isinstance(previous.get('files'), dict):
        raise ValueError('Unexpected client compatibility record')
    private_directory(state / BACKUPS)
    originals = originals_for_prefix(state, previous)
    restore = []
    for name in WINE_MODULES:
        target = state / 'prefix/drive_c/windows/system32' / name
        try:
            check_parents(state, target)
            current = read_file(target)
        except FileNotFoundError:
            continue
        if sha(current) != previous['files'].get(name):
            continue
        if name not in originals:
            raise ValueError('Original Wine component could not be identified')
        backup = read_file(state / BACKUPS / originals[name], private=True)
        if sha(backup) != originals[name]:
            raise ValueError('Saved Wine component failed verification')
        restore.append((target, current, backup))
    for target, current, backup in restore:
        if read_file(target) != current:
            raise ValueError('Wine component changed during removal')
        atomic_file(target, backup, target.stat().st_mode & 0o777)
    (state / RECORD).unlink()


def install_client_compat(state, client, assets):
    """Run under the launcher lock before booting the dedicated Wine prefix."""
    state, client, assets = map(Path, (state, client, assets))
    if os.geteuid() == 0:
        raise ValueError('Client compatibility requires the game user')
    if client.name != 'ExitLag.exe' or client.lstat().st_size != CLIENT_SIZE:
        return 'unsupported'
    private_directory(state)
    relative = client.relative_to(state / 'prefix')
    if str(relative.parent) not in ('drive_c/ExitLag', 'drive_c/Program Files/ExitLag',
                                    'drive_c/Program Files (x86)/ExitLag'):
        raise ValueError('Unexpected client directory')
    check_parents(state, client)
    if sha(read_file(client, limit=CLIENT_SIZE)) != CLIENT_SHA:
        return 'unsupported'
    manifest = json.loads(read_file(assets / 'manifest.json', asset=True, limit=16384))
    if (not isinstance(manifest, dict) or manifest.get('project') != 'exitlag-bridge'
            or manifest.get('wine_commit') != WINE_COMMIT or not isinstance(manifest.get('files'), dict)
            or (assets / PROFILE).is_symlink()):
        raise ValueError('Unexpected client compatibility package')
    files = manifest['files']
    previous = record(state / RECORD)
    if previous and (previous.get('client') != CLIENT_SHA or not isinstance(previous.get('files'), dict)):
        raise ValueError('Unexpected client compatibility record')
    setup = record(state / 'setup-manifest.json')
    if setup and setup.get('client_relative') != str(relative):
        return 'preserved'
    system = state / 'prefix/drive_c/windows/system32'
    runtime = state / 'runtime/lib/wine/x86_64-windows'
    # Wine can resolve builtins from either location. Always check both copies.
    paths = [folder / name for folder in (runtime, system) for name in WINE_MODULES]
    paths += [client.parent / 'nfapi.dll', system / 'drivers/nfextlag.sys']
    originals = originals_for_prefix(state, previous)
    hashes, replacements, changes = {}, {}, []
    for name in ORIGINALS:
        data = read_file(assets / PROFILE / name, asset=True)
        hashes[name] = sha(data)
        if hashes[name] != files.get(PROFILE + '/' + name):
            raise ValueError('Packaged client component failed verification')
        replacements[name] = data
    for path in paths:
        check_parents(state, path)
        name = path.name
        current = read_file(path)
        digest = sha(current)
        if digest == hashes[name]:
            continue
        known = set(ORIGINALS[name])
        known.add(previous.get('files', {}).get(name))
        if name in ('nfapi.dll', 'nfextlag.sys'):
            known.add(files.get(name))
            known.add(setup.get('shim_sha256' if name == 'nfapi.dll' else 'driver_sha256'))
        if digest not in known:
            return 'preserved'
        if path.parent == system and digest in ORIGINALS[name]:
            originals[name] = digest
        changes.append((path, current, path.stat().st_mode & 0o777))
    receipt = dict(project='exitlag-bridge', schema=1, client=CLIENT_SHA, files=hashes,
                   prefix_originals=originals)
    updated = dict(setup, client_sha256=CLIENT_SHA, shim_sha256=hashes['nfapi.dll'],
                   driver_sha256=hashes['nfextlag.sys'])
    if changes:
        backups = state / BACKUPS
        private_directory(backups)
        for path, current, mode in changes:
            backup = backups / sha(current)
            if backup.exists() or backup.is_symlink():
                if read_file(backup, private=True) != current:
                    raise ValueError('Saved client component failed verification')
            else:
                atomic_file(backup, current, 0o600)
    # Keep the setup uninstaller in sync. Only publish records after verified writes.
    written = []
    try:
        for path, current, mode in changes:
            if read_file(path) != current:
                raise ValueError('Client component changed during startup')
            atomic_file(path, replacements[path.name], mode)
            written.append((path, current, mode))
            if sha(read_file(path)) != hashes[path.name]:
                raise ValueError('Installed client component failed verification')
        if previous != receipt:
            atomic_file(state / RECORD, encoded(receipt), 0o600)
        if setup and updated != setup:
            atomic_file(state / 'setup-manifest.json', encoded(updated), 0o600)
    except Exception:
        for path, current, mode in reversed(written):
            if read_file(path) == replacements[path.name]:
                atomic_file(path, current, mode)
        if previous != receipt and record(state / RECORD) == receipt:
            if previous:
                atomic_file(state / RECORD, encoded(previous), 0o600)
            else:
                (state / RECORD).unlink()
        raise
    return 'installed' if changes else 'current'
