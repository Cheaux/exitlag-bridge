# ExitLag Bridge for macOS — experimental

An unofficial compatibility bridge for the official ExitLag Windows client, using Wine and a native macOS TCP routing helper. It requires the official client and a valid ExitLag account. It is not affiliated with or supported by ExitLag.

Opening **ExitLag Bridge.app** opens the actual ExitLag dashboard. The bridge runs in the menu bar; its status window stays hidden until **Show routing status** is selected. The launcher has an original icon and does not redistribute vendor branding assets.

The official client runs inside a generated, private `ExitLag.app` wrapper, so
macOS labels its Dock icon **ExitLag**. Reopening that app or choosing **Show
ExitLag dashboard** in the bridge menu restores its minimized window through
macOS. The verified 5.25.0 client uses Vulkan with Qt's threaded render loop
to reduce white flashes. Earlier clients start with software
OpenGL to avoid a black window on Dock restore. Game graphics settings are unchanged.
The wrapper's transparent red-and-white icon is extracted locally from the
installed official client's dashboard assets. It has transparent padding to
keep its Dock size balanced. If an update drops the SVG, as 5.25.0 did, the
launcher preserves the wrapper's existing high-resolution icon. On a fresh
install it centers the Windows icon on a transparent canvas with the same
12.5% margin on each edge. No vendor icon is distributed in the bridge.
The scoped Wine Dock correction draws that image directly, preserving its
transparency when macOS would otherwise add a white backing to the app icon.
A minimal Dock tile plug-in draws the same locally extracted image while the
app is closed. The running-client correction alone cannot control the pinned,
inactive tile. The plug-in reads only the generated wrapper's marker and icon.
The Finder icon receives the same transparent image after code signing.
The visible wrapper is a foreground app so macOS can animate its Dock launch;
the separate menu-bar bridge remains an accessory app.

The launcher enables the existing Qt timer compatibility fallback. Qt uses its
Windows message timer implementation when the precision timer is unavailable;
this avoids the stalled login and unresponsive route controls observed with
the precision timer under Wine. The foreground launcher uses the same default.
Before opening the dashboard or starting a game companion, the launcher waits
for a built-in Wine command to complete the prefix's normal service startup.
This lets the official client restore its own saved session on a cold start;
the bridge never reads or re-enters account credentials.
If the official client records a crash during its first two minutes, the
launcher retries up to twice. Each retry restarts Wine within the dedicated
ExitLag prefix and keeps the saved session. The first retry uses Vulkan with
the basic render loop. The second returns to the initial settings.
It checks only crash-file metadata and the dump signature. Normal quits do
not restart the client. For a blank window with a running process, see
[dashboard recovery](../docs/faq.md#why-is-the-mac-dashboard-flashing-white).

The Mac shim also guards a send-completion crash observed while connecting
to WoW Forever with ExitLag 5.23.3. The guard checks the relay DLL build, the faulting
instruction, and the caller before letting an empty-socket completion return.
The launcher leaves the vendor DLL on disk intact and records only the number
of recovered completions in the shim log.

## ExitLag 5.25.0

The Mac build includes a separate set of components for the verified x64
5.25.0 executable. Before Wine starts, [client_compat.py](../installers/bridge_setup/client_compat.py)
checks the client SHA-256, packaged hashes and the existing files. It backs up
recognized components in the private state directory under
`.client-compat-backups`. It preserves unrelated modifications. The bridge
records installed hashes in `.client-5.25.0.json` so subsequent starts can
verify the installation without rewriting files.

The [Wine 11.17 patch](wine-patches/0003-resolve-client-imports.patch) adds
11 missing Windows functions to `iphlpapi.dll` and `powrprof.dll`. Wine can
load these from either its private runtime or the prefix's System32 directory,
so the launcher verifies both locations. UDP process lookup uses Wine's existing
owner lookup. Network configuration, DNS and power changes remain unsupported.
The Mac bridge uses extension version 10 with its 1.7.3.4 presence-only Wine
service. It installs no Windows network driver on macOS. The official client
executable stays intact.

The launcher uses Wine's default C++ library selection. The status window
shows a pending connection until the helper receives data from a relay.
Check the current game's latency in WoW.

The native Wine driver patch in
[`wine-patches/0001-preserve-exitlag-cropped-window-frame.patch`](wine-patches/0001-preserve-exitlag-cropped-window-frame.patch)
retains the masked, cropped window image during the Dock animation and fits the
temporary image to the viewport on restore. Capturing Wine's whole backing
buffer would include padding and briefly show a smaller picture. The installer
bundles the rebuilt driver and applies it automatically when the private runtime
matches the pinned build, including upgrades from an earlier recorded correction.
The original module is backed up. Unrecognized Wine modifications are preserved.
Live window testing used Wine 11.17 and ExitLag 5.23.3.

## Compatibility

| Game | Evidence | Scope |
|---|---|---|
| World of Warcraft Classic Era | Verified | In-world TCP relay traffic and stable gameplay |
| World of Warcraft Forever | Partial | 5.25.0 relayed a TCP connection through character selection and world entry. A second connection went directly over UDP in one session and over TCP outside the configured server ranges in another. |
| Other games | Untested / not implemented | The current Mac adapter supports these two exact game identities |

The maintainer played Classic Era and Forever on Apple Silicon before
ExitLag 5.24.2. See the [version history](../docs/compatibility.md).

The installed Mac routing service handles IPv4 TCP only. An experimental local
UDP callback test does not enable game routing. Native process attribution uses
exact executable paths. A game can have several connections even when only one
appears in the ExitLag dashboard.

### Try TCP for WoW Forever

Quit WoW, then choose **Show routing status → Use TCP for next launch**
in the bridge menu. Start Forever from Battle.net. This optional test adds
`SET useTCP "1"` to Forever's `WTF/Config.wtf` for the standard installation.
It keeps one private backup, leaves existing preferences alone and never
edits the file while the game is open. **Undo** removes the pending line
only if the file hasn't changed. WoW may remove the line during startup.

In one Mac test, two TCP relays carried traffic in both directions after
world entry. Both returned after reconnecting in the same game session.
The default launch used one TCP relay and a direct UDP connection.

### Check WoW connections

Run `python3 macos/doctor.py --wow --watch --summary` from the checkout.
It checks every two seconds and prints routing changes until Ctrl+C.
Omit `--summary` for JSON with byte counts or `--watch` for one snapshot.
The report omits addresses, process IDs and packet contents.

* `tcp_3724_outside_unpaired` counts connections outside the two initial ranges
  with no matching proxy socket. If `extra_tcp_servers` increases, reconnect to
  the same server and check again. Learned rules only affect new connections.
* `bridge_tcp_3724` shows active relays and direct fallbacks for each game
  process. `bidirectional` counts relays with traffic both ways, including
  `outside_bidirectional` for destinations outside the initial ranges.
* `connected_udp_29503` counts connected UDP sockets on that port.
  `udp_29503_other_host` counts those using a different IP from all active
  TCP 3724 peers. Compare `udp_29503_bytes` and `tcp_3724_bytes` for activity.
  Totals can reset on reconnect. UDP goes directly to the server.

A `null` value means the measurement is unavailable or ambiguous. Older helpers
lack per-game counters. Compare Home and World in WoW after each reconnect in
the same zone. Socket counts alone cannot identify either latency reading.

Build the [0.4.1 Mac package](../installers/README.md#macos) for ExitLag 5.25.0 on Apple Silicon. Validation was performed with macOS 27.2 and Wine 11.17 Staging. Other hardware, OS versions and long-duration sessions need testing. Full Mac reboot and sleep/wake recovery have not been exercised with the launcher.

## Current installation scope

The package installs the native launcher, a fixed-scope administrator helper, and its own standalone Python interpreter. The first-run screen links to ExitLag's official download page and accepts a Windows `.exe` downloaded by the user. It prepares a verified private Wine runtime, checks the WMI patch in a fresh prefix and runs the official wizard interactively. The user's ExitLag account and settings remain local. See [`../installers/README.md`](../installers/README.md) for build and validation details.

The installer selects the signed-in installation user's UID. The helper derives that user's home from the operating system account database; no developer username or fixed UID is required.

1. Install **ExitLag Mac Setup.pkg** using macOS Installer.
2. Open **ExitLag Bridge** from Applications or Spotlight. Complete first-run setup using your own official `.exe`; review the vendor terms and leave Launch ExitLag unchecked. Subsequent launches need no Terminal or daily password.
3. Select the game and apply its routes in the official ExitLag dashboard, then launch the game.
4. Use the bridge's menu-bar icon to inspect routing status or quit.

Quitting and reopening either game automatically replaces its own socket companion. Closing the status window leaves routing available. Quitting the bridge stops the official client and routing; existing routed connections may need to reconnect.

## Architecture and privilege boundary

The official client runs in a dedicated Wine prefix. Era and Forever each
start a separate socket companion while the native game is open. Updates
recognize previously shipped companions even when only the build timestamp
changed. Unrecognized executables are preserved. If the status menu reports
a direct connection, check the route and reconnect once the companion is ready.

Only the installed native routing service runs as root. Its code is root-owned, Python starts in isolated mode, and its API accepts only an enable/disable lease from the installation user. It cannot execute user-selected scripts or run Wine as root. The lease expires after six seconds if the launcher stops responding.

The service starts with two Blizzard IPv4 ranges on TCP port 3724. While
routing is active, it checks established connections every eight seconds.
After a new WoW connection reaches the proxy, it checks every two seconds
for eight seconds. It learns up to 16 additional public IPv4 addresses
from the installation user's exact WoW executables. Each learned address
has its own /32 rule for TCP port 3724. The list stays in memory and entries
expire after 30 minutes without a sighting. It is cleared when the bridge
session ends. A first connection outside the ranges can go direct. Reconnect
to the same server after discovery to give the bridge a chance to route it.

PF applies these rules only to the installation user. The service owns a
dedicated child anchor under `com.apple/*` and recovers that anchor after a
crash. It retains existing connections on refresh and leaves global PF
configuration alone. Unknown processes or unavailable adapters fall back
to the original destination.

The developer-only [VM tunnel](vm_tunnel.py) is separate from the installer.
It accepts a single game process, a private SSH socket per endpoint and at
most four observed TCP destinations. The [socket owner check](vm-owner.c)
matches the process and the socket endpoints before forwarding traffic. Its
[isolated tests](../docs/compatibility.md#exitlag-5250-source-build) do not
cover live game routing on Linux.

The optional [datagram experiment](vm_udp.py) pairs with the
[Linux endpoint](../tools/vm-wow-udp.c) on a separate local SSH channel.
Only one verified connected WoW UDP socket on port 29503 is eligible.
Its server and source socket stay fixed during the test. A server change
needs a new trial. Neither installer enables this path.

## Privacy

Account data, the Wine prefix, authentication tokens, runtime logs, screenshots, game account files and diagnostic dumps are local and excluded from source control. No account credentials or game payloads are logged by the bridge. The official client still connects to ExitLag's services normally. Review and redact diagnostics before submitting a compatibility report.

## Build and validation

From the repository root, with the matching Zig toolchain available:

```sh
python3 installers/build_runtime.py payloads --output installers/payloads
bash macos/app/build.sh
```

The app build creates a signed-local app and installer in `macos/app/dist`. It does not notarize a public release. Generated binaries, package staging and runtime state are ignored by Git.

```sh
cd macos
python3 -m unittest -v test_bridge.py test_pf_plan.py test_session_control.py test_wine_socket.py test_recover.py test_auto_launcher.py test_client_app.py test_window_driver.py test_client_compat.py test_doctor.py test_forever_tcp.py test_vm_tunnel.py
```

The local checks cover real loopback data transfer, the shim protocol, source-tuple preservation, authentication, private configuration checks, both game identities, companion restart handling, fallback, PF scope, recovery, the generated client app, and atomic window-driver upgrades. They do not replace live game testing.

`python3 -m unittest -v test_client_app.py` checks the generated app's identity,
private configuration, preservation of unrelated apps, and refusal of links that
could overwrite unrelated files. These checks do not replace a live dashboard
minimize/restore test on macOS.

The native rendering regression check uses hidden AppKit windows and the actual
patched Wine drawing methods. It checks a padded backing buffer, full-size
restore, input transparency, and removal of the temporary image:

```sh
python3 test_native_window_snapshot.py \
  --wine-source ../build/installer/wine-source/wine-wine-11.17
python3 test_native_dock_icon.py \
  --wine-source ../build/installer/wine-source/wine-wine-11.17
```

It requires macOS, Xcode command-line tools, and the unmodified pinned Wine
source already downloaded by the payload build. It does not use an ExitLag
account, run Wine, or capture the desktop.
The Dock check invokes the actual view drawing callback and checks visible
pixels as well as transparent padding, so an empty tile cannot pass. It also
checks that Wine applications without the ExitLag icon setting keep their Dock
behavior.

The command-line foreground launchers remain available for diagnostics; do not run them concurrently with the installed app. See the repository's Linux README for Linux installation and testing.

Licensing and the outstanding interface review are documented in `../THIRD_PARTY.md`. Wine-derived patches retain their LGPL notices. The official ExitLag installer and full Wine runtime are obtained separately.
