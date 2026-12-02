import Foundation

/// The person's login `PATH` (design, section 1, "`PATH`"): the app runs `$SHELL -l -c` with a fixed marker around `$PATH` and a
/// 5-second limit, keeps only absolute folders that exist, then merges a fixed list of usual places.
public enum LoginPath {
    public static let beginMarker = "__MIDSTORY_PATH_BEGIN__"
    public static let endMarker = "__MIDSTORY_PATH_END__"
    public static let timeout: TimeInterval = 5

    /// The `-c` script to hand to the login shell.
    public static var script: String { "printf '%s' '\(beginMarker)'; printf '%s' \"$PATH\"; printf '%s' '\(endMarker)'" }

    public enum Result: Equatable, Sendable {
        /// Absolute folders that exist, in the shell's order, without repeats.
        case folders([String])
        /// The shell didn't answer in time.
        case timedOut
        /// The markers were there but nothing usable was between them (or every folder was dropped).
        case empty
        /// The markers were not in the output at all.
        case noMarkers
    }

    /// Parses what the shell printed. Noise before, after and around the markers (a profile that prints a banner) is ignored; if
    /// the markers appear more than once, the last complete pair wins.
    public static func parse(output: String, timedOut: Bool = false, directories: DirectoryChecking) -> Result {
        if timedOut { return .timedOut }
        guard let value = between(output) else { return .noMarkers }
        var seen = Set<String>()
        var folders: [String] = []
        for part in value.split(separator: ":", omittingEmptySubsequences: true) {
            let folder = String(part)
            guard folder.hasPrefix("/"), !folder.contains("\n"), !folder.contains("\0") else { continue }
            guard !seen.contains(folder), directories.directoryExists(atPath: folder) else { continue }
            seen.insert(folder)
            folders.append(folder)
        }
        return folders.isEmpty ? .empty : .folders(folders)
    }

    static func between(_ output: String) -> String? {
        var best: String?
        var searchStart = output.startIndex
        while let b = output.range(of: beginMarker, range: searchStart..<output.endIndex) {
            guard let e = output.range(of: endMarker, range: b.upperBound..<output.endIndex) else { break }
            let inner = String(output[b.upperBound..<e.lowerBound])
            // A begin marker inside the text means this pair is not the innermost one; take the text after the last begin.
            if let nested = inner.range(of: beginMarker, options: .backwards) {
                best = String(inner[nested.upperBound...])
            } else {
                best = inner
            }
            searchStart = e.upperBound
        }
        return best
    }

    /// The usual places (`~/.local/bin`, `/opt/homebrew/bin`, `/usr/local/bin`) and the engines folder, merged after the login
    /// folders, keeping only folders that exist and dropping repeats.
    public static func merged(login: [String], home: String, enginesFolder: String?, directories: DirectoryChecking) -> [String] {
        var extra = ["\(home)/.local/bin", "/opt/homebrew/bin", "/usr/local/bin"]
        if let engines = enginesFolder { extra.append(engines) }
        var seen = Set<String>()
        var out: [String] = []
        for f in login + extra where f.hasPrefix("/") && !seen.contains(f) && directories.directoryExists(atPath: f) {
            seen.insert(f)
            out.append(f)
        }
        return out
    }
}

/// What a shell run gave back. The real runner (a `Process`) lives in the Mac app target.
public struct ShellOutput: Equatable, Sendable {
    public var stdout: String
    public var timedOut: Bool
    public init(stdout: String, timedOut: Bool = false) {
        self.stdout = stdout
        self.timedOut = timedOut
    }
}

public protocol ShellRunning: Sendable {
    func run(shell: String, arguments: [String], timeout: TimeInterval) async throws -> ShellOutput
}

extension LoginPath {
    public static func resolve(shell: String, runner: ShellRunning, directories: DirectoryChecking) async -> Result {
        do {
            let out = try await runner.run(shell: shell, arguments: ["-l", "-c", script], timeout: timeout)
            return parse(output: out.stdout, timedOut: out.timedOut, directories: directories)
        } catch {
            return .empty
        }
    }
}
