import Foundation

public enum PairingLinkError: Error, Equatable, LocalizedError {
    case malformed
    case notHTTPS
    case userInfo
    case port
    case badHost
    /// The host is a valid https host that doesn't end in `.ts.net`. The app shows the host and asks, then parses again with
    /// `allowOtherHosts: true`.
    case otherHost(String)
    case badCode

    public var errorDescription: String? {
        switch self {
        case .malformed: return "That isn't a Midstory pairing link."
        case .notHTTPS: return "Pairing links must use https://."
        case .userInfo: return "A pairing link with a user name or password in it isn't accepted."
        case .port: return "A pairing link with its own port number isn't accepted."
        case .badHost: return "That pairing link's host name isn't valid."
        case .otherHost(let h): return "\(h) is not a Tailscale name (.ts.net)."
        case .badCode: return "That pairing code has characters a code never has."
        }
    }
}

public struct PairingLink: Equatable, Sendable {
    /// `https://<host>`, no path.
    public let base: URL
    public let host: String
    public let code: String
    /// True when the host ends in `.ts.net`.
    public let isTailscaleHost: Bool

    /// Accepts `midstory-pair:v1?url=<https base>&code=<code>` (the QR payload) and `https://<host>/pair/<code>` (the pasted link).
    public static func parse(_ text: String, allowOtherHosts: Bool = false) throws -> PairingLink {
        let s = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !s.isEmpty, s.utf8.count <= 2048, s.allSatisfy({ $0.isASCII && !$0.isWhitespace && !$0.isNewline }) else {
            throw PairingLinkError.malformed
        }
        if s.lowercased().hasPrefix("midstory-pair:") { return try parseQR(s, allowOtherHosts) }
        if s.lowercased().hasPrefix("https://") || s.lowercased().hasPrefix("http://") { return try parseLink(s, allowOtherHosts) }
        throw PairingLinkError.malformed
    }

    private static func parseQR(_ s: String, _ allow: Bool) throws -> PairingLink {
        guard let c = URLComponents(string: s), c.scheme?.lowercased() == "midstory-pair", c.path == "v1", c.fragment == nil,
              c.host == nil, c.user == nil else { throw PairingLinkError.malformed }
        let items = c.queryItems ?? []
        guard items.count == 2, Set(items.map(\.name)) == ["url", "code"],
              let urlText = items.first(where: { $0.name == "url" })?.value,
              let code = items.first(where: { $0.name == "code" })?.value else { throw PairingLinkError.malformed }
        let (base, host) = try parseBase(urlText, allow)
        try checkCode(code)
        return PairingLink(base: base, host: host, code: code, isTailscaleHost: isTailscale(host))
    }

    private static func parseLink(_ s: String, _ allow: Bool) throws -> PairingLink {
        guard let c = URLComponents(string: s) else { throw PairingLinkError.malformed }
        guard c.query == nil, c.fragment == nil else { throw PairingLinkError.malformed }
        let parts = c.path.split(separator: "/", omittingEmptySubsequences: false).map(String.init)
        // "/pair/<code>" or "/pair/<code>/"
        guard parts.count >= 3, parts[0] == "", parts[1] == "pair", parts.count == 3 || (parts.count == 4 && parts[3] == "") else {
            throw PairingLinkError.malformed
        }
        let originText = originOf(s)
        let (base, host) = try parseBase(originText, allow)
        try checkCode(parts[2])
        return PairingLink(base: base, host: host, code: parts[2], isTailscaleHost: isTailscale(host))
    }

    private static func parseBase(_ text: String, _ allow: Bool) throws -> (URL, String) {
        guard text.allSatisfy({ $0.isASCII && !$0.isWhitespace }), let c = URLComponents(string: text) else {
            throw PairingLinkError.malformed
        }
        guard c.scheme?.lowercased() == "https" else { throw PairingLinkError.notHTTPS }
        let authority = authorityOf(text)
        if authority.contains("@") || c.user != nil || c.password != nil { throw PairingLinkError.userInfo }
        if authority.contains("[") { throw PairingLinkError.badHost }
        if let colon = authority.firstIndex(of: ":") {
            guard authority[authority.index(after: colon)...] == "443" else { throw PairingLinkError.port }
        }
        guard c.query == nil, c.fragment == nil, c.path.isEmpty || c.path == "/" else { throw PairingLinkError.malformed }
        let hostPart = authority.split(separator: ":", maxSplits: 1, omittingEmptySubsequences: false).first.map(String.init) ?? ""
        guard let rawHost = c.host, rawHost.lowercased() == hostPart.lowercased(), validHostName(rawHost) else { throw PairingLinkError.badHost }
        let host = rawHost.lowercased()
        if !isTailscale(host) && !allow { throw PairingLinkError.otherHost(host) }
        var out = URLComponents()
        out.scheme = "https"
        out.host = host
        guard let url = out.url else { throw PairingLinkError.malformed }
        return (url, host)
    }

    /// The text between `scheme://` and the first `/`, `?` or `#`.
    static func authorityOf(_ text: String) -> String {
        guard let r = text.range(of: "://") else { return "" }
        return String(text[r.upperBound...].prefix(while: { $0 != "/" && $0 != "?" && $0 != "#" }))
    }

    static func originOf(_ text: String) -> String {
        guard let r = text.range(of: "://") else { return "" }
        return String(text[..<r.upperBound]) + authorityOf(text)
    }

    static func isTailscale(_ host: String) -> Bool {
        host.hasSuffix(".ts.net") && host.count > ".ts.net".count
    }

    /// Letters, digits, hyphens and dots; at least two labels; no IP literals.
    static func validHostName(_ host: String) -> Bool {
        let h = host.lowercased()
        guard h.utf8.count <= 253 else { return false }
        let labels = h.split(separator: ".", omittingEmptySubsequences: false)
        guard labels.count >= 2 else { return false }
        for l in labels {
            guard !l.isEmpty, l.utf8.count <= 63, !l.hasPrefix("-"), !l.hasSuffix("-"),
                  l.allSatisfy({ $0.isASCII && ($0.isLetter || $0.isNumber || $0 == "-") }) else { return false }
        }
        // An all-numeric last label is an IP address, not a name.
        if labels.last!.allSatisfy({ $0.isNumber }) { return false }
        return true
    }

    /// The code is `token_urlsafe`: letters, digits, `-` and `_`. 8 to 128 characters.
    static func checkCode(_ code: String) throws {
        guard (8...128).contains(code.utf8.count),
              code.allSatisfy({ $0.isASCII && ($0.isLetter || $0.isNumber || $0 == "-" || $0 == "_") }) else {
            throw PairingLinkError.badCode
        }
    }
}
