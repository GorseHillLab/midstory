import Foundation

/// Tells whether the address a connection actually used is a Tailscale address. A `.ts.net` name is not proof of that: anyone can
/// publish one on the internet (Tailscale Funnel), and it then resolves to a public address. A Mac on a Tailscale network is reached
/// at `100.64.0.0/10` (IPv4) or `fd7a:115c:a1e0::/48` (IPv6), so the phone keeps a pairing token only when the pairing request went
/// to an address in one of those ranges.
public enum TailscaleAddress {
    /// True for an address inside `100.64.0.0/10` or `fd7a:115c:a1e0::/48`, or the IPv4-mapped IPv6 form of a `100.64.0.0/10`
    /// address (`::ffff:100.64.0.1`). Accepts brackets and a zone id (`[fd7a:115c:a1e0::1%en0]`). Anything else, including nil, empty
    /// or garbage, is false: the check fails closed.
    public static func isTailscale(_ address: String?) -> Bool {
        guard var text = address?.trimmingCharacters(in: .whitespacesAndNewlines), !text.isEmpty else { return false }
        if text.hasPrefix("["), text.hasSuffix("]") { text = String(text.dropFirst().dropLast()) }
        if let zone = text.firstIndex(of: "%") { text = String(text[..<zone]) }
        guard !text.isEmpty else { return false }

        var v4 = in_addr()
        if inet_pton(AF_INET, text, &v4) == 1 {
            return isTailscaleV4(withUnsafeBytes(of: &v4) { Array($0) })
        }
        var v6 = in6_addr()
        if inet_pton(AF_INET6, text, &v6) == 1 {
            let b = withUnsafeBytes(of: &v6) { Array($0) }
            guard b.count == 16 else { return false }
            if Array(b[0...5]) == [0xfd, 0x7a, 0x11, 0x5c, 0xa1, 0xe0] { return true }
            let mapped = b[0..<10].allSatisfy { $0 == 0 } && b[10] == 0xff && b[11] == 0xff
            return mapped && isTailscaleV4(Array(b[12...15]))
        }
        return false
    }

    private static func isTailscaleV4(_ b: [UInt8]) -> Bool {
        b.count == 4 && b[0] == 100 && (b[1] & 0xC0) == 0x40 // 100.64.0.0 to 100.127.255.255
    }
}
