import Foundation

/// The web view's own device token: a `browser`-kind token, kept apart from the app's bearer token (design, section 2).
/// The only ways to get one are `BrowserTokenVault.load` and `BrowserTokenVault.fresh` (for the answer to a `browser`-kind
/// pairing), and the only thing that accepts one is `BrowserCookie.make`. There is no function that turns a plain string into a
/// cookie, so the app's bearer token can't reach the web view by accident.
public struct BrowserToken: Equatable, Sendable {
    public let value: String
    fileprivate init(value: String) { self.value = value }
}

public enum BrowserTokenError: Error, Equatable, LocalizedError {
    case notLoopback

    public var errorDescription: String? {
        switch self {
        case .notLoopback: return "The window's cookie is only made for the Lookout on this Mac."
        }
    }
}

/// Keeps the window's token in its own keychain slot, written as `browser:<token>`, so that a token saved any other way (the
/// app's own, which has no prefix) is refused when read back, even if the two slots were ever mixed up.
public struct BrowserTokenVault: Sendable {
    static let prefix = "browser:"
    private let store: TokenStore

    public init(store: TokenStore) { self.store = store }

    /// The keychain account of the window's token for a Lookout base address. It differs from the app's account (the base address).
    public static func account(forBase base: String) -> String { base + "#window" }

    public func save(_ token: BrowserToken, base: String) throws {
        try store.saveToken(Self.prefix + token.value, forAccount: Self.account(forBase: base))
    }

    /// Nil when there is none, or when what is stored isn't marked as a browser token.
    public func load(base: String) throws -> BrowserToken? {
        guard let raw = try store.token(forAccount: Self.account(forBase: base)), raw.hasPrefix(Self.prefix) else { return nil }
        let value = String(raw.dropFirst(Self.prefix.count))
        return value.isEmpty ? nil : BrowserToken(value: value)
    }

    public func delete(base: String) throws { try store.deleteToken(forAccount: Self.account(forBase: base)) }

    /// A token from a pairing the app made with `kind: "browser"` (the caller passes only that answer's token).
    public static func fresh(fromBrowserPairing token: String) -> BrowserToken { BrowserToken(value: token) }
}

public enum BrowserCookie {
    public static let name = "midstory_device"

    /// The `HttpOnly` cookie the window carries: for `127.0.0.1` only, path `/`, `SameSite=Strict`, not `Secure` (the Lookout on
    /// this Mac is plain http). It takes only a `BrowserToken`.
    public static func make(_ token: BrowserToken, for origin: Origin) throws -> HTTPCookie {
        guard origin.host == "127.0.0.1", origin.scheme == "http" else { throw BrowserTokenError.notLoopback }
        let properties: [HTTPCookiePropertyKey: Any] = [
            .name: name,
            .value: token.value,
            .domain: origin.host,
            .path: "/",
            .sameSitePolicy: HTTPCookieStringPolicy.sameSiteStrict,
            HTTPCookiePropertyKey("HttpOnly"): "TRUE",
        ]
        guard let cookie = HTTPCookie(properties: properties) else { throw BrowserTokenError.notLoopback }
        return cookie
    }
}
