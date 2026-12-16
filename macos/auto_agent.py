#!/usr/bin/env python3
"""Ordinary-user launcher and actual-game companion lifecycle. Never runs as root."""
import argparse
import ctypes
import fcntl
import json
import os
from pathlib import Path
import signal
import stat
import subprocess
import sys
import time
import threading
from auto_common import atomic_private, publish, read_private, runtime_for, write_control
from bridge import NativeIdentity, load_identities
from companion import Companion

STATE = Path.home() / 'Library/Application Support/ExitLag Mac Bridge'
HERE = Path(__file__).resolve().parent
STOPPING = False
RESTART_REQUESTED = False


def publish_status(value):
    # The launcher briefly holds a shared lock while reading. A missed status
    # update must not stop the client and companions; the next loop retries it.
    try:
        publish(STATE / 'launcher-status.json', os.getuid(), value)
    except BlockingIOError:
        pass


class Lease:
    def __init__(self, parent):
        self.parent = parent
        self.stop_event = threading.Event()
        self.enabled = False
        self.thread = threading.Thread(target=self.pulse, daemon=True)
        self.thread.start()

    def pulse(self):
        runtime = runtime_for(os.getuid())
        while not self.stop_event.is_set():
            try:
                status, _ = read_private(runtime / 'status.json', os.getuid())
                if time.time() - status['updated_at'] < 3:
                    write_control(runtime / 'control', os.getuid(), dict(version=1, epoch=status['epoch'],
                        run=self.enabled and not STOPPING and alive(self.parent) and not self.stop_event.is_set()))
            except (OSError, ValueError, KeyError):
                pass
            if self.stop_event.wait(1):
                break

    def close(self):
        self.enabled = False
        self.stop_event.set()
        self.thread.join(timeout=2)
        try:
            runtime = runtime_for(os.getuid())
            status, _ = read_private(runtime / 'status.json', os.getuid())
            write_control(runtime / 'control', os.getuid(), dict(version=1, epoch=status['epoch'], run=False))
        except (OSError, ValueError, KeyError):
            pass


def alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def client_pids(executable):
    listing = subprocess.check_output(['/bin/ps', '-ww', '-axo', 'pid=,uid=,args='], text=True, timeout=5)
    result = []
    for line in listing.splitlines():
        parts = line.strip().split(None, 2)
        if len(parts) == 3 and parts[0].isdigit() and parts[1] == str(os.getuid()):
            if parts[2] == str(executable) or parts[2].startswith(str(executable) + ' '):
                result.append(int(parts[0]))
    return result


def client_crash_reports(state):
    """Identify client crash reports by metadata and signature, never payload."""
    users = Path(state) / 'prefix/drive_c/users'
    reports = set()
    if users.is_symlink():
        return reports
    for path in users.glob('*/AppData/Local/ExitLag/crashpad/reports/*.dmp'):
        if any(parent.is_symlink() for parent in path.parents if users in parent.parents):
            continue
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd, 'rb') as stream:
                info = os.fstat(stream.fileno())
                if (stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
                        and info.st_nlink == 1 and info.st_size >= 32
                        and stream.read(4) == b'MDMP'):
                    reports.add((path, info.st_ino, info.st_mtime_ns, info.st_size))
        except OSError:
            pass
    return reports


class ClientStartup:
    """Retry confirmed early crashes, while allowing deliberate quits to close."""
    def __init__(self, state, clock=time.monotonic):
        self.state, self.clock = state, clock
        self.reports = client_crash_reports(state)
        self.first_launch = self.attempt_started = self.last_seen = None
        self.retries = 0

    def launched(self):
        self.attempt_started = self.clock()
        if self.first_launch is None:
            self.first_launch = self.attempt_started
        self.last_seen = None

    def observe(self, pids):
        now = self.clock()
        if pids:
            self.last_seen = now
            return 'running'
        # Allow a short process handoff and time for Crashpad to finish writing.
        since = self.last_seen if self.last_seen is not None else self.attempt_started
        grace = 3 if self.last_seen is not None else 20
        if now - since < grace:
            return 'starting'
        new_reports = client_crash_reports(self.state) - self.reports
        self.reports.update(new_reports)
        if new_reports:
            if now - self.first_launch <= 120 and self.retries < 2:
                self.retries += 1
                return 'retry'
            return 'failed'
        return 'closed' if self.last_seen is not None else 'failed'


def stop_clients(executable):
    pids = client_pids(executable)
    for pid in pids:
        try:
            os.kill(pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
    deadline = time.monotonic() + 5
    while any(alive(pid) for pid in pids) and time.monotonic() < deadline:
        time.sleep(.1)
    if any(alive(pid) for pid in pids):
        env = os.environ.copy()
        env.update(WINEPREFIX=str(STATE / 'prefix'), WINEDEBUG='-all')
        subprocess.run([str(STATE / 'runtime/bin/wine'), 'taskkill', '/IM', 'ExitLag.exe', '/F'],
                       env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15)


def wait_for_client_runtime(log):
    """Do not boot the next dashboard on a Wine session still shutting down."""
    environment = os.environ.copy()
    environment.update(WINEPREFIX=str(STATE / 'prefix'), WINEDEBUG='-all')
    subprocess.run([str(STATE / 'runtime/bin/wineserver'), '-w'], env=environment,
                   stdin=subprocess.DEVNULL, stdout=log, stderr=log, check=True, timeout=15)


def reset_client_runtime(log):
    # A crash can leave Wine services wedged even though the client PID exited.
    # The dedicated prefix contains only ExitLag and its bridge companions.
    environment = os.environ.copy()
    environment.update(WINEPREFIX=str(STATE / 'prefix'), WINEDEBUG='-all')
    wineserver = str(STATE / 'runtime/bin/wineserver')
    subprocess.run([wineserver, '-k'], env=environment, stdin=subprocess.DEVNULL,
                   stdout=log, stderr=log, timeout=10)
    # There may be no server left to signal. Always confirm it has exited.
    wait_for_client_runtime(log)


def start_client(executable, log, *, alternate_renderer=False):
    from client_app import prepare_client_app
    from bridge_setup.client_compat import install_client_compat
    from window_driver import install_window_driver
    profile = 'unsupported'
    if (HERE / 'payloads').is_dir():
        profile = install_client_compat(STATE, executable, HERE / 'payloads')
        if profile == 'preserved':
            print('Client compatibility skipped because the private components were modified', flush=True)
    # On 5.25.0 both OpenGL modes crashed during startup. Keep retries on
    # Vulkan and switch only the Qt render loop. Older clients keep their
    # software OpenGL default for Dock restore.
    matched = profile in ('installed', 'current')
    try:
        result = install_window_driver(STATE, HERE / 'window-driver')
        if result == 'preserved':
            print('Window correction skipped: the private Wine driver has unrelated modifications', flush=True)
    except (OSError, ValueError) as error:
        # Cosmetic support must never prevent the client or routing from starting.
        print('Window correction skipped: ' + str(error), flush=True)
    bundle = HERE.parents[2]
    bridge_app = bundle if bundle.suffix == '.app' else Path('/Applications/ExitLag Bridge.app')
    app = prepare_client_app(STATE, executable, bridge_app)
    # Finish Wine's service/Internet initialization before the client's saved
    # session starts. Opening the app asynchronously while a game companion
    # boots the same cold prefix can otherwise leave login stuck at 0%.
    environment = os.environ.copy()
    environment.update(WINEPREFIX=str(STATE / 'prefix'), WINEDEBUG='-all',
                       EXITLAG_NETD='127.0.0.1:51900',
                       EXITLAG_NETD_TOKEN='Z:/var/run/cheaux-exitlag-%s/session.token' % os.getuid())
    # A normal built-in command waits for Wine's automatic boot event. An
    # explicit wineboot --init here would start a second services.exe instance.
    subprocess.run([str(STATE / 'runtime/bin/wine'), 'cmd.exe', '/d', '/c', 'exit', '0'],
                   env=environment, cwd=STATE, stdin=subprocess.DEVNULL,
                   stdout=log, stderr=log, check=True, timeout=45)
    arguments = ['/usr/bin/open', '-n', '-a', str(app), '--args', '--bridge-launch']
    if matched and not alternate_renderer:
        arguments.append('--vulkan-threaded')
    elif alternate_renderer:
        arguments.append('--vulkan')
    return subprocess.Popen(arguments, cwd=STATE, stdin=subprocess.DEVNULL,
                            stdout=log, stderr=log, start_new_session=True)


def close_companions(companions):
    for native, companion in companions.items():
        name = 'forever' if '/_forever_/' in native else 'era'
        (STATE / f'auto-companion-{name}.json').unlink(missing_ok=True)
        companion.close()
    companions.clear()


class RelayProgress:
    """Read live TCP counters, including on Macs with the previous helper."""
    def __init__(self):
        self.baseline = 0

    def received(self, service):
        if not service:
            return 0
        total = service.get('bytes_received', 0)
        if not service.get('relay_active') or total < self.baseline:
            self.baseline = total if not service.get('relay_active') else 0
        return service.get('active_bytes_received', total - self.baseline)


def native_pids(resolver):
    count = resolver.lib.proc_listallpids(None, 0)
    pids = (ctypes.c_int * min(max(count + 128, 128), 131072))()
    count = resolver.lib.proc_listallpids(pids, ctypes.sizeof(pids))
    return {resolver.path(pid): pid for pid in list(pids)[:max(0, count)] if pid > 0}


def legacy_active():
    try:
        state, _ = read_private(Path('/var/run') / f'exitlag-macos-{os.getuid()}' / 'state.json', os.getuid(), 4096)
        return alive(state['pid'])
    except (OSError, ValueError, KeyError):
        return False


def request_restart(signum, frame):
    global RESTART_REQUESTED
    RESTART_REQUESTED = True


def can_restart_dashboard(service, pids, found, companions):
    # A disconnected shim is also normal while signing in. Only restart on a
    # deliberate menu request, never just because the client is taking time.
    return (service.get('stage') == 'waiting_client' and service.get('requested') is True
            and service.get('routing') is False and service.get('shim_connected') is False
            and service.get('relay_active') == 0 and len(pids) == 1
            and not found and not companions)


def routing_status(service, games, companions, received):
    """A connected ExitLag dashboard alone does not prove game routing."""
    stage, message = service['stage'], service['message']
    if stage != 'ready':
        return stage, message
    if games.keys() - companions.keys():
        return 'companion_pending', 'WoW companion unavailable. Retrying…'
    flows = service.get('tcp_3724_by_pid')
    if isinstance(flows, dict):
        for pid in games.values():
            counts = flows.get(str(pid))
            if isinstance(counts, dict) and type(counts.get('direct')) is int and counts['direct'] > 0:
                return 'direct', 'A WoW TCP connection is direct. Check the route and reconnect.'
    if service.get('relay_active'):
        message = ('WoW TCP traffic is flowing through ExitLag' if received
                   else 'Waiting for the game server to respond through ExitLag')
    elif companions:
        message = 'Ready · reconnect your character to route a new connection'
    return stage, message


def stop(signum, frame):
    global STOPPING
    STOPPING = True


def main():
    global RESTART_REQUESTED
    parser = argparse.ArgumentParser()
    parser.add_argument('--parent', type=int, required=True)
    args = parser.parse_args()
    if os.geteuid() == 0 or os.getuid() < 500 or not alive(args.parent):
        raise SystemExit('Run ExitLag.app as the installed game user')
    STATE.mkdir(mode=0o700, parents=True, exist_ok=True)
    lock = os.open(STATE / 'auto-agent.lock', os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    info = os.fstat(lock)
    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1:
        raise SystemExit('Unexpected app lock')
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        raise SystemExit('ExitLag launcher is already running')
    for signum in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
        signal.signal(signum, stop)
    signal.signal(signal.SIGUSR1, request_restart)
    runtime = runtime_for(os.getuid())
    identities = load_identities(HERE / 'games.auto.map')
    resolver = NativeIdentity(identities)
    companions, failures = {}, {}
    client = None
    from bridge_setup.core import find_client
    executable = find_client(STATE / 'prefix')
    if executable is None:
        raise SystemExit('Complete the first-run setup before launching ExitLag')
    log_path = STATE / 'launcher-client.log'
    log_fd = os.open(log_path, os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW, 0o600)
    os.fchmod(log_fd, 0o600)
    log = os.fdopen(log_fd, 'ab', buffering=0)
    startup = ClientStartup(STATE)
    progress = RelayProgress()
    lease = Lease(args.parent)
    try:
        while not STOPPING and alive(args.parent):
            restart, RESTART_REQUESTED = RESTART_REQUESTED, False
            service = None
            client_pid = None
            restart_available = False
            try:
                service, _ = read_private(runtime / 'status.json', os.getuid())
                if not 0 <= time.time() - service['updated_at'] < 3:
                    service = None
            except (OSError, ValueError, KeyError):
                pass
            received = progress.received(service)
            stage, message = 'starting', 'Starting ExitLag'
            if not service:
                stage, message = 'setup', 'Install ExitLag Mac Setup.pkg to enable automatic routing'
            elif legacy_active():
                stage, message = 'legacy', 'The previous script session is still running. Waiting for it to finish.'
            else:
                if client is None:
                    # The previous command launcher used another token path.
                    # Restart only this prefix's exact official client once.
                    stop_clients(executable)
                    wait_for_client_runtime(log)
                    if STOPPING or not alive(args.parent):
                        break
                    client = start_client(executable, log)
                    startup.launched()
                    lease.enabled = True
                try:
                    pids = client_pids(executable)
                except subprocess.SubprocessError:
                    # A failed process scan is not evidence that the client quit.
                    if STOPPING:
                        break
                    time.sleep(.5)
                    continue
                client_pid = pids[0] if pids else None
                action = startup.observe(pids)
                if action == 'retry':
                    publish_status(dict(stage='starting', message='Retrying ExitLag startup', updated_at=time.time()))
                    print('ExitLag startup crash detected; retry %d/2' % startup.retries, flush=True)
                    reset_client_runtime(log)
                    close_companions(companions)
                    client = start_client(executable, log, alternate_renderer=startup.retries == 1)
                    startup.launched()
                    continue
                if action == 'failed':
                    publish_status(dict(stage='error', message='ExitLag could not finish starting. Open it again to retry.', updated_at=time.time()))
                    raise RuntimeError('ExitLag did not stay open during startup')
                if action == 'closed':
                    stage, message = 'closed', 'ExitLag is closed. Ordinary routing is active.'
                    publish_status(dict(stage=stage, message=message, updated_at=time.time()))
                    break
                found = native_pids(resolver)
                restart_available = can_restart_dashboard(
                    service, pids, identities.keys() & found.keys(), companions)
                if restart and restart_available and not STOPPING:
                    publish_status(dict(stage='starting', message='Restarting the ExitLag dashboard',
                                        updated_at=time.time()))
                    stop_clients(executable)
                    wait_for_client_runtime(log)
                    if STOPPING or not alive(args.parent):
                        break
                    startup = ClientStartup(STATE)
                    client = start_client(executable, log)
                    startup.launched()
                    continue
                for native in identities:
                    name = 'forever' if '/_forever_/' in native else 'era'
                    config_path = STATE / f'auto-companion-{name}.json'
                    old = companions.get(native)
                    if old and (found.get(native) != old.native_pid or old.child.poll() is not None):
                        config_path.unlink(missing_ok=True)
                        old.close()
                        del companions[native]
                    if native in found and native not in companions and time.monotonic() >= failures.get(native, 0):
                        candidate = None
                        try:
                            candidate = Companion(identities, native=native, port=51903 if name == 'forever' else 51902)
                            config = candidate.start()
                            atomic_private(config_path, json.loads(config.read_text()))
                            companions[native] = candidate
                        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
                            print(name + ': ' + type(error).__name__ + ': ' + str(error), flush=True)
                            if candidate:
                                candidate.close()
                            failures[native] = time.monotonic() + 4
                games = {path: found[path] for path in identities if path in found}
                stage, message = routing_status(service, games, companions, received)
            value = dict(stage=stage, message=message, updated_at=time.time(), client_pid=client_pid, games=[
                'Forever' if '/_forever_/' in native else 'Classic Era' for native in companions],
                routing=bool(service and service.get('routing')), relay_active=(service or {}).get('relay_active', 0),
                restart_agent_pid=os.getpid() if restart_available else None,
                extra_tcp_servers=(service or {}).get('extra_tcp_servers'),
                bytes_received=received)
            publish_status(value)
            time.sleep(.5)
    finally:
        lease.close()
        close_companions(companions)
        if client is not None:
            stop_clients(executable)
        log.close()
        os.close(lock)


if __name__ == '__main__':
    main()
