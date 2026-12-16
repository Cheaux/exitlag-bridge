#!/usr/bin/env python3
"""Check the installed Windows client and bridge receipt without starting Wine.
SPDX-License-Identifier: GPL-3.0-only
"""
import argparse
import json
import os
from pathlib import Path

from bridge_setup import client_compat as compat
from bridge_setup.core import default_state, find_client


def check(state):
    """Report only fixed labels. The receipt records local files, not publisher trust."""
    if os.geteuid() == 0:
        raise ValueError('Run as the installation user')
    client = find_client(state / 'prefix')
    if not client:
        return {'client': 'missing'}
    compat.check_parents(state, client)
    if (client.stat().st_size != compat.CLIENT_SIZE
            or compat.sha(compat.read_file(client, limit=compat.CLIENT_SIZE)) != compat.CLIENT_SHA):
        return {'client': 'unrecognized'}
    report = {'client': compat.PROFILE}
    receipt = compat.record(state / compat.RECORD)
    if not receipt:
        return dict(report, components='no_receipt')
    if receipt.get('client') != compat.CLIENT_SHA or not isinstance(receipt.get('files'), dict):
        return dict(report, components='invalid_receipt')
    system = state / 'prefix/drive_c/windows/system32'
    runtime = state / 'runtime/lib/wine/x86_64-windows'
    targets = {'runtime/' + name: runtime / name for name in compat.WINE_MODULES}
    targets.update({'system32/' + name: system / name for name in compat.WINE_MODULES})
    targets['nfapi.dll'] = client.parent / 'nfapi.dll'
    targets['nfextlag.sys'] = system / 'drivers/nfextlag.sys'
    changed = []
    for label, path in targets.items():
        try:
            compat.check_parents(state, path)
            if compat.sha(compat.read_file(path)) == receipt['files'].get(path.name):
                continue
        except (OSError, ValueError):
            pass
        changed.append(label)
    if changed:
        return dict(report, components='changed_or_unreadable', affected=changed)
    return dict(report, components='match_receipt')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state', type=Path, default=default_state(), help='Bridge state directory')
    args = parser.parse_args()
    if os.geteuid() == 0:
        parser.error('Run as the installation user')
    try:
        result = check(args.state)
    except (OSError, ValueError, RuntimeError):
        parser.exit(2, 'Could not verify the installed client or its private receipt.\n')
    print(json.dumps(result, indent=2))
    return 0 if result.get('components') == 'match_receipt' else 1


if __name__ == '__main__':
    raise SystemExit(main())
