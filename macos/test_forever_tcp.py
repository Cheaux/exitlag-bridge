"""Isolated one-launch preference tests. Never inspect the installed game."""
import fcntl
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'installers'))
import forever_tcp as tcp


class ForeverTCP(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name).resolve()
        self.config = root / '_forever_/WTF/Config.wtf'
        self.config.parent.mkdir(parents=True)
        self.state = root / 'bridge'
        self.exe = root / '_forever_/WoW.app/Contents/MacOS/World of Warcraft'
        self.exe.parent.mkdir(parents=True)
        self.exe.touch()
        self.original = b'SET Example "unchanged"\n'
        self.config.write_bytes(self.original)
        self.backup = self.state / 'forever-tcp/before.wtf'
        paths = mock.patch.multiple(tcp, STATE=self.state, EXECUTABLE=self.exe, CONFIG=self.config)
        paths.start()
        self.addCleanup(paths.stop)
        check = mock.patch.object(tcp.subprocess, 'check_output', return_value=b'/sbin/launchd\n')
        self.scan = check.start()
        self.addCleanup(check.stop)

    def test_roundtrip_preserves_settings_permissions_and_newline_style(self):
        for eol in (b'\n', b'\r\n', b''):
            with self.subTest(eol=eol):
                old = b'\xef\xbb\xbfSET Example "unchanged"' + eol
                self.config.write_bytes(old)
                self.config.chmod(0o644)
                identity = self.config.stat()
                self.assertEqual(tcp.change(), tcp.PREPARED)
                self.assertEqual(self.backup.read_bytes(), old)
                self.assertEqual(self.backup.stat().st_mode & 0o777, 0o600)
                self.assertEqual(self.backup.parent.stat().st_mode & 0o777, 0o700)
                self.assertEqual(self.config.read_bytes(),
                                 old + (b'' if eol else b'\n') + b'SET useTCP "1"' + (eol or b'\n'))
                self.assertEqual(tcp.change(), tcp.EXISTING)
                self.assertEqual(tcp.change(undo=True), tcp.UNDONE)
                self.assertEqual(self.config.read_bytes(), old)
                self.assertEqual(self.config.stat().st_ino, identity.st_ino)
                self.assertEqual(self.config.stat().st_mode, identity.st_mode)
                self.assertEqual(tcp.change(undo=True), tcp.NO_CHANGE)

    def test_undo_never_overwrites_settings_saved_later(self):
        self.assertEqual(tcp.change(), tcp.PREPARED)
        for changed in (self.original, b'SET Example "new"\n', self.config.read_bytes() + b'new\n'):
            self.config.write_bytes(changed)
            self.assertEqual(tcp.change(undo=True), tcp.NO_CHANGE)
            self.assertEqual(self.config.read_bytes(), changed)

    def test_preserve_explicit_choice_and_reject_malformed_file(self):
        for value in (b'SET usetcp "0"\n', b'SET USETCP "1"\n'):
            self.config.write_bytes(value)
            self.assertEqual(tcp.change(), tcp.EXISTING)
            self.assertEqual(self.config.read_bytes(), value)
        for invalid in (b'', b'other file', b'SET test "\x00"', b'x' * (tcp.MAX_BYTES + 1)):
            self.config.write_bytes(invalid)
            with self.assertRaises(ValueError):
                tcp.change()
            self.assertEqual(self.config.read_bytes(), invalid)
        self.assertFalse(self.backup.exists())

    def test_do_not_write_to_a_running_or_starting_game_or_failed_scan(self):
        active = os.fsencode(self.exe) + b'\n'
        self.scan.return_value = active
        self.assertEqual(tcp.change(), tcp.RUNNING)
        self.assertEqual(tcp.change(undo=True), tcp.RUNNING)
        self.assertFalse(self.state.exists())
        self.scan.side_effect = [b'/sbin/launchd', active]
        self.assertEqual(tcp.change(), tcp.RUNNING)
        self.scan.side_effect = subprocess.TimeoutExpired('ps', 3)
        with self.assertRaises(subprocess.TimeoutExpired):
            tcp.change()
        self.assertEqual(self.config.read_bytes(), self.original)

    def test_interleaved_save_and_incomplete_append(self):
        def update(*args, **kwargs):
            self.config.write_bytes(self.original + b'other\n')
            return b'/sbin/launchd'
        self.scan.side_effect = [b'/sbin/launchd', b'/sbin/launchd']
        pwrite = os.pwrite
        with mock.patch.object(os, 'pwrite', side_effect=lambda fd, extra, off: pwrite(fd, extra[:4], off)):
            with self.assertRaises(OSError):
                tcp.change()
        self.assertEqual(self.config.read_bytes(), self.original)
        with mock.patch('bridge_setup.component_io.atomic_file', side_effect=OSError):
            self.scan.side_effect = None
            with self.assertRaises(OSError):
                tcp.change()
        self.assertEqual(self.config.read_bytes(), self.original)
        self.scan.side_effect = lambda *a, **kw: update() if self.scan.call_count % 2 == 0 else b'/sbin/launchd'
        self.scan.reset_mock()
        with self.assertRaises(OSError):
            tcp.change()
        self.assertEqual(self.config.read_bytes(), self.original + b'other\n')

    def test_refuse_root_locked_files_links_and_unowned_paths(self):
        with mock.patch.object(os, 'geteuid', return_value=0), self.assertRaises(ValueError):
            tcp.change()
        with self.config.open('rb') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            with self.assertRaises(BlockingIOError):
                tcp.change()
        actual = self.config.rename(self.config.parent / 'other')
        self.config.symlink_to(actual)
        with self.assertRaises(ValueError):
            tcp.change()
        self.config.unlink()
        os.link(actual, self.config)
        with self.assertRaises(ValueError):
            tcp.change()
        self.assertEqual(actual.read_bytes(), self.original)
        self.assertFalse(self.backup.exists())


if __name__ == '__main__':
    unittest.main()
