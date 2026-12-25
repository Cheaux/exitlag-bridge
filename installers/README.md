# Install ExitLag Bridge

For the official **ExitLag 5.25.0 x64** client, choose **Bridge 0.4.1**.
Linux installers are available in [v0.4.1-alpha.3](https://github.com/Cheaux/exitlag-bridge/releases/tag/v0.4.1-alpha.3).
Build the Mac package from source for this client version.

| System | Get started |
|---|---|
| Arch Linux and Ubuntu x86_64 | [Download a Linux installer](../docs/linux.md#get-bridge-041) or [build both package formats](#build-the-linux-packages). |
| Apple Silicon Mac | [Build and install the Mac package](#macos). |

The bridge is GPL-3.0-only. Obtain the Windows installer from
[ExitLag](https://www.exitlag.com/download). You need your own account and an
active subscription or trial. The bridge downloads a private Wine runtime and
checks its SHA-256. It does not include the proprietary Windows client.

## macOS

Use an Apple Silicon Mac with macOS 15 or later, Rosetta and an administrator
account for installation. The routing helper recognizes WoW Classic Era and
Forever in the standard `/Applications/World of Warcraft` installation.
The current Mac adapter routes IPv4 TCP. Intel builds are unavailable.

### Build the Mac installer

Install Xcode Command Line Tools and Python 3.10 or newer with `lzma` support.
Run these commands from the repository root as your normal user. The build
downloads the pinned toolchain and Wine source and creates its own Python
runtime for the installed app.

```sh
python3 -c 'import lzma'
python3 installers/build_runtime.py payloads --output installers/payloads
bash macos/app/build.sh
```

The output directory is `macos/app/dist/`. Local packages are unsigned and
unnotarized. The app uses an ad hoc signature. Keep system protections enabled.

### Install or upgrade on Mac

1. Quit the game and choose **Quit ExitLag Bridge** from the menu bar. Install
   **ExitLag Mac Setup.pkg** from the output directory. An upgrade updates
   the system helper and preserves your private Wine prefix and settings.
2. Open **ExitLag Bridge** in Applications. Install Rosetta through Apple's
   prompt if needed. The bridge supports one installation user.
3. On first run, open **Download from ExitLag**, download the Windows installer,
   then select it with **Choose installer…**. Review the terms in the wizard.
   Keep `C:\ExitLag` and uncheck **Launch ExitLag** before finishing.
   The native helper handles routing, so you can acknowledge the specific
   Windows NDIS driver warning `0x80004001`. Check any other error.
4. Choose the game and apply its route in the official dashboard, then launch
   the game. Use **Show routing status** in the menu bar to check the connection.

For WoW Forever, you can [request TCP for one launch](../macos/README.md#try-tcp-for-wow-forever)
before opening the game. The Mac helper leaves UDP traffic direct.

To remove the Mac app and administrator helper, quit the bridge and run
**ExitLag Bridge Uninstall.pkg** from the same build. It preserves the private
Wine prefix. See [Mac compatibility and diagnostics](../macos/README.md).

## Linux

The [Linux installation guide](../docs/linux.md) covers desktop requirements,
the polkit prompt, game mappings, upgrades and removal. Arch and Ubuntu use the
same portable x86_64 package. The 0.4.1 build started in Ubuntu and Arch VMs.
The [optional WoW Forever mode](../docs/linux.md#wow-forever-on-linux) also
carried two TCP connections during live gameplay on Arch Linux.
[Test results](../docs/compatibility.md#exitlag-5250-source-build)

### Optional Ubuntu package

Use [the Debian package instructions](../docs/linux.md#ubuntu) to install
`exitlag-bridge_0.4.1-1_amd64.deb` through APT. The package accepts `pkexec`
or `policykit-1` on older systems. Choose one installation method at a time.
[Switching methods](../docs/linux.md#upgrading-an-existing-installation)
preserves the existing Wine prefix.

### Build the Linux packages

Use an x86_64 Ubuntu build machine and Python 3.10 or newer. The shared
portable build uses Ubuntu 22.04 for compatibility with older glibc versions.
You can build for your own system on a newer Ubuntu release. Run these
commands at the repository root. The [validation workflow](../.github/workflows/installer-validation.yml)
also lists dependencies for running the tests.

```sh
sudo apt-get update
sudo apt-get install build-essential python3 dpkg-dev clang lld llvm bison flex patch \
  pkg-config libmnl-dev libnftables-dev curl ca-certificates xz-utils
make -C backend
python3 installers/build_runtime.py payloads --output installers/payloads
python3 installers/linux/build.py --output build/releases
```

The build produces a portable `.tar.gz`, a Debian `.deb` and `SHA256SUMS.json`
in `build/releases/`. Continue with the [desktop prerequisites](../docs/linux.md#before-you-start).
Keep the matching Wine source in `build/installer/exitlag-bridge-wine-source.tar.gz`
if you distribute the packages.

With the nftables development files installed, the helper updates flow maps
through the library. A developer build without those files calls `nft`.
Both paths use the same user scope and rules.

### Launch and removal

Open **ExitLag** as the game user. The launcher shows setup on first use.
After setup, the same shortcut starts the bridge and official client directly.
Standard routing is the default. Reopen **ExitLag** during a session for
**Configure games…** and **Quit ExitLag**. See [launcher controls](../docs/linux.md#launcher-controls)
for client repairs and game settings before launch.

The polkit prompt authorizes a
root-owned supervisor that starts the installed backend, reads game mappings
and limits nftables rules to that user. It stops when the launcher exits or
its six-second lease expires. The official client runs as the desktop user.

[Removal instructions](../docs/linux.md#removal) cover both package formats.
Removing the program preserves your local data. The setup CLI requires a
separate confirmation to purge a managed prefix.

## Verification and distribution

`tests/test_installer.py` checks download verification, archive extraction,
private ownership, interrupted setup, interactive vendor handoff and removal.
`tests/installer_fresh_runtime.py` boots the actual pinned Wine distribution in a
fresh temporary prefix and verifies the patched WMI class, repeat setup and
preserved data. No real account or proprietary executable is used in CI.
Desktop/supervisor checks are in `tests/test_linux_desktop.py`.

Installer checks do not prove routing for every game. Reports must distinguish
world gameplay, character selection, synthetic tests and untested games. Submit
compatibility reports using the issue template; redact account information and
local paths. Do not upload prefixes or raw Wine logs.

Release assets must include the matching GPL bridge source and the generated
`exitlag-bridge-wine-source.tar.gz` corresponding to the patched Wine DLL.
Runtime licenses retain their upstream terms; see `THIRD_PARTY.md` and `LICENSES`.
This repository starts from a source-only snapshot. Runtime data, prior local
histories, build caches and settings are excluded. `tools/audit-source.py` checks
committed source and reachable author/committer emails before release. It detects
specific privacy hazards and does not provide legal or security clearance.
