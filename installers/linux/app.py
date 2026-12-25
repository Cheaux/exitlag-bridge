#!/usr/bin/python3
"""Desktop setup and launcher; the vendor client always runs as the user.
SPDX-License-Identifier: GPL-3.0-only
"""
import argparse
import fcntl
import os
from pathlib import Path
import queue
import signal
import subprocess
import sys
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk
import webbrowser

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'installers'))
sys.path.insert(0, str(ROOT / 'installers/linux'))
from bridge_setup.core import Setup, default_state, find_client
from bridge_setup.client_compat import install_client_compat
from bridge_setup.util import State, private_json, read_private
import forever as wow

ROUTING_TOKEN = Path('/run/exitlag-linux/ipc.token')


def starttime(pid):
    return (Path('/proc') / str(pid) / 'stat').read_text().rsplit(')', 1)[1].split()[19]


def quit_session(state, expected=None):
    """A status window must never quit a different, newer session."""
    try:
        record = read_private(state / 'desktop-session.json')
        if expected is not None and record != expected:
            return
        pid = record['pid']
        if (type(pid) is int and pid > 1 and pid != os.getpid()
                and (Path('/proc') / str(pid)).stat().st_uid == os.getuid()
                and starttime(pid) == record['start']):
            os.kill(pid, signal.SIGTERM)
    except (OSError, ValueError, TypeError, KeyError):
        pass


def wine_env(state):
    env = os.environ.copy()
    overrides = env.get('WINEDLLOVERRIDES', '')
    env.update(WINEPREFIX=str(state / 'prefix'), WINEDEBUG='-all',
               WINEDLLOVERRIDES=(overrides + ';' if overrides else '') + 'winemenubuilder.exe=')
    return env


class Desktop:
    def __init__(self, manage=False, forever=None, setup=False):
        if os.geteuid() == 0:
            raise SystemExit('Open ExitLag from your desktop as the game user')
        self.state = default_state()
        self.forever = forever
        self.preference_error = False
        if self.forever is None:
            try:
                self.forever = wow.saved_game(self.state)
            except (OSError, ValueError):
                self.preference_error = True
        self.adapter = None
        self.window = tk.Tk()
        # Keep a configured launch invisible, even while polkit is waiting.
        self.window.withdraw()
        self.window.title('ExitLag')
        self.window.minsize(570, 200)
        self.window.protocol('WM_DELETE_WINDOW', self.close)
        signal.signal(signal.SIGTERM, lambda *_: self.window.after(0, self.close))
        self.events = queue.Queue()
        self.busy = False
        self.client = self.helper = None
        self.lock = None
        self.started = None
        self.last_check = 0
        self.checking = False
        self.message = tk.StringVar()
        box = ttk.Frame(self.window, padding=24); box.pack(fill='both', expand=True)
        ttk.Label(box, text='ExitLag', font=('', 20, 'bold')).pack(anchor='w')
        ttk.Label(box, text='Unofficial Linux compatibility launcher').pack(anchor='w', pady=(0, 16))
        ttk.Label(box, textvariable=self.message, wraplength=510).pack(anchor='w', pady=8)
        ready = self.configured()
        if setup or not ready:
            self.message.set('Download the official Windows installer, then choose its .exe.')
            ttk.Label(box, text='Review the vendor terms in its wizard. Leave Launch ExitLag unchecked.\nYour account stays in your own private installation.', wraplength=510).pack(anchor='w', pady=8)
            ttk.Label(box, text='If the wizard warns that its Windows NDIS driver could not install, click OK to continue. The bridge supplies native routing instead.', wraplength=510).pack(anchor='w', pady=8)
            buttons = ttk.Frame(box); buttons.pack(anchor='w', pady=10)
            ttk.Button(buttons, text='Download from ExitLag', command=lambda: webbrowser.open('https://www.exitlag.com/download')).pack(side='left', padx=(0, 8))
            self.choose = ttk.Button(buttons, text='Choose installer…', command=self.install); self.choose.pack(side='left')
        else:
            self.message.set('Configure your games or launch ExitLag.')
        bottom = ttk.Frame(box); bottom.pack(anchor='w', pady=8)
        ttk.Button(bottom, text='Configure games…', command=self.games).pack(side='left', padx=(0, 8))
        self.launch_button = ttk.Button(bottom, text='Launch ExitLag', command=self.launch)
        self.launch_button.pack(side='left', padx=(0, 8))
        ttk.Button(bottom, text='Close', command=self.close).pack(side='left')
        self.tcp = ttk.Frame(box)
        ttk.Label(self.tcp, text='WoW Forever only').pack(side='left', padx=(0, 8))
        ttk.Button(self.tcp, text='Use TCP for next launch', command=self.preference).pack(side='left')
        ttk.Button(self.tcp, text='Undo TCP', command=lambda: self.preference(True)).pack(side='left', padx=8)
        if self.forever:
            self.tcp.pack(anchor='w')
        self.window.after(300, self.poll)
        if ready and not (manage or setup):
            self.window.after_idle(self.launch)
        else:
            self.window.deiconify()
            if manage:
                self.window.after(100, self.games)

    def show(self, text):
        self.message.set(text)
        self.window.deiconify()

    def show_running(self):
        try:
            session = read_private(self.state / 'desktop-session.json')
            if not isinstance(session, dict) or 'pid' not in session or 'start' not in session:
                raise ValueError('Missing session identity')
        except (OSError, ValueError):
            self.show('ExitLag is starting. Open it again in a moment.')
            return

        def quit_running():
            quit_session(self.state, session)
            self.close()

        self.launch_button.configure(text='Quit ExitLag', command=quit_running)
        status = wow.status_text(self.state) if (self.state / 'forever-status.json').is_file() else 'ExitLag is running.'
        self.show(status + '\n\nChanges to game mappings take effect next time you start ExitLag.')

    def configured(self):
        try:
            return State(self.state).load().get('complete') and find_client(self.state / 'prefix') is not None
        except (OSError, ValueError):
            return False

    def install(self):
        if self.busy or self.client or self.helper:
            return
        selected = filedialog.askopenfilename(title='Official ExitLag Windows installer', filetypes=[('Windows executable', '*.exe')])
        if not selected:
            return
        self.busy = True; self.choose.state(['disabled'])
        def work():
            try:
                Setup(self.state, ROOT / 'installers/payloads', emit=lambda stage, message: self.events.put(message)).run(Path(selected))
            except Exception as error:
                self.events.put('Setup stopped: ' + str(error))
            finally:
                self.events.put(None)
        threading.Thread(target=work, daemon=True).start()

    def preference(self, undo=False):
        if not self.forever or self.busy or self.helper:
            return
        try:
            result = wow.prepare_tcp(self.state, self.forever, undo)
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
            messagebox.showerror('WoW Forever', 'Check the game path, settings and backup.', parent=self.window)
            return
        messagebox.showinfo('WoW Forever', result, parent=self.window)

    def games(self):
        if self.busy or self.helper:
            return
        try:
            State(self.state, create=True)
        except (OSError, ValueError) as error:
            messagebox.showerror('Setup directory', str(error)); return
        dialog = tk.Toplevel(self.window); dialog.title('Game mappings'); dialog.minsize(680, 400)
        dialog.transient(self.window)
        dialog.grab_set()
        ttk.Label(dialog, text='One mapping per line: game path, a Tab, then its Windows executable path.\nUse the executable that owns the game connection. A Wine-prefix mapping covers that whole prefix.', wraplength=640).pack(padx=16, pady=12, anchor='w')
        editor = tk.Text(dialog, wrap='none', height=12); editor.pack(padx=16, fill='both', expand=True)
        path = self.state / 'games.map'
        if path.exists():
            editor.insert('1.0', path.read_text())
        enabled = tk.BooleanVar(dialog, value=bool(self.forever))
        selected_game = self.forever

        def select_game():
            nonlocal selected_game
            if not enabled.get():
                return
            selected = filedialog.askopenfilename(title='Select _forever_/Wow.exe', parent=dialog,
                                                  filetypes=[('WoW Forever', 'Wow.exe')])
            if not selected:
                enabled.set(False)
                return
            try:
                exe = wow.game_executable(self.state, selected)
                if not wow.mapped_prefixes(self.state, editor.get('1.0', 'end')):
                    prefix = filedialog.askdirectory(title='Select the game’s Wine prefix (contains drive_c)', parent=dialog)
                    if not prefix:
                        enabled.set(False)
                        return
                    source = Path(prefix).resolve(strict=True)
                    if (source == (self.state / 'prefix').resolve() or not (source / 'drive_c').is_dir()
                            or any(c in str(source) for c in '\r\n\t')):
                        raise ValueError('Choose the game’s Wine prefix containing drive_c, separate from ExitLag.')
                    if editor.get('1.0', 'end-1c') and not editor.get('1.0', 'end-1c').endswith('\n'):
                        editor.insert('end', '\n')
                    editor.insert('end', f'wineprefix:{source}\t{wow.IDENTITY}\n')
                selected_game = exe
            except (OSError, ValueError, RuntimeError) as error:
                enabled.set(False)
                messagebox.showerror('WoW Forever', str(error), parent=dialog)

        ttk.Checkbutton(dialog, text='Use WoW Forever compatibility mode (other games stay direct)',
                        variable=enabled, command=select_game).pack(anchor='w', padx=16, pady=(8, 0))

        def add(prefix=False):
            selected = (filedialog.askdirectory(title='Game Wine prefix', parent=dialog) if prefix else
                        filedialog.askopenfilename(title='Game executable', parent=dialog))
            if selected:
                identity = simpledialog.askstring('Windows game identity', 'Windows executable path recognized by ExitLag', parent=dialog)
                if identity:
                    source = ('wineprefix:' if prefix else '') + str(Path(selected).resolve())
                    editor.insert('end', source + '\t' + identity + '\n')
        def save():
            text = editor.get('1.0', 'end').strip() + '\n'
            # Same parser used by the installed supervisor, running unprivileged here.
            sys.path.insert(0, str(Path(__file__).parent))
            from run_root import read_map
            temporary = self.state / 'games.draft.map'
            fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
            with os.fdopen(fd, 'w') as output: output.write(text)
            try:
                read_map(temporary, os.getuid())
                game = wow.game_executable(self.state, selected_game) if enabled.get() else None
                if game and not wow.mapped_prefixes(self.state, text):
                    raise ValueError('Reselect WoW Forever to map the game’s Wine prefix.')
                os.replace(temporary, path)
                if game != self.forever or self.preference_error:
                    wow.save_game(self.state, game)
                self.forever = game
                self.preference_error = False
                if game:
                    self.tcp.pack(anchor='w')
                else:
                    self.tcp.pack_forget()
                dialog.destroy()
            except Exception as error:
                messagebox.showerror('Game mappings', str(error), parent=dialog)
                temporary.unlink(missing_ok=True)
        controls = ttk.Frame(dialog); controls.pack(padx=16, pady=12, anchor='w')
        for label, command in [('Add executable…', lambda: add()), ('Add Wine prefix…', lambda: add(True)), ('Save', save)]:
            ttk.Button(controls, text=label, command=command).pack(side='left', padx=(0, 8))

    def launch(self):
        if self.busy or self.helper:
            return
        if self.preference_error:
            self.show('Could not read the game preference. Review and save Configure games first.')
            return
        if not self.configured():
            self.show('Complete setup using the official installer first.'); return
        if not (self.state / 'games.map').is_file():
            self.show('Configure the game you want to route first.'); self.games(); return
        try:
            self.lock = os.open(self.state / 'desktop.lock', os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600)
            try:
                fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                os.close(self.lock); self.lock = None
                self.show_running()
                return
            # Check for a private client update before authorizing routing.
            client = find_client(self.state / 'prefix')
            if client is None:
                raise ValueError('The official ExitLag executable is missing.')
            program = ROOT
            if self.forever:
                # A source checkout may use only an installed supervisor.
                installed = (Path('/usr/local/lib/exitlag-bridge'), Path('/usr/lib/exitlag-bridge'))
                if ROOT not in installed:
                    program = next((p for p in installed if (p / 'installers/linux/run_root.py').is_file()), None)
                    if program is None:
                        raise ValueError('Install ExitLag Bridge before using the Forever adapter.')
                if not wow.OWNER.is_file():
                    raise ValueError('Build the Wine ownership check with bash installers/linux/build-owner.sh.')
                game = wow.Game(self.state, self.forever)
            payloads = program / 'installers/payloads'
            with Setup(self.state, payloads).lock():
                profile = install_client_compat(self.state, client, payloads)
            if profile == 'preserved':
                raise ValueError('Unrecognized Wine components were preserved. Check the private runtime.')
            if self.forever:
                self.adapter = wow.Session(self.state, game, payloads / 'WowClassic.exe')
            private_json(self.state / 'desktop-session.json', dict(pid=os.getpid(), start=starttime(os.getpid())))
            leasefd = os.open(self.state / 'desktop.lease', os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
            with os.fdopen(leasefd, 'w') as output: output.write('run\n')
        except (OSError, ValueError, RuntimeError, TypeError) as error:
            if self.lock is not None:
                os.close(self.lock); self.lock = None
            self.adapter = None
            self.show('Could not prepare the ExitLag client. ' + str(error))
            return
        self.started = time.time()
        self.window.withdraw()
        try:
            self.helper = subprocess.Popen([
                'pkexec', '/usr/bin/python3', '-I', str(program / 'installers/linux/run_root.py'),
                '--uid', str(os.getuid()), '--parent', str(os.getpid()),
                '--map', str(self.state / 'games.map'), '--lease', str(self.state / 'desktop.lease')
            ], stdin=subprocess.DEVNULL)
        except OSError as error:
            self.stop_session()
            self.show('Could not start routing authorization. ' + str(error))
            return

    def start_client(self):
        try:
            info = ROUTING_TOKEN.stat()
        except FileNotFoundError:
            info = None
        if info is None or info.st_uid != os.getuid() or info.st_mtime < self.started:
            if time.time() - self.started > 120:
                raise RuntimeError('The routing helper did not start. Close and try again.')
            return
        client = find_client(self.state / 'prefix')
        if client is None:
            raise ValueError('The official ExitLag executable is missing.')
        env = wine_env(self.state)
        for name in list(env):
            if name.startswith('EXITLAG_') or name in ('WINEDLLPATH', 'WINELOADER', 'QT_QUICK_BACKEND', 'QT_OPENGL'):
                env.pop(name, None)
        env.update(QSG_RHI_BACKEND='opengl', EXITLAG_NETD='127.0.0.1:51900', EXITLAG_NETD_TOKEN='Z:' + str(ROUTING_TOKEN))
        if self.adapter:
            env.update(self.adapter.start(ROUTING_TOKEN))
        logfd = os.open(self.state / 'client.log', os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW, 0o600)
        with os.fdopen(logfd, 'ab') as log:
            self.client = subprocess.Popen([str(self.state / 'runtime/bin/wine'), str(client)], cwd=client.parent,
                                           env=env, stdin=subprocess.DEVNULL, stdout=log, stderr=log)

    def poll(self):
        try:
            while True:
                value = self.events.get_nowait()
                if value == ('client_closed',):
                    self.stop_session()
                    self.window.destroy()
                    return
                elif value is None:
                    self.busy = False; self.choose.state(['!disabled'])
                else: self.message.set(value)
        except queue.Empty:
            pass
        if self.helper:
            try:
                (self.state / 'desktop.lease').touch()
                if self.helper.poll() is not None:
                    raise RuntimeError('Routing stopped or authorization was cancelled. You can retry Launch ExitLag.')
                if not self.client:
                    self.start_client()
            except (OSError, EOFError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
                self.show('Could not run ExitLag. ' + str(error))
                self.stop_session()
            if self.client and time.time() - self.started > 25 and time.time() - self.last_check > 5 and not self.checking:
                self.last_check = time.time(); self.checking = True
                def check_client():
                    try:
                        env = wine_env(self.state)
                        result = subprocess.run([str(self.state / 'runtime/bin/wine'), 'tasklist.exe', '/FI', 'IMAGENAME eq ExitLag.exe', '/NH'], env=env, capture_output=True, timeout=10)
                        if result.returncode == 0 and b'exitlag.exe' not in result.stdout.lower():
                            self.events.put(('client_closed',))
                    except (OSError, subprocess.TimeoutExpired):
                        pass
                    finally: self.checking = False
                threading.Thread(target=check_client, daemon=True).start()
        self.window.after(500, self.poll)

    def stop_session(self):
        if self.lock is None:
            return  # A second window must not remove the running launcher's lease.
        (self.state / 'desktop.lease').unlink(missing_ok=True)
        (self.state / 'desktop-session.json').unlink(missing_ok=True)
        if self.adapter:
            self.adapter.close()
            self.adapter = None
        if self.client:
            env = wine_env(self.state)
            subprocess.run([str(self.state / 'runtime/bin/wine'), 'taskkill.exe', '/IM', 'ExitLag.exe', '/F'], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15)
            self.client = None
        if self.helper and self.helper.poll() is None:
            # The elevated supervisor watches this process; it stops after exit.
            pass
        self.helper = None
        if self.lock is not None:
            os.close(self.lock); self.lock = None

    def close(self):
        if self.busy:
            messagebox.showinfo('Setup in progress', 'Finish or cancel the vendor installer before closing.'); return
        self.stop_session()
        self.window.destroy()


def main():
    parser = argparse.ArgumentParser()
    action = parser.add_mutually_exclusive_group()
    action.add_argument('--setup', action='store_true', help='Open the installer to update or repair the Windows client.')
    action.add_argument('--manage-games', action='store_true')
    action.add_argument('--quit', action='store_true')
    action.add_argument('--forever-status', action='store_true', help='Check live WoW TCP relay counters.')
    action.add_argument('--prepare-tcp', action='store_true', help='Request TCP for one closed-game launch.')
    action.add_argument('--undo-tcp', action='store_true', help='Undo a pending TCP preference if unchanged.')
    parser.add_argument('--forever', type=Path, metavar='WOW_EXE',
                        help='Use the Wine socket companion for WoW Forever only. Other traffic stays direct.')
    args = parser.parse_args()
    if args.forever_status:
        print(wow.status_text(default_state()))
        return
    if args.prepare_tcp or args.undo_tcp:
        try:
            state = default_state()
            game = args.forever or wow.saved_game(state)
            if not game:
                parser.error('Select WoW Forever in Configure games or specify --forever WOW_EXE')
            print(wow.prepare_tcp(state, game, args.undo_tcp))
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
            raise SystemExit('Could not verify the game installation, settings, or backup.')
        return
    if args.quit:
        quit_session(default_state())
        return
    Desktop(args.manage_games, args.forever, setup=args.setup).window.mainloop()


if __name__ == '__main__':
    main()
