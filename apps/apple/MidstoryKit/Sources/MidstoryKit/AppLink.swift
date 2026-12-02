import Foundation

/// The links that open the iPhone app: `midstory://asks/<id>` (one question) and `midstory://` (the waiting list; what a private
/// notification sends). A link carries an ask id and nothing else (design, section 4): never a secret, a host or a pairing code.
/// Anything else is refused, so another app can't steer the app with a crafted link.
public enum AppLink: Equatable, Sendable {
    case waitingList
    case ask(String)

    public static let scheme = "midstory"

    public static func parse(_ url: URL) -> AppLink? {
        guard url.scheme?.lowercased() == scheme,
              let c = URLComponents(url: url, resolvingAgainstBaseURL: false),
              c.user == nil, c.password == nil, c.port == nil, c.query == nil, c.fragment == nil else { return nil }
        let host = c.host ?? ""
        let parts = c.path.split(separator: "/", omittingEmptySubsequences: false).map(String.init)
        if host.isEmpty {
            // `midstory://` (or `midstory:///`) alone.
            return c.path.isEmpty || c.path == "/" ? .waitingList : nil
        }
        guard host.lowercased() == "asks", parts.count == 2, parts[0] == "", VoiceNoteID.isValid(parts[1]) else { return nil }
        return .ask(parts[1])
    }

    public static func parse(_ text: String) -> AppLink? {
        URL(string: text).flatMap { parse($0) }
    }
}
