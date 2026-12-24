# ExitLag Bridge on Arch Linux

For **ExitLag 5.25.0 x64**, use the **Bridge 0.4.1 portable archive**.
The older 0.4.0 alpha download predates this update. The 0.4.1 client started
in an Arch VM. The [WoW Forever adapter](linux.md#wow-forever-on-linux)
carried two TCP connections in-world on a physical Arch Linux PC.
CachyOS users can try the same steps. CachyOS has not been tested separately.

1. [Get the 0.4.1 test build](linux.md#get-bridge-041). The artifact named
   `linux-ubuntu-22.04` contains the portable x86_64 installer for Arch.
   Unzip it and open `releases`. Choose `exitlag-bridge-0.4.1-linux-x86_64.tar.gz`.
2. Check the [desktop prerequisites](linux.md#before-you-start) and install the
   [Arch packages](linux.md#arch-linux). On Wayland, include `xorg-xwayland`.
3. Quit any running bridge and [install the portable archive](linux.md#2-install-the-portable-archive).
   An [in-place upgrade](linux.md#upgrading-an-existing-installation) keeps the
   existing Wine prefix and mappings.
4. Open **ExitLag Bridge** from your desktop and [set up the official client](linux.md#3-set-up-the-official-client).
   Use the normal desktop user for the bridge and game.
5. For WoW Forever, enable [compatibility mode](linux.md#wow-forever-on-linux)
   under **Configure games** in the same launcher.

[Hyprland tray add-on](hyprland-tray.md) · [Removal](linux.md#removal) · [VM checks and earlier Arch gameplay](compatibility.md)
