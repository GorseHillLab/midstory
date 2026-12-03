import Foundation

/// What the kernel's commands print for the app (`--json`). The shapes match `midstory/cli/background.py`.

/// `midstory lookout pair --json`.
public struct PairCode: Decodable, Equatable, Sendable {
    public let link: String
    public let code: String
    public let baseURL: String
    public let kind: String
    public let expiresAt: String

    enum CodingKeys: String, CodingKey {
        case link, code, kind
        case baseURL = "base_url"
        case expiresAt = "expires_at"
    }

    /// The Lookout on this Mac, for the app's own pairing: the printed base when it is plain loopback `http`, else (the Lookout
    /// has a Tailscale name, so the printed base is `https`) `http://127.0.0.1:<defaultPort>`. The code is spent on this Mac, and
    /// only a local request is given a `browser` token.
    public func localOrigin(defaultPort: Int) -> Origin {
        if let url = URL(string: baseURL), let o = Origin(url), o.scheme == "http", o.host == "127.0.0.1" { return o }
        return .loopback(port: defaultPort)
    }

    /// What a phone's QR holds, or nil when the Lookout has no Tailscale (`https`) name, so there is nothing a phone could reach.
    public var qrPayload: String? {
        guard let url = URL(string: baseURL), url.scheme?.lowercased() == "https", url.query == nil else { return nil }
        var allowed = CharacterSet.alphanumerics
        allowed.insert(charactersIn: "-._~")
        guard let base = baseURL.addingPercentEncoding(withAllowedCharacters: allowed),
              let c = code.addingPercentEncoding(withAllowedCharacters: allowed) else { return nil }
        return "midstory-pair:v1?url=\(base)&code=\(c)"
    }
}

/// `midstory lookout pair --json --revoke CODE`.
public struct RevokeResult: Decodable, Equatable, Sendable { public let revoked: Bool }

/// One line of `midstory lookout devices --json` (a plain array; never a token or a hash).
public struct DeviceRecord: Decodable, Equatable, Sendable {
    public let id: String
    public let label: String
    public let name: String
    public let kind: String
    public let platform: String
    public let paired: String
    public let lastSeen: String

    enum CodingKeys: String, CodingKey {
        case id, label, name, kind, platform, paired
        case lastSeen = "last_seen"
    }
}

/// The first line of `midstory setup --app`: `{"link": "http://127.0.0.1:<port>/setup/<code>", "port": <port>}`. The process keeps
/// running after it.
public struct SetupLink: Decodable, Equatable, Sendable {
    public let link: String
    public let port: Int

    /// The setup link, only when it is exactly the loopback origin it names (a link to anywhere else is never loaded).
    public var url: URL? {
        guard let url = URL(string: link), let o = Origin(url), o == .loopback(port: port), url.path.hasPrefix("/setup/") else { return nil }
        return url
    }
}

public enum CLIOutput {
    public enum ParseError: Error, Equatable { case noJSON }

    /// The first non-empty line that is a JSON object, ignoring any other text the command printed.
    static func firstJSONLine(_ text: String) -> Data? {
        for line in text.split(whereSeparator: \.isNewline) {
            let t = line.trimmingCharacters(in: .whitespaces)
            if t.hasPrefix("{") || t.hasPrefix("[") { return Data(t.utf8) }
        }
        return nil
    }

    public static func pairCode(_ stdout: String) throws -> PairCode {
        guard let d = firstJSONLine(stdout) else { throw ParseError.noJSON }
        return try JSONDecoder().decode(PairCode.self, from: d)
    }

    public static func revoke(_ stdout: String) throws -> RevokeResult {
        guard let d = firstJSONLine(stdout) else { throw ParseError.noJSON }
        return try JSONDecoder().decode(RevokeResult.self, from: d)
    }

    /// `devices --json` is pretty-printed over many lines, so the whole output is decoded, not one line.
    public static func devices(_ stdout: String) throws -> [DeviceRecord] {
        guard let start = stdout.firstIndex(of: "[") else { throw ParseError.noJSON }
        return try JSONDecoder().decode([DeviceRecord].self, from: Data(stdout[start...].utf8))
    }

    public static func setupLink(_ firstLine: String) throws -> SetupLink {
        guard let d = firstJSONLine(firstLine) else { throw ParseError.noJSON }
        return try JSONDecoder().decode(SetupLink.self, from: d)
    }

    /// Devices in `after` that weren't in `before`, apps and windows alike: "A device just paired: <name>".
    public static func newDevices(before: [DeviceRecord], after: [DeviceRecord]) -> [DeviceRecord] {
        let known = Set(before.map(\.id))
        return after.filter { !known.contains($0.id) }
    }

    /// `midstory lookout tailscale --json`. It prints its JSON for every outcome (and exits 1 for all but `ok`), so the text is
    /// read whatever the exit status was.
    public static func tailscaleSetup(_ stdout: String) throws -> TailscaleSetup {
        guard let d = firstJSONLine(stdout) else { throw ParseError.noJSON }
        return try JSONDecoder().decode(TailscaleSetup.self, from: d)
    }
}

/// `midstory lookout tailscale --json`: one status word and one plain sentence.
public struct TailscaleSetup: Decodable, Equatable, Sendable {
    public let status: String
    public let message: String
    public let host: String?
    public let base: String?
    public let link: String?

    /// The only page the app opens for `needs_enabling`: an `https://login.tailscale.com/` address, nothing else.
    public static let enableHost = "login.tailscale.com"
    /// Tailscale's download page, for `not_installed`.
    public static let downloadURL = URL(string: "https://tailscale.com/download")!

    public var isOK: Bool { status == "ok" }

    /// The link to open, only when it is `https` on exactly `login.tailscale.com` (no user name, no other port).
    public var enableURL: URL? {
        guard status == "needs_enabling", let text = link, let url = URL(string: text),
              url.scheme?.lowercased() == "https", url.host?.lowercased() == Self.enableHost,
              url.user == nil, url.port == nil,
              text.unicodeScalars.allSatisfy({ $0.value > 0x20 && $0.value < 0x7F }) else { return nil }  // printable ASCII only
        return url
    }

    /// Which extra button the view shows under the sentence.
    public enum Extra: Equatable, Sendable { case none, openTailscalePage(URL), downloadTailscale }

    public var extra: Extra {
        if let url = enableURL { return .openTailscalePage(url) }
        return status == "not_installed" ? .downloadTailscale : .none
    }
}
