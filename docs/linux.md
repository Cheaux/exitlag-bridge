# Install ExitLag Bridge on Linux

Use **Bridge 0.4.1** with the official **ExitLag 5.25.0 x64** Windows client.
The Linux installer adds one application named **ExitLag**. It starts the
bridge and the Windows client together. Standard routing is the default.
Choose the games you want to route. WoW Forever mode is optional.

> The client started in Arch Linux and Ubuntu VMs. The optional Forever mode
> also carried two live TCP connections on Arch Linux.
> [See the test results](compatibility.md#exitlag-5250-source-build).

## Get Bridge 0.4.1

Choose **one** installer from [GitHub Releases · v0.4.1-alpha.3](https://github.com/Cheaux/exitlag-bridge/releases/tag/v0.4.1-alpha.3).
You can download either file without signing in to GitHub.

| Desktop | Download |
|---|---|
| Arch Linux and Arch-based systems | [Portable archive (.tar.gz)](https://github.com/Cheaux/exitlag-bridge/releases/download/v0.4.1-alpha.3/exitlag-bridge-0.4.1-linux-x86_64.tar.gz) |
| Ubuntu | [Debian package (.deb)](https://github.com/Cheaux/exitlag-bridge/releases/download/v0.4.1-alpha.3/exitlag-bridge_0.4.1-1_amd64.deb) or the portable archive above |

The [SHA-256 checksums](https://github.com/Cheaux/exitlag-bridge/releases/download/v0.4.1-alpha.3/SHA256SUMS) cover both installers and the source archives.
To check a downloaded file, save `SHA256SUMS` beside it and run
`sha256sum --check --ignore-missing SHA256SUMS`. Confirm your installer reports `OK`.

CachyOS has not been tested separately. Developers can also
[build both packages from source](../installers/README.md#build-the-linux-packages).

## Before you start

Use an x86_64 Linux desktop with Python 3.10 or newer, Tk, a working graphics
driver and a kernel with nftables and NFQUEUE support. The routing helper needs
a desktop polkit agent to show its authorization prompt. On Wayland, install
`xorg-xwayland` on Arch or `xwayland` on Ubuntu. Set a default web browser.

Setup downloads a private Wine 11.17 runtime. A system Wine or Proton installation
is optional. You need the [official Windows client](https://www.exitlag.com/download)
and your own ExitLag subscription or trial. Run the launcher as the user who plays
the game. Only package installation and the routing helper need administrator access.

## Upgrading an existing installation

Quit the game and ExitLag. Install the new package using the same method
as before. The new **ExitLag** entry replaces **ExitLag Bridge** and keeps
your existing Wine prefix, game mappings and selected routing mode.
If you switch methods, [remove the old program](#removal) first.

On Ubuntu, install [the new Debian package](#ubuntu). APT recognizes
`0.4.1-1` as an upgrade from `0.4.1`. For a portable installation, extract the
new archive into an empty folder and repeat [step 2](#2-install-the-portable-archive).

The bridge and the Windows client update separately. The 5.25.0 compatibility
files apply automatically when the launcher recognizes that client build.
To update an earlier Windows client, use [the setup command](#launcher-controls)
and follow [step 3](#3-set-up-the-official-client). Avoid copying DLLs into the prefix.

## 1. Install dependencies

### Ubuntu

For the **Debian package**, run this in the folder containing the new `.deb`.
APT installs its runtime dependencies. Continue with [step 3](#3-set-up-the-official-client).

```sh
sudo apt-get update
sudo apt install ./exitlag-bridge_0.4.1-1_amd64.deb procps util-linux xdg-utils
```

For the **portable archive**, install these packages and continue with step 2.

```sh
sudo apt-get update
bridge_audio_package=libasound2
bridge_tls_package=libgnutls30
bridge_auth_package=pkexec
if apt-cache show libasound2t64 >/dev/null 2>&1; then bridge_audio_package=libasound2t64; fi
if apt-cache show libgnutls30t64 >/dev/null 2>&1; then bridge_tls_package=libgnutls30t64; fi
if ! apt-cache show pkexec >/dev/null 2>&1; then bridge_auth_package=policykit-1; fi
sudo apt-get install python3 python3-tk nftables libmnl0 "$bridge_auth_package" curl ca-certificates \
  procps util-linux tar gzip xdg-utils libfreetype6 "$bridge_audio_package" "$bridge_tls_package" \
  libx11-6 libxext6 libxrender1 libxrandr2 libxcursor1 libxi6 libxinerama1 libxxf86vm1 \
  libgl1 libvulkan1 fontconfig fonts-liberation libdbus-1-3 libudev1
```

### Arch Linux

Use this package list for Arch and as a starting point for CachyOS.
The `-Syu` operation also updates the system. Review the transaction before continuing.

```sh
sudo pacman -Syu --needed python tk xz nftables libmnl polkit curl ca-certificates \
  procps-ng util-linux tar gzip xdg-utils freetype2 libx11 libxext libxrender \
  libxrandr libxcursor libxi libxinerama libxxf86vm libglvnd vulkan-icd-loader \
  fontconfig dbus systemd-libs alsa-lib gnutls ttf-liberation
```

## 2. Install the portable archive

Run these commands from the folder containing the portable archive. Keep the
extracted folder for its uninstall script.

```sh
tar -xzf exitlag-bridge-0.4.1-linux-x86_64.tar.gz
cd exitlag-bridge-0.4.1-linux-x86_64
sudo bash ./install.sh
```

The portable installer writes to `/usr/local/lib/exitlag-bridge`. The Debian
package uses `/usr/lib/exitlag-bridge`. Both add **ExitLag** to the
applications menu.

## 3. Set up the official client

1. Open **ExitLag** from the applications menu. Setup opens on first use.
   If you already configured the client, skip to [launcher controls](#launcher-controls).
2. For a new or updated Windows installation, click **Download from ExitLag**,
   download the Windows x64 installer and select its `.exe` with **Choose installer…**.
3. Review the vendor terms, keep `C:\ExitLag` and uncheck **Launch ExitLag**
   before finishing the wizard. If the wizard reports the specific Windows
   NDIS driver warning `0x80004001`, click **OK**. The native helper handles
   routing. Check any other installation error before continuing.
4. Open **Configure games…**. Select **Add executable…** for a native game or
   **Add Wine prefix…** for a Wine or Proton game. Choose the executable that
   owns the connection or the game's own prefix. Enter its Windows executable
   path as recognized by ExitLag and click **Save**. A prefix mapping covers
   every program in that prefix. Leave the WoW checkbox off for standard
   routing. If you play WoW Forever, you can instead follow the
   [optional compatibility instructions](#wow-forever-on-linux).
5. Click **Launch ExitLag** and approve the polkit prompt. Select the game
   and apply its route in the official dashboard before starting a new game
   connection. A game listed in the dashboard alone does not prove routing.

## Launcher controls

After setup, open **ExitLag** to start routing and the official client.
The system may ask you to authorize routing. If you cancel, click
**Launch ExitLag** to retry.

Open **ExitLag** again while it runs to see status, **Configure games…**
and **Quit ExitLag**. **Close** dismisses the controls and leaves the
session running. Changes to game mappings take effect on the next start.

For terminal controls, set the path below as your normal user. Quit ExitLag
before updating the Windows client.

```sh
app=/usr/local/lib/exitlag-bridge/installers/linux/app.py
# Use this path instead for the Debian package
# app=/usr/lib/exitlag-bridge/installers/linux/app.py
```

| Task | Command |
|---|---|
| Edit game mappings | `python3 -I "$app" --manage-games` |
| Update or repair the Windows client | `python3 -I "$app" --setup` |
| Quit a running session | `python3 -I "$app" --quit` |

## WoW Forever on Linux

The regular **ExitLag** launcher has an optional compatibility mode
for WoW Forever. It uses the Mac bridge’s Wine socket companion and requires
separate Wine prefixes for the game and ExitLag. If the option is missing,
[upgrade to the current release](#upgrading-an-existing-installation). Older
0.4.1 builds lack the adapter.

1. Click **Configure games…** during setup. If ExitLag is already running,
   reopen **ExitLag** and click **Configure games…** there.
2. Check **Use WoW Forever compatibility mode**. Choose the actual
   `_forever_/Wow.exe`. If prompted, choose the game’s Wine prefix (the
   directory containing `drive_c`). The launcher reuses an existing Forever
   mapping or adds the Windows identity
   `C:\Program Files (x86)\World of Warcraft\_forever_\Wow.exe`. Click **Save**.
3. To try the two-connection setup, close WoW and click **Use TCP for next
   launch** in the launcher. This optional step backs up `WTF/Config.wtf`
   privately and appends `SET useTCP "1"` if absent. WoW may remove it at
   startup. **Undo TCP** only removes an unchanged pending preference.
4. Click **Launch ExitLag** during setup. If you changed modes during a
   session, click **Quit ExitLag** and open **ExitLag** again. Approve
   the system prompt and apply the **World of Warcraft Forever** route.
   The installed supervisor manages the firewall. The adapter and both
   Wine programs run as your user.
5. Launch through Battle.net or reconnect in WoW. Open **ExitLag**
   again to see routing status. A two-way connection has sent and received
   data through ExitLag. Totals also count closed connections.

The adapter checks the exact game and socket before contacting ExitLag.
It uses the Mac IPv4 ranges on TCP port 3724 and can learn up to 16 extra
public peers observed on the game’s established sockets for 30 minutes.
A newly discovered peer can require a reconnect. UDP, IPv6 and other games
stay direct while this mode is enabled.

To return to normal routing, uncheck the option in **Configure games…**,
save and restart ExitLag. This keeps all mappings, including the game’s
prefix. Remove that line too if you no longer want the prefix mapped.
To change the executable path, uncheck and recheck the option before saving.

### Terminal and source checkout

For a portable install, use the commands below. For a Debian install,
replace `/usr/local/lib` with `/usr/lib`. Adjust the game path as needed.

```sh
app=/usr/local/lib/exitlag-bridge/installers/linux/app.py
game="$HOME/Games/World of Warcraft/_forever_/Wow.exe"
python3 -I "$app" --forever "$game"
```

In another terminal run `python3 -I "$app" --forever-status` after setting
`app` there. To request or undo the one-launch setting while WoW is closed,
add `--prepare-tcp` or `--undo-tcp` to the launch command.

To use this checkout with an installed 0.4.1 supervisor, run
`bash installers/linux/build-owner.sh` with Clang, LLVM and LLD installed.
Use `app=installers/linux/app.py` from the checkout. Packages built from this
revision already include the ownership check.

## Optional: minimize to the tray on Hyprland

On Hyprland, the ExitLag title bar's minimize button may leave the XWayland
window visible. The [Hyprland tray add-on](hyprland-tray.md) makes the button hide
ExitLag and adds a desktop tray icon that restores the same running window.

## Removal

Quit ExitLag first. For the Debian package run `sudo apt remove exitlag-bridge`.
For the portable archive run `sudo bash ./uninstall.sh` from the extracted folder.
Both methods preserve settings, game mappings and the private Wine prefix.

[Setup FAQ](faq.md) · [Compatibility and evidence](compatibility.md) · [Installer builds](../installers/README.md)
