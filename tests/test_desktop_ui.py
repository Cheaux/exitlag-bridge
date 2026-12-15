#!/usr/bin/env python3
"""Exercise the installed Linux first-run UI with no vendor or account."""
import importlib.util
from pathlib import Path
import sys
import tempfile
import time
from unittest import mock

root = Path(sys.argv[1]).resolve(strict=True)
spec = importlib.util.spec_from_file_location('desktop_app', root / 'installers/linux/app.py')
app = importlib.util.module_from_spec(spec); spec.loader.exec_module(app)
with tempfile.TemporaryDirectory(prefix='desktop setup ') as temporary:
    state = Path(temporary) / 'state'
    invalid = Path(temporary) / 'invalid.exe'; invalid.write_text('not an executable')
    with mock.patch.object(app, 'default_state', return_value=state):
        desktop = app.Desktop()
        desktop.window.update()
        assert not state.exists(), 'Opening first-run setup should not create a prefix'
        with mock.patch.object(app.filedialog, 'askopenfilename', return_value=str(invalid)):
            desktop.install()
        deadline = time.monotonic() + 8
        while desktop.busy and time.monotonic() < deadline:
            desktop.window.update()
            time.sleep(.05)
        assert not desktop.busy
        assert desktop.message.get().startswith('Setup stopped:'), desktop.message.get()
        assert not (state / 'runtime').exists()
        assert desktop.helper is None and desktop.client is None
        # Exercise a client updated between setup and launch. No real client,
        # authorization agent, or elevated command runs in this test.
        fake = state / 'prefix/drive_c/ExitLag/ExitLag.exe'
        fake.parent.mkdir(parents=True)
        fake.write_bytes(b'fixture')
        (state / 'games.map').write_text('/usr/bin/sleep\tC:\\Games\\Game.exe\n')
        with mock.patch.object(desktop, 'configured', return_value=True), \
                mock.patch.object(app, 'Setup') as setup, \
                mock.patch.object(app, 'install_client_compat', return_value='preserved') as check, \
                mock.patch.object(app.subprocess, 'Popen', side_effect=FileNotFoundError('pkexec')) as launch:
            desktop.launch()
            check.assert_called_once_with(state, fake, root / 'installers/payloads')
            setup.return_value.lock.assert_called_once()
            launch.assert_not_called()
            assert 'preserved' in desktop.message.get() and desktop.lock is None
            assert not (state / 'desktop.lease').exists()
            check.return_value = 'installed'
            desktop.launch()
            assert launch.call_args.args[0][0] == 'pkexec'
            assert 'pkexec' in desktop.message.get() and desktop.lock is None
            assert not (state / 'desktop.lease').exists()
        desktop.close()
print('Installed desktop first-run and invalid-installer rejection passed; no vendor, root routing or account used.')
