import Foundation

/// Where the app may install services from (design, section 1, "Where the app may install from"). A quarantined app opened from
/// Downloads runs from a random read-only path, and a plist that points there breaks on the next launch.
public enum InstallLocation: Equatable, Sendable {
    case ok
    /// Gatekeeper's randomised read-only copy (`/AppTranslocation/`).
    case translocated
    /// A temporary folder, or a mounted disk image (`/Volumes/`): the path will not last.
    case temporary

    public var isAllowed: Bool { self == .ok }

    /// One plain sentence for the person, or nil when the location is fine.
    public var explanation: String? {
        switch self {
        case .ok: return nil
        case .translocated:
            return "Midstory is running from a temporary read-only copy that macOS makes for apps opened straight from Downloads. Move Midstory to your Applications folder, open it from there, and then set it up."
        case .temporary:
            return "Midstory is running from a temporary place (a temporary folder or a disk image). Move Midstory to your Applications folder, open it from there, and then set it up."
        }
    }

    static let temporaryRoots = ["/tmp", "/private/tmp", "/var/folders", "/private/var/folders", "/var/tmp", "/private/var/tmp", "/volumes"]

    /// - Parameters:
    ///   - bundlePath: the path of the running `.app`.
    ///   - extraTemporary: more temporary folders to refuse (the process's own `TMPDIR`).
    /// Paths are compared without case (the usual macOS disk ignores it), after `..` and `.` are removed.
    public static func check(bundlePath: String, extraTemporary: [String] = []) -> InstallLocation {
        let path = normalize(bundlePath)
        if path.split(separator: "/").contains(where: { $0.lowercased() == "apptranslocation" }) { return .translocated }
        for root in temporaryRoots + extraTemporary.map(normalize) where !root.isEmpty && root != "/" {
            let r = root.lowercased()
            if path == r || path.hasPrefix(r + "/") { return .temporary }
        }
        return .ok
    }

    static func normalize(_ path: String) -> String {
        var parts: [Substring] = []
        for part in path.split(separator: "/", omittingEmptySubsequences: true) {
            if part == "." { continue }
            if part == ".." { _ = parts.popLast(); continue }
            parts.append(part)
        }
        return "/" + parts.joined(separator: "/")
            .lowercased()
    }
}
