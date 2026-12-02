import Foundation

/// Dev mode: the build can read what a hands-on tester sees. This file holds the pure parts (the decision, the redaction, the
/// log file with its rotation) so tests can run them; the Mac app wires them to `os.Logger`, its alerts and its menu.
///
/// Never in a line: tokens, pairing links or codes, keychain secrets, note text, transcript text, spoken text, the body of an ask a
/// module wrote. `DevRedaction.redact` is the one function every line goes through; the Python side has its twin in
/// `midstory/devlog.py`, with the same rules.
public enum DevMode {
    public struct Decision: Equatable, Sendable {
        public var on: Bool
        public var reason: String
    }

    public static let environmentKey = "MIDSTORY_DEV"
    public static let defaultsKey = "devMode"

    /// The `devMode` setting as written into one defaults domain (the app's own), nil when it was never written there.
    /// `UserDefaults.object(forKey:)` would also see the global domain and any argument-domain override (`-devMode YES`), so a
    /// signed release could be switched on without the person choosing it.
    public static func setting(in defaults: UserDefaults = .standard, domain: String) -> Bool? {
        defaults.persistentDomain(forName: domain)?[defaultsKey] as? Bool
    }

    /// On for an unsigned or ad-hoc-signed build (no Team ID in its code signature), with `MIDSTORY_DEV=1` in the environment, or
    /// with `defaults write org.midstory.Midstory devMode -bool YES`. A signed release build has it off unless one of the last two
    /// turns it on, and so does a build whose signature could not be read: unknown is not "unsigned".
    /// - Parameters:
    ///   - teamID: the Team ID from the code signature; nil or empty when the build is unsigned or signed ad hoc.
    ///   - signatureReadable: false when the signature could not be read at all.
    ///   - defaultsValue: the `devMode` setting from the app's own defaults domain, nil when it was never written.
    public static func decide(teamID: String?, signatureReadable: Bool = true, environment: [String: String], defaultsValue: Bool?) -> Decision {
        if let v = environment[environmentKey]?.trimmingCharacters(in: .whitespaces).lowercased(), ["1", "true", "yes", "on"].contains(v) {
            return Decision(on: true, reason: "\(environmentKey)=1 is in the environment")
        }
        if defaultsValue == true {
            return Decision(on: true, reason: "the devMode setting is on")
        }
        if !signatureReadable {
            return Decision(on: false, reason: "this build's code signature could not be read, so it is treated as a signed build")
        }
        if teamID == nil || teamID?.isEmpty == true {
            return Decision(on: true, reason: "this build has no Team ID in its code signature (unsigned or ad hoc)")
        }
        return Decision(on: false, reason: "this is a signed build and nothing turned dev mode on")
    }
}

public enum DevRedaction {
    public static let marker = "[redacted]"

    private static let rules: [(NSRegularExpression, String)] = {
        let table: [(String, String)] = [
            // a pairing or setup link or path: nothing after /pair/ or /setup/ is kept
            (#"(/(?:pair|setup)/)[^\s"'<>)\]]+"#, "$1" + marker),
            (#"\b([Bb]earer|[Bb]asic)\s+[A-Za-z0-9._~+/=\-]+"#, "$1 " + marker),
            (#"\b([Aa]uthorization)\b(\s*[:=]\s*)(?:(?:[Bb]earer|[Bb]asic)\s+)?[^\s"',;]+"#, "$1$2" + marker),
            (#"("?\b(?:token|access_token|api[_-]?key|pair(?:ing)?[_-]?code|secret|password|passwd|cookie|key|topic)"?\s*[:=]\s*)("[^"]*"|'[^']*'|[^\s,;&]+)"#, "$1" + marker),
        ]
        return table.compactMap { pattern, template in
            (try? NSRegularExpression(pattern: pattern, options: [.caseInsensitive])).map { ($0, template) }
        }
    }()

    // A long run of token characters is a secret unless it is a slug (hyphens, only lower-case letters: a file name) or an ask id
    // written as `ask=<id>`, `ask <id>` or `id=<id>`. Over-redacting is fine; missing a code is not.
    private static let long = try! NSRegularExpression(
        pattern: #"(?<![A-Za-z0-9_\-])(?<!ask=)(?<!ask )(?<!id=)([A-Za-z0-9_\-]{26,})(?![A-Za-z0-9_\-])"#)

    public static func redact(_ text: String) -> String {
        var out = text
        for (re, template) in rules {
            out = re.stringByReplacingMatches(in: out, range: NSRange(out.startIndex..., in: out), withTemplate: template)
        }
        let ns = out as NSString
        var result = ""
        var last = 0
        for m in long.matches(in: out, range: NSRange(location: 0, length: ns.length)) {
            let run = ns.substring(with: m.range(at: 1))
            result += ns.substring(with: NSRange(location: last, length: m.range.location - last))
            let slug = (run.contains("-") || run.contains("_")) && run == run.lowercased() && !run.contains(where: \.isNumber)
            result += slug ? run : marker
            last = m.range.location + m.range.length
        }
        result += ns.substring(from: last)
        return result
    }
}

/// `<home>/logs/app.log`: plain text, one line per event, ISO time first, kept to about `maxBytes` with one older file
/// (`app.log.1`). Safe to call from any thread. Nothing is written until the home exists (its `config.toml` is there): lines
/// wait in memory, so the log can't make a folder look used when the app checks it is empty.
public final class DevLogFile: @unchecked Sendable {
    public let maxBytes: Int
    private let logsFolder: () -> URL?
    private let now: () -> Date
    private let lock = NSLock()
    private var waiting: [String] = []
    private static let waitingCap = 200

    /// - Parameter logsFolder: where the log goes, or nil while the home isn't there yet.
    public init(maxBytes: Int = 1_000_000, now: @escaping () -> Date = Date.init, logsFolder: @escaping () -> URL?) {
        self.maxBytes = maxBytes
        self.now = now
        self.logsFolder = logsFolder
    }

    public static func stamp(_ date: Date) -> String {
        let f = ISO8601DateFormatter()
        f.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        return f.string(from: date)
    }

    /// One line: `<time> <category> <message>`, the message redacted and kept to one line.
    public func line(category: String, message: String) -> String {
        let flat = DevRedaction.redact(message).split(whereSeparator: \.isWhitespace).joined(separator: " ")
        return "\(Self.stamp(now())) \(category) \(flat)"
    }

    public func append(category: String, message: String, file name: String = "app.log") {
        let text = line(category: category, message: message)
        lock.lock()
        defer { lock.unlock() }
        guard let folder = logsFolder() else {
            waiting.append(text)
            if waiting.count > Self.waitingCap { waiting.removeFirst(waiting.count - Self.waitingCap) }
            return
        }
        let target = folder.appendingPathComponent(name)
        for held in waiting { write(held, to: target) }
        waiting.removeAll()
        write(text, to: target)
    }

    /// Opens for appending, refusing a symbolic link planted at the log's name (-1 then).
    private func openLog(_ url: URL) -> Int32 {
        open(url.path, O_WRONLY | O_APPEND | O_CREAT | O_NOFOLLOW, 0o600)
    }

    private func write(_ text: String, to url: URL) {
        let fm = FileManager.default
        do {
            try fm.createDirectory(at: url.deletingLastPathComponent(), withIntermediateDirectories: true)
        } catch { return }  // A log must never break the app.
        let data = Array((text + "\n").utf8)
        var fd = openLog(url)
        guard fd >= 0 else { return }
        // Rotate first, so the newest line is always in `app.log` and the pair never holds much more than the limit. The size is
        // the open file's, never a link's target's.
        var info = stat()
        if fstat(fd, &info) == 0, info.st_size > 0, Int(info.st_size) + data.count > maxBytes {
            close(fd)
            let older = url.deletingLastPathComponent().appendingPathComponent(url.lastPathComponent + ".1")
            try? fm.removeItem(at: older)
            guard (try? fm.moveItem(at: url, to: older)) != nil else { return }
            fd = openLog(url)
            guard fd >= 0 else { return }
        }
        defer { close(fd) }
        var offset = 0
        while offset < data.count {
            let n = data[offset...].withUnsafeBytes { Foundation.write(fd, $0.baseAddress, $0.count) }
            if n <= 0 { return }
            offset += n
        }
    }
}
