# ExitLag Bridge on Arch Linux

For **ExitLag 5.25.0 x64**, use the **Bridge 0.4.1 portable archive**.
The older 0.4.0 alpha download predates this update. The 0.4.1 client started
in an Arch VM. The [WoW Forever adapter](linux.md#wow-forever-on-linux)
carried two TCP connections in-world on a physical Arch Linux PC.
CachyOS users can try the same steps. CachyOS has not been tested separately.

1. [Download the x86_64 portable archive](https://github.com/Cheaux/exitlag-bridge/releases/download/v0.4.1-alpha.3/exitlag-bridge-0.4.1-linux-x86_64.tar.gz)
   from [GitHub Releases](https://github.com/Cheaux/exitlag-bridge/releases/tag/v0.4.1-alpha.3) and [verify its checksum](linux.md#get-bridge-041).
2. Check the [desktop prerequisites](linux.md#before-you-start) and install the
   [Arch packages](linux.md#arch-linux). On Wayland, include `xorg-xwayland`.
3. Quit any running bridge and [install the portable archive](linux.md#2-install-the-portable-archive).
   An [in-place upgrade](linux.md#upgrading-an-existing-installation) keeps the
   existing Wine prefix and mappings.
4. Open **ExitLag** from the applications menu and [set up the official client](linux.md#3-set-up-the-official-client).
   Run the bridge and game as your normal desktop user.
5. Choose your games in **Configure games…**. Standard routing is the default.
   [WoW Forever mode](linux.md#wow-forever-on-linux) is optional.
   Reopen **ExitLag** while it runs to change settings or quit.

[Hyprland tray add-on](hyprland-tray.md) · [Removal](linux.md#removal) · [VM checks and earlier Arch gameplay](compatibility.md)
