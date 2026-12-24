"""User-owned Wine socket companion tied to a native WoW process."""
import ctypes
import hashlib
import json
import os
from pathlib import Path
import secrets
import socket
import stat
import subprocess
import tempfile
import threading
import time
from bridge import NativeIdentity, write_token


# Exact hashes from earlier builds. Never replace an executable based on
# its name, path, size or PE header alone.
PREVIOUS_COMPANIONS = {
    '59e8da771a72f906c2b527c867d8371969bc68d1cc34f2e3702dbe86aa2e7f86',
    'a4f8428e5c067262ff9c195a069501f2d5eb5846346baf82c6c370e2f9ed27e8',
    '1355d6034330cfa446d6981910558d3dd827b914aa93aaf19c1ad9915a17e12e',
    'b1c9c044983ca492985c1cf9a275047830b91cc8b60b040c07832f7f13765bb4',
}
# SHA-256 after zeroing only the four-byte COFF TimeDateStamp, for the
# two verified companion variants built with different timestamps.
PREVIOUS_IMAGES = {
    '3934acdfacf96b51670ad669fe5339db8506edbc895e518fe181fb9aeb3e4d8b',
    'e32c7e56858fac1ddaa957219e3cd4ba20b3631cca873fc6dc5e6ee7fe1082af',
}


def image_digest(data):
    """Compare all bytes except a valid x64 PE's COFF build timestamp."""
    pe = int.from_bytes(data[60:64], 'little')
    if (data[:2] != b'MZ' or pe < 64 or pe + 24 > len(data)
            or data[pe:pe + 6] != b'PE\0\0\x64\x86'):
        raise ValueError('Unexpected Wine companion image')
    return hashlib.sha256(data[:pe + 8] + bytes(4) + data[pe + 12:]).hexdigest()


def install_companion(prefix, destination, binary):
    """Upgrade a known bridge file atomically in the private prefix."""
    from bridge_setup.component_io import atomic_file, read_file
    if os.geteuid() == 0:
        raise ValueError('Never install a game companion as root')
    parts = destination.relative_to(prefix).parts
    if (len(parts) < 2 or parts[0] != 'drive_c' or '..' in parts
            or parts[-1].lower() not in ('wowclassic.exe', 'wow.exe')):
        raise ValueError('Unexpected companion destination')
    replacement = read_file(binary, asset=True)
    packaged = image_digest(replacement)
    manifest = binary.parents[1] / 'payloads/manifest.json'
    if manifest.is_file() or manifest.is_symlink():
        record = json.loads(read_file(manifest, asset=True, limit=16384))
        if (not isinstance(record, dict) or not isinstance(record.get('files'), dict)
                or record['files'].get('WowClassic.exe') != hashlib.sha256(replacement).hexdigest()):
            raise ValueError('Packaged companion failed verification')
    directory = prefix
    for part in ('', *parts[:-1]):
        directory /= part
        if part:
            directory.mkdir(mode=0o700, exist_ok=True)
        info = directory.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid():
            raise ValueError('Unexpected Wine companion directory')
    if destination.exists() or destination.is_symlink():
        current = read_file(destination)
        if current == replacement:
            return
        if (hashlib.sha256(current).hexdigest() not in PREVIOUS_COMPANIONS
                and image_digest(current) not in PREVIOUS_IMAGES | {packaged}):
            raise ValueError('Refusing to replace an unrelated executable in the dedicated Wine prefix')
    atomic_file(destination, replacement, 0o700)


class Companion:
    def __init__(self, identities, native=None, port=51902, *, resolver=None,
                 native_pid=None, state=None, binary=None):
        if os.geteuid() == 0:
            raise ValueError("Never run the Wine companion as root")
        candidates = [(source, windows) for source, windows in identities.items()
                      if (native == source if native else "/_classic_era_/" in source)
                      and windows.lower().endswith(("\\wowclassic.exe", "\\wow.exe"))]
        if len(candidates) != 1:
            raise ValueError("This companion requires one exact WoW game identity")
        self.native, self.identity = candidates[0]
        expected_port = 51903 if '/_forever_/' in self.native else 51902
        if port != expected_port:
            raise ValueError('Unexpected companion port for this game')
        self.port = port
        if resolver is None:
            resolver = NativeIdentity(identities)
            count = resolver.lib.proc_listallpids(None, 0)
            pids = (ctypes.c_int * min(max(count + 128, 128), 131072))()
            count = resolver.lib.proc_listallpids(pids, ctypes.sizeof(pids))
            native_pid = next((pid for pid in list(pids)[:max(0, count)]
                               if pid > 0 and resolver.path(pid) == self.native), None)
        elif not native_pid or resolver.path(native_pid) != self.native:
            raise ValueError("The selected game has exited")
        self.resolver = resolver
        self.native_pid = native_pid
        if not self.native_pid:
            raise ValueError("Open WoW first and reconnect after the routing session starts")
        self.state = state or Path.home() / "Library/Application Support/ExitLag Mac Bridge"
        self.binary = binary or Path(__file__).resolve().parent / "build/WowClassic.exe"
        self.prefix = self.state / "prefix"
        self.wine = self.state / "runtime/bin/wine"
        if not self.wine.is_file():
            raise ValueError("The validated Wine runtime is not installed")
        self.folder = None
        self.child = None
        self.thread = None
        self.stop_event = threading.Event()

    def start(self):
        deadline = time.monotonic() + 8
        while True:
            probe = socket.socket()
            try:
                probe.bind(("127.0.0.1", self.port))
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise RuntimeError("The previous Wine socket adapter has not released its port")
                time.sleep(.1)
            finally:
                probe.close()
        binary = self.binary
        parts = self.identity.replace("\\", "/").split("/")
        if parts[0].lower() != "c:" or any(part in ("", ".", "..") for part in parts[1:]):
            raise ValueError("Expected an explicit companion path on C:")
        destination = self.prefix / "drive_c" / Path(*parts[1:])
        install_companion(self.prefix, destination, binary)
        sessions = self.state / "sessions"
        sessions.mkdir(mode=0o700, exist_ok=True)
        self.folder = Path(tempfile.mkdtemp(prefix="wow-", dir=sessions))
        self.heartbeat = self.folder / "heartbeat"
        self.heartbeat.write_text("native-classic-era-alive\n")
        self.heartbeat.chmod(0o600)
        pid_file, token_file = self.folder / "wine.pid", self.folder / "socket.token"
        pid_file.write_text(""); pid_file.chmod(0o600)
        token = secrets.token_bytes(32)
        write_token(token_file, token)

        def pulse():
            try:
                while not self.stop_event.wait(.5):
                    if self.resolver.path(self.native_pid) != self.native:
                        break
                    self.heartbeat.touch()
            finally:
                self.heartbeat.unlink(missing_ok=True)
        self.thread = threading.Thread(target=pulse, daemon=True)
        self.thread.start()
        env = os.environ.copy()
        env.update(WINEPREFIX=str(self.prefix), WINEDEBUG="-all",
                   EXITLAG_COMPANION_PORT=str(self.port),
                   EXITLAG_COMPANION_PID_FILE="Z:" + str(pid_file),
                   EXITLAG_COMPANION_HEARTBEAT="Z:" + str(self.heartbeat),
                   EXITLAG_COMPANION_TOKEN_FILE="Z:" + str(token_file))
        self.child = subprocess.Popen([str(self.wine), str(destination)],
                    cwd=destination.parent, env=env, stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    start_new_session=True)
        deadline = time.monotonic() + 10
        while not pid_file.read_text().strip() and time.monotonic() < deadline:
            if self.child.poll() is not None:
                raise RuntimeError("Wine socket companion stopped during startup")
            time.sleep(.1)
        pid = int(pid_file.read_text())
        config = self.folder / "config.json"
        fd = os.open(config, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as out:
            json.dump(dict(version=1, pid=pid, identity=self.identity,
                           port=self.port, token=token.hex()), out)
        return config

    def close(self):
        self.stop_event.set()
        if self.thread:
            self.thread.join(timeout=2)
        if self.folder:
            (self.folder / "heartbeat").unlink(missing_ok=True)
        if self.child and self.child.poll() is None:
            try:
                self.child.wait(timeout=8)
            except subprocess.TimeoutExpired:
                self.child.terminate()
                self.child.wait(timeout=3)
        if self.folder:
            for name in ("wine.pid", "socket.token", "config.json"):
                (self.folder / name).unlink(missing_ok=True)
            self.folder.rmdir()
