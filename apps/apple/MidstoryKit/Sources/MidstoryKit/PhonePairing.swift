import Foundation

/// What the phone shows before it pairs: the host and its tailnet, so the person can tell it from a stranger's. A `.ts.net` name does
/// NOT mean "on your tailnet": anyone can publish a `.ts.net` name on the internet (Tailscale Funnel), so a stranger's QR code or link
/// passes the host check. What protects the person is these prompts: pair only with a code your own Mac is showing right now, and a
/// second, explicit question when the tailnet differs from the one this phone was paired with. The app never calls
/// `PairingLink.parse(_, allowOtherHosts: true)`: a host that isn't `.ts.net` is a refusal, not a question.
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

    /// The sentence every pairing confirm carries.
    public static let ownMacWarning = "Pair only with a code your own Mac is showing right now. A code or link from anyone else, even one that looks right, would let them read what you record."

    /// What the first alert says. When the phone is already paired it says plainly that this replaces that Mac, and shows both names
    /// with their tailnets.
    public func message(replacing current: URL?) -> String {
        var text = "This phone will pair with\n\(host)\n(tailnet \(Self.tailnet(of: host)))"
        if let current = current, let old = current.host, current != base {
            text += "\n\nThis replaces\n\(old)\n(tailnet \(Self.tailnet(of: old)))."
            text += " Notes made for that Mac wait on this phone until you send or delete them."
        }
        text += "\n\n" + Self.ownMacWarning
        return text
    }

    /// The last paired host to remember: the stored one, else the host of the paired address (a phone paired on a build that never
    /// wrote it). Nil when neither is known.
    public static func lastHost(stored: String?, pairedBase: URL?) -> String? {
        if let stored = stored, !stored.isEmpty { return stored }
        return pairedBase?.host
    }

    /// The tailnet this phone was paired with before: the current Mac's, else the last one's (kept after "Forget this Mac").
    /// Nil for a first pairing.
    public static func referenceTailnet(current: URL?, lastHost: String?) -> String? {
        if let host = current?.host { return tailnet(of: host) }
        return lastHost.map { tailnet(of: $0) }
    }

    /// True when this pairing points at a different tailnet than the current or last pairing. A first pairing has none to differ from.
    public func isDifferentTailnet(current: URL?, lastHost: String?) -> Bool {
        guard let reference = Self.referenceTailnet(current: current, lastHost: lastHost) else { return false }
        return reference != Self.tailnet(of: host)
    }

    /// The second, explicit question for a different tailnet; nil when the tailnet is the same or this is a first pairing. It names
    /// both tailnets. The alert makes Cancel, the safe choice, the default.
    public func secondQuestion(current: URL?, lastHost: String?) -> String? {
        guard let reference = Self.referenceTailnet(current: current, lastHost: lastHost),
              reference != Self.tailnet(of: host) else { return nil }
        return "This code is for the tailnet \(Self.tailnet(of: host)), but this phone was paired with the tailnet \(reference). "
            + "Your own Mac is normally on the same tailnet as before. Continue only if you have moved to a new tailnet yourself."
    }

    /// How many confirmations the person goes through: one, or two for a different tailnet.
    public func steps(current: URL?, lastHost: String?) -> Int { secondQuestion(current: current, lastHost: lastHost) == nil ? 1 : 2 }
}

public struct PairedPhone: Equatable, Sendable {
    public let base: URL
    public let deviceId: String
    public let kernel: String
}

/// Passes requests on and remembers whether every reply came from a Tailscale address. No reply yet counts as not.
final class AddressRecordingTransport: HTTPTransport, @unchecked Sendable {
    private let inner: HTTPTransport
    private let lock = NSLock()
    private var seen = 0
    private var bad = 0

    init(_ inner: HTTPTransport) { self.inner = inner }

    var allOnTailscale: Bool { lock.lock(); defer { lock.unlock() }; return seen > 0 && bad == 0 }

    func send(_ request: HTTPRequest) async throws -> HTTPResponse {
        let response = try await inner.send(request)
        lock.lock()
        seen += 1
        if !TailscaleAddress.isTailscale(response.remoteAddress) { bad += 1 }
        lock.unlock()
        return response
    }
}

public enum PhonePairing {
    /// The keychain account of a Lookout's token is its base address.
    public static func account(for base: URL) -> String { base.absoluteString }

    /// Spends the code (`POST /api/v1/pair`, platform `iphone`), checks that the connection went to a Tailscale address (a stranger's
    /// public `.ts.net` name resolves to a public one) and that the server can prove it is the Lookout, and only then keeps the
    /// token. Either failure leaves nothing in the keychain and the current pairing untouched. An unknown address fails the same way.
    public static func pair(_ prompt: PairingPrompt, transport: HTTPTransport, store: TokenStore,
                            deviceName: String, appVersion: String) async throws -> PairedPhone {
        let recorder = AddressRecordingTransport(transport)
        let anonymous = try APIClient(base: prompt.base, transport: recorder)
        let paired = try await anonymous.pair(code: prompt.code, name: deviceName, platform: "iphone", appVersion: appVersion)
        // The code is spent either way; the token is dropped unless the request went to a Tailscale address.
        guard recorder.allOnTailscale else { throw APIError.notOnTailscale }
        let client = try APIClient(base: prompt.base, token: paired.token, transport: recorder)
        // Whatever goes wrong here (a refused proof, a 404, bad JSON, a dropped connection) the code is already spent: one message.
        do { try await client.proveServer() } catch { throw APIError.pairingNotProven }
        guard recorder.allOnTailscale else { throw APIError.notOnTailscale }
        try store.saveToken(paired.token, forAccount: account(for: prompt.base))
        return PairedPhone(base: prompt.base, deviceId: paired.deviceId, kernel: paired.kernel)
    }
}
