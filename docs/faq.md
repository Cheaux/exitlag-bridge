# ExitLag on Linux and Mac: setup FAQ

ExitLag Bridge is an unofficial, experimental open-source compatibility project.
It uses the official ExitLag Windows client under Wine and a native routing
backend. [Download installers](https://github.com/Cheaux/exitlag-bridge/releases)
or read the [full installation guide](../installers/README.md).

## Does ExitLag work on Linux?

Bridge 0.4.1 started ExitLag 5.25.0 in Arch Linux and Ubuntu VMs. Live game
routing still needs testing with this version on a Linux PC. Earlier versions
supported WoW Classic Era on Arch and WoW Forever on Linux.
See the [Linux guide](linux.md) and [test results](compatibility.md).

## Which version should I use for “Wrong DLL present”?

This error affected ExitLag 5.24.2 under Wine. The new compatibility files
target the official 5.25.0 x64 client. Use [Bridge 0.4.1](../installers/README.md)
and keep the existing Wine prefix when upgrading. If the error persists,
include your distribution, bridge version and exact ExitLag version in
[issue #1](https://github.com/Cheaux/exitlag-bridge/issues/1).

## Can I use ExitLag on a Mac?

The experimental Mac installer targets Apple Silicon and macOS 15+. Actual live
testing used Apple Silicon and macOS 27.2. WoW Classic Era world gameplay works.
In WoW Forever, ExitLag 5.25.0 kept an IPv4 TCP relay active after entering
the world. The game also opened a separate UDP connection outside the bridge.
The Mac adapter supports selected WoW IPv4 TCP connections only.
No Intel Mac binary is provided. The Mac installers are unsigned and not notarized.

## Why is the Mac dashboard flashing white?

The dashboard can stop drawing while its Wine process is still running.
The launcher's crash recovery waits for a crash report and a process exit,
so it may leave that window open. In one 5.25.0 session a clean restart
restored the window with the same graphics settings. The trigger
remains unknown.

If the app stays blank, check **Show routing status** in the bridge menu.
When no game is connected, choose
**Quit ExitLag Bridge** from the menu bar, wait for the bridge and the
dashboard to close, then reopen **ExitLag Bridge**. Wait for the dashboard
and apply your game route before reconnecting. Keep the Wine folder and
your saved settings in place.

## Why can Home and World latency differ on Mac?

Check the protocol and number of active connections in ExitLag. One TCP
entry reports latency for that connection. In a Forever session with a
separate UDP stream, Home tracked the relayed TCP latency closely while
World was slower. The UDP route count in the dashboard sets a preference
for UDP traffic that reaches the client. It cannot enable UDP interception
in the Mac helper. Enabling IPv6 in WoW also requires an IPv6 internet route
to reach a server over IPv6.

Run `python3 macos/doctor.py --wow` in the repository while in the world.
It counts established TCP/3724 sockets, matching local proxy connections
and connected IPv4 UDP sockets. It cannot identify which socket supplies a
latency reading. The current source build remembers extra WoW TCP servers
for reconnects. It cannot migrate a connection that is already open.
Compare Home and World after reconnecting and after changing zones.

## Is ExitLag Bridge free? Do I still need an ExitLag subscription?

The bridge's own code is free and open source under GPL-3.0-only. You still need
the official ExitLag client and your own valid account and active subscription
or trial. The bridge does not supply accounts or bypass service access checks.
Third-party components retain their existing licenses.

## Where do I get the Windows installer?

Download it yourself from [ExitLag's official page](https://www.exitlag.com/download).
First-run setup offers **Download from ExitLag** to open that page and
**Choose installer…** to open a file picker for the local `.exe`. Complete
the vendor wizard, review its terms, keep `C:\ExitLag`, and uncheck **Launch
ExitLag** at the end. Sign in directly in the official dashboard afterward.
The bridge does not bundle, mirror or automatically download the proprietary client.

## Why does the ExitLag login challenge stay on “Loading” on Linux?

The challenge needs Microsoft WebView2. Follow the
[Linux WebView2 setup](wine-setup.md#exitlag-login-challenge-stuck-on-loading-on-linux)
to install Microsoft's runtime and point ExitLag to it in your Wine prefix.

## What does the NDIS driver error 0x80004001 mean?

The Windows vendor wizard can report that it could not install the NDIS driver.
For this specific `0x80004001` warning, choose **OK** to continue: native bridge
routing replaces the Windows filtering driver. Other installer failures are
not ignored. Leave ExitLag's redirection method set to **Automatic**; its Windows
NDIS driver is not available on these platforms.

## Do I need to run a routing script in Terminal?

The packaged app starts the bridge and native helper. Open **ExitLag Bridge**,
configure your game if needed, and apply its routes in the official ExitLag
dashboard before making new game connections. The installed Linux helper uses a
graphical polkit prompt. The Mac package installs an administrator helper during
installation. Wine and the official client's account login run as the ordinary user.
The shell commands elsewhere in the repository are for developer setups.

## Can it route native Linux, Wine and Proton games?

Linux supports mappings from a real native executable or a Wine/Proton prefix to
the Windows game identity recognized by ExitLag. Use **Configure games** in the
app. Mapping a prefix covers that entire prefix, so use separate game prefixes.
Detection in the dashboard alone does not prove working relay traffic. Consult
the [tested-games table](compatibility.md) before assuming support.

## Does the bridge connect to ExitLag's relays?

The complete setup does. Our native backend attributes and intercepts recognized
game connections, asks the official client's routing callback for a destination,
and steers traffic into its local proxy. The official client under Wine handles
authentication, route selection and transport through ExitLag's relays. The bridge
does not independently implement the remote route API or relay protocol.

## Is the commercial NetFilter SDK bundled?

No commercial SDK implementation or vendor filtering driver is bundled. The
project supplies its own `nfapi.dll` compatibility implementation and a
presence-only driver stub. Linux nftables/NFQUEUE is separate from the commercial
SDK. The original authoring record for some interface declarations is incomplete;
[THIRD_PARTY.md](../THIRD_PARTY.md) records that provenance limitation.

## Will it lower my ping?

Lower latency is not guaranteed. Geography, the selected relay route, the game
server and the local network affect the result. Compare the same game's latency
measurements on the same server under similar conditions. A lower number in a
different app or at another time is not a controlled comparison.

## How do I uninstall it or report another game?

Quit the bridge first. Use the Mac uninstall package, your Linux package manager,
or the portable archive's uninstall script. Account data is preserved by default;
see the [removal guide](../installers/README.md).

Use the [game compatibility report](https://github.com/Cheaux/exitlag-bridge/issues/new?template=game-compatibility.yml)
for new tests, or submit a pull request. State the game/build, OS/architecture,
launch method and exactly what worked: detection, login, character selection,
gameplay or bidirectional relay traffic. Remove personal details from diagnostics
and do not upload accounts, tokens or Wine prefixes.
