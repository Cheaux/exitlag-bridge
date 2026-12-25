# Compatibility and evidence

An ExitLag dashboard entry does not prove traffic is being relayed. Keep user
reports, automated tests and observed game connections distinct.

## ExitLag 5.25.0 source build

The 0.4.1 source build checks the official x64 executable against SHA-256
`fae78b8b0cefce21843442ef5855ef40ddafd00d0b6a2f586ec7009703f5f217`.
It selects matching compatibility components for Wine 11.17 and leaves the
official executable unchanged. The [Linux v0.4.1-alpha.4 release](https://github.com/Cheaux/exitlag-bridge/releases/tag/v0.4.1-alpha.4)
includes these files and one **ExitLag** launcher. Game selection and
route settings live in the official dashboard. The bridge automatically
recognizes eligible Wine sockets without asking for a game path.
[Release checks and hashes](releases/v0.4.1-alpha.4-validation.json)

An Arch Linux test on December 24, 2026 used the 0.4.1 helper with the
[Wine socket adapter for WoW Forever](linux.md#wow-forever-on-linux) from this checkout.
The standard routing path repeatedly disconnected shortly after login.
Direct connections stayed up. With the adapter, two consecutive connections
to character selection completed through ExitLag, including a reconnect.
The player then confirmed stable in-world play while two simultaneous TCP
connections carried data in both directions. The game socket byte counts
matched the companion sockets connected to the official client.

The test used separate Wine prefixes and the one-launch TCP preference.
The new launcher leaves game preferences alone. Automatic discovery has
passed local tests and still needs a live gameplay check. UDP, IPv6, other
games and any latency benefit remain unverified for that setup.
The table below covers VM tests.

| QEMU guest | Bridge package | Client startup | Isolated transport checks |
|---|---|---|---|
| Ubuntu 26.10, kernel 7.3 | 0.4.1 Debian package | Passed | TCP, reused TCP connections, UDP observation and test steering passed |
| Ubuntu 26.04.1 LTS, kernel 7.0 | Same Debian package | Passed | Same checks passed |
| Arch Linux, kernel 7.3.8 | 0.4.1 portable archive | Passed | Same checks passed |
| Ubuntu 24.04.5, kernel 6.8 | Earlier Debian build | Passed | Same checks passed |
| Ubuntu 22.04.5, kernel 5.15 | Earlier Debian build | Passed with Mesa software rendering | Same checks passed |

The current packages use the same x86_64 helper built on Ubuntu 22.04.
Using an older glibc for compilation lets newer systems run the same binary.
Ubuntu 26.10 could not install the original package because its repositories
lacked `policykit-1`. Declaring `pkexec | policykit-1` fixed the installation.

Each VM ran its own kernel. The tests used separate Wine prefixes and stock
client files from the official installer. On Ubuntu 24.04, the updated
components resolved the DLL import error seen with the original configuration.

Closing a launcher during startup used to leave an nftables table behind if
the kernel committed it just before the shell recorded ownership. The Linux
runner now defers shutdown until it knows whether the transaction succeeded.
The [interruption test](../tests/test-runner-interrupt.py) passed against the
installed packages on Ubuntu 26.10, 26.04 LTS and Arch. It also checked that
a pre-existing table survived a refused start.

A separate test opened two simultaneous TCP streams from macOS through
private SSH forwards into Ubuntu 26.10, 26.04 LTS and Arch. The Mac required
the selected PID and executable. A second process using that executable was
rejected on both ports.
The installed Linux helper used synthetic callbacks in a network namespace
with no external interface. All 540 echoes per VM returned intact over three
connection cycles. This checks the path to the guest and back. It yields no
measurement of live ExitLag or WoW latency.

While both streams were active, an optional lab test passed 140 datagrams per
VM over a separate SSH channel. The Linux helper handled the callbacks against
a synthetic peer on UDP port 29503. A second sender was refused. The channel
preserves packet boundaries, but a delayed SSH write can delay later packets.
This experiment is separate from the normal TCP-only launcher.

## Game results by client version

Client versions are a separate compatibility boundary. The
[5.24.0 review](exitlag-updates.md#client-5240-review--2026-11-02) records static
import checks and fresh-prefix configuration on macOS. A separate
[Linux test](exitlag-updates.md#linux-client-sign-in-and-startup--2026-11-27)
verified 5.24.0 sign-in with WebView2. The game results below cover the versions
recorded in their respective tests.

ExitLag 5.24.2 showed “Wrong DLL present” under Wine on Linux and macOS.
[Issue #1](https://github.com/Cheaux/exitlag-bridge/issues/1) tracks that startup error.

| Game | Platform | Recorded result | Tested scope |
|---|---|---|---|
| World of Warcraft Classic Era | **Arch Linux, x86_64** | Working — maintainer verified | Real gameplay on Arch Linux with the original bridge. |
| World of Warcraft Classic Era | macOS / Apple Silicon | Working | Stable gameplay and bidirectional world-server traffic through ExitLag. |
| World of Warcraft Forever | Linux and macOS (Apple Silicon) | Working on earlier versions | The maintainer played on both platforms before ExitLag 5.24.2. |
| World of Warcraft Forever | Arch Linux, ExitLag 5.25.0 | In-world TCP verified | Two simultaneous TCP relays in the earlier test with a one-launch TCP preference. |
| World of Warcraft Forever | macOS (Apple Silicon), ExitLag 5.25.0 | Partial | One session used relayed TCP and direct UDP. A [one-launch TCP test](../macos/README.md#try-tcp-for-wow-forever) showed two bidirectional TCP relays in the world before and after a reconnect. |
| Minecraft Java Edition | Native Linux | Unstable | Traffic was relayed, but sessions disconnected; not considered working gameplay. |
| Dota 2 | Native Linux | Detection only | Game/UDP traffic recognized; relay steering was not established. |
| Tibia | Native Linux | Detection only | In-world flows recognized; no redirect was supplied in the recorded test. |
| PEAK | Arch Linux / Proton Experimental | Community report — relay unverified | AlexYT18 reported detection, UDP callbacks and lobby creation in his modified fork on November 5, 2026. The observed game-server flow passed through unchanged. [Report](https://github.com/AlexYT18/ExitLag-bridge/pull/1#issuecomment-6654023267). |
| Other games | Linux / macOS | Untested | Community reports and pull requests are welcome. |

**The original Arch Linux bridge was tested in live gameplay before ExitLag 5.24.2.** The
[Arch setup guide](arch-linux.md) uses the shared Linux portable installer.
Automated packaging checks are separate from gameplay: Ubuntu 22.04 and 24.04
cover clean Wine/WMI setup, installed first-run UI, ownership checks, UID-scoped
routing startup, removed/expired leases, parent-exit cleanup and account-preserving
removal. CI uses no official client or account.

For [v0.4.1-alpha.4](https://github.com/Cheaux/exitlag-bridge/actions/runs/51845480666), each Ubuntu runner checked both packages for one desktop entry and
tested the setup and configured windows under Xvfb. These tests simulated
polkit and the official client, verified dashboard startup with an empty game
list and checked upgrades with stale game preferences. Local socket tests
covered direct and redirected connections, including a second game using
the same server. The published installers come from the Ubuntu 22.04
runner. The live gameplay evidence above is from the earlier adapter test.

The earlier v0.4.0-alpha.2 portable archive passed checks on both Ubuntu
versions and in Arch userspace in a disposable Docker container. The Arch
container uses an Ubuntu CI host kernel; it is not a native Arch kernel or live
gameplay test. [Portable installer checks](https://github.com/Cheaux/exitlag-bridge/actions/runs/41244802664).

Minecraft, Dota 2 and Tibia results come from earlier native Linux experiments.
Their source reports establish the scope above, not current-version support.
The Minecraft tests carried real relay traffic and then disconnected; detection
or byte counters alone must not be relabelled as working gameplay.

## Community report — PEAK on AlexYT18’s fork

On November 5, 2026, AlexYT18 reported a local test on Arch Linux x86_64,
kernel 6.18.60-1-lts, Steam / Proton Experimental and ExitLag 5.24.0. The test
used his modified fork, build `0.4.0+arch.1` at
`f1a957cbff08d1e60969dd8425e57318c8c2088c`, with experimental UDP enabled.

He reported detection of PEAK (Steam AppID `3527290`), real UDP callbacks,
main-menu access and network-lobby creation. His inspected log showed an applied
`nf_udpPostSend` for one UDP flow. The game-server flow on UDP/5055 passed through
unchanged in both directions. Bidirectional gameplay through ExitLag’s relay,
co-op play, long-session stability and reconnect remain unverified. This report
applies to Alex’s fork and has not been reproduced with this project’s release.
[Read Alex’s original report](https://github.com/AlexYT18/ExitLag-bridge/pull/1#issuecomment-6654023267).

## Platform scope and further testing

Mac live-game testing used Apple Silicon, macOS 27.2 and Wine 11.17 Staging.
The current Mac adapter recognizes Classic Era and Forever at the standard WoW
installation paths and supports IPv4 TCP only. Linux uses exact executable or
Wine-prefix mappings; UDP/IPv6 experiments do not imply support for every game.

Further tests include reboot and sleep recovery, additional Macs, longer
game sessions and direct versus relayed latency in the same zone.

Use the game-compatibility issue template for new reports. Include the exact game
build, OS/architecture, client/Wine versions, tested stage, observed relay traffic
and cleanup behavior. Remove personal information before attaching diagnostics.
