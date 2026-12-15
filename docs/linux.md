# Install ExitLag Bridge on Linux

Use **Bridge 0.4.1** with the official **ExitLag 5.25.0 x64** Windows client.
The earlier 0.4.0 alpha installer lacks the new compatibility files.

> The client started in Arch Linux and Ubuntu VMs. Live game routing with
> this version still needs testing on a physical Linux PC.
> [See the test results](compatibility.md#exitlag-5250-source-build).

## Get Bridge 0.4.1

* **Test build** — Open [Installer validation runs on main](https://github.com/Cheaux/exitlag-bridge/actions/workflows/installer-validation.yml?query=branch%3Amain+event%3Apush).
  Choose a successful 0.4.1 run from this repository. Under **Artifacts**,
  download `linux-ubuntu-22.04` and unzip it. Open the `releases` folder.
  Use your GitHub account to [download the artifact](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/download-workflow-artifacts).
  This project keeps the artifacts for seven days.
* **Source build** — If the artifact has expired, [build the packages on Ubuntu](../installers/README.md#build-the-linux-packages).
  Open `build/releases` in your checkout.

The artifact name identifies the build machine. You don’t need to install Ubuntu 22.04.
Choose **one** file from the folder.

| Desktop | Package |
|---|---|
| Arch Linux or an Arch-based system such as CachyOS | `exitlag-bridge-0.4.1-linux-x86_64.tar.gz` |
| Ubuntu | `exitlag-bridge_0.4.1_amd64.deb` or the portable archive above |

CachyOS has not been tested separately. The Wine source archive is for developers.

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

Quit the game and ExitLag Bridge. Install the new package using the same method
as before. The bridge keeps your existing Wine prefix and game mappings.
If you switch methods, [remove the old program](#removal) first.

The bridge and the Windows client update separately. The 5.25.0 compatibility
files apply automatically when the launcher recognizes that client build.
If you still have an earlier client, use the official installer in
[step 3](#3-set-up-the-official-client). Avoid copying DLLs into the prefix.

## 1. Install dependencies

### Ubuntu

For the **Debian package**, run this in the folder containing the new `.deb`.
APT installs its runtime dependencies. Continue with [step 3](#3-set-up-the-official-client).

```sh
sudo apt-get update
sudo apt install ./exitlag-bridge_0.4.1_amd64.deb procps util-linux xdg-utils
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
package uses `/usr/lib/exitlag-bridge`. Both add **ExitLag Bridge** to the
applications menu.

## 3. Set up the official client

1. Open **ExitLag Bridge** from your desktop. A configured installation can
   launch directly. To return to the setup window, use the **Configure games**
   action on the desktop entry, then close the mappings dialog.
2. For a new or updated Windows installation, click **Download from ExitLag**,
   download the Windows x64 installer and select its `.exe` with **Choose installer…**.
3. Review the vendor terms, keep `C:\ExitLag` and uncheck **Launch ExitLag**
   before finishing the wizard. If the wizard reports the specific Windows
   NDIS driver warning `0x80004001`, click **OK**. The native helper handles
   routing. Check any other installation error before continuing.
4. In **Configure games…**, select **Add executable…** for a native game or
   **Add Wine prefix…** for a Wine or Proton game. Choose the executable that
   owns the connection or the game's own prefix. Enter its Windows executable
   path as recognized by ExitLag and click **Save**. A prefix mapping covers
   every program in that prefix.
5. Click **Launch ExitLag** and approve the polkit prompt. Select the game
   and apply its route in the official dashboard before starting a new game
   connection. A game listed in the dashboard alone does not prove routing.

## Optional: minimize to the tray on Hyprland

On Hyprland, the ExitLag title bar's minimize button may leave the XWayland
window visible. The [Hyprland tray add-on](hyprland-tray.md) makes the button hide
ExitLag and adds a desktop tray icon that restores the same running window.

## Removal

Quit ExitLag Bridge first. For the Debian package run `sudo apt remove exitlag-bridge`.
For the portable archive run `sudo bash ./uninstall.sh` from the extracted folder.
Both methods preserve settings, game mappings and the private Wine prefix.

[Setup FAQ](faq.md) · [Compatibility and evidence](compatibility.md) · [Installer builds](../installers/README.md)
