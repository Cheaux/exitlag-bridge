"""Offline tests for the shared client profile. No Wine or account required."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'installers'))

import auto_agent
import check_client
from bridge_setup import client_compat as compat


class ClientCompatibility(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        base = Path(folder.name)
        self.state = base / 'state'
        self.state.mkdir(mode=0o700)
        self.assets = base / 'Test.app/Contents/Resources/bridge/payloads'
        self.profile = self.assets / compat.PROFILE
        self.profile.mkdir(parents=True)
        self.client = self.state / 'prefix/drive_c/ExitLag/ExitLag.exe'
        self.client.parent.mkdir(parents=True)
        client_bytes = b'MZ known client'
        self.client.write_bytes(client_bytes)
        system = self.state / 'prefix/drive_c/windows/system32'
        runtime = self.state / 'runtime/lib/wine/x86_64-windows'
        self.paths = [d / name for d in (runtime, system) for name in ('iphlpapi.dll', 'powrprof.dll')]
        self.paths += [self.client.parent / 'nfapi.dll', system / 'drivers/nfextlag.sys']
        self.old = {p: b'original ' + p.name.encode() for p in self.paths}
        originals = {}
        for path, data in self.old.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            originals[path.name] = {compat.sha(data)}
        for key, value in (('CLIENT_SIZE', len(client_bytes)), ('CLIENT_SHA', compat.sha(client_bytes)),
                           ('ORIGINALS', originals)):
            patch = mock.patch.object(compat, key, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.package(b'build one')

    def package(self, prefix):
        files = {}
        for name in compat.ORIGINALS:
            data = prefix + name.encode()
            (self.profile / name).write_bytes(data)
            files[compat.PROFILE + '/' + name] = compat.sha(data)
        manifest = dict(project='exitlag-bridge', wine_commit=compat.WINE_COMMIT, files=files)
        (self.assets / 'manifest.json').write_text(json.dumps(manifest))

    def install(self):
        return compat.install_client_compat(self.state, self.client, self.assets)

    def test_complete_install_is_idempotent_and_upgradeable(self):
        self.assertEqual(self.install(), 'installed')
        inodes = [p.stat().st_ino for p in self.paths]
        for path, old in self.old.items():
            self.assertEqual(path.read_bytes(), (self.profile / path.name).read_bytes())
            backup = self.state / compat.BACKUPS / compat.sha(old)
            self.assertEqual(backup.read_bytes(), old)
            self.assertEqual(backup.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.install(), 'current')
        self.assertEqual(inodes, [p.stat().st_ino for p in self.paths])
        self.package(b'build two')
        self.assertEqual(self.install(), 'installed')
        self.assertEqual(self.install(), 'current')

    def test_read_only_client_check_detects_updates_and_local_drift(self):
        self.assertEqual(check_client.check(self.state)['components'], 'no_receipt')
        self.assertFalse((self.state / compat.BACKUPS).exists())
        self.install()
        before = {p: p.stat().st_mtime_ns for p in self.paths}
        self.assertEqual(check_client.check(self.state),
                         dict(client=compat.PROFILE, components='match_receipt'))
        self.assertEqual(before, {p: p.stat().st_mtime_ns for p in self.paths})
        self.paths[0].write_bytes(b'changed')
        self.paths[2].unlink()
        self.paths[-1].unlink()
        self.paths[-1].symlink_to(self.client)
        drift = check_client.check(self.state)
        self.assertEqual(drift['affected'], ['runtime/iphlpapi.dll', 'system32/iphlpapi.dll', 'nfextlag.sys'])
        self.assertNotIn(str(self.state), json.dumps(drift))
        self.assertTrue(self.paths[-1].is_symlink())
        self.client.write_bytes(b'x' * compat.CLIENT_SIZE)
        self.assertEqual(check_client.check(self.state), {'client': 'unrecognized'})
        self.client.unlink()
        self.assertEqual(check_client.check(self.state), {'client': 'missing'})

    def test_wrong_client_even_with_same_size_is_untouched(self):
        self.client.write_bytes(b'x' * compat.CLIENT_SIZE)
        self.assertEqual(self.install(), 'unsupported')
        self.client.write_bytes(b'other')
        self.assertEqual(self.install(), 'unsupported')
        self.assertFalse((self.state / compat.BACKUPS).exists())

    def test_unrelated_module_preserves_the_whole_install(self):
        self.paths[-1].write_bytes(b'unrelated component')
        self.assertEqual(self.install(), 'preserved')
        self.assertFalse((self.state / compat.BACKUPS).exists())
        for path in self.paths[:-1]:
            self.assertEqual(path.read_bytes(), self.old[path])

    def test_corrupt_asset_does_not_start_writing(self):
        (self.profile / 'nfextlag.sys').write_bytes(b'bad')
        with self.assertRaises(ValueError):
            self.install()
        self.assertFalse((self.state / compat.BACKUPS).exists())

    def test_links_are_never_followed(self):
        original = self.paths[-1]
        outside = self.state.parent / 'outside'
        original.rename(outside)
        original.symlink_to(outside)
        with self.assertRaises((OSError, ValueError)):
            self.install()
        original.unlink()
        outside.rename(original)
        parent = original.parent
        parent.rename(outside)
        parent.symlink_to(outside)
        with self.assertRaises(ValueError):
            self.install()
        self.assertEqual((outside / original.name).read_bytes(), self.old[original])
        self.assertFalse((self.state / compat.BACKUPS).exists())

    def test_replacement_failure_restores_every_file_and_allows_retry(self):
        atomic = compat.atomic_file
        def fail_last(path, data, mode):
            if path == self.paths[-1]:
                raise OSError('write interrupted')
            atomic(path, data, mode)
        with mock.patch.object(compat, 'atomic_file', side_effect=fail_last):
            with self.assertRaises(OSError):
                self.install()
        self.assertFalse((self.state / compat.RECORD).exists())
        self.assertEqual({p: p.read_bytes() for p in self.paths}, self.old)
        self.assertEqual(self.install(), 'installed')

    def test_setup_uninstaller_tracks_the_new_components(self):
        path = self.state / 'setup-manifest.json'
        record = dict(project='exitlag-bridge', schema=1, client_relative='drive_c/ExitLag/ExitLag.exe',
                      vendor_nfapi_backup='vendor-backups/original.dll', complete=True)
        compat.atomic_file(path, compat.encoded(record), 0o600)
        self.install()
        saved = json.loads(path.read_text())
        self.assertEqual(saved['shim_sha256'], compat.sha(self.paths[-2].read_bytes()))
        self.assertEqual(saved['driver_sha256'], compat.sha(self.paths[-1].read_bytes()))
        for key in record:
            self.assertEqual(saved[key], record[key])

    def test_upgrade_restores_original_wine_files_but_keeps_local_edits(self):
        self.install()
        self.package(b'build two')
        self.install()
        self.paths[3].write_bytes(b'local addition')
        compat.restore_client_compat(self.state)
        self.assertEqual(self.paths[2].read_bytes(), self.old[self.paths[2]])
        self.assertEqual(self.paths[3].read_bytes(), b'local addition')
        self.assertFalse((self.state / compat.RECORD).exists())
        compat.restore_client_compat(self.state)

    def test_uninstall_migrates_old_receipt_and_validates_all_backups_first(self):
        self.install()
        path = self.state / compat.RECORD
        receipt = compat.record(path)
        originals = receipt.pop('prefix_originals')
        compat.atomic_file(path, compat.encoded(receipt), 0o600)
        backup = self.state / compat.BACKUPS / originals['powrprof.dll']
        backup.write_bytes(b'corrupted')
        with self.assertRaises(ValueError):
            compat.restore_client_compat(self.state)
        self.assertEqual(self.paths[2].read_bytes(), (self.profile / 'iphlpapi.dll').read_bytes())
        backup.write_bytes(self.old[self.paths[3]])
        compat.restore_client_compat(self.state)
        for target in self.paths[2:4]:
            self.assertEqual(target.read_bytes(), self.old[target])

    def test_uninstall_refuses_untrusted_backup_paths(self):
        self.install()
        path = self.state / compat.RECORD
        receipt = compat.record(path)
        receipt['prefix_originals']['iphlpapi.dll'] = '../private-file'
        compat.atomic_file(path, compat.encoded(receipt), 0o600)
        with self.assertRaises(ValueError):
            compat.restore_client_compat(self.state)
        self.assertTrue(path.exists())

    def test_verified_client_retries_on_vulkan_without_returning_to_opengl(self):
        def check_runtime(*args, **kwargs):
            self.assertEqual(self.install(), 'current')
        with mock.patch.object(auto_agent, 'HERE', self.assets.parent), \
                mock.patch.object(auto_agent, 'STATE', self.state), \
                mock.patch('client_app.prepare_client_app', return_value=self.state / 'ExitLag.app'), \
                mock.patch('window_driver.install_window_driver', return_value='current'), \
                mock.patch.object(auto_agent.subprocess, 'run', side_effect=check_runtime), \
                mock.patch.object(auto_agent.subprocess, 'Popen') as launch:
            auto_agent.start_client(self.client, None)
            self.assertEqual(launch.call_args.args[0][-2:], ['--bridge-launch', '--vulkan-threaded'])
            auto_agent.start_client(self.client, None, alternate_renderer=True)
            self.assertEqual(launch.call_args.args[0][-2:], ['--bridge-launch', '--vulkan'])
            auto_agent.start_client(self.client, None)
            self.assertEqual(launch.call_args.args[0][-2:], ['--bridge-launch', '--vulkan-threaded'])

    def test_root_never_writes_an_install(self):
        with mock.patch.object(os, 'geteuid', return_value=0):
            with self.assertRaises(ValueError):
                self.install()
        self.assertFalse((self.state / compat.BACKUPS).exists())
