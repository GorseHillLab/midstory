import Foundation

/// Where the Mac app's web view may go (design, section 1, "Navigation policy"). The web view holds a cookie for `127.0.0.1`,
/// and a cookie for a host is sent to every port on it, so the view may load only the exact origin (scheme, host and port) of
/// the Lookout. Everything else goes to the default browser, or nowhere.
public struct Origin: Equatable, Sendable {
    public let scheme: String
    public let host: String
    public let port: Int

    public init(scheme: String, host: String, port: Int) {
        self.scheme = scheme.lowercased()
        self.host = host.lowercased()
        self.port = port
    }

    /// The origin of an `http` or `https` URL with no user name or password. Anything else has no origin.
    public init?(_ url: URL) {
        guard let scheme = url.scheme?.lowercased(), scheme == "http" || scheme == "https",
              let host = url.host?.lowercased(), !host.isEmpty, url.user == nil, url.password == nil else { return nil }
        self.init(scheme: scheme, host: host, port: url.port ?? (scheme == "https" ? 443 : 80))
    }

    /// The Lookout on this Mac: `http://127.0.0.1:<port>`.
    public static func loopback(port: Int) -> Origin { Origin(scheme: "http", host: "127.0.0.1", port: port) }

    public var url: URL? {
        var c = URLComponents()
        c.scheme = scheme
        c.host = host
        c.port = port
        return c.url
    }
}

public enum NavigationDecision: Equatable, Sendable {
    /// Load it in the web view.
    case allow
    /// Hand it to the default browser; the web view does not load it.
    case openInBrowser
    /// Neither: `file:`, `javascript:`, `data:` and the like are dropped, never opened by anything.
    case block
}

public enum NavigationPolicy {
    /// `localhost` is not `127.0.0.1`, another port is not this port, and a URL with a user name is not this origin.
    public static func decide(_ url: URL?, allowed: Origin) -> NavigationDecision {
        guard let url = url else { return .block }
        if url.absoluteString.lowercased() == "about:blank" { return .allow }
        guard let scheme = url.scheme?.lowercased() else { return .block }
        guard scheme == "http" || scheme == "https" else { return .block }
        if let origin = Origin(url), origin == allowed { return .allow }
        return .openInBrowser
    }
}
