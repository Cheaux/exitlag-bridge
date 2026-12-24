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

        # Use the regular launcher for both modes. Cancelling either picker
        # must leave existing mappings and the default routing mode alone.
        prefix = Path(temporary) / 'Wine prefix'
        (prefix / "drive_c").mkdir(parents=True)
        game = Path(temporary) / 'World of Warcraft/_forever_/Wow.exe'
        game.parent.mkdir(parents=True)
        game.touch()
        mapping = state / 'games.map'
        original = mapping.read_text()
        assert desktop.forever is None and app.wow.saved_game(state) is None
        with mock.patch.object(app.messagebox, 'showerror') as error, \
                mock.patch.object(app.filedialog, 'askopenfilename', side_effect=['', str(game), str(game)]), \
                mock.patch.object(app.filedialog, 'askdirectory', side_effect=['', str(prefix)]):
            desktop.games()
            dialog = control(desktop.window, app.tk.Toplevel)
            toggle = control(dialog, app.ttk.Checkbutton, 'Use WoW Forever')
            for _ in range(2):
                toggle.invoke()
                assert not toggle.instate(['selected'])
                assert control(dialog, app.tk.Text).get('1.0', 'end-1c') == original
            toggle.invoke()
            assert toggle.instate(['selected'])
            assert mapping.read_text() == original and app.wow.saved_game(state) is None
            control(dialog, app.ttk.Button, 'Save').invoke()
            error.assert_not_called()
            assert app.wow.saved_game(state) == desktop.forever == game
            assert app.wow.Game(state, game).prefixes == {prefix}
            assert desktop.tcp.winfo_manager() == 'pack'
            saved = mapping.read_text()
            assert saved.startswith(original)
            desktop.games()
            dialog = control(desktop.window, app.tk.Toplevel)
            toggle = control(dialog, app.ttk.Checkbutton, 'Use WoW Forever')
            assert toggle.instate(['selected'])
            toggle.invoke()
            control(dialog, app.ttk.Button, 'Save').invoke()
            error.assert_not_called()
            assert desktop.forever is None and app.wow.saved_game(state) is None
            assert not desktop.tcp.winfo_manager() and mapping.read_text() == saved
        desktop.close()
print('Desktop setup, installer rejection and game mode selection passed without a vendor client or account.')
