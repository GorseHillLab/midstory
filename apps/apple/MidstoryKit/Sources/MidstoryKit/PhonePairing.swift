import Foundation

/// What the phone shows before it pairs: the host, so the person can tell it from an attacker's. Only `.ts.net` hosts get this far
/// (an attacker's QR would send the person's voice audio to the attacker's server). The app never calls
/// `PairingLink.parse(_, allowOtherHosts: true)`: another host is a refusal, not a question.
public struct PairingPrompt: Equatable, Sendable {
    public let host: String
    public let base: URL
    public let code: String

    /// Takes a scanned QR payload (`midstory-pair:v1?...`) or a pasted link (`https://<host>/pair/<code>`).
    /// - Throws: `PairingLinkError` (`.otherHost` for a host that isn't `.ts.net`).
    public static func from(_ text: String) throws -> PairingPrompt {
        let link = try PairingLink.parse(text)
        guard link.isTailscaleHost else { throw PairingLinkError.otherHost(link.host) }
        return PairingPrompt(host: link.host, base: link.base, code: link.code)
    }

    public var question: String { "Pair this phone with \(host)? Only say yes if that is your own Mac." }

    /// The tailnet part of a host: `<machine>.<tailnet>.ts.net` gives `<tailnet>.ts.net`. Another tailnet's Mac can look like yours,
    /// so the prompt spells this part out.
    public static func tailnet(of host: String) -> String {
        let labels = host.split(separator: ".").map(String.init)
        return labels.count > 3 ? labels.suffix(3).joined(separator: ".") : host
    }

    /// What the alert says. When the phone is already paired it says plainly that this replaces that Mac, and shows both names with
    /// their tailnets, so a code for someone else's Mac can't pass for your own.
    public func message(replacing current: URL?) -> String {
        var text = "This phone will pair with\n\(host)\n(tailnet \(Self.tailnet(of: host)))"
        if let current = current, let old = current.host, current != base {
            text += "\n\nThis replaces\n\(old)\n(tailnet \(Self.tailnet(of: old)))."
            text += " Notes made for that Mac wait on this phone until you send or delete them."
        }
        text += "\n\nOnly continue if that is your own Mac."
        return text
    }
}

public struct PairedPhone: Equatable, Sendable {
    public let base: URL
    public let deviceId: String
    public let kernel: String
}

public enum PhonePairing {
    /// The keychain account of a Lookout's token is its base address.
    public static func account(for base: URL) -> String { base.absoluteString }

    /// Spends the code (`POST /api/v1/pair`, platform `iphone`), checks that the server can prove it is the Lookout, and only then
    /// keeps the token. A server that fails the proof leaves nothing in the keychain.
    public static func pair(_ prompt: PairingPrompt, transport: HTTPTransport, store: TokenStore,
                            deviceName: String, appVersion: String) async throws -> PairedPhone {
        let anonymous = try APIClient(base: prompt.base, transport: transport)
        let paired = try await anonymous.pair(code: prompt.code, name: deviceName, platform: "iphone", appVersion: appVersion)
        let client = try APIClient(base: prompt.base, token: paired.token, transport: transport)
        // Whatever goes wrong here (a refused proof, a 404, bad JSON, a dropped connection) the code is already spent: one message.
        do { try await client.proveServer() } catch { throw APIError.pairingNotProven }
        try store.saveToken(paired.token, forAccount: account(for: prompt.base))
        return PairedPhone(base: prompt.base, deviceId: paired.deviceId, kernel: paired.kernel)
    }

    /// The page that pairs the phone's own web view (the "pages" step). The Lookout's pages know browsers by a cookie only the
    /// server can set; this link, made with `midstory lookout pair`, is the one way to get one. It must be on the host already paired.
    public static func pagesPairURL(_ text: String, pairedBase: URL) throws -> URL {
        let link = try PairingLink.parse(text)
        guard link.isTailscaleHost, link.base == pairedBase else {
            throw PairingLinkError.otherHost(link.host)
        }
        return pairedBase.appendingPathComponent("pair").appendingPathComponent(link.code)
    }
}
