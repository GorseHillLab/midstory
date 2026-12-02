import Foundation

/// Whether the Mac app's updater may start, from the two build settings that reach its Info.plist (`SPARKLE_FEED_URL`,
/// `SPARKLE_PUBLIC_KEY`). With either one missing or unusable the updater never starts and "Check for Updates…" is disabled
/// with the reason in its tooltip. Nothing else about the app changes.
public enum UpdateSettings: Equatable, Sendable {
    case ready(feed: URL)
    case off(reason: String)

    /// `debug` is true only in a Debug build: it is the one place `http://127.0.0.1` (the local update test) is accepted.
    /// Everywhere else the feed must be HTTPS. A key is Sparkle's public EdDSA key: 32 bytes in base64.
    public static func evaluate(feedURL: String?, publicKey: String?, debug: Bool) -> UpdateSettings {
        let feed = (feedURL ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        let key = (publicKey ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        if feed.isEmpty { return .off(reason: "This build has no update feed (SPARKLE_FEED_URL is not set in Signing.local.xcconfig).") }
        if key.isEmpty { return .off(reason: "This build has no update signing key (SPARKLE_PUBLIC_KEY is not set in Signing.local.xcconfig).") }
        guard let data = Data(base64Encoded: key), data.count == 32 else {
            return .off(reason: "The update signing key (SPARKLE_PUBLIC_KEY) is not a public EdDSA key.")
        }
        guard let url = URL(string: feed), let scheme = url.scheme?.lowercased(), let host = url.host, !host.isEmpty else {
            return .off(reason: "The update feed address (SPARKLE_FEED_URL) is not a web address.")
        }
        if url.user != nil || url.password != nil { return .off(reason: "The update feed address must not carry a login.") }
        if scheme == "https" { return .ready(feed: url) }
        if scheme == "http", debug, host == "127.0.0.1" { return .ready(feed: url) }
        return .off(reason: "Updates need an https feed address (SPARKLE_FEED_URL).")
    }

    public var feed: URL? { if case .ready(let u) = self { return u } else { return nil } }

    /// The one feed address the updater may use: the address `evaluate` checked, or nil when the updater is off. Sparkle reads
    /// `SUFeedURL` from the user defaults before the Info.plist, so anything that can write the app's defaults could point the
    /// updater elsewhere; the app's updater delegate answers with this string instead, and clears the stored value at start.
    public var feedURLString: String? { feed?.absoluteString }
    public var reason: String? { if case .off(let r) = self { return r } else { return nil } }
}

/// After an update the first launch rewrites the version stamp the way `schedule install` does, so the Lookout, the tick and
/// `voice process` see the change, exit cleanly, and launchd starts them on the new code.
public enum ServiceStamp {
    public enum Decision: Equatable, Sendable { case rewrite, nothing }

    /// What this build is: its version, its build number and the hash of the kernel package inside it, so a rebuilt runtime with
    /// the same version number still counts as new.
    public static func current(version: String, build: String, packageHash: String?) -> String {
        "\(version)|\(build)|\(packageHash ?? "")"
    }

    /// `recorded` is what the app stored after its last rewrite (nil: never). Only a home whose services are installed is touched.
    public static func decide(current: String, recorded: String?, servicesInstalled: Bool) -> Decision {
        guard servicesInstalled else { return .nothing }
        return recorded == current ? .nothing : .rewrite
    }
}
