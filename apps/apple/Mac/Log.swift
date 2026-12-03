import AppKit
import Foundation
import os
import Security
import MidstoryKit

/// What the Mac app tells the system log (`log show --info --predicate 'subsystem == "org.midstory.Midstory"'`), always, at levels
/// that keep a release's log quiet (`info` for what happened, `error` for what went wrong). Outside dev mode the text is marked
/// private, so another process or a shared log archive shows `<private>`; in dev mode it is public. In dev mode it also appends to
/// `<home>/logs/app.log` so `midstory dev log` can read it with the pages' and the services' logs.
///
/// Dev mode (`DevMode.decide`): on for a build with no Team ID in its code signature (a signature that cannot be read counts as
/// signed, so off), with `MIDSTORY_DEV=1`, or with `defaults write org.midstory.Midstory devMode -bool YES` (read from the
/// app's own defaults domain only, never the global one).
///
/// Never logged: tokens, pairing links or codes, keychain secrets, note, transcript or spoken text, the body of an ask. Every
/// line goes through `DevRedaction.redact` first, and callers log only what is safe by construction (a command's name, an exit
/// status, a count, a folder).
enum AppLog {
    enum Category: String { case ui, services, pairing, keychain, move }

    static let subsystem = "org.midstory.Midstory"
    private static let loggers: [Category: Logger] = Dictionary(uniqueKeysWithValues:
        [Category.ui, .services, .pairing, .keychain, .move].map { ($0, Logger(subsystem: subsystem, category: $0.rawValue)) })

    /// The Team ID in this app's code signature: `readable` is false when the signature could not be read at all (then dev mode
    /// stays off); `team` is nil when it was read and the build is unsigned or signed ad hoc.
    static func signature() -> (readable: Bool, team: String?) {
        var me: SecCode?
        guard SecCodeCopySelf([], &me) == errSecSuccess, let code = me else { return (false, nil) }
        var staticCode: SecStaticCode?
        guard SecCodeCopyStaticCode(code, [], &staticCode) == errSecSuccess, let sc = staticCode else { return (false, nil) }
        var info: CFDictionary?
        guard SecCodeCopySigningInformation(sc, SecCSFlags(rawValue: kSecCSSigningInformation), &info) == errSecSuccess,
              let dict = info as? [String: Any] else { return (false, nil) }
        return (true, dict[kSecCodeInfoTeamIdentifier as String] as? String)
    }

    /// The `devMode` setting from this app's own defaults domain. `UserDefaults.standard.object(forKey:)` would also see the
    /// global domain and any argument-domain override, so a signed release could be switched on without the person choosing it.
    static func devModeSetting() -> Bool? {
        DevMode.setting(domain: subsystem)
    }

    static let decision: DevMode.Decision = {
        let sig = signature()
        return DevMode.decide(teamID: sig.team, signatureReadable: sig.readable, environment: ProcessInfo.processInfo.environment,
                              defaultsValue: devModeSetting())
    }()

    static var devOn: Bool { decision.on }

    private final class HomeBox: @unchecked Sendable {
        private let lock = NSLock()
        private var path: String?
        func set(_ p: String?) { lock.lock(); path = p; lock.unlock() }
        func get() -> String? { lock.lock(); defer { lock.unlock() }; return path }
    }
    private static let home = HomeBox()

    /// The Midstory home the file log goes to (once its `config.toml` exists).
    static func setHome(_ path: String?) { home.set(path) }

    private static let file = DevLogFile(logsFolder: {
        guard let path = home.get(), !path.isEmpty, FileManager.default.fileExists(atPath: path + "/config.toml") else { return nil }
        return URL(fileURLWithPath: path).appendingPathComponent("logs")
    })

    static func log(_ category: Category, _ message: String, error: Bool = false) {
        let text = DevRedaction.redact(message)
        if let logger = loggers[category] {
            // Private outside dev mode: a release's messages are not readable by other processes or in a shared log archive.
            if devOn {
                logger.log(level: error ? .error : .info, "\(text, privacy: .public)")
            } else {
                logger.log(level: error ? .error : .info, "\(text, privacy: .private)")
            }
        }
        if devOn { file.append(category: category.rawValue, message: text) }
    }

    /// Once, at launch: whether dev mode is on and why, and which build this is.
    static func start() {
        let bundle = Bundle.main
        var line = "launch: version \((bundle.infoDictionary?["CFBundleShortVersionString"] as? String) ?? "0"), bundle \(bundle.bundlePath), dev mode \(decision.on ? "on" : "off") (\(decision.reason))"
        if let url = bundle.resourceURL?.appendingPathComponent("midstory-build.json"), let data = try? Data(contentsOf: url),
           let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any], let commit = obj["commit"] as? String {
            line += ", built from \(commit)"
        }
        log(.ui, line)
    }
}

extension Phase {
    /// What the window shows, in words, for the log.
    var logText: String {
        switch self {
        case .starting: return "starting"
        case .chooseHome(let note): return "choose a home" + (note.map { " (banner: \($0))" } ?? "")
        case .blocked(let why): return "blocked, screen says: \(why)"
        case .failed(let why): return "problem screen: \(why)"
        case .settingUp: return "setup page showing"
        case .needsServices: return "needs services (install button showing)"
        case .ready: return "ready (Lookout showing)"
        }
    }
}

extension QRState {
    /// Never the picture or the code.
    var logText: String {
        switch self {
        case .idle: return "idle"
        case .working: return "making a code"
        case .code(_, let expires): return "showing a code that expires \(DevLogFile.stamp(expires))"
        case .paired: return "a device paired"
        case .needsTailscale: return "says the phone can't reach this Mac (needs Tailscale)"
        case .settingUpTailscale: return "setting up Tailscale"
        case .tailscaleStopped(let r): return "Tailscale setup stopped: \(r.status)"
        case .expired: return "code ran out"
        case .failed: return "failed (the message is not logged)"
        }
    }
}

extension DevicesState {
    /// Counts only: a device's name can be a person's own.
    var logText: String {
        switch self {
        case .loading: return "loading"
        case .rows(let rows): return "\(rows.count) devices"
        case .failed: return "failed (the message is not logged)"
        }
    }
}

extension Dialogs {
    /// Runs an alert and logs its title, text and buttons, then the button chosen. An alert that can quote a person's own words
    /// (a device's name) passes `logText`, a sentence that is safe by construction: that is all the log gets of it.
    @MainActor
    static func runLogged(_ a: NSAlert, logText: String? = nil) -> NSApplication.ModalResponse {
        let buttons = a.buttons.map(\.title)
        let what = logText ?? "\(a.messageText) | \(a.informativeText)"
        AppLog.log(.ui, "alert shown: \(what) | buttons: \(buttons.joined(separator: ", "))")
        NSApp.activate(ignoringOtherApps: true)
        let response = a.runModal()
        let index = Int(response.rawValue) - Int(NSApplication.ModalResponse.alertFirstButtonReturn.rawValue)
        AppLog.log(.ui, "alert answered: \(logText ?? a.messageText) -> \(buttons.indices.contains(index) ? buttons[index] : "closed")")
        return response
    }
}
