import SwiftUI
import AppKit
import MidstoryKit

enum Phase: Equatable {
    case starting
    /// First launch with no remembered home: the person picks an existing home or makes a new one. `note` says why, if a
    /// remembered folder is gone.
    case chooseHome(note: String?)
    /// The app runs from a translocated or temporary place; it installs nothing until it is moved.
    case blocked(String)
    case failed(String)
    /// First run: the setup page is showing (the app's child serves it).
    case settingUp
    /// A home exists but nothing answers on the Lookout's port: the services aren't installed (or aren't running).
    case needsServices
    case ready
}

/// The Devices window's list.
enum DevicesState: Equatable {
    case loading
    case rows([DeviceRow])
    case failed(String)
}

/// What the QR view shows.
enum QRState: Equatable {
    case idle
    case working
    case code(png: Data, expires: Date)
    /// A phone paired while the view was open: its name shows for a moment, then the view closes.
    case paired(name: String)
    /// The Lookout has no Tailscale name, so there is nothing a phone could reach.
    case needsTailscale
    case expired
    case failed(String)
}

@MainActor
final class AppModel: ObservableObject {
    @Published var phase: Phase = .starting
    @Published var waiting = 0
    @Published var statusLine = "Starting…"
    @Published var servicesNote: String?
    @Published var qr: QRState = .idle
    @Published var claudeFound: Bool?
    @Published var gitFound: Bool?
    @Published var busy = false
    @Published var devices: DevicesState = .loading
    /// A one-line problem or result for the Devices window (for example "that device was forgotten").
    @Published var devicesNote: String?
    /// Set when the QR view should close by itself (a phone paired).
    @Published var closeQR = false

    let web = WebController()
    private let keychain = KeychainTokenStore()
    private let defaults = UserDefaults.standard
    private var commands: RuntimeCommands?
    private var setupChild: SetupChild?
    private var setupOrigin: Origin?
    private var origin: Origin?
    private var api: APIClient?
    private var pollTask: Task<Void, Never>?
    private var qrTask: Task<Void, Never>?
    private var qrCode: String?
    private var lastBlocking = 0
    private var lastAlert = ""
    private var started = false
    private var lastPathFolders: [String] = []
    private var home: String?
    private var ownDeviceIds: Set<String> = []

    // MARK: where things are

    var runtimeRoot: String? {
        guard let r = Bundle.main.resourceURL?.appendingPathComponent("runtime").path,
              FileManager.default.isExecutableFile(atPath: r + "/bin/python3") else { return nil }
        return r
    }

    /// The home this app manages: `--home <folder>` on the command line (not remembered), else the one the person chose on first
    /// launch (remembered). There is no silent default. Never set system-wide.
    var homePath: String { home ?? "" }

    private var configExists: Bool { FileManager.default.fileExists(atPath: homePath + "/config.toml") }

    private var configuredPort: Int {
        let text = (try? String(contentsOfFile: homePath + "/config.toml", encoding: .utf8)) ?? ""
        return LookoutPort.read(fromConfig: text)
    }

    private var enginesFolder: String { NSHomeDirectory() + "/Library/Application Support/Midstory/engines/bin" }

    private var location: InstallLocation {
        InstallLocation.check(bundlePath: Bundle.main.bundlePath, extraTemporary: [NSTemporaryDirectory()])
    }

    // MARK: start

    func start() async {
        guard !started else { return }
        started = true
        guard let runtime = runtimeRoot else {
            phase = .failed("This copy of Midstory has no runtime inside it (Contents/Resources/runtime). Build it again with apps/apple/scripts/build-mac.sh.")
            statusLine = "No runtime"
            return
        }
        if await offerMove() { return }  // the copy is opening; this one is quitting
        if let explanation = location.explanation {
            phase = .blocked(explanation)
            statusLine = "Move Midstory to Applications"
            return
        }
        switch HomeChoice.start(arguments: CommandLine.arguments, remembered: defaults.string(forKey: "homePath"),
                                userHome: NSHomeDirectory(), folderExists: { FileManager.default.fileExists(atPath: $0) }) {
        case .use(let path, _):
            home = path
            await proceed(runtime: runtime)
        case .ask(let forgotten):
            phase = .chooseHome(note: forgotten.map { "The Midstory home you used before (\($0)) isn't there any more." })
            statusLine = "Choose a Midstory home"
        }
    }

    private func proceed(runtime: String) async {
        await resolvePath(runtime: runtime)
        Task { await Notifier.shared.requestPermission() }  // not awaited: the prompt can wait for an answer
        if configExists {
            await connect()
        } else {
            await beginSetup()
        }
    }

    // MARK: choosing the home (first launch)

    /// "Choose an existing Midstory home" (`existing`) or "Make a new home": a folder panel; the choice is checked, remembered, and
    /// the app carries on with it. `~/midstory-home` is only the name the panel suggests.
    func chooseHome(existing: Bool) async {
        guard let runtime = runtimeRoot else { return }
        let folder: String?
        if existing {
            let panel = NSOpenPanel()
            panel.message = "Choose your Midstory home: the folder that has config.toml in it."
            panel.prompt = "Use this home"
            panel.canChooseDirectories = true
            panel.canChooseFiles = false
            panel.allowsMultipleSelection = false
            panel.directoryURL = URL(fileURLWithPath: NSHomeDirectory())
            NSApp.activate(ignoringOtherApps: true)
            folder = panel.runModal() == .OK ? panel.url?.path : nil
        } else {
            let panel = NSSavePanel()
            panel.message = "Make a new Midstory home. Midstory keeps its settings and records in this folder, not your notes."
            panel.prompt = "Make this home"
            panel.nameFieldLabel = "Folder name:"
            panel.nameFieldStringValue = HomeChoice.suggestedName
            panel.canCreateDirectories = true
            panel.directoryURL = URL(fileURLWithPath: NSHomeDirectory())
            NSApp.activate(ignoringOtherApps: true)
            folder = panel.runModal() == .OK ? panel.url?.path : nil
        }
        guard let picked = folder else { return }
        let fm = FileManager.default
        let entries = (try? fm.contentsOfDirectory(atPath: picked)) ?? []
        let verdict = HomeChoice.assess(kind: existing ? .existing : .new, folder: picked, userHome: NSHomeDirectory(),
                                        bundlePath: Bundle.main.bundlePath,
                                        hasConfig: fm.fileExists(atPath: picked + "/config.toml"),
                                        isMissingOrEmpty: entries.isEmpty)
        switch verdict {
        case .refuse(let why):
            Dialogs.show("That folder can't be the Midstory home", why)
        case .useExisting(let path), .makeNew(let path):
            defaults.set(path, forKey: "homePath")
            home = path
            phase = .starting
            statusLine = "Starting…"
            await proceed(runtime: runtime)
        }
    }

    // MARK: moving to Applications

    /// Offers to copy the app into Applications when it runs from anywhere else. Returns true when the copy was started and this
    /// copy is about to quit. Nothing moves without a yes.
    private func offerMove() async -> Bool {
        let fm = FileManager.default
        let decision = MoveToApplications.decide(bundlePath: Bundle.main.bundlePath, userHome: NSHomeDirectory(),
                                                 systemApplicationsWritable: fm.isWritableFile(atPath: "/Applications"),
                                                 declinedForever: defaults.bool(forKey: "moveDeclined"),
                                                 exists: { fm.fileExists(atPath: $0) })
        guard case .offer(let destination, let replaces, let mustMove, let canRemove) = decision else { return false }
        let folder = (destination as NSString).deletingLastPathComponent
        let a = NSAlert()
        a.messageText = "Move Midstory to your Applications folder?"
        a.informativeText = (mustMove ? "Midstory is running from a temporary place, so it can't set up its background services from here. " : "")
            + "Midstory will copy itself to \(folder)" + (replaces ? ", replacing the copy that is there" : "")
            + (canRemove ? ", put this copy in the Trash," : ",") + " and open the new one."
        a.addButton(withTitle: "Move to Applications")
        a.addButton(withTitle: "Not now")
        if !mustMove { a.addButton(withTitle: "Don't ask again") }
        NSApp.activate(ignoringOtherApps: true)
        switch a.runModal() {
        case .alertFirstButtonReturn:
            return moveApp(to: destination, replacing: replaces, removeOriginal: canRemove)
        case .alertThirdButtonReturn:
            defaults.set(true, forKey: "moveDeclined")
            return false
        default:
            return false
        }
    }

    private func moveApp(to destination: String, replacing: Bool, removeOriginal: Bool) -> Bool {
        let fm = FileManager.default
        let source = Bundle.main.bundlePath
        do {
            try fm.createDirectory(atPath: (destination as NSString).deletingLastPathComponent, withIntermediateDirectories: true)
            if replacing { try fm.trashItem(at: URL(fileURLWithPath: destination), resultingItemURL: nil) }
            try fm.copyItem(atPath: source, toPath: destination)
        } catch {
            Dialogs.show("Midstory could not be moved", error.localizedDescription)
            return false
        }
        if removeOriginal { try? fm.trashItem(at: URL(fileURLWithPath: source), resultingItemURL: nil) }
        let config = NSWorkspace.OpenConfiguration()
        config.createsNewApplicationInstance = true
        // `--home` is passed on; nothing else is.
        let args = CommandLine.arguments
        if let i = args.firstIndex(of: "--home"), i + 1 < args.count { config.arguments = ["--home", args[i + 1]] }
        NSWorkspace.shared.openApplication(at: URL(fileURLWithPath: destination), configuration: config) { _, error in
            DispatchQueue.main.async {
                if let error = error { Dialogs.show("The moved Midstory did not open", error.localizedDescription) } else { NSApp.terminate(nil) }
            }
        }
        return true
    }

    private func resolvePath(runtime: String) async {
        let shell = ProcessInfo.processInfo.environment["SHELL"].flatMap { $0.hasPrefix("/") ? $0 : nil } ?? "/bin/zsh"
        let result = await LoginPath.resolve(shell: shell, runner: LoginShellRunner(), directories: FileManagerDirectoryChecker())
        var login: [String] = []
        if case .folders(let f) = result { login = f }
        if login.isEmpty { login = ["/usr/bin", "/bin", "/usr/sbin", "/sbin"] }
        let merged = LoginPath.merged(login: login, home: NSHomeDirectory(), enginesFolder: enginesFolder, directories: FileManagerDirectoryChecker())
        // `claude` may be on a PATH that only `.zshrc` sets, which a login shell misses: remember the path once it is found, and
        // use the remembered one when a later launch doesn't find it.
        var claude = merged.map { $0 + "/claude" }.first { FileManager.default.isExecutableFile(atPath: $0) }
        if let found = claude {
            defaults.set(found, forKey: "claudePath")
        } else if let saved = defaults.string(forKey: "claudePath"), saved.hasPrefix("/"), FileManager.default.isExecutableFile(atPath: saved) {
            claude = saved
        }
        let git = merged.map { $0 + "/git" }.first { FileManager.default.isExecutableFile(atPath: $0) }
        claudeFound = claude != nil
        gitFound = git != nil
        lastPathFolders = RuntimeCommands.pathFolders(login: merged, claudePath: claude)
        commands = RuntimeCommands(runtimeRoot: runtime, home: homePath, pathFolders: lastPathFolders, environment: ProcessInfo.processInfo.environment)
    }

    // MARK: first run

    private func beginSetup() async {
        guard let commands = commands else { return }
        statusLine = "Setting up"
        let child = SetupChild()
        setupChild = child
        guard let link = await child.start(commands.setupApp()), let url = link.url else {
            child.stop()
            setupChild = nil
            phase = .failed("Midstory could not start its setup page. Run “Check” from the menu, or try again.")
            return
        }
        let o = Origin.loopback(port: link.port)
        setupOrigin = o
        phase = .settingUp
        await web.show(url, origin: o, cookie: nil)
        pollTask?.cancel()
        pollTask = Task { [weak self] in await self?.waitForServices() }
    }

    /// While setting up, the app's child serves the pages. When the home exists and the service answers on its usual port, the
    /// app stops its child and points the window there.
    private func waitForServices() async {
        while !Task.isCancelled {
            try? await Task.sleep(nanoseconds: 2_000_000_000)
            // The services' own record must exist too: something else on the port (another Lookout) is not ours.
            guard configExists, FileManager.default.fileExists(atPath: homePath + "/state/service.json") else { continue }
            if await lookoutAnswers(on: .loopback(port: configuredPort)) {
                setupChild?.stop()
                setupChild = nil
                setupOrigin = nil
                await connect()
                return
            }
        }
    }

    // MARK: connect and pair

    /// A home exists. If the Lookout answers, pair (once) and show it; if not, offer to install the services.
    func connect() async {
        guard let commands = commands else { return }
        let target = Origin.loopback(port: configuredPort)
        guard await lookoutAnswers(on: target) else {
            phase = .needsServices
            statusLine = "Background services not installed"
            web.clear()
            return
        }
        do {
            try await pairAndShow(target, commands: commands)
        } catch {
            phase = .failed(error.localizedDescription)
            statusLine = "Could not connect"
        }
    }

    private func pairAndShow(_ target: Origin, commands: RuntimeCommands) async throws {
        guard let baseURL = target.url else { return }
        let base = baseURL.absoluteString
        let transport = URLSessionTransport()
        let vault = BrowserTokenVault(store: keychain)
        var appToken = try keychain.token(forAccount: base)
        var windowToken = try vault.load(base: base)

        // Tokens we hold may have been unpaired (`lookout forget`, or a new home on the same port). The Lookout's device list holds
        // each device's id, the first 8 characters of its token's hash, so both of ours can be checked against it. If the list
        // can't be read, nothing is thrown away.
        if appToken != nil || windowToken != nil, let known = await deviceIds(commands) {
            let appKnown = appToken.map { known.contains(Proof.deviceId(token: $0)) } ?? false
            let windowKnown = windowToken.map { known.contains(Proof.deviceId(token: $0.value)) } ?? false
            if !appKnown || !windowKnown {
                try keychain.deleteToken(forAccount: base)
                try vault.delete(base: base)
                appToken = nil
                windowToken = nil
            }
        }
        let client = try APIClient(base: baseURL, transport: transport)
        if appToken == nil {
            let paired = try await client.pair(code: try await mintCode(kind: "app", commands: commands), name: "Midstory Mac app",
                                               platform: "mac", appVersion: Self.version, kind: "app")
            try keychain.saveToken(paired.token, forAccount: base)
            appToken = paired.token
        }
        if windowToken == nil {
            let paired = try await client.pair(code: try await mintCode(kind: "browser", commands: commands), name: "Midstory window",
                                               platform: "mac", appVersion: Self.version, kind: "browser")
            let fresh = BrowserTokenVault.fresh(fromBrowserPairing: paired.token)
            try vault.save(fresh, base: base)
            windowToken = fresh
        }
        guard let appTokenValue = appToken, let window = windowToken else { return }
        ownDeviceIds = DeviceListing.ownIds(appToken: appTokenValue, windowToken: window.value)

        // Proof first: the server must show it holds the app's token before the window's cookie is handed to it. (`proof` answers
        // for app devices only, so the app token is the one checked.)
        let authed = try APIClient(base: baseURL, token: appTokenValue, transport: transport)
        try await authed.proveServer()
        api = authed
        origin = target

        let cookie = try BrowserCookie.make(window, for: target)
        await web.show(baseURL, origin: target, cookie: cookie)
        phase = .ready
        await refreshSummary(notify: false)
        startPolling()
        await checkServices(commands: commands)
    }

    private func mintCode(kind: String, commands: RuntimeCommands) async throws -> String {
        let r = await Runner.run(commands.pair(kind: kind, ttl: 120))
        guard r.status == 0 else { throw Failure(r.text.isEmpty ? "Midstory could not make a pairing code." : r.text) }
        return try CLIOutput.pairCode(r.stdout).code
    }

    private func lookoutAnswers(on o: Origin) async -> Bool {
        guard let url = o.url?.appendingPathComponent("api/v1/proof"),
              var c = URLComponents(url: url, resolvingAgainstBaseURL: false) else { return false }
        c.queryItems = [URLQueryItem(name: "c", value: Proof.makeChallenge()), URLQueryItem(name: "d", value: "00000000")]
        guard let full = c.url else { return false }
        let t = URLSessionTransport(timeout: 3)
        // An unknown device id gives a 404 with the server's own JSON sentence: something that speaks the API is there.
        guard let r = try? await t.send(HTTPRequest(url: full, method: "GET", headers: ["Accept": "application/json"])) else { return false }
        return r.status == 404 && (try? JSONSerialization.jsonObject(with: r.body)) is [String: Any]
    }

    struct Failure: LocalizedError {
        let message: String
        init(_ m: String) { message = m }
        var errorDescription: String? { message }
    }

    static var version: String { (Bundle.main.infoDictionary?["CFBundleShortVersionString"] as? String) ?? "0" }

    // MARK: services

    private func checkServices(commands: RuntimeCommands) async {
        let r = await Runner.run(commands.scheduleCheck())
        servicesNote = r.status == 0 ? nil : String(r.text.split(separator: "\n").first ?? "The background services need a fix. Open the Setup tab.")
    }

    /// "Install background services": the same command as the Setup tab's button. If the command line owns this home, the person
    /// is asked before the app takes over.
    func installServices() async {
        guard let commands = commands, location.isAllowed else { return }
        busy = true
        defer { busy = false }
        var r = await Runner.run(commands.scheduleInstall())
        if r.status != 0, r.text.contains("belong to the command line") {
            guard Dialogs.confirm("Midstory is already running from the command line for this home. Run it from the app instead?",
                                  detail: r.text, ok: "Run it from the app") else { return }
            r = await Runner.run(commands.scheduleInstall(takeOver: true))
        }
        if r.status != 0 { Dialogs.show("The background services were not installed", r.text); return }
        await connect()
    }

    /// "Remove background services".
    func removeServices() async {
        guard let commands = commands else { return }
        guard Dialogs.confirm("Remove Midstory's background services?",
                              detail: "This stops the one-minute timer and the Lookout service and removes their files. Your notes and your Midstory home stay.",
                              ok: "Remove") else { return }
        let r = await Runner.run(commands.scheduleUninstall())
        pollTask?.cancel()
        api = nil
        servicesNote = nil
        waiting = 0
        if r.status == 0 {
            Dialogs.show("Background services removed", r.text.isEmpty ? "The timer and the Lookout service are gone." : r.text)
            if configExists { phase = .needsServices; statusLine = "Background services not installed"; web.clear() }
        } else {
            Dialogs.show("Midstory could not remove the services", r.text)
        }
    }

    /// "Install the midstory command": `~/.local/bin/midstory` → the launcher in this app. Refuses to replace one it didn't make.
    func installCommandLink() {
        guard let launcher = Bundle.main.resourceURL?.appendingPathComponent(CommandLink.launcherName).path,
              FileManager.default.isExecutableFile(atPath: launcher) else {
            Dialogs.show("The command could not be installed", "This copy of Midstory has no launcher inside it.")
            return
        }
        let dir = NSHomeDirectory() + "/.local/bin"
        let linkPath = dir + "/" + CommandLink.launcherName
        let fm = FileManager.default
        var state = CommandLinkState.absent
        if let attrs = try? fm.attributesOfItem(atPath: linkPath) {
            switch attrs[.type] as? FileAttributeType {
            case .typeSymbolicLink: state = .symlink(target: (try? fm.destinationOfSymbolicLink(atPath: linkPath)) ?? "")
            case .typeDirectory: state = .directory
            default: state = .regularFile
            }
        }
        switch CommandLink.decide(existing: state, launcher: launcher, linkPath: linkPath) {
        case .refuse(let why):
            Dialogs.show("The midstory command was not installed", why)
        case .alreadyInstalled:
            Dialogs.show("Already installed", "\(linkPath) already points at this app.")
        case .create, .replaceOurOwn:
            do {
                try fm.createDirectory(atPath: dir, withIntermediateDirectories: true)
                if case .symlink = state { try fm.removeItem(atPath: linkPath) }
                try fm.createSymbolicLink(atPath: linkPath, withDestinationPath: launcher)
                Dialogs.show("The midstory command is installed", "\(linkPath) now runs the Midstory inside this app. Open a new Terminal window and run: midstory --help")
            } catch {
                Dialogs.show("The midstory command was not installed", error.localizedDescription)
            }
        }
    }

    // MARK: the menu bar count and notifications

    private func startPolling() {
        pollTask?.cancel()
        pollTask = Task { [weak self] in
            while !Task.isCancelled {
                try? await Task.sleep(nanoseconds: 60_000_000_000)
                await self?.refreshSummary(notify: true)
            }
        }
    }

    /// Also called when the Mac wakes.
    func refreshSummary(notify: Bool) async {
        guard let api = api else { return }
        do {
            let s = try await api.summary()
            waiting = s.waiting
            statusLine = s.waiting == 0 ? (s.allWell ? "All well" : "Needs a look") : "\(s.waiting) waiting"
            if notify {
                if s.blocking > lastBlocking {
                    await Notifier.shared.post(title: "Midstory", body: s.blocking == 1 ? "1 question is waiting for you." : "\(s.blocking) questions are waiting for you.", id: "blocking")
                } else if s.blocking == 0, !s.allWell {
                    let first = String(s.status.split(separator: "\n").first ?? "")
                    if first != lastAlert { await Notifier.shared.post(title: "Midstory", body: "Midstory needs a look. Open the app.", id: "status") }
                    lastAlert = first
                }
            }
            if s.allWell { lastAlert = "" }
            lastBlocking = s.blocking
        } catch {
            statusLine = "Can't reach the Lookout"
        }
    }

    func openSetupTab() async {
        guard let o = origin, let url = o.url?.appendingPathComponent("setup") else { return }
        await web.show(url, origin: o, cookie: nil)
    }

    // MARK: the phone's QR code

    /// Makes a two-minute code and draws it; the code is revoked when the view closes, however it closes.
    func beginQR() {
        guard let commands = commands, phase == .ready else { qr = .failed("Midstory isn't ready yet."); return }
        qrTask?.cancel()
        closeQR = false
        qr = .working
        qrTask = Task { [weak self] in
            guard let self = self else { return }
            let before = await self.deviceList(commands)
            let r = await Runner.run(commands.pair(kind: "app", ttl: 120))
            guard r.status == 0, let pair = try? CLIOutput.pairCode(r.stdout) else {
                self.qr = .failed(r.text.isEmpty ? "Midstory could not make a pairing code." : r.text); return
            }
            // The view may have closed while the code was being made: then nobody holds it, so revoke it here.
            if Task.isCancelled { await self.revoke(pair.code); return }
            guard let payload = pair.qrPayload else { await self.revoke(pair.code); self.qr = .needsTailscale; return }
            do {
                let png = try CoreImageQR().pngData(for: payload)
                self.qrCode = pair.code
                let expires = Date().addingTimeInterval(120)
                self.qr = .code(png: png, expires: expires)
                while !Task.isCancelled, Date() < expires {
                    try? await Task.sleep(nanoseconds: 3_000_000_000)
                    if Task.isCancelled { return }
                    let now = await self.deviceList(commands)
                    if let d = PairingWatch.newPhone(before: before, after: now, ownIds: self.ownDeviceIds) {
                        // Show who paired inside the view, revoke the code now, then close the view.
                        await self.finishQR(revoke: pair.code)
                        self.qr = .paired(name: d.name)
                        try? await Task.sleep(nanoseconds: 2_500_000_000)
                        if !Task.isCancelled { self.closeQR = true }
                        return
                    }
                }
                if !Task.isCancelled { await self.finishQR(revoke: pair.code); self.qr = .expired }
            } catch {
                await self.revoke(pair.code)
                self.qr = .failed(error.localizedDescription)
            }
        }
    }

    // MARK: the Devices window

    func loadDevices() async {
        guard let commands = commands else { devices = .failed("Midstory isn't ready yet."); return }
        let r = await Runner.run(commands.devices())
        guard r.status == 0, let list = try? CLIOutput.devices(r.stdout) else {
            devices = .failed(r.text.isEmpty ? "Midstory could not read the device list." : r.text)
            return
        }
        devices = .rows(DeviceListing.rows(list, ownIds: ownDeviceIds))
    }

    /// Forget a device, after a confirmation that names it. The app's own two devices are refused here too, not only in the view.
    func forget(_ row: DeviceRow) async {
        guard let commands = commands else { return }
        let r0 = await Runner.run(commands.devices())
        guard r0.status == 0, let current = try? CLIOutput.devices(r0.stdout),
              DeviceListing.mayForget(id: row.id, devices: current, ownIds: ownDeviceIds) else {
            devicesNote = "“\(row.name)” can't be forgotten from here."
            await loadDevices()
            return
        }
        guard Dialogs.confirm(row.forgetQuestion, detail: row.forgetDetail, ok: "Forget") else { return }
        let r = await Runner.run(commands.forget(deviceId: row.id))
        devicesNote = r.status == 0 ? "Forgot “\(row.name)”." : (r.text.isEmpty ? "Midstory could not forget that device." : r.text)
        await loadDevices()
    }

    private func deviceIds(_ commands: RuntimeCommands) async -> Set<String>? {
        let r = await Runner.run(commands.devices())
        guard r.status == 0, let list = try? CLIOutput.devices(r.stdout) else { return nil }
        return Set(list.map(\.id))
    }

    private func deviceList(_ commands: RuntimeCommands) async -> [DeviceRecord] {
        let r = await Runner.run(commands.devices())
        return r.status == 0 ? ((try? CLIOutput.devices(r.stdout)) ?? []) : []
    }

    private func revoke(_ code: String) async {
        guard let commands = commands else { return }
        _ = await Runner.run(commands.revoke(code: code))
    }

    private func finishQR(revoke code: String) async {
        qrCode = nil
        await revoke(code)
    }

    /// The QR view closed: stop and revoke the code if it is still open.
    func endQR() {
        qrTask?.cancel()
        qrTask = nil
        if let code = qrCode {
            qrCode = nil
            Task { await revoke(code) }
        }
        qr = .idle
    }

    /// The app is quitting: revoke now, before the process ends.
    func revokeOnQuit() {
        qrTask?.cancel()
        if let code = qrCode, let commands = commands {
            qrCode = nil
            let c = commands.revoke(code: code)
            _ = Runner.runBlocking(executable: c.executable, arguments: c.arguments, environment: c.environment, timeout: 5)
        }
        setupChild?.stop()
    }
}
