import Foundation

/// Which Midstory home the Mac app manages (native-apps design, "First run in the app"). There is no silent default: with no
/// `--home` and no remembered folder, the app asks. `~/midstory-home` is only the name the folder panel suggests.
public enum HomeChoice {
    public static let suggestedName = "midstory-home"

    public enum Start: Equatable, Sendable {
        /// Use this folder. `remember` is false for `--home` (a one-off that is never saved).
        case use(path: String, remember: Bool)
        /// Ask the person. `forgotten` is the remembered folder that no longer exists, if that is why.
        case ask(forgotten: String?)
    }

    /// `--home <folder>` wins and is never remembered. Else the remembered folder, if it still exists. Else ask.
    public static func start(arguments: [String], remembered: String?, userHome: String, folderExists: (String) -> Bool) -> Start {
        if let i = arguments.firstIndex(of: "--home"), i + 1 < arguments.count {
            let given = expandTilde(arguments[i + 1], userHome: userHome)
            if given.hasPrefix("/") { return .use(path: given, remember: false) }
        }
        if let saved = remembered, saved.hasPrefix("/") {
            return folderExists(saved) ? .use(path: saved, remember: false) : .ask(forgotten: saved)
        }
        return .ask(forgotten: nil)
    }

    public enum Kind: Equatable, Sendable {
        /// "Choose an existing Midstory home": the folder must hold a `config.toml`.
        case existing
        /// "Make a new one": the folder must be new or empty (a home that is already there is accepted as it is).
        case new
    }

    public enum Verdict: Equatable, Sendable {
        case useExisting(path: String)
        case makeNew(path: String)
        case refuse(String)
    }

    /// What the person picked, judged on facts the app read from disk (so tests need no disk).
    /// - Parameters:
    ///   - hasConfig: the folder holds `config.toml`.
    ///   - isMissingOrEmpty: the folder doesn't exist yet, or has nothing in it.
    ///   - bundlePath: the running app, which can never be a home or sit inside one.
    public static func assess(kind: Kind, folder: String, userHome: String, bundlePath: String,
                              hasConfig: Bool, isMissingOrEmpty: Bool) -> Verdict {
        let path = clean(folder)
        guard path.hasPrefix("/"), path != "/" else { return .refuse("Pick a folder.") }
        let p = InstallLocation.normalize(path), b = InstallLocation.normalize(bundlePath)
        if p == InstallLocation.normalize(userHome) {
            return .refuse("That is your whole home folder. Pick or make a folder inside it, for example “\(suggestedName)”.")
        }
        if p == b || p.hasPrefix(b + "/") || b.hasPrefix(p + "/") {
            return .refuse("That folder holds the Midstory app. Pick a different one.")
        }
        switch kind {
        case .existing:
            return hasConfig ? .useExisting(path: path)
                : .refuse("That folder isn't a Midstory home (it has no config.toml). Pick the folder `midstory init` made, or choose “Make a new home”.")
        case .new:
            if hasConfig { return .useExisting(path: path) }
            return isMissingOrEmpty ? .makeNew(path: path)
                : .refuse("That folder already has things in it and isn't a Midstory home. Pick a new or empty folder.")
        }
    }

    static func expandTilde(_ path: String, userHome: String) -> String {
        if path == "~" { return userHome }
        if path.hasPrefix("~/") { return userHome + String(path.dropFirst(1)) }
        return path
    }

    static func clean(_ path: String) -> String {
        var p = path
        while p.count > 1 && p.hasSuffix("/") { p.removeLast() }
        return p
    }
}
