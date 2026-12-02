import Foundation

// JSON models for the routes of docs/design/native-apps.md, section 2. Written from the design before the golden files
// existed: every field the design doesn't pin down is optional, and each guessed key is noted in the brief's report.

public enum APIError: Error, Equatable, LocalizedError {
    /// The server's own `{"error": ...}` sentence.
    case server(status: Int, message: String)
    case transport(String)
    case decoding(String)
    case wrongSchema(found: String, expected: String)
    case insecureBase(String)
    case serverNotProven
    case invalidArgument(String)

    public var errorDescription: String? {
        switch self {
        case .server(_, let message): return message
        case .transport(let message): return message
        case .decoding(let message): return message
        case .wrongSchema(let found, let expected): return "The Mac answered with \(found), not \(expected). Update Midstory on both sides."
        case .insecureBase(let message): return message
        case .serverNotProven: return "This server could not prove it is your Lookout, so no secret was sent."
        case .invalidArgument(let message): return message
        }
    }
}

/// Anything the API returns with a `schema` field.
public protocol APIModel: Decodable, Sendable {
    /// The part before the `/`, e.g. `midstory.api.paired`.
    static var schemaName: String { get }
    /// The version after the `/`.
    static var schemaVersion: Int { get }
}

extension APIModel {
    public static var schemaVersion: Int { 1 }
}

private struct SchemaProbe: Decodable { let schema: String? }

public enum APICodec {
    public static func schemaField(of data: Data) -> String? {
        (try? JSONDecoder().decode(SchemaProbe.self, from: data))?.schema
    }

    /// Decodes `T` after checking its `schema` field (`<name>/<version>`).
    public static func decode<T: APIModel>(_ type: T.Type, from data: Data) throws -> T {
        let expected = "\(T.schemaName)/\(T.schemaVersion)"
        guard let found = schemaField(of: data) else {
            throw APIError.decoding("The Mac's answer has no schema field (expected \(expected)).")
        }
        guard found == expected else { throw APIError.wrongSchema(found: found, expected: expected) }
        do {
            return try JSONDecoder().decode(T.self, from: data)
        } catch {
            throw APIError.decoding("The Mac's answer (\(expected)) couldn't be read: \(error)")
        }
    }

    /// Decodes by looking at the `schema` field. Used to check every golden file.
    public static func decodeAny(_ data: Data) throws -> Any {
        guard let schema = schemaField(of: data) else { throw APIError.decoding("no schema field") }
        switch schema {
        case "\(PairedResponse.schemaName)/1": return try decode(PairedResponse.self, from: data)
        case "\(ProofResponse.schemaName)/1": return try decode(ProofResponse.self, from: data)
        case "\(HelloResponse.schemaName)/1": return try decode(HelloResponse.self, from: data)
        case "\(SummaryResponse.schemaName)/1": return try decode(SummaryResponse.self, from: data)
        case "\(AsksResponse.schemaName)/1": return try decode(AsksResponse.self, from: data)
        case "\(ActionResponse.schemaName)/1": return try decode(ActionResponse.self, from: data)
        case "\(ChangesResponse.schemaName)/1": return try decode(ChangesResponse.self, from: data)
        case "\(TargetsResponse.schemaName)/1": return try decode(TargetsResponse.self, from: data)
        case "\(NoteResponse.schemaName)/1": return try decode(NoteResponse.self, from: data)
        case "\(VoiceNoteStatus.schemaName)/1": return try decode(VoiceNoteStatus.self, from: data)
        default: throw APIError.decoding("unknown schema \(schema)")
        }
    }
}

// MARK: JSON value (for parts the design leaves open, such as diffs)

public enum JSONValue: Codable, Equatable, Sendable {
    case null
    case bool(Bool)
    case number(Double)
    case string(String)
    case array([JSONValue])
    case object([String: JSONValue])

    public init(from decoder: Decoder) throws {
        let c = try decoder.singleValueContainer()
        if c.decodeNil() { self = .null }
        else if let v = try? c.decode(Bool.self) { self = .bool(v) }
        else if let v = try? c.decode(Double.self) { self = .number(v) }
        else if let v = try? c.decode(String.self) { self = .string(v) }
        else if let v = try? c.decode([JSONValue].self) { self = .array(v) }
        else { self = .object(try c.decode([String: JSONValue].self)) }
    }

    public func encode(to encoder: Encoder) throws {
        var c = encoder.singleValueContainer()
        switch self {
        case .null: try c.encodeNil()
        case .bool(let v): try c.encode(v)
        case .number(let v): try c.encode(v)
        case .string(let v): try c.encode(v)
        case .array(let v): try c.encode(v)
        case .object(let v): try c.encode(v)
        }
    }
}

// MARK: pair, proof, hello, summary

public struct PairedResponse: APIModel {
    public static let schemaName = "midstory.api.paired"
    public let schema: String
    public let token: String
    public let deviceId: String
    public let kernel: String?
    public let api: Int?

    enum CodingKeys: String, CodingKey { case schema, token, kernel, api; case deviceId = "device_id" }
}

public struct ProofResponse: APIModel {
    public static let schemaName = "midstory.api.proof"
    public let schema: String
    /// Hex of the HMAC. GUESSED key name: `hmac`.
    public let hmac: String
}

public struct HelloResponse: APIModel {
    public static let schemaName = "midstory.api.hello"
    public let schema: String
    public let kernel: String?
    public let api: Int?
    public let deviceId: String?
    public let name: String?
    public let local: Bool?

    enum CodingKeys: String, CodingKey { case schema, kernel, api, name, local; case deviceId = "device_id" }
}

public struct SummaryResponse: APIModel {
    public static let schemaName = "midstory.api.summary"
    public let schema: String
    public let waiting: Int?
    public let blocking: Int?
    /// The quiet status line.
    public let status: String?
    /// Time of the newest change.
    public let newestChange: String?

    enum CodingKeys: String, CodingKey { case schema, waiting, blocking, status; case newestChange = "newest_change" }
}

// MARK: asks

public struct AskOption: Decodable, Equatable, Sendable {
    public let id: String
    public let label: String

    public init(from decoder: Decoder) throws {
        // A bare string, or an object with `id`/`label`/`value`/`text`.
        if let s = try? decoder.singleValueContainer().decode(String.self) {
            id = s; label = s; return
        }
        let c = try decoder.container(keyedBy: Keys.self)
        let ident = try c.decodeIfPresent(String.self, forKey: .id) ?? c.decodeIfPresent(String.self, forKey: .value)
        let text = try c.decodeIfPresent(String.self, forKey: .label) ?? c.decodeIfPresent(String.self, forKey: .text)
        guard let some = ident ?? text else {
            throw DecodingError.dataCorruptedError(forKey: .id, in: c, debugDescription: "an option needs an id or a label")
        }
        id = ident ?? some
        label = text ?? some
    }

    enum Keys: String, CodingKey { case id, value, label, text }
}

public struct AskPlan: Decodable, Equatable, Sendable {
    public let ok: Bool
    public let diffs: [JSONValue]?
}

public struct Ask: Decodable, Equatable, Sendable {
    public let id: String
    public let nonce: String?
    public let title: String
    public let body: String?
    public let options: [AskOption]?
    public let blocks: JSONValue?
    public let created: String?
    public let expires: String?
    /// `question` or `card`.
    public let kind: String?
    /// A draft reply from a voice note. GUESSED key name: `draft`.
    public let draft: String?
    public let plan: AskPlan?
}

public struct AsksResponse: APIModel {
    public static let schemaName = "midstory.api.asks"
    public let schema: String
    public let asks: [Ask]
}

/// Answers to `answer`, `dismiss`, `undo`, `to-today` and `discard`: the design gives no body, so everything is optional.
public struct ActionResponse: APIModel {
    public static let schemaName = "midstory.api.result"
    public let schema: String
    public let ok: Bool?
    public let message: String?
    public let state: String?
    public let change: String?
}

// MARK: changes, targets, notes

public struct Change: Decodable, Equatable, Sendable {
    public let runId: String
    public let summary: String?
    public let time: String?
    public let person: Bool?
    public let undoable: Bool?

    enum CodingKeys: String, CodingKey { case summary, time, person, undoable; case runId = "run_id" }
}

public struct ChangesResponse: APIModel {
    public static let schemaName = "midstory.api.changes"
    public let schema: String
    public let changes: [Change]
}

public struct TargetAsk: Decodable, Equatable, Sendable {
    public let id: String
    public let title: String
    public let kind: String?
}

public struct TargetLine: Decodable, Equatable, Sendable {
    /// `path@` and 8 hex characters.
    public let item: String
    public let path: String?
    public let text: String
}

public struct TargetsResponse: APIModel {
    public static let schemaName = "midstory.api.targets"
    public let schema: String
    public let asks: [TargetAsk]?
    public let lines: [TargetLine]?
}

public struct NoteResponse: APIModel {
    public static let schemaName = "midstory.api.note"
    public let schema: String
    public let state: String?
    public let change: String?
    public let message: String?
}

/// `GET /api/v1/voice-notes/<id>`: its state and, once done, its transcript and change id. Also what the server keeps in
/// `note.json` (schema `midstory.voice-note/1`). GUESSED: the route uses the stored note's schema.
public struct VoiceNoteStatus: APIModel {
    public static let schemaName = "midstory.voice-note"
    public let schema: String
    public let id: String
    public let state: String
    public let transcript: String?
    public let change: String?
    public let request: String?
    public let engine: String?
    public let received: String?
    public let made: String?
    public let device: String?
}
