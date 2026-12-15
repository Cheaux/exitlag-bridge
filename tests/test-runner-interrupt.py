#!/usr/bin/env python3
"""Interrupt a real Linux runner just after nft commits its table.

Run as root in a disposable network and mount namespace. No external peers.
SPDX-License-Identifier: GPL-3.0-only
"""
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile


def main():
    if os.geteuid() or any(os.path.samefile(f'/proc/self/ns/{kind}', f'/proc/1/ns/{kind}')
                          for kind in ('net', 'mnt')):
        raise SystemExit('Run inside sudo unshare --net --mount')
    if subprocess.check_output(['findmnt', '-n', '-o', 'PROPAGATION', '-T', '/run']).strip() != b'private':
        raise SystemExit('A private mount namespace is required')
    root = Path(sys.argv[1]).resolve(strict=True) if len(sys.argv) > 1 else Path(__file__).resolve().parents[1]
    nft = shutil.which('nft')
    assert nft and Path(nft).is_absolute()
    table = ['table', 'inet', 'exitlag']
    def present():
        tables = subprocess.check_output([nft, 'list', 'tables'], text=True)
        return 'table inet exitlag' in tables.splitlines()
    assert not present(), 'Expected a clean network namespace'
    subprocess.run(['mount', '-t', 'tmpfs', '-o', 'mode=755,size=4m', 'tmpfs', '/run'], check=True)
    try:
        with tempfile.TemporaryDirectory() as name:
            tmp = Path(name)
            # Hold the runner in the foreground setup command while signalling
            # it. Without deferral, Bash runs its EXIT trap before recording
            # successful ownership and leaves the table behind.
            wrapper = tmp / 'nft'
            wrapper.write_text('''#!/bin/bash
set -eu
if [[ "$1" == -f ]]; then
    "$REAL_NFT" "$@"
    echo committed > "$COMMITTED"
    kill -s "$INTERRUPT" -- "$TARGET"
    exit 0
fi
exec "$REAL_NFT" "$@"
''')
            wrapper.chmod(0o700)
            marker = tmp / 'committed'
            env = dict(PATH=name + ':' + os.environ['PATH'], REAL_NFT=nft, COMMITTED=str(marker),
                       NETD_LOG=str(tmp / 'backend.log'), TEST_DEST='192.0.2.1', ENABLE_REDIRECT='1',
                       UDP_TEST_DEST='192.0.2.2', UDP_TEST_PORT='29503', UDP_TEST_EXE='Wow.exe',
                       EXL_USER_UID='1001', SUDO_UID='1001', SUDO_GID='1001')
            for mode in ('tcp-redirect', 'udp-steer', 'udp-observe', 'passive'):
                runner = root / 'backend' / ('run-' + mode + '.sh')
                if len(sys.argv) > 1 and not runner.exists() and mode != 'tcp-redirect':
                    continue  # Only the TCP runner ships in the Linux installer.
                for sig, group in [('TERM', False), ('HUP', False), ('INT', True), ('TERM', True)]:
                    marker.unlink(missing_ok=True)
                    command = ['bash', '-c', 'export TARGET=' + ('-' if group else '') +
                               '$$; exec /bin/bash "$1" 2', 'test', str(runner)]
                    config = dict(env, INTERRUPT=sig, ENABLE_UDP_STEER=str(int(mode == 'udp-steer')),
                                  ENABLE_UDP_OBSERVE=str(int(mode == 'udp-observe')))
                    result = subprocess.run(command, env=config, start_new_session=True,
                                            capture_output=True, text=True, timeout=18)
                    assert marker.is_file(), (mode, result.stderr)
                    assert not present(), (mode, sig, group, 'left a table after shutdown')
                    assert result.returncode == 128 + int(getattr(signal, 'SIG' + sig)), (mode, sig, result)
                    for path in ('helper.pid', 'ipc.token'):
                        assert not (Path('/run/exitlag-linux') / path).exists(), (mode, sig, path)
                print(mode, 'cleaned up after TERM, HUP and process-group INT/TERM', flush=True)
            # A different owner must keep its pre-existing table.
            subprocess.run([nft, 'create', *table], check=True)
            try:
                result = subprocess.run(['bash', root / 'backend/run-tcp-redirect.sh', '1'],
                                        env=env, capture_output=True, timeout=8)
                assert result.returncode == 4 and present()
            finally:
                subprocess.run([nft, 'delete', *table], check=True)
            print('Refused a pre-existing table and preserved it.')
    finally:
        subprocess.run(['umount', '/run'], check=True)


if __name__ == '__main__':
    main()
