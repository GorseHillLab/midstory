import Foundation

/// One call of the bundled kernel: a program, an argument list and an environment. Never a shell string; the app runs it with
/// `Process` and `executableURL`, so nothing is ever parsed by a shell.
public struct RuntimeCommand: Equatable, Sendable {
    public var executable: String
    public var arguments: [String]
    public var environment: [String: String]

    /// What a log line may say about this call: the first two words after `-m midstory` (`lookout pair`, `schedule install`),
    /// never the rest of the arguments (a revoke carries its code there, a forget a device id).
    public var label: String {
        let words = arguments.drop(while: { $0 != "midstory" }).dropFirst().prefix(while: { !$0.hasPrefix("-") })
        return words.prefix(2).joined(separator: " ")
    }
}

/// Builds the app's calls of `Contents/Resources/runtime/bin/python3 -I -B -m midstory <args>` (design, section 1).
/// `-I` keeps out `PYTHON*` variables and the person's own site folder; `-B` stops bytecode writes into the signed bundle.
public struct RuntimeCommands: Sendable {
    public let runtimeRoot: String
    public let home: String
    /// The login `PATH` folders the app worked out (already merged with the usual places and the engines folder).
    public let pathFolders: [String]
    private let baseEnvironment: [String: String]

    /// The variables of the app's own environment that a call may inherit. Everything else, `PYTHON*` above all, is dropped.
    static let inherited = ["HOME", "USER", "LOGNAME", "TMPDIR", "LANG", "LC_ALL", "LC_CTYPE", "SHELL"]

    /// Dev mode is on: every Python process the app starts gets `MIDSTORY_DEV=1` (so the pages log, and the services it installs
    /// carry it). Off, the environment is exactly what it always was; the app's own `MIDSTORY_DEV` is never inherited.
    public let dev: Bool

    public init(runtimeRoot: String, home: String, pathFolders: [String], environment: [String: String] = [:], dev: Bool = false) {
        self.runtimeRoot = runtimeRoot.hasSuffix("/") && runtimeRoot.count > 1 ? String(runtimeRoot.dropLast()) : runtimeRoot
        self.home = home
        self.pathFolders = pathFolders
        self.baseEnvironment = environment
        self.dev = dev
    }

    public var python: String { runtimeRoot + "/bin/python3" }

    var env: [String: String] {
        var out: [String: String] = [:]
        for key in Self.inherited { if let v = baseEnvironment[key] { out[key] = v } }
        out["PATH"] = pathFolders.joined(separator: ":")
        if dev { out[DevMode.environmentKey] = "1" }
        return out
    }

    private func midstory(_ words: [String], home useHome: Bool = true) -> RuntimeCommand {
        RuntimeCommand(executable: python,
                       arguments: ["-I", "-B", "-m", "midstory"] + words + (useHome ? ["--home", home] : []),
                       environment: env)
    }

    /// First run: no browser, one JSON line (`{"link", "port"}`) on standard output, and the process keeps serving.
    public func setupApp(port: Int? = nil) -> RuntimeCommand {
        midstory(["setup", "--app"] + (port.map { ["--port", String($0)] } ?? []))
    }

    /// A one-time code for a device. A QR view uses `kind: "app"`, `ttl: 120`.
    public func pair(kind: String, ttl: Int) -> RuntimeCommand {
        midstory(["lookout", "pair", "--json", "--kind", kind, "--ttl", String(ttl)])
    }

    /// Makes an unused code stop working; the QR view runs this when it closes.
    public func revoke(code: String) -> RuntimeCommand {
        midstory(["lookout", "pair", "--json", "--revoke", code])
    }

    /// Puts the Lookout on the tailnet (`tailscale serve`, never funnel) and adds the Mac's name to its allowed hosts. Run only when
    /// the person presses the button.
    public func tailscaleSetup() -> RuntimeCommand { midstory(["lookout", "tailscale", "--json"]) }

    public func devices() -> RuntimeCommand { midstory(["lookout", "devices", "--json"]) }
    public func forget(deviceId: String) -> RuntimeCommand { midstory(["lookout", "forget", deviceId]) }
    /// `--plain`: the problem in plain words with no file paths, for the window's warning line.
    public func scheduleCheck() -> RuntimeCommand { midstory(["schedule", "check", "--plain"]) }
    public func scheduleRestart() -> RuntimeCommand { midstory(["schedule", "restart"]) }
    /// "Remove background services."
    public func scheduleUninstall() -> RuntimeCommand { midstory(["schedule", "uninstall"]) }

    /// `--take-over` only after the person has agreed to run from the app instead of the command line.
    public func scheduleInstall(takeOver: Bool = false) -> RuntimeCommand {
        midstory(["schedule", "install"] + (takeOver ? ["--take-over"] : []))
    }

    public func doctor() -> RuntimeCommand { midstory(["doctor"]) }
}

extension RuntimeCommands {
    /// The folder of an absolute `claude` path joins the `PATH` the services get (the design's marker keeps `claude`'s own
    /// path in the kernel; this only makes sure the folder is on the services' `PATH`).
    public static func pathFolders(login: [String], claudePath: String?) -> [String] {
        var out = login
        if let claude = claudePath, claude.hasPrefix("/") {
            let folder = (claude as NSString).deletingLastPathComponent
            if !folder.isEmpty && !out.contains(folder) { out.append(folder) }
        }
        return out
    }
}
