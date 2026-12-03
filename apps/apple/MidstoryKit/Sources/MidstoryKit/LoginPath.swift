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

    /// The usual places and the engines folder, merged after the login folders, keeping only folders that exist and dropping
    /// repeats. The usual places: `~/.local/bin`, `/opt/homebrew/bin`, `/usr/local/bin`, then the folders Node version managers and
    /// Claude Code's own installs use (the nvm version in use, `~/.volta/bin`, `~/.asdf/shims`, `~/.local/share/mise/shims`,
    /// `~/.bun/bin`, `~/.npm-global/bin`, `~/.claude/local`). Several of those are put on PATH from `.zshrc`, which a login shell
    /// doesn't read.
    public static func merged(login: [String], home: String, enginesFolder: String?, directories: DirectoryChecking,
                              files: FileReading? = nil) -> [String] {
        var extra = ["\(home)/.local/bin", "/opt/homebrew/bin", "/usr/local/bin"]
        if let files = files, let nvm = nvmBinFolder(home: home, files: files) { extra.append(nvm) }
        extra += [".volta/bin", ".asdf/shims", ".local/share/mise/shims", ".bun/bin", ".npm-global/bin", ".claude/local"].map { "\(home)/\($0)" }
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

/// What the `claude` lookup needs from the disk besides folders: a folder's entries, a small text file, and whether a path is an
/// executable file. The real one is `FileManagerFileReader`; tests use a fake.
public protocol FileReading: Sendable {
    func entries(atPath path: String) -> [String]
    func text(atPath path: String) -> String?
    func isExecutableFile(atPath path: String) -> Bool
}

public struct FileManagerFileReader: FileReading {
    public init() {}
    public func entries(atPath path: String) -> [String] { (try? FileManager.default.contentsOfDirectory(atPath: path)) ?? [] }
    public func text(atPath path: String) -> String? {
        var isDir: ObjCBool = false
        guard FileManager.default.fileExists(atPath: path, isDirectory: &isDir), !isDir.boolValue,
              let data = FileManager.default.contents(atPath: path), data.count < 4096 else { return nil }
        return String(data: data, encoding: .utf8)
    }
    public func isExecutableFile(atPath path: String) -> Bool {
        var isDir: ObjCBool = false
        return FileManager.default.fileExists(atPath: path, isDirectory: &isDir) && !isDir.boolValue && FileManager.default.isExecutableFile(atPath: path)
    }
}

extension LoginPath {
    /// `~/.nvm/versions/node/<version>/bin` for the version nvm uses by default (`~/.nvm/alias/default`, following alias files as
    /// far as they go), else for the highest installed version. Nothing is run. `nil` when no version is installed.
    public static func nvmBinFolder(home: String, files: FileReading) -> String? {
        let root = "\(home)/.nvm/versions/node"
        let installed = files.entries(atPath: root).compactMap { name -> (name: String, version: [Int])? in
            versionNumbers(name).map { (name, $0) }
        }
        guard !installed.isEmpty else { return nil }
        func highest(_ list: [(name: String, version: [Int])]) -> String? {
            list.max { compareVersions($0.version, $1.version) < 0 }?.name
        }
        var chosen: String?
        var value = files.text(atPath: "\(home)/.nvm/alias/default")?.trimmingCharacters(in: .whitespacesAndNewlines)
        var hops = 0
        while let v = value, !v.isEmpty, hops < 5, chosen == nil {
            hops += 1
            // `lts/*` is a file too (`alias/lts/*`), so one `/` is fine; `..` never is.
            if !v.contains(".."), let next = files.text(atPath: "\(home)/.nvm/alias/\(v)")?.trimmingCharacters(in: .whitespacesAndNewlines),
               !next.isEmpty, next != v {
                value = next
                continue
            }
            if let want = versionNumbers(v) {
                chosen = highest(installed.filter { Array($0.version.prefix(want.count)) == want })
            }
            break
        }
        guard let name = chosen ?? highest(installed) else { return nil }
        return "\(root)/\(name)/bin"
    }

    /// `v20.11.0`, `20` or `20.11` as numbers; `nil` for anything else (`node`, `lts/*`, `system`).
    static func versionNumbers(_ text: String) -> [Int]? {
        var t = Substring(text)
        if t.hasPrefix("v") { t = t.dropFirst() }
        var out: [Int] = []
        for p in t.split(separator: ".", omittingEmptySubsequences: false) {
            guard !p.isEmpty, p.allSatisfy({ $0.isASCII && $0.isNumber }), let n = Int(p) else { return nil }
            out.append(n)
        }
        return out.isEmpty ? nil : out
    }

    /// Compares as version numbers (10 is after 9), with missing parts as 0.
    static func compareVersions(_ a: [Int], _ b: [Int]) -> Int {
        for i in 0..<max(a.count, b.count) {
            let x = i < a.count ? a[i] : 0, y = i < b.count ? b[i] : 0
            if x != y { return x < y ? -1 : 1 }
        }
        return 0
    }

    /// The `-c` script for the interactive fallback: the shell's answer to `command -v claude`, between the same markers.
    public static var claudeScript: String { "printf '%s' '\(beginMarker)'; command -v claude; printf '%s' '\(endMarker)'" }

    /// Last resort when `claude` is in no known folder: ask an interactive login shell (`-l -i -c`, so `.zshrc` runs). Anything the
    /// profile prints is ignored. Only an absolute path to an executable file is accepted; a timeout, an alias line, a relative path
    /// or garbage gives `nil`.
    public static func findClaudeInteractively(shell: String, runner: ShellRunning, files: FileReading) async -> String? {
        guard let out = try? await runner.run(shell: shell, arguments: ["-l", "-i", "-c", claudeScript], timeout: timeout),
              !out.timedOut, let value = between(out.stdout) else { return nil }
        let path = value.trimmingCharacters(in: .whitespacesAndNewlines)
        guard path.hasPrefix("/"), !path.contains("\n"), !path.contains("\0"), files.isExecutableFile(atPath: path) else { return nil }
        return path
    }

    public static func resolve(shell: String, runner: ShellRunning, directories: DirectoryChecking) async -> Result {
        do {
            let out = try await runner.run(shell: shell, arguments: ["-l", "-c", script], timeout: timeout)
            return parse(output: out.stdout, timedOut: out.timedOut, directories: directories)
        } catch {
            return .empty
        }
    }
}
