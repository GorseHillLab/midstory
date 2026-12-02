import Foundation
import CryptoKit

/// The `proof` check (design, section 2; `api.proof_for` on the server): before sending its token, the app asks
/// `GET /api/v1/proof?c=<challenge>&d=<device id>`. The Lookout answers `{"schema", "proof"}`, the HMAC-SHA-256 of the
/// challenge keyed by the stored token's hash.
///
/// Key = the UTF-8 bytes of the lowercase hex SHA-256 of the token (the exact string the server stores in
/// `lookout-devices.json`), message = the UTF-8 bytes of the challenge string, answer = lowercase hex. The device id is the
/// first 8 characters of that same hash, so the app can work it out from its token. The challenge must be 16 to 128 letters,
/// digits, `-` or `_`.
public enum Proof {
    public static func makeChallenge() -> String {
        var generator = SystemRandomNumberGenerator()
        return (0..<32).map { _ in String(format: "%02x", UInt8.random(in: 0...255, using: &generator)) }.joined()
    }

    /// The hash the server stores for a token (lowercase hex SHA-256 of its UTF-8 bytes).
    public static func tokenHash(_ token: String) -> String {
        SHA256.hash(data: Data(token.utf8)).map { String(format: "%02x", $0) }.joined()
    }

    /// The id the server gives a paired device: the first 8 characters of the token's hash.
    public static func deviceId(token: String) -> String { String(tokenHash(token).prefix(8)) }

    public static func expectedAnswer(token: String, challenge: String) -> String {
        let key = SymmetricKey(data: Data(tokenHash(token).utf8))
        let mac = HMAC<SHA256>.authenticationCode(for: Data(challenge.utf8), using: key)
        return mac.map { String(format: "%02x", $0) }.joined()
    }

    /// True only when `answer` equals the right HMAC. Compared in constant time; anything that isn't 64 hex characters is refused.
    public static func verify(token: String, challenge: String, answer: String) -> Bool {
        guard let given = hexData(answer) else { return false }
        let key = SymmetricKey(data: Data(tokenHash(token).utf8))
        return HMAC<SHA256>.isValidAuthenticationCode(given, authenticating: Data(challenge.utf8), using: key)
    }

    static func hexData(_ s: String) -> Data? {
        let chars = Array(s.utf8)
        guard chars.count == 64 else { return nil }
        var out = Data()
        func nibble(_ c: UInt8) -> UInt8? {
            switch c {
            case 48...57: return c - 48
            case 97...102: return c - 87
            case 65...70: return c - 55
            default: return nil
            }
        }
        var i = 0
        while i < chars.count {
            guard let hi = nibble(chars[i]), let lo = nibble(chars[i + 1]) else { return nil }
            out.append(hi << 4 | lo)
            i += 2
        }
        return out
    }
}

/// The Mac's receipt for a voice note (`midstory.voice.receipt`): lowercase hex HMAC-SHA-256 over `"<id>:<sha256>"`, keyed exactly as
/// the proof is (the UTF-8 bytes of the hex SHA-256 of the token). The phone computes it from its own token and its own digest, so
/// a reply that carries the right one can only come from a Lookout that holds this device's token hash and stored these exact bytes.
public enum Receipt {
    public static func expected(token: String, id: String, sha256: String) -> String {
        let key = SymmetricKey(data: Data(Proof.tokenHash(token).utf8))
        let mac = HMAC<SHA256>.authenticationCode(for: Data("\(id):\(sha256)".utf8), using: key)
        return mac.map { String(format: "%02x", $0) }.joined()
    }

    /// True only for the right receipt (64 hex characters). Compared in constant time.
    public static func verify(token: String, id: String, sha256: String, receipt: String?) -> Bool {
        guard let receipt = receipt, let given = Proof.hexData(receipt) else { return false }
        let key = SymmetricKey(data: Data(Proof.tokenHash(token).utf8))
        return HMAC<SHA256>.isValidAuthenticationCode(given, authenticating: Data("\(id):\(sha256)".utf8), using: key)
    }
}
