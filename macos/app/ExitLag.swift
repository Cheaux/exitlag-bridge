import SwiftUI
import Darwin
import UniformTypeIdentifiers

struct Status: Decodable, Sendable {
    let stage: String
    let message: String
    let updated_at: Double
    let games: [String]?
    let routing: Bool?
    let relay_active: Int?
    let extra_tcp_servers: Int?
    let bytes_received: Int?
    let client_pid: Int32?
    let restart_agent_pid: Int32?
}

func readStatus() -> Status? {
    let url = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Library/Application Support/ExitLag Mac Bridge/launcher-status.json")
    let fd = Darwin.open(url.path, O_RDONLY | O_NOFOLLOW | O_NONBLOCK)
    guard fd >= 0 else { return nil }
    defer { Darwin.close(fd) }
    var info = stat()
    guard fstat(fd, &info) == 0, info.st_uid == getuid(), info.st_nlink == 1,
          info.st_mode & S_IFMT == S_IFREG, info.st_mode & 0o077 == 0, info.st_size <= 16384,
          flock(fd, LOCK_SH | LOCK_NB) == 0 else { return nil }
    defer { flock(fd, LOCK_UN) }
    var data = [UInt8](repeating: 0, count: Int(info.st_size))
    let count = data.withUnsafeMutableBytes { Darwin.pread(fd, $0.baseAddress, $0.count, 0) }
    guard count == data.count, let value = try? JSONDecoder().decode(Status.self, from: Data(data)),
          abs(Date().timeIntervalSince1970 - value.updated_at) < 4 else { return nil }
    return value
}

@MainActor final class Launcher: ObservableObject {
    @Published var status: Status?
    @Published var error: String?
    @Published var needsSetup = false
    @Published var settingUp = false
    @Published var preparingTCP = false
    @Published var tcpMessage: String?
    @Published var setupMessage = "Download the Windows installer from ExitLag, then choose the .exe below."
    private var agent: Process?
    private var setup: Process?
    private let folder = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Library/Application Support/ExitLag Mac Bridge")
    private let python = "/Library/PrivilegedHelperTools/local.cheaux.ExitLagRouting/python/bin/python3"
    private var clientInstalled: Bool {
        let manifest = folder.appendingPathComponent("setup-manifest.json")
        if FileManager.default.fileExists(atPath: manifest.path) {
            guard let data = try? Data(contentsOf: manifest),
                  let value = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any],
                  value["complete"] as? Bool == true else { return false }
        }
        return ["ExitLag", "Program Files/ExitLag", "Program Files (x86)/ExitLag"].contains {
            FileManager.default.fileExists(atPath: folder.appendingPathComponent("prefix/drive_c/\($0)/ExitLag.exe").path)
        } && FileManager.default.fileExists(atPath: folder.appendingPathComponent("runtime/bin/wine").path)
    }
    init() {
        Session.launcher = self
        needsSetup = !clientInstalled
        if !needsSetup { start() }
        Task {
            while !Task.isCancelled {
                if settingUp {
                    let path = folder.appendingPathComponent("setup-status.json")
                    if let bytes = try? Data(contentsOf: path),
                       let progress = try? JSONDecoder().decode(Status.self, from: bytes) {
                        setupMessage = progress.message
                    }
                    if let setup, !setup.isRunning {
                        settingUp = false
                        if setup.terminationStatus == 0 && clientInstalled {
                            needsSetup = false
                            start()
                        } else { error = "Setup did not finish. Review the message and choose the installer again to retry." }
                    }
                }
                status = await Task.detached { readStatus() }.value
                if status?.games?.contains("Forever") == true { tcpMessage = nil }
                if let agent, !agent.isRunning {
                    if agent.terminationStatus == 0 { NSApp.terminate(nil) }
                    else { error = "The bridge could not finish starting. Open it again to retry." }
                }
                try? await Task.sleep(for: .seconds(1))
            }
        }
    }
    func start() {
        guard agent?.isRunning != true else { return }
        guard let entry = Bundle.main.url(forResource: "entry", withExtension: "py", subdirectory: "bridge") else {
            error = "The launcher files are missing. Reinstall ExitLag Mac Setup."; return
        }
        let folder = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Library/Application Support/ExitLag Mac Bridge")
        do {
            try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
            let path = folder.appendingPathComponent("launcher-agent.log")
            let fd = Darwin.open(path.path, O_WRONLY | O_APPEND | O_CREAT | O_NOFOLLOW, 0o600)
            guard fd >= 0 else { throw CocoaError(.fileWriteNoPermission) }
            let log = FileHandle(fileDescriptor: fd, closeOnDealloc: true)
            let child = Process()
            child.executableURL = URL(fileURLWithPath: python)
            child.arguments = ["-I", entry.path, "--parent", String(getpid())]
            child.currentDirectoryURL = URL(fileURLWithPath: "/")
            child.standardInput = FileHandle.nullDevice
            child.standardOutput = log
            child.standardError = log
            try child.run()
            agent = child
            error = nil
        } catch { self.error = "ExitLag could not start: \(error.localizedDescription)" }
    }
    func chooseInstaller() {
        guard !settingUp else { return }
        if !FileManager.default.fileExists(atPath: python) {
            error = "Install ExitLag Mac Setup.pkg first to add the routing helper."; return
        }
        let panel = NSOpenPanel()
        panel.title = "Choose the official ExitLag Windows installer"
        panel.canChooseDirectories = false
        panel.allowsMultipleSelection = false
        if let exe = UTType(filenameExtension: "exe") { panel.allowedContentTypes = [exe] }
        guard panel.runModal() == .OK, let selected = panel.url,
              let entry = Bundle.main.url(forResource: "entry", withExtension: "py", subdirectory: "bridge") else { return }
        let process = Process()
        process.executableURL = URL(fileURLWithPath: python)
        process.arguments = ["-I", entry.path, "--setup", "--installer", selected.path]
        process.currentDirectoryURL = URL(fileURLWithPath: "/")
        process.standardInput = FileHandle.nullDevice
        process.standardOutput = FileHandle.nullDevice
        process.standardError = FileHandle.nullDevice
        do {
            try process.run()
            setup = process
            settingUp = true
            setupMessage = "Preparing setup…"
            error = nil
        } catch { self.error = "Setup could not start: \(error.localizedDescription)" }
    }
    func showDashboard() {
        guard !needsSetup else { return }
        guard let pid = status?.client_pid,
              NSRunningApplication(processIdentifier: pid)?.bundleIdentifier == "local.cheaux.ExitLagClient" else {
            start(); return
        }
        let application = folder.appendingPathComponent("ExitLag.app")
        let configuration = NSWorkspace.OpenConfiguration()
        configuration.activates = true
        configuration.createsNewApplicationInstance = false
        NSWorkspace.shared.openApplication(at: application, configuration: configuration) { _, failure in
            if failure != nil {
                Task { @MainActor in self.error = "The ExitLag dashboard could not be opened." }
            }
        }
    }
    var foreverRunning: Bool { status?.games?.contains("Forever") == true }
    func prepareForever(undo: Bool) {
        guard !preparingTCP, !foreverRunning,
              let command = Bundle.main.url(forResource: "forever_tcp", withExtension: "py",
                                             subdirectory: "bridge") else { return }
        preparingTCP = true
        tcpMessage = nil
        let interpreter = python
        Task {
            let result = await Task.detached {
                let tool = Process()
                let output = Pipe()
                tool.executableURL = URL(fileURLWithPath: interpreter)
                tool.arguments = ["-I", "-B", command.path] + (undo ? ["--undo"] : [])
                tool.standardInput = FileHandle.nullDevice
                tool.standardOutput = output
                tool.standardError = FileHandle.nullDevice
                do {
                    try tool.run()
                    tool.waitUntilExit()
                    if tool.terminationStatus == 0 {
                        let bytes = output.fileHandleForReading.readDataToEndOfFile()
                        let text = String(decoding: bytes, as: UTF8.self).trimmingCharacters(in: .whitespacesAndNewlines)
                        if !text.isEmpty { return text }
                    }
                } catch {}
                return "Could not verify the WoW Forever installation, settings or backup."
            }.value
            preparingTCP = false
            tcpMessage = result
        }
    }
    var canRestartDashboard: Bool {
        guard let agent, agent.isRunning, let status else { return false }
        return status.restart_agent_pid == agent.processIdentifier &&
            status.stage == "waiting_client" && status.routing == false &&
            status.games?.isEmpty == true && (status.relay_active ?? -1) == 0 &&
            abs(Date().timeIntervalSince1970 - status.updated_at) < 3
    }
    func restartDashboard() {
        guard canRestartDashboard, let agent else { return }
        if Darwin.kill(agent.processIdentifier, SIGUSR1) == 0 { status = nil }
    }
    func stop() {
        if agent?.isRunning == true { agent?.terminate() }
        if setup?.isRunning == true { setup?.terminate() }
    }
    var message: String {
        if let error { return error }
        if needsSetup { return settingUp ? "Setting up ExitLag…" : "Set up ExitLag" }
        guard let status else { return "Starting the ExitLag client…" }
        if status.stage == "companion_pending" || status.stage == "direct" { return status.message }
        if (status.relay_active ?? 0) > 0 {
            return (status.bytes_received ?? 0) > 0
                ? "Routing WoW TCP traffic through ExitLag" : "Waiting for the game server to respond"
        }
        switch status.stage {
        case "ready": return status.games?.isEmpty == false ? status.message : "Ready for a supported game"
        case "waiting_client": return "Connecting to the ExitLag client…"
        default: return status.message
        }
    }
    var ready: Bool {
        status?.stage == "ready" && status?.routing == true && error == nil &&
            ((status?.relay_active ?? 0) == 0 || (status?.bytes_received ?? 0) > 0)
    }
}

@MainActor enum Session { static weak var launcher: Launcher? }
@MainActor final class AppDelegate: NSObject, NSApplicationDelegate {
    func applicationWillTerminate(_ notification: Notification) {
        Session.launcher?.stop()
    }
    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        Session.launcher?.showDashboard()
        return false
    }
}

@main struct ExitLagMacApp: App {
    @NSApplicationDelegateAdaptor(AppDelegate.self) private var delegate
    @StateObject private var launcher: Launcher
    init() {
        // A menu-bar app may launch without constructing any window content.
        // Create the controller eagerly so the backend always starts.
        let controller = Launcher()
        _launcher = StateObject(wrappedValue: controller)
    }
    var body: some Scene {
        Window("ExitLag Bridge", id: "main") {
            VStack(alignment: .leading, spacing: 18) {
                HStack(spacing: 12) {
                    Image(nsImage: launcherIcon())
                        .resizable().frame(width: 45, height: 45)
                    VStack(alignment: .leading, spacing: 4) {
                        Text("ExitLag Bridge").font(.title.bold())
                        Text("Unofficial macOS launcher").foregroundStyle(.secondary)
                    }
                }
                Label(launcher.message, systemImage: launcher.ready ? "checkmark.circle.fill" : "clock")
                    .foregroundStyle(launcher.ready ? Color.green : Color.secondary)
                    .fixedSize(horizontal: false, vertical: true)
                Divider()
                if launcher.needsSetup {
                    Text(launcher.setupMessage).fixedSize(horizontal: false, vertical: true)
                    Text("Complete the official wizard, review its terms yourself, and leave Launch ExitLag unchecked. Sign in directly in ExitLag afterward.")
                        .font(.callout).foregroundStyle(.secondary)
                    Text("If the wizard warns that its Windows NDIS driver could not install, click OK to continue. The bridge supplies native routing instead.")
                        .font(.callout).foregroundStyle(.secondary)
                    HStack {
                        Button("Download from ExitLag") { NSWorkspace.shared.open(URL(string: "https://www.exitlag.com/download")!) }
                        Button("Choose installer…") { launcher.chooseInstaller() }.disabled(launcher.settingUp)
                    }
                    if launcher.settingUp { ProgressView().controlSize(.small) }
                } else {
                Text("Choose your game and apply its routes in the ExitLag dashboard, then launch the game.")
                    .fixedSize(horizontal: false, vertical: true)
                Text("WoW Classic Era and Forever · IPv4 TCP only. UDP and IPv6 connections stay outside the bridge.")
                    .font(.callout).foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
                if let active = launcher.status?.relay_active, active > 0 {
                    Text("\(active) active TCP connection\(active == 1 ? "" : "s") · \((launcher.status?.bytes_received ?? 0) / 1024) KB received")
                        .font(.callout).monospacedDigit()
                }
                if let extra = launcher.status?.extra_tcp_servers, (1...16).contains(extra) {
                    Text("\(extra) additional TCP server\(extra == 1 ? "" : "s") learned. Reconnect to the same server to try the new route.")
                        .font(.callout).fixedSize(horizontal: false, vertical: true)
                }
                Divider()
                VStack(alignment: .leading, spacing: 8) {
                    Text("WoW Forever").font(.headline)
                    Text(launcher.foreverRunning
                         ? "Close WoW Forever to request TCP for the next launch."
                         : "Request TCP so the bridge can route both game connections. This backs up Config.wtf and adds useTCP once.")
                        .font(.callout).fixedSize(horizontal: false, vertical: true)
                    HStack {
                        Button("Use TCP for next launch") { launcher.prepareForever(undo: false) }
                        Button("Undo") { launcher.prepareForever(undo: true) }
                        if launcher.preparingTCP { ProgressView().controlSize(.small) }
                    }.disabled(launcher.preparingTCP || launcher.foreverRunning)
                    if let message = launcher.tcpMessage {
                        Text(message).font(.callout).fixedSize(horizontal: false, vertical: true)
                    }
                }
                HStack {
                    Text("Closing this window keeps the bridge running.").font(.caption).foregroundStyle(.secondary)
                    Spacer()
                    if launcher.error != nil { Button("Retry") { launcher.start() } }
                }
                }
            }.padding(26).frame(width: 450)
        }.windowResizability(.contentSize)
            .defaultLaunchBehavior(launcher.needsSetup ? .presented : .suppressed).restorationBehavior(.disabled)
        MenuBarExtra {
            ExitLagMenu(launcher: launcher)
        } label: { Image(systemName: "arrow.triangle.branch") }
    }
}

struct ExitLagMenu: View {
    @ObservedObject var launcher: Launcher
    @Environment(\.openWindow) var openWindow
    var body: some View {
        Text(launcher.message)
        Button("Show ExitLag dashboard") { launcher.showDashboard() }.disabled(launcher.needsSetup)
        if launcher.canRestartDashboard {
            Button("Restart unresponsive dashboard") { launcher.restartDashboard() }
        }
        Button("Show routing status") { openWindow(id: "main"); NSApp.activate() }
        Divider()
        Button("Quit ExitLag Bridge") { NSApp.terminate(nil) }.keyboardShortcut("q")
    }
}

func launcherIcon() -> NSImage {
    if let url = Bundle.main.url(forResource: "BridgeIcon", withExtension: "icns"),
       let image = NSImage(contentsOf: url) { return image }
    return NSImage(systemSymbolName: "arrow.triangle.branch", accessibilityDescription: "ExitLag Bridge") ?? NSImage()
}
