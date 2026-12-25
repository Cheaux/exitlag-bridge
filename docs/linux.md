# Install ExitLag Bridge on Linux

Use **Bridge 0.4.1** with the official **ExitLag 5.25.0 x64** Windows client.
The Linux installer adds one application named **ExitLag**. It starts the
bridge and the Windows client together. **Choose your game and apply its
route in the official ExitLag dashboard.** No game is preselected. You can
complete setup without a game installed.

> The client started in Arch Linux and Ubuntu VMs. Game support varies.
> [See the test results](compatibility.md#exitlag-5250-source-build).

## Get Bridge 0.4.1

Choose **one** installer from [GitHub Releases · v0.4.1-alpha.4](https://github.com/Cheaux/exitlag-bridge/releases/tag/v0.4.1-alpha.4).
You can download either file without signing in to GitHub.

| Desktop | Download |
|---|---|
| Arch Linux and Arch-based systems | [Portable archive (.tar.gz)](https://github.com/Cheaux/exitlag-bridge/releases/download/v0.4.1-alpha.4/exitlag-bridge-0.4.1-linux-x86_64.tar.gz) |
| Ubuntu | [Debian package (.deb)](https://github.com/Cheaux/exitlag-bridge/releases/download/v0.4.1-alpha.4/exitlag-bridge_0.4.1-2_amd64.deb) or the portable archive above |

The [SHA-256 checksums](https://github.com/Cheaux/exitlag-bridge/releases/download/v0.4.1-alpha.4/SHA256SUMS) cover both installers and the source archives.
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
as before. The installer keeps your Wine prefix and game mappings.
The launcher ignores the old game selection and skips the old prefix-wide
WoW Forever mapping. You can leave those files in place.
If you switch methods, [remove the old program](#removal) first.

On Ubuntu, install [the new Debian package](#ubuntu). APT recognizes
`0.4.1-2` as an upgrade from `0.4.1` and `0.4.1-1`. For a portable installation, extract the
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
sudo apt install ./exitlag-bridge_0.4.1-2_amd64.deb procps util-linux xdg-utils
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
4. Click **Launch ExitLag** and approve the system routing prompt.
5. Sign in to ExitLag. Search for your game in the dashboard, choose the
   region you want and apply the route.
6. Start the game normally. If you were already playing, reconnect to create
   a new connection. Established sockets keep their original routes.

## Launcher controls

After setup, open **ExitLag** to start routing and the official client.
The system may ask you to authorize routing. If you cancel, click
**Launch ExitLag** to retry.

Open **ExitLag** again while it runs to see status, **Advanced mappings…**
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
| Show routing status | `python3 -I "$app" --status` |
| Edit advanced mappings | `python3 -I "$app" --manage-games` |
| Update or repair the Windows client | `python3 -I "$app" --setup` |
| Quit a running session | `python3 -I "$app" --quit` |

## Advanced mappings

If ExitLag cannot identify a game, reopen **ExitLag** and choose **Advanced
mappings…**. Click **Add executable…** for a native game or **Add Wine
prefix…** for a dedicated Wine or Proton installation. Enter the Windows
executable path ExitLag recognizes, click **Save**, then quit and reopen
ExitLag. Apply the route in the dashboard.

A prefix mapping covers every program in that prefix. Avoid mapping a shared
launcher when several games use it. To remove manual translations, clear the
list and save. [How mappings work](external-process-routing.md)

## WoW Forever on Linux

Search for **World of Warcraft Forever** in ExitLag, apply the route and
start the game through Battle.net as usual. There is no separate launcher
setting or game file to select. The bridge leaves your game settings alone.

The bridge checks the live Wine game and its socket before using the Wine
socket adapter. The game must run as the same Linux user, in a separate
Wine prefix from ExitLag. Other games can use their normal routes at the
same time. ExitLag decides whether a connection should use a relay.

This adapter handles eligible IPv4 TCP connections on port 3724. UDP and
IPv6 stay direct. A newly observed server may need a reconnect. Reopen
**ExitLag** to check for two-way traffic. An earlier Arch Linux play test
used a one-launch TCP preference. The new automatic detection has been
tested offline. [Evidence and limits](compatibility.md#exitlag-5250-source-build)

## Optional: minimize to the tray on Hyprland

On Hyprland, the ExitLag title bar's minimize button may leave the XWayland
window visible. The [Hyprland tray add-on](hyprland-tray.md) makes the button hide
ExitLag and adds a desktop tray icon that restores the same running window.

## Removal

Quit ExitLag first. For the Debian package run `sudo apt remove exitlag-bridge`.
For the portable archive run `sudo bash ./uninstall.sh` from the extracted folder.
Both methods preserve settings, game mappings and the private Wine prefix.

[Setup FAQ](faq.md) · [Compatibility and evidence](compatibility.md) · [Installer builds](../installers/README.md)
