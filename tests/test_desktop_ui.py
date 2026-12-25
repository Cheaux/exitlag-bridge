#!/usr/bin/env python3
"""Exercise the installed Linux setup and configured launcher without an account."""
import importlib.util
import os
from pathlib import Path
import sys
import tempfile
import time
from unittest import mock

root = Path(sys.argv[1]).resolve(strict=True)
spec = importlib.util.spec_from_file_location('desktop_app', root / 'installers/linux/app.py')
app = importlib.util.module_from_spec(spec); spec.loader.exec_module(app)
# The portable archive is tested in its staging directory before installation.
# Popen stays mocked, including for this test-only program directory.
app.INSTALLED = (root,)


def control(parent, kind, label=''):
    """Find the control by its visible label in the actual Tk window."""
    for child in parent.winfo_children():
        if isinstance(child, kind) and (not label or child.cget('text').startswith(label)):
            return child
        found = control(child, kind, label)
        if found is not None:
            return found
    return None


with tempfile.TemporaryDirectory(prefix='desktop setup ') as temporary:
    state = Path(temporary) / 'state'
    invalid = Path(temporary) / 'invalid.exe'; invalid.write_text('not an executable')
    with mock.patch.object(app, 'default_state', return_value=state):
        desktop = app.Desktop()
        desktop.window.update()
        assert desktop.window.winfo_ismapped()
        assert control(desktop.window, app.ttk.Button, 'Choose installer')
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
        (state / 'games.map').chmod(0o600)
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

        # Older builds could leave a stale game and a whole-prefix alias.
        # Neither may force a mode or send Battle.net through that game's route.
        mapping = state / 'games.map'
        original = mapping.read_text()
        legacy = f'wineprefix:{state}/moved-prefix\t{app.routing.IDENTITY}\n'
        mapping.write_text(original + legacy)
        old = state / 'forever-game.json'
        old.write_text('invalid stale preference')
        assert not control(desktop.window, app.ttk.Checkbutton)
        assert not control(desktop.window, app.ttk.Button, 'Use TCP')
        with mock.patch.object(app.messagebox, 'showerror') as error, \
                mock.patch.object(app.filedialog, 'askopenfilename', return_value='') as picker:
            control(desktop.window, app.ttk.Button, 'Advanced mappings').invoke()
            dialog = control(desktop.window, app.tk.Toplevel)
            assert not control(dialog, app.ttk.Checkbutton)
            control(dialog, app.ttk.Button, 'Add executable').invoke()
            picker.assert_called_once()
            assert control(dialog, app.tk.Text).get('1.0', 'end-1c') == original
            assert mapping.read_text() == original + legacy
            dialog.destroy()
            error.assert_not_called()
        desktop.close()

        # Use the real setup marker and desktop lock. Only Wine, polkit and
        # the compatibility file checks are replaced for this launch.
        app.State(state, create=True).save({'complete': True})
        token = state / 'test-token'
        lease = state / 'desktop.lease'
        helper = mock.Mock()
        helper.poll.return_value = None
        with mock.patch.object(app.routing.Session, 'start', return_value={
                'EXITLAG_NETD': '127.0.0.1:40000', 'EXITLAG_NETD_TOKEN': 'Z:test'}) as start, \
                mock.patch.object(app, 'ROUTING_TOKEN', token), \
                mock.patch.object(app, 'install_client_compat', return_value='installed'), \
                mock.patch.object(app.subprocess, 'Popen', return_value=helper) as launch, \
                mock.patch.object(app.subprocess, 'run'), \
                mock.patch.object(app.Setup, 'run') as installer:
            desktop = app.Desktop()
            mapped = []
            desktop.window.bind('<Map>', lambda event: mapped.append(event.widget))
            desktop.window.update()
            assert launch.call_count == 1 and launch.call_args.args[0][0] == 'pkexec'
            assert not mapped and not desktop.window.winfo_ismapped()
            assert not control(desktop.window, app.ttk.Button, 'Choose installer')
            assert lease.is_file()
            assert (state / 'desktop.map').read_text() == original
            assert mapping.read_text() == original + legacy
            assert old.read_text() == 'invalid stale preference'
            token.touch()
            os.utime(token, (desktop.started + 1, desktop.started + 1))
            desktop.poll()
            desktop.window.update()
            assert not mapped and not desktop.window.winfo_ismapped()
            start.assert_called_once_with(token)
            assert launch.call_count == 2 and launch.call_args.args[0][-1] == str(fake)
            assert launch.call_args.kwargs['env']['EXITLAG_NETD'] == '127.0.0.1:40000'
            assert 'winemenubuilder.exe=' in launch.call_args.kwargs['env']['WINEDLLOVERRIDES']

            # The same launcher exposes settings and Quit without starting
            # another helper, showing setup or removing the live lease.
            second = app.Desktop()
            second.window.update()
            assert second.window.winfo_ismapped()
            assert control(second.window, app.ttk.Button, 'Advanced mappings')
            assert 'WoW' not in second.message.get()
            assert not control(second.window, app.ttk.Button, 'Choose installer')
            with mock.patch.object(app, 'quit_session') as quit_session:
                control(second.window, app.ttk.Button, 'Quit ExitLag').invoke()
                quit_session.assert_called_once_with(state, app.read_private(state / 'desktop-session.json'))
            assert lease.is_file() and launch.call_count == 2
            desktop.close()
            assert not lease.exists()

            # A cancelled authorization must leave a visible retry path.
            token.unlink()
            desktop = app.Desktop()
            desktop.window.update()
            helper.poll.return_value = 126
            desktop.poll()
            desktop.window.update()
            assert desktop.window.winfo_ismapped() and 'cancelled' in desktop.message.get()
            assert not lease.exists() and desktop.lock is None
            assert not control(desktop.window, app.ttk.Button, 'Choose installer')
            helper.poll.return_value = None
            control(desktop.window, app.ttk.Button, 'Launch ExitLag').invoke()
            assert lease.exists()
            desktop.started -= 121
            desktop.poll()
            desktop.window.update()
            assert desktop.window.winfo_ismapped() and 'did not start' in desktop.message.get()
            assert not lease.exists()
            control(desktop.window, app.ttk.Button, 'Launch ExitLag').invoke()
            with mock.patch.object(desktop, 'start_client', side_effect=OSError('Wine unavailable')):
                desktop.poll()
            desktop.window.update()
            assert desktop.window.winfo_ismapped() and 'Wine unavailable' in desktop.message.get()
            assert not lease.exists() and not (state / 'desktop-session.json').exists()
            desktop.close()

            launch.reset_mock()
            repair = app.Desktop(setup=True)
            repair.window.update()
            assert control(repair.window, app.ttk.Button, 'Choose installer').winfo_ismapped()
            repair.close()
            settings = app.Desktop(manage=True)
            settings.window.update()
            assert settings.window.winfo_ismapped()
            assert not control(settings.window, app.ttk.Button, 'Choose installer')
            settings.close()
            desktop = app.Desktop(manage=True)
            desktop.games()
            dialog = control(desktop.window, app.tk.Toplevel)
            control(dialog, app.tk.Text).delete('1.0', 'end')
            control(dialog, app.ttk.Button, 'Save').invoke()
            assert mapping.read_bytes() == b''
            desktop.close()
            launch.assert_not_called()
            mapping.unlink()
            old.unlink()
            missing = app.Desktop()
            missing.window.update()
            assert not missing.window.winfo_ismapped() and not control(missing.window, app.tk.Toplevel)
            assert (state / 'desktop.map').read_bytes() == b''
            assert not mapping.exists() and not old.exists()
            assert launch.call_count == 1 and launch.call_args.args[0][0] == 'pkexec'
            assert '--map' in launch.call_args.args[0]
            assert not control(missing.window, app.ttk.Button, 'Choose installer')
            missing.close()
            assert not (state / 'desktop.map').exists()
            installer.assert_not_called()
print('Dashboard launch without mappings, legacy upgrade, direct startup, session controls and recovery passed without a vendor client or account.')
