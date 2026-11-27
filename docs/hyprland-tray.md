# ExitLag minimize and tray on Hyprland

This optional Linux add-on makes ExitLag's **−** button hide its XWayland
window and show an icon in the desktop system tray. Click the icon to restore
the same running client. It was verified with Hyprland 0.56.2, ExitLag 5.24.0
under Wine and the DankMaterialShell system tray.

## Start the add-on

Use a Hyprland session with the Lua configuration API, XWayland and a desktop
bar with a StatusNotifierItem tray. Install Python with PyQt6 (including Qt
Wayland and SVG support), a C compiler, Xlib development headers and `flock`.
For example, on Arch Linux:

```sh
sudo pacman -S --needed gcc libx11 python-pyqt6 qt6-wayland qt6-svg util-linux
```

From a checkout of this repository, run as your desktop user:

```sh
tools/hyprland/run.sh
```

Run ExitLag as usual. The add-on listens for the minimize request from ExitLag's
main window and moves it to a private Hyprland scratchpad. The tray entry is
visible while that scratchpad is hidden. Opening the icon restores the window
and removes the tray entry. Source checkouts and packaged bridge installs can
use the same add-on.

To start it at login with Hyprland's Lua config, add the following to your
`hyprland.lua` using the absolute path to your checkout:

```lua
hl.on("hyprland.start", function()
    hl.exec_cmd([["/path/to/exitlag-bridge/tools/hyprland/run.sh"]])
end)
```

Restore ExitLag from the icon before stopping the add-on. If the add-on has
already stopped while ExitLag was minimized, restore it with:

```sh
hyprctl dispatch 'hl.dsp.workspace.toggle_special("exitlag-bridge")'
```

## Hide Wine's separate tray window

If Wine also paints a small standalone tray window, disable it in the Wine
prefix where ExitLag runs. For a bridge install on Linux:

```sh
state="${XDG_DATA_HOME:-$HOME/.local/share}/exitlag-bridge"
WINEPREFIX="$state/prefix" "$state/runtime/bin/wine" reg add \
  'HKCU\Software\Wine\Explorer' /v ShowSystray /t REG_DWORD /d 0 /f
```

For a source checkout with the developer setup, use `runtime/prefix-game`
under the checkout as `WINEPREFIX` and
`wine-wbemprox/runtime-staging/x86_64-unix/wine` as the Wine executable.
The setting takes effect when Wine's Explorer next starts, after the programs
in that prefix have exited. To restore Wine's default, use `reg delete` with
the same key and `/v ShowSystray /f`.
