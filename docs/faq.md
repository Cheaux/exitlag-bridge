# ExitLag on Linux and Mac: setup FAQ

ExitLag Bridge is an unofficial, experimental open-source compatibility project.
It uses the official ExitLag Windows client under Wine and a native routing
backend. [Download installers](https://github.com/Cheaux/exitlag-bridge/releases)
or read the [full installation guide](../installers/README.md).

## Does ExitLag work on Linux?

Bridge 0.4.1 passed startup and isolated TCP/UDP checks with ExitLag 5.25.0
in Arch Linux and Ubuntu VMs. An earlier Arch Linux game session carried
two simultaneous TCP connections through the Wine socket adapter.
See the [Linux guide](linux.md) and [test results](compatibility.md).

## Why is there only one ExitLag shortcut on Linux?

**ExitLag** starts the bridge and the official Windows client together. After
first-time setup, the normal shortcut skips the installer. The system may
still ask you to authorize routing. Choose the game and apply its route in
ExitLag, then start the game or reconnect. Reopen **ExitLag** during a session
to check status, edit **Advanced mappings…** or **Quit ExitLag**.
See [launcher controls](linux.md#launcher-controls) for client repairs.

## Which version should I use for “Wrong DLL present”?

This error affected ExitLag 5.24.2 under Wine. The new compatibility files
target the official 5.25.0 x64 client. Use [Bridge 0.4.1](../installers/README.md)
and keep the existing Wine prefix when upgrading. If the error persists,
include your distribution, bridge version and exact ExitLag version in
[issue #1](https://github.com/Cheaux/exitlag-bridge/issues/1).

## Can I use ExitLag on a Mac?

The experimental Mac installer targets Apple Silicon and macOS 15+. Actual live
testing used Apple Silicon and macOS 27.2. WoW Classic Era world gameplay works.
In WoW Forever, the optional TCP setting produced two in-world relays with
ExitLag 5.25.0, including after a reconnect. UDP stays direct.
The Mac adapter supports selected WoW IPv4 TCP connections only.
No Intel Mac binary is provided. The Mac installers are unsigned and not notarized.

## Why is the Mac dashboard flashing white?

The updated launcher uses threaded Vulkan for the verified 5.25.0 dashboard.
Loading apps can pause at 80% for a while. If the window stays white or
route analysis stalls, finish any sign-in check and close WoW. With routing
inactive, choose **Restart unresponsive dashboard** in the bridge menu.
This restarts the private Wine session and keeps your settings.

If the menu option is unavailable, quit the bridge after closing the game and
reopen it from Applications.

## Why can Home and World latency differ on Mac?

Forever can use two different servers. ExitLag may display only one row
even when the bridge relays two TCP connections. A separate UDP connection
goes directly to the server regardless of the dashboard's UDP route count.

For Forever, [try TCP for the next launch](../macos/README.md#try-tcp-for-wow-forever)
with the game closed. Run `python3 macos/doctor.py --wow --watch --summary`
to see TCP relays and direct UDP connections. Compare Home and World in
the same zone after reconnecting. The watcher cannot tell which connection
supplies each reading.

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

The packaged app starts the bridge and native helper. Open **ExitLag** on Linux
or **ExitLag Bridge** on Mac. Configure your game if needed and apply its
routes in the official dashboard before starting a new game connection.
The installed Linux helper uses a graphical polkit prompt. The Mac package
installs an administrator helper during installation. Wine and the official
client run as the ordinary user.

## Can it route native Linux, Wine and Proton games?

Choose the game in ExitLag first. If ExitLag cannot recognize it, use
[advanced mappings](linux.md#advanced-mappings) to associate a native
executable or a dedicated Wine or Proton prefix with its Windows identity.
A prefix mapping covers every app in that prefix.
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
