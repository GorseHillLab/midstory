import Foundation

/// A note id: 128 random bits as 26 lowercase base32 characters (RFC 4648 alphabet `a-z2-7`, no padding), the same format as
/// `midstory/ids.py`.
public enum VoiceNoteID {
    static let alphabet = Array("abcdefghijklmnopqrstuvwxyz234567")

    public static func isValid(_ id: String) -> Bool {
        guard id.utf8.count == 26 else { return false }
        let ok = Set(alphabet)
        guard id.allSatisfy({ ok.contains($0) }) else { return false }
        // 26 characters carry 130 bits; the last character's 2 spare bits are zero for a 128-bit value.
        let last = alphabet.firstIndex(of: id.last!)!
        return last & 0b11 == 0
    }

    public static func make() -> String {
        var generator = SystemRandomNumberGenerator()
        return encode((0..<16).map { _ in UInt8.random(in: 0...255, using: &generator) })
    }

    static func encode(_ bytes: [UInt8]) -> String {
        var out = ""
        var buffer = 0, bits = 0
        for b in bytes {
            buffer = buffer << 8 | Int(b)
            bits += 8
            while bits >= 5 {
                out.append(alphabet[(buffer >> (bits - 5)) & 31])
                bits -= 5
            }
            buffer &= (1 << bits) - 1
        }
        if bits > 0 { out.append(alphabet[(buffer << (5 - bits)) & 31]) }
        return out
    }
}

public enum VoiceNoteError: Error, Equatable, LocalizedError {
    case badID
    case badMetadata(String)
    case tooLarge

    public var errorDescription: String? {
        switch self {
        case .badID: return "That isn't a valid note id."
        case .badMetadata(let why): return "The note's details are not valid: \(why)"
        case .tooLarge: return "The note's details are too large."
        }
    }
}

public struct VoiceNoteTarget: Codable, Equatable, Sendable {
    public enum Kind: String, Codable, Sendable { case line, card, question }
    public let kind: Kind
    /// Item id (`path@` + 8 hex) for a line; the ask id for a card or a question.
    public let reference: String

    public static func line(item: String) -> VoiceNoteTarget { .init(kind: .line, reference: item) }
    public static func card(id: String) -> VoiceNoteTarget { .init(kind: .card, reference: id) }
    public static func question(id: String) -> VoiceNoteTarget { .init(kind: .question, reference: id) }

    public init(kind: Kind, reference: String) {
        self.kind = kind
        self.reference = reference
    }

    enum CodingKeys: String, CodingKey { case kind, item, id }

    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        kind = try c.decode(Kind.self, forKey: .kind)
        reference = try c.decode(String.self, forKey: kind == .line ? .item : .id)
    }

    public func encode(to encoder: Encoder) throws {
        var c = encoder.container(keyedBy: CodingKeys.self)
        try c.encode(kind, forKey: .kind)
        try c.encode(reference, forKey: kind == .line ? .item : .id)
    }
}

public enum VoiceNoteIntent: String, Codable, Sendable { case detail, reword }

public struct VoiceNoteBody: Codable, Equatable, Sendable {
    public static let audioType = "audio/mp4"
    public static let textType = "text/plain"
    public static let maxBytes = 4 * 1024 * 1024
    public static let maxSeconds = 120.0

    public let type: String
    public let bytes: Int
    public let sha256: String
    public let seconds: Double?

    public init(type: String, bytes: Int, sha256: String, seconds: Double? = nil) {
        self.type = type
        self.bytes = bytes
        self.sha256 = sha256
        self.seconds = seconds
    }
}

/// What the device sends in a header, and the device-side part of the server's `note.json` (design, section 5). The server
/// fields (`device`, `received`, `state`, ...) are never sent by a device.
public struct VoiceNoteMetadata: Equatable, Sendable {
    public static let schema = "midstory.voice-note/1"
    public static let maxEncodedBytes = 4096

    public let id: String
    public let made: Date
    public let target: VoiceNoteTarget
    public let intent: VoiceNoteIntent
    public let body: VoiceNoteBody

    public init(id: String, made: Date, target: VoiceNoteTarget, intent: VoiceNoteIntent, body: VoiceNoteBody) throws {
        self.id = id
        self.made = made
        self.target = target
        self.intent = intent
        self.body = body
        try validate()
    }

    func validate() throws {
        guard VoiceNoteID.isValid(id) else { throw VoiceNoteError.badID }
        guard !target.reference.isEmpty, target.reference.utf8.count <= 300 else { throw VoiceNoteError.badMetadata("target") }
        guard body.type == VoiceNoteBody.audioType || body.type == VoiceNoteBody.textType else {
            throw VoiceNoteError.badMetadata("body type")
        }
        guard body.bytes > 0, body.bytes <= VoiceNoteBody.maxBytes else { throw VoiceNoteError.badMetadata("body size") }
        guard body.sha256.utf8.count == 64, body.sha256.allSatisfy({ $0.isHexDigit && !$0.isUppercase }) else {
            throw VoiceNoteError.badMetadata("sha256")
        }
        if let s = body.seconds, !(s >= 0 && s <= VoiceNoteBody.maxSeconds) { throw VoiceNoteError.badMetadata("seconds") }
        if intent == .reword && target.kind != .line { throw VoiceNoteError.badMetadata("only a line can be reworded") }
    }

    // MARK: wire form

    private struct Wire: Codable {
        let schema: String
        let id: String
        let made: String
        let target: VoiceNoteTarget
        let intent: VoiceNoteIntent
        let body: VoiceNoteBody
    }

    static func format(_ date: Date, in zone: TimeZone) -> String {
        let f = ISO8601DateFormatter()
        f.formatOptions = [.withInternetDateTime]
        f.timeZone = zone
        return f.string(from: date)
    }

    static func parse(_ text: String) -> Date? {
        let f = ISO8601DateFormatter()
        f.formatOptions = [.withInternetDateTime]
        if let d = f.date(from: text) { return d }
        f.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        return f.date(from: text)
    }

    public func encoded(timeZone: TimeZone = .current) throws -> Data {
        let wire = Wire(schema: Self.schema, id: id, made: Self.format(made, in: timeZone), target: target, intent: intent, body: body)
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.sortedKeys, .withoutEscapingSlashes]
        let data = try encoder.encode(wire)
        guard data.count <= Self.maxEncodedBytes else { throw VoiceNoteError.tooLarge }
        return data
    }

    public static func decode(_ data: Data) throws -> VoiceNoteMetadata {
        guard data.count <= maxEncodedBytes else { throw VoiceNoteError.tooLarge }
        let wire: Wire
        do { wire = try JSONDecoder().decode(Wire.self, from: data) } catch {
            throw VoiceNoteError.badMetadata("not readable")
        }
        guard wire.schema == schema else { throw VoiceNoteError.badMetadata("schema") }
        guard let made = parse(wire.made) else { throw VoiceNoteError.badMetadata("made") }
        return try VoiceNoteMetadata(id: wire.id, made: made, target: wire.target, intent: wire.intent, body: wire.body)
    }

    /// base64url JSON without padding, at most 4 KB (before encoding).
    public func headerValue(timeZone: TimeZone = .current) throws -> String {
        try Self.base64url(try encoded(timeZone: timeZone))
    }

    public static func decode(headerValue: String) throws -> VoiceNoteMetadata {
        guard let data = Self.unbase64url(headerValue) else { throw VoiceNoteError.badMetadata("not base64url") }
        return try decode(data)
    }

    static func base64url(_ data: Data) -> String {
        data.base64EncodedString().replacingOccurrences(of: "+", with: "-").replacingOccurrences(of: "/", with: "_")
            .replacingOccurrences(of: "=", with: "")
    }

    static func unbase64url(_ s: String) -> Data? {
        guard s.utf8.count <= maxEncodedBytes * 2 else { return nil }
        guard s.allSatisfy({ $0.isASCII && ($0.isLetter || $0.isNumber || $0 == "-" || $0 == "_") }) else { return nil }
        var t = s.replacingOccurrences(of: "-", with: "+").replacingOccurrences(of: "_", with: "/")
        while t.count % 4 != 0 { t.append("=") }
        return Data(base64Encoded: t)
    }
}
