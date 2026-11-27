#!/usr/bin/env python3
"""Restore a minimized ExitLag window from the desktop system tray."""
# SPDX-License-Identifier: GPL-3.0-only

import os
from pathlib import Path
import subprocess
import sys

from PyQt6.QtCore import QObject, QProcess, QTimer
from PyQt6.QtGui import QIcon
from PyQt6.QtNetwork import QLocalSocket
from PyQt6.QtWidgets import QApplication, QSystemTrayIcon


HERE = Path(__file__).resolve().parent
WINDOW_EVENTS = {
    b"activespecial", b"activespecialv2", b"closewindow", b"configreloaded",
    b"movewindow", b"movewindowv2", b"openwindow", b"windowtitle", b"windowtitlev2",
}


def hypr_call(action, pid=None):
    # Lua decimal escapes preserve the script path, including spaces and quotes.
    path = "".join(f"\\{byte:03d}" for byte in os.fsencode(HERE / "window.lua"))
    arguments = "" if pid is None else str(pid)
    command = f'dofile("{path}").{action}({arguments})'
    try:
        result = subprocess.run(
            ["hyprctl", "repl", command], check=True, capture_output=True, text=True, timeout=1,
        )
    except (OSError, subprocess.SubprocessError) as error:
        print(f"ExitLag tray: {error}", file=sys.stderr)
        return None
    return result.stdout.strip() == "true"


class ExitLagTray(QObject):
    def __init__(self, app, socket_path, listener_path):
        super().__init__(app)
        icon_file = HERE.parents[1] / "macos/app/BridgeIcon.svg"
        self.icon = QSystemTrayIcon(QIcon(str(icon_file)), self)
        self.icon.setToolTip("ExitLag Bridge (minimized)")
        self.icon.activated.connect(self.activate)

        self.refresh_timer = QTimer(self)
        self.refresh_timer.setSingleShot(True)
        self.refresh_timer.setInterval(50)
        self.refresh_timer.timeout.connect(self.refresh)

        self.events = QLocalSocket(self)
        self.events.connected.connect(self.refresh)
        self.events.readyRead.connect(self.read_events)
        self.events.disconnected.connect(lambda: app.exit(1))
        self.events.errorOccurred.connect(lambda _error: app.exit(1))

        self.listener = QProcess(self)
        self.listener.setProcessChannelMode(QProcess.ProcessChannelMode.ForwardedErrorChannel)
        self.listener.readyReadStandardOutput.connect(self.read_minimize_requests)
        self.listener.finished.connect(lambda *_: app.exit(1))
        self.listener.errorOccurred.connect(lambda _error: app.exit(1))

        QTimer.singleShot(0, lambda: self.events.connectToServer(str(socket_path)))
        QTimer.singleShot(0, lambda: self.listener.start(str(listener_path), []))

    def read_events(self):
        refresh = False
        while self.events.canReadLine():
            event = bytes(self.events.readLine()).partition(b">>")[0]
            refresh = refresh or event in WINDOW_EVENTS
        if refresh:
            self.refresh_timer.start()

    def read_minimize_requests(self):
        while self.listener.canReadLine():
            pid = bytes(self.listener.readLine()).strip()
            if pid.isdigit():
                hypr_call("hide", int(pid))
                self.refresh_timer.start()

    def refresh(self):
        hidden = hypr_call("is_hidden")
        if hidden is not None:
            self.icon.setVisible(hidden)

    def activate(self, reason):
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            hypr_call("show")
            self.refresh()

    def stop(self):
        if self.listener.state() != QProcess.ProcessState.NotRunning:
            self.listener.terminate()
            if not self.listener.waitForFinished(500):
                self.listener.kill()
                self.listener.waitForFinished(500)


if __name__ == "__main__":
    socket_path = (Path(os.environ["XDG_RUNTIME_DIR"]) / "hypr"
                   / os.environ["HYPRLAND_INSTANCE_SIGNATURE"] / ".socket2.sock")
    app = QApplication([])
    app.setApplicationName("ExitLag Bridge")
    app.setQuitOnLastWindowClosed(False)
    tray = ExitLagTray(app, socket_path, Path(sys.argv[1]))
    app.aboutToQuit.connect(tray.stop)
    sys.exit(app.exec())
