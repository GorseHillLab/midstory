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
    /// "Set up Tailscale for my phone" is running.
    case settingUpTailscale
    /// The setup stopped at something that isn't right: its sentence shows, with an extra button when there is one.
    case tailscaleStopped(TailscaleSetup)
    case expired
    case failed(String)
}

@MainActor
final class AppModel: ObservableObject {
    /// The Lookout's colour theme from the summary, for this app's own screens. `system` until a summary says otherwise.
    /// It goes into `OrganizerThemeSetting`, which the colours read each time they are drawn.
    @Published private(set) var theme: OrganizerTheme = .system {
        didSet { OrganizerThemeSetting.shared.current = theme }
    }
    // Each of these logs when it changes (not on every poll that leaves it as it was): it is what the window and the menu bar show.
    @Published var phase: Phase = .starting {
        didSet { if phase != oldValue { AppLog.log(.ui, "window: \(phase.logText)"); logMenu() } }
    }
    @Published var waiting = 0 {
        didSet { if waiting != oldValue { AppLog.log(.ui, "menu bar: waiting count is now \(waiting)"); logMenu() } }
    }
    @Published var statusLine = "Starting…" {
        didSet { if statusLine != oldValue { AppLog.log(.ui, "status line: \(statusLine)"); logMenu() } }
    }
    @Published var servicesNote: String? {
        didSet { if servicesNote != oldValue { AppLog.log(.ui, "banner (services): \(servicesNote ?? "gone")"); logMenu() } }
    }
    @Published var qr: QRState = .idle {
        didSet { if qr != oldValue { AppLog.log(.pairing, "pair-a-phone sheet: \(qr.logText)") } }
    }
    @Published var claudeFound: Bool? {
        didSet { if claudeFound != oldValue { AppLog.log(.ui, "the claude command was \(claudeFound == true ? "found" : "not found")\(claudeFound == false ? " (the setup page shows a banner)" : "")") } }
    }
    @Published var gitFound: Bool? {
        didSet { if gitFound != oldValue { AppLog.log(.ui, "git was \(gitFound == true ? "found" : "not found")") } }
    }
    @Published var busy = false
    /// The result of "Remove background services", shown in the window where the services page is (no second alert).
    @Published var removalNote: String? {
        didSet { if removalNote != oldValue, removalNote != nil { AppLog.log(.ui, "window note (services removed) shown; its text is not logged") } }
    }
    @Published var devices: DevicesState = .loading {
        didSet { if devices != oldValue { AppLog.log(.ui, "devices window: \(devices.logText)") } }
    }
    /// A one-line problem or result for the Devices window (for example "that device was forgotten").
    @Published var devicesNote: String? {
        didSet { if devicesNote != oldValue, devicesNote != nil { AppLog.log(.ui, "banner (devices) shown; its text is not logged (it can name a device)") } }
    }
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
    private var home: String? { didSet { AppLog.setHome(home) } }
    private var ownDeviceIds: Set<String> = []
    private var lastMenuLog = ""
    private var lastNoNoteLog = ""

    /// The items that are disabled until the app is ready; the window's views read these too, so the log can't disagree with them.
    var devicesMenuEnabled: Bool { phase == .ready }
    var pairButtonEnabled: Bool { phase == .ready }
    /// "Remove background services" has something to remove only when this home's services are installed (the record the install wrote).
    var removeServicesEnabled: Bool { FileManager.default.fileExists(atPath: homePath + "/state/service.json") }
    /// The menu bar item's name for VoiceOver (its symbol's own name is "Inbox").
    var menuBarLabel: String { MenuStatusItem.menuBarLabel(waiting: waiting) }
    /// The Lookout's port for this home, shown in the "do it yourself" Tailscale line.
    var lookoutPort: Int { configuredPort }
    var menuStatus: MenuStatusItem { MenuStatusItem(waiting: waiting, statusLine: statusLine) }

    /// The menu bar as it is now, written to the log when it changes: the count on its icon and each item and whether it is enabled.
    private func logMenu() {
        let d = devicesMenuEnabled ? "enabled" : "disabled"
        let text = "menu bar: icon \(waiting > 0 ? "shows \(waiting)" : "has no count"); status line \"\(menuStatus.title)\" \(menuStatus.enabled ? "enabled (opens the Waiting page)" : "plain text")"
            + "\(servicesNote.map { "; note \"\($0)\"" } ?? ""); items: Open Midstory enabled, Devices… \(d), "
            + "Install the midstory command enabled, Remove background services \(removeServicesEnabled ? "enabled" : "disabled"), Quit Midstory enabled; window toolbar: Pair a phone… \(pairButtonEnabled ? "enabled" : "disabled")"
        if text != lastMenuLog { lastMenuLog = text; AppLog.log(.ui, text) }
    }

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
        AppLog.log(.ui, "start: arguments \(CommandLine.arguments.dropFirst().joined(separator: " "))")
        guard let runtime = runtimeRoot else {
            phase = .failed("This copy of Midstory has no runtime inside it (Contents/Resources/runtime). Build it again with apps/apple/scripts/build-mac.sh.")
            statusLine = "No runtime"
            return
        }
        if await offerMove() { return }  // the copy is opening; this one is quitting
        if let explanation = location.explanation {
            AppLog.log(.move, "install location is not allowed: \(explanation)")
            phase = .blocked(explanation)
            statusLine = "Move Midstory to Applications"
            return
        }
        switch HomeChoice.start(arguments: CommandLine.arguments, remembered: defaults.string(forKey: "homePath"),
                                userHome: NSHomeDirectory(), folderExists: { FileManager.default.fileExists(atPath: $0) }) {
        case .use(let path, let remembered):
            AppLog.log(.ui, "home: using \(path) (\(remembered ? "remembered" : "from the command line"))")
            home = path
            await proceed(runtime: runtime)
        case .ask(let forgotten):
            AppLog.log(.ui, "home: asking the person where it goes\(forgotten.map { "; the remembered folder \($0) is gone" } ?? "")")
            phase = .chooseHome(note: forgotten.map { "The Midstory home you used before (\($0)) isn't there any more." })
            statusLine = "Choose a Midstory home"
        }
    }

    private func proceed(runtime: String) async {
        await resolvePath(runtime: runtime)
        Task { await Notifier.shared.requestPermission() }  // not awaited: the prompt can wait for an answer
        if configExists {
            await rewriteStampAfterUpdate()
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
            AppLog.log(.ui, "panel shown: \(panel.message) | buttons: \(panel.prompt), Cancel")
            folder = panel.runModal() == .OK ? panel.url?.path : nil
            AppLog.log(.ui, "panel answered: \(folder.map { "chose \($0)" } ?? "Cancel")")
        } else {
            let panel = NSSavePanel()
            panel.message = "Make a new Midstory home. Midstory keeps its settings and records in this folder, not your notes."
            panel.prompt = "Make this home"
            panel.nameFieldLabel = "Folder name:"
            panel.nameFieldStringValue = HomeChoice.suggestedName
            panel.canCreateDirectories = true
            panel.directoryURL = URL(fileURLWithPath: NSHomeDirectory())
            NSApp.activate(ignoringOtherApps: true)
            AppLog.log(.ui, "panel shown: \(panel.message) | buttons: \(panel.prompt), Cancel")
            folder = panel.runModal() == .OK ? panel.url?.path : nil
            AppLog.log(.ui, "panel answered: \(folder.map { "chose \($0)" } ?? "Cancel")")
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
            AppLog.log(.ui, "home: remembering \(path)")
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
                                                 launchedWithHome: CommandLine.arguments.contains("--home"),
                                                 exists: { fm.fileExists(atPath: $0) })
        AppLog.log(.move, "decision from \(Bundle.main.bundlePath): \(decision)")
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
        switch Dialogs.runLogged(a) {
        case .alertFirstButtonReturn:
            AppLog.log(.move, "the person chose to move to \(destination)")
            return moveApp(to: destination, replacing: replaces, removeOriginal: canRemove)
        case .alertThirdButtonReturn:
            AppLog.log(.move, "the person chose not to be asked again")
            defaults.set(true, forKey: "moveDeclined")
            return false
        default:
            AppLog.log(.move, "the person chose not now")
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
            AppLog.log(.move, "copying to \(destination) failed: \(error.localizedDescription)", error: true)
            Dialogs.show("Midstory could not be moved", error.localizedDescription)
            return false
        }
        AppLog.log(.move, "copied to \(destination)")
        if removeOriginal {
            do { try fm.trashItem(at: URL(fileURLWithPath: source), resultingItemURL: nil); AppLog.log(.move, "the old copy went to the Trash") } catch {
                AppLog.log(.move, "the old copy could not go to the Trash: \(error.localizedDescription)", error: true)
            }
        }
        let config = NSWorkspace.OpenConfiguration()
        config.createsNewApplicationInstance = true
        // `--home` is passed on; nothing else is.
        let args = CommandLine.arguments
        if let i = args.firstIndex(of: "--home"), i + 1 < args.count { config.arguments = ["--home", args[i + 1]] }
        NSWorkspace.shared.openApplication(at: URL(fileURLWithPath: destination), configuration: config) { _, error in
            DispatchQueue.main.async {
                if let error = error {
                    AppLog.log(.move, "the moved copy did not open: \(error.localizedDescription)", error: true)
                    Dialogs.show("The moved Midstory did not open", error.localizedDescription)
                } else {
                    AppLog.log(.move, "the moved copy is opening; this one quits")
                    NSApp.terminate(nil)
                }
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
        let merged = LoginPath.merged(login: login, home: NSHomeDirectory(), enginesFolder: enginesFolder, directories: FileManagerDirectoryChecker(),
                                   files: FileManagerFileReader())
        // `claude` may be on a PATH that only `.zshrc` sets, which a login shell misses: remember the path once it is found, and
        // use the remembered one when a later launch doesn't find it.
        var claude = merged.map { $0 + "/claude" }.first { FileManager.default.isExecutableFile(atPath: $0) }
        var how = "known folders"
        if let found = claude {
            defaults.set(found, forKey: "claudePath")
        } else if let saved = defaults.string(forKey: "claudePath"), saved.hasPrefix("/"), FileManager.default.isExecutableFile(atPath: saved) {
            claude = saved
            how = "remembered path"
        } else if let found = await LoginPath.findClaudeInteractively(shell: shell, runner: LoginShellRunner(), files: FileManagerFileReader()) {
            // In no known folder: an interactive shell (which reads `.zshrc`) knows where it is.
            claude = found
            defaults.set(found, forKey: "claudePath")
            how = "interactive shell"
        }
        let git = merged.map { $0 + "/git" }.first { FileManager.default.isExecutableFile(atPath: $0) }
        AppLog.log(.ui, "path: login shell \(login.count) folders, merged \(merged.count); claude \(claude ?? "not found")\(claude == nil ? "" : " (via \(how))"), git \(git ?? "not found")")
        claudeFound = claude != nil
        gitFound = git != nil
        lastPathFolders = RuntimeCommands.pathFolders(login: merged, claudePath: claude)
        commands = RuntimeCommands(runtimeRoot: runtime, home: homePath, pathFolders: lastPathFolders, environment: ProcessInfo.processInfo.environment,
                                   dev: AppLog.devOn)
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
            AppLog.log(.pairing, "setup page did not start", error: true)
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
                AppLog.log(.services, "setup: the Lookout answers on its port; the app's child steps aside")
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
        // Just after an install, or a new build restarting the services on its own code, the Lookout takes a moment to listen:
        // when this home's services are installed, give it up to 20 seconds before saying they aren't running.
        let installed = FileManager.default.fileExists(atPath: homePath + "/state/service.json")
        let answers = installed
            ? await WaitUntil.ready(timeout: 20) { await self.lookoutAnswers(on: target) }
            : await lookoutAnswers(on: target)
        guard answers else {
            AppLog.log(.services, "the Lookout does not answer on its port \(configuredPort)")
            phase = .needsServices
            statusLine = "Background services not installed"
            web.clear()
            return
        }
        do {
            try await pairAndShow(target, commands: commands)
        } catch {
            AppLog.log(.pairing, "connecting failed: \(error.localizedDescription)", error: true)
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
        let haveApp = appToken != nil, haveWindow = windowToken != nil
        AppLog.log(.pairing, "credentials in the keychain: app \(haveApp ? "present" : "none"), window \(haveWindow ? "present" : "none")")

        // Tokens we hold may have been unpaired (`lookout forget`, or a new home on the same port). The Lookout's device list holds
        // each device's id, the first 8 characters of its token's hash, so both of ours can be checked against it. If the list
        // can't be read, nothing is thrown away.
        if appToken != nil || windowToken != nil, let known = await deviceIds(commands) {
            let appKnown = appToken.map { known.contains(Proof.deviceId(token: $0)) } ?? false
            let windowKnown = windowToken.map { known.contains(Proof.deviceId(token: $0.value)) } ?? false
            if !appKnown || !windowKnown {
                AppLog.log(.pairing, "the Lookout does not know our token(s) (app known: \(appKnown), window known: \(windowKnown)); pairing again")
                try keychain.deleteToken(forAccount: base)
                try vault.delete(base: base)
                appToken = nil
                windowToken = nil
            }
        }
        let client = try APIClient(base: baseURL, transport: transport)
        if appToken == nil {
            AppLog.log(.pairing, "pairing the app")
            let paired = try await client.pair(code: try await mintCode(kind: "app", commands: commands), name: "Midstory Mac app",
                                               platform: "mac", appVersion: Self.version, kind: "app")
            try keychain.saveToken(paired.token, forAccount: base)
            appToken = paired.token
        }
        if windowToken == nil {
            AppLog.log(.pairing, "pairing the window")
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
        AppLog.log(.pairing, "the Lookout proved it holds the app's token")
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
        guard r.status == 0 else { AppLog.log(.pairing, "could not make a \(kind) pairing code", error: true); throw Failure(r.text.isEmpty ? "Midstory could not make a pairing code." : r.text) }
        return try CLIOutput.pairCode(r.stdout).code
    }

    private func lookoutAnswers(on o: Origin) async -> Bool {
        guard let url = o.url?.appendingPathComponent("api/v1/proof"),
              var c = URLComponents(url: url, resolvingAgainstBaseURL: false) else { return false }
        c.queryItems = [URLQueryItem(name: "c", value: Proof.makeChallenge()), URLQueryItem(name: "d", value: "00000000")]
        guard let full = c.url else { return false }
        let t = URLSessionTransport(timeout: 3)
        // An unknown device id gives a 404 with the server's own JSON sentence: something that speaks the API is there.
        do {
            let r = try await t.send(HTTPRequest(url: full, method: "GET", headers: ["Accept": "application/json"]))
            let ours = r.status == 404 && (try? JSONSerialization.jsonObject(with: r.body)) is [String: Any]
            AppLog.log(.services, "probe of the Lookout: HTTP \(r.status), \(ours ? "it is ours" : "not the Lookout")")
            return ours
        } catch {
            AppLog.log(.services, "probe of the Lookout: no answer (\(error.localizedDescription))")
            return false
        }
    }

    struct Failure: LocalizedError {
        let message: String
        init(_ m: String) { message = m }
        var errorDescription: String? { message }
    }

    static var version: String { (Bundle.main.infoDictionary?["CFBundleShortVersionString"] as? String) ?? "0" }

    // MARK: services

    /// The first launch of a new build (after an update, or any new copy) rewrites the version stamp the way the install does, by
    /// running `schedule install` through the bundled runtime, so the Lookout, the tick and `voice process` exit cleanly and
    /// launchd starts them on the new code. It runs only when this home's services are already installed.
    private func rewriteStampAfterUpdate() async {
        guard let commands = commands else { return }
        let info = Bundle.main.infoDictionary
        let hash = (Bundle.main.resourceURL?.appendingPathComponent("midstory-build.json")).flatMap { try? Data(contentsOf: $0) }
            .flatMap { try? JSONSerialization.jsonObject(with: $0) as? [String: Any] }.flatMap { $0["package_sha256"] as? String }
        let current = ServiceStamp.current(version: (info?["CFBundleShortVersionString"] as? String) ?? "0",
                                           build: (info?["CFBundleVersion"] as? String) ?? "0", packageHash: hash)
        let key = "serviceStamp:" + homePath
        let installed = FileManager.default.fileExists(atPath: homePath + "/state/service.json")
        let diskBuild = ServiceStamp.build(inStampText: try? String(contentsOfFile: homePath + "/state/runtime-version", encoding: .utf8))
        let myBuild = info?["CFBundleVersion"] as? String
        switch ServiceStamp.decide(current: current, recorded: defaults.string(forKey: key), servicesInstalled: installed,
                                   myBuild: myBuild, diskBuild: diskBuild) {
        case .nothing: return
        case .older:
            // Never move the services to older code; `schedule check` (the services note) and `doctor` say so too.
            AppLog.log(.services, "this copy (build \(myBuild ?? "?")) is older than the build the services run (\(diskBuild ?? "?")): leaving the stamp alone", error: true)
            return
        case .rewrite: break
        }
        AppLog.log(.services, "new build since the stamp was last written: rewriting it")
        let r = await Runner.run(commands.scheduleInstall())
        if r.status == 0 {
            defaults.set(current, forKey: key)
        } else {  // a refusal (the command line owns the home) is tried again next launch
            AppLog.log(.services, "rewriting the stamp failed (exit status \(r.status)); it is tried again at the next launch", error: true)
        }
    }

    private func checkServices(commands: RuntimeCommands) async {
        let r = await Runner.run(commands.scheduleCheck())
        AppLog.log(.services, "services check: \(r.status == 0 ? "all well" : "needs a fix")")
        servicesNote = r.status == 0 ? nil : String(r.text.split(separator: "\n").first ?? "The background services need a fix. Open the Setup tab.")
    }

    /// "Install background services": the same command as the Setup tab's button. If the command line owns this home, the person
    /// is asked before the app takes over.
    func installServices() async {
        guard let commands = commands, location.isAllowed else {
            AppLog.log(.services, "install refused: no commands yet, or the app is not in an allowed place", error: true)
            return
        }
        busy = true
        defer { busy = false }
        AppLog.log(.services, "install: starting")
        removalNote = nil
        var r = await Runner.run(commands.scheduleInstall())
        if r.status != 0, r.text.contains("belong to the command line") {
            guard Dialogs.confirm("Midstory is already running from the command line for this home. Run it from the app instead?",
                                  detail: r.text, ok: "Run it from the app") else { AppLog.log(.services, "install: the person declined to take over from the command line"); return }
            AppLog.log(.services, "install: taking over from the command line")
            r = await Runner.run(commands.scheduleInstall(takeOver: true))
        }
        if r.status != 0 { AppLog.log(.services, "install: failed", error: true); Dialogs.show("The background services were not installed", r.text); return }
        AppLog.log(.services, "install: done (dev mode \(AppLog.devOn ? "on, so the units carry MIDSTORY_DEV=1" : "off"))")
        await connect()
    }

    /// "Remove background services".
    func removeServices() async {
        guard let commands = commands else { return }
        guard Dialogs.confirm("Remove Midstory's background services?",
                              detail: "This stops the one-minute timer and the Lookout service and removes their files. Your notes and your Midstory home stay.",
                              ok: "Remove") else { AppLog.log(.services, "removal: the person cancelled"); return }
        AppLog.log(.services, "removal: starting")
        let r = await Runner.run(commands.scheduleUninstall())
        pollTask?.cancel()
        api = nil
        servicesNote = nil
        waiting = 0
        AppLog.log(.services, "removal: \(r.status == 0 ? "done" : "failed")", error: r.status != 0)
        if r.status == 0 {
            // Success is shown in the window, not in a second alert after the confirmation.
            removalNote = r.text.isEmpty ? "The timer and the Lookout service are gone. Your notes and your Midstory home stay." : r.text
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
        let verdict = CommandLink.decide(existing: state, launcher: launcher, linkPath: linkPath)
        AppLog.log(.ui, "install the midstory command: \(verdict)")
        switch verdict {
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
                AppLog.log(.ui, "install the midstory command failed: \(error.localizedDescription)", error: true)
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
            theme = s.organizerTheme
            waiting = s.waiting
            statusLine = s.waiting == 0 ? (s.allWell ? "All well" : "Needs a look") : "\(s.waiting) waiting"
            if notify {
                let first = String(s.status.split(separator: "\n").first ?? "")
                if let note = NotificationPlan.decide(previousBlocking: lastBlocking, blocking: s.blocking, allWell: s.allWell,
                                                      statusFirstLine: first, lastAlert: lastAlert) {
                    AppLog.log(.ui, "notification wanted (\(note.id)): blocking questions \(lastBlocking) -> \(s.blocking)")
                    await Notifier.shared.post(title: "Midstory", body: note.body, id: note.id)
                } else if s.waiting > 0 {
                    let why = "no notification: \(s.waiting) waiting, \(s.blocking) holding a job up; only a rise in blocking questions posts one"
                    if why != lastNoNoteLog { lastNoNoteLog = why; AppLog.log(.ui, why) }
                }
                if s.blocking == 0, !s.allWell { lastAlert = first }
            }
            if s.allWell { lastAlert = "" }
            lastBlocking = s.blocking
        } catch {
            AppLog.log(.services, "summary: could not reach the Lookout: \(error.localizedDescription)", error: true)
            statusLine = "Can't reach the Lookout"
        }
    }

    /// The menu bar's "N waiting" line: the window shows the Waiting page.
    func openWaitingPage() async {
        guard phase == .ready, let o = origin, let url = o.url?.appendingPathComponent(LookoutPages.waitingPath) else {
            AppLog.log(.ui, "menu: the Waiting page was asked for, but the window is not ready")
            return
        }
        await web.show(url, origin: o, cookie: nil)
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
                AppLog.log(.pairing, "pair-a-phone: no code could be made (exit \(r.status))", error: true)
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
                        AppLog.log(.pairing, "pair-a-phone: a new device paired")
                        await self.finishQR(revoke: pair.code)
                        self.qr = .paired(name: d.name)
                        try? await Task.sleep(nanoseconds: 2_500_000_000)
                        if !Task.isCancelled { self.closeQR = true }
                        return
                    }
                }
                if !Task.isCancelled { await self.finishQR(revoke: pair.code); self.qr = .expired }
            } catch {
                AppLog.log(.pairing, "pair-a-phone: drawing the code failed: \(error.localizedDescription)", error: true)
                await self.revoke(pair.code)
                self.qr = .failed(error.localizedDescription)
            }
        }
    }

    /// The "Set up Tailscale for my phone" button: runs `lookout tailscale --json`; on `ok` goes on to the QR code.
    func setUpTailscale() {
        guard let commands = commands, phase == .ready else { return }
        qrTask?.cancel()
        qr = .settingUpTailscale
        qrTask = Task { [weak self] in
            guard let self = self else { return }
            let r = await Runner.run(commands.tailscaleSetup(), timeout: 120)
            if Task.isCancelled { return }
            // The command prints its JSON for every outcome, so it is read whatever the exit status was.
            guard let result = try? CLIOutput.tailscaleSetup(r.stdout) else {
                AppLog.log(.pairing, "tailscale setup: no answer could be read (exit \(r.status))", error: true)
                self.qr = .failed(r.text.isEmpty ? "Midstory could not set up Tailscale." : r.text)
                return
            }
            AppLog.log(.pairing, "tailscale setup: \(result.status)", error: !result.isOK)
            if result.isOK { self.beginQR() } else { self.qr = .tailscaleStopped(result) }
        }
    }

    /// Opens Tailscale's own page (the enabling link, or the download page) in the browser, after checking it again.
    func openTailscalePage(_ url: URL) {
        guard url == TailscaleSetup.downloadURL || (url.scheme == "https" && url.host == TailscaleSetup.enableHost) else { return }
        NSWorkspace.shared.open(url)
    }

    // MARK: the Devices window

    func loadDevices() async {
        guard let commands = commands else { devices = .failed("Midstory isn't ready yet."); return }
        let r = await Runner.run(commands.devices())
        guard r.status == 0, let list = try? CLIOutput.devices(r.stdout) else {
            AppLog.log(.ui, "devices: the list could not be read (exit \(r.status))", error: true)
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
        let ask = NSAlert()
        ask.messageText = row.forgetQuestion
        ask.informativeText = row.forgetDetail
        ask.addButton(withTitle: "Forget")
        ask.addButton(withTitle: "Cancel")
        guard Dialogs.runLogged(ask, logText: "forget a device?") == .alertFirstButtonReturn else { return }  // the question names the device
        AppLog.log(.pairing, "forgetting a device")
        let r = await Runner.run(commands.forget(deviceId: row.id))
        AppLog.log(.pairing, r.status == 0 ? "forgot a device" : "could not forget a device (exit \(r.status))", error: r.status != 0)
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
        let r = await Runner.run(commands.revoke(code: code))
        AppLog.log(.pairing, "a pairing code was \(r.status == 0 ? "cancelled" : "not cancelled")", error: r.status != 0)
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
