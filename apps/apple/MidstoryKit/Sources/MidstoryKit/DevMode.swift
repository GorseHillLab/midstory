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

    /// On for an unsigned or ad-hoc-signed build (no Team ID in its code signature), with `MIDSTORY_DEV=1` in the environment, or
    /// with `defaults write org.midstory.Midstory devMode -bool YES`. A signed release build has it off unless one of the last two
    /// turns it on.
    /// - Parameters:
    ///   - teamID: the Team ID from the code signature; nil or empty when the build is unsigned or signed ad hoc.
    ///   - defaultsValue: the `devMode` setting, nil when it was never written.
    public static func decide(teamID: String?, environment: [String: String], defaultsValue: Bool?) -> Decision {
        if let v = environment[environmentKey]?.trimmingCharacters(in: .whitespaces).lowercased(), ["1", "true", "yes", "on"].contains(v) {
            return Decision(on: true, reason: "\(environmentKey)=1 is in the environment")
        }
        if defaultsValue == true {
            return Decision(on: true, reason: "the devMode setting is on")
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

    private func write(_ text: String, to url: URL) {
        let fm = FileManager.default
        do {
            try fm.createDirectory(at: url.deletingLastPathComponent(), withIntermediateDirectories: true)
            let data = Data((text + "\n").utf8)
            // Rotate first, so the newest line is always in `app.log` and the pair never holds much more than the limit.
            let size = (try? fm.attributesOfItem(atPath: url.path)[.size] as? Int) ?? 0
            if size > 0, size + data.count > maxBytes {
                let older = url.deletingLastPathComponent().appendingPathComponent(url.lastPathComponent + ".1")
                try? fm.removeItem(at: older)
                try fm.moveItem(at: url, to: older)
            }
            if !fm.fileExists(atPath: url.path) { fm.createFile(atPath: url.path, contents: nil, attributes: [.posixPermissions: 0o600]) }
            let handle = try FileHandle(forWritingTo: url)
            defer { try? handle.close() }
            try handle.seekToEnd()
            try handle.write(contentsOf: data)
        } catch {
            // A log must never break the app.
        }
    }
}
