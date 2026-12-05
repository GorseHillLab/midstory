import Foundation

// JSON models for the routes of docs/design/native-apps.md, section 2. The models for pair, proof, hello, summary, asks,
// answer, dismiss, changes, undo, targets and note match what `midstory/lookout/api.py` sends (the golden files in
// tests/fixtures/api/ are decoded by the tests). The voice-note models and `ActionResponse` (the answer to the voice-note
// actions) match it too: the golden files voice-*.json come from `midstory/lookout/api.py`.

public enum APIError: Error, Equatable, LocalizedError {
    /// The server's own `{"error": ...}` sentence.
    case server(status: Int, message: String)
    case transport(String)
    case decoding(String)
    case wrongSchema(found: String, expected: String)
    case insecureBase(String)
    case serverNotProven
    /// The server took the one-time pairing code but could not prove it is the Lookout.
    case pairingNotProven
    /// The pairing request went to an address that is not a Tailscale address (or the address is unknown): the token was thrown away.
    case notOnTailscale
    case invalidArgument(String)

    public var errorDescription: String? {
        switch self {
        case .server(_, let message): return message
        case .transport(let message): return message
        case .decoding(let message): return message
        case .wrongSchema(let found, let expected): return "The Mac answered with \(found), not \(expected). Update Midstory on both sides."
        case .insecureBase(let message): return message
        case .serverNotProven: return "This server could not prove it is your Lookout, so the phone did not send it the token."
        case .pairingNotProven:
            return "This server could not prove it is your Lookout. The one-time pairing code was already sent to it, so make a new code on your Mac and run `midstory lookout devices` to check which devices are paired."
        case .notOnTailscale:
            return "The Mac for this code isn't on your Tailscale network, so the phone didn't pair. Scan a code from your own Mac, with Tailscale on."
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
        case "\(PageCodeResponse.schemaName)/1": return try decode(PageCodeResponse.self, from: data)
        case "\(ProofResponse.schemaName)/1": return try decode(ProofResponse.self, from: data)
        case "\(HelloResponse.schemaName)/1": return try decode(HelloResponse.self, from: data)
        case "\(SummaryResponse.schemaName)/1": return try decode(SummaryResponse.self, from: data)
        case "\(AsksResponse.schemaName)/1": return try decode(AsksResponse.self, from: data)
        case "\(AnsweredResponse.schemaName)/1": return try decode(AnsweredResponse.self, from: data)
        case "\(DismissedResponse.schemaName)/1": return try decode(DismissedResponse.self, from: data)
        case "\(UndoneResponse.schemaName)/1": return try decode(UndoneResponse.self, from: data)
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
    public let kernel: String
    public let api: Int

    enum CodingKeys: String, CodingKey { case schema, token, kernel, api; case deviceId = "device_id" }
}

/// A one-time code the paired app takes to its own web view (`POST /api/v1/page-code`): 60 seconds, once.
public struct PageCodeResponse: APIModel {
    public static let schemaName = "midstory.api.page-code"
    public let schema: String
    public let code: String
    /// When the code stops working (UTC, `YYYY-MM-DDTHH:MM:SSZ`).
    public let expires: String
}

public struct ProofResponse: APIModel {
    public static let schemaName = "midstory.api.proof"
    public let schema: String
    /// Hex of the HMAC (the server's key is `proof`).
    public let proof: String
}

public struct HelloResponse: APIModel {
    public static let schemaName = "midstory.api.hello"
    public let schema: String
    public let kernel: String
    public let api: Int
    public let deviceId: String
    public let name: String
    /// True when the request came from the Mac itself.
    public let isLocal: Bool

    enum CodingKeys: String, CodingKey { case schema, kernel, api, name; case deviceId = "device_id"; case isLocal = "local" }
}

public struct SummaryResponse: APIModel {
    public static let schemaName = "midstory.api.summary"
    public let schema: String
    public let waiting: Int
    public let blocking: Int
    /// The status text (a sentence, then the jobs table).
    public let status: String
    public let allWell: Bool
    /// ISO time of the newest change, or nil when there is none.
    public let newestChange: String?
    /// The Lookout's colour theme, one of the six `OrganizerTheme` names. Optional: an older Lookout does not send it.
    public let theme: String?

    /// The theme to draw the apps' own screens in; missing or unknown means `system`.
    public var organizerTheme: OrganizerTheme { OrganizerTheme(name: theme) }

    enum CodingKeys: String, CodingKey {
        case schema, waiting, blocking, status, theme
        case allWell = "all_well"
        case newestChange = "newest_change"
    }
}

// MARK: asks

public struct AskOption: Decodable, Equatable, Sendable {
    public let id: String
    public let label: String
    public let recommended: Bool
}

/// One file's change in an apply plan: a unified diff of the file at `path`.
public struct PlanDiff: Decodable, Equatable, Sendable {
    public let path: String
    public let diff: String
}

/// The plan an apply question would run. `ok` false means it could not be shown, so "yes" is refused.
public struct AskPlan: Decodable, Equatable, Sendable {
    public let ok: Bool
    public let diffs: [PlanDiff]
}

public struct Ask: Decodable, Equatable, Sendable {
    public let id: String
    /// The compare-and-set value an answer must send back.
    public let nonce: String
    /// `question` or `card`.
    public let kind: String
    public let title: String
    public let body: String
    /// Empty for a card.
    public let options: [AskOption]
    /// True when a job is held up until this is answered.
    public let blocks: Bool
    public let created: String
    public let expires: String
    /// Only an apply question has a plan; nil otherwise.
    public let plan: AskPlan?
    /// The option ids that make the Mac apply a change (empty for any other question). Absent from a Mac that doesn't say.
    public let applies: [String]?
    /// A spoken draft reply waiting for Send; absent when there is none.
    public let draft: AskDraft?
}

extension Ask {
    /// The options the phone must not offer, because the Mac would apply a change it can't show. Exactly the options in `applies`
    /// when the plan can't be shown. A Mac that doesn't say which options apply (no `applies` field) gets every option blocked, rather
    /// than a guess; the person can answer on the Mac.
    public var blockedOptionIds: Set<String> {
        guard plan?.ok == false else { return [] }
        return applies.map(Set.init) ?? Set(options.map(\.id))
    }
}

/// A voice note's transcript kept as a draft reply to a question. Nothing is answered until the person sends it.
public struct AskDraft: Decodable, Equatable, Sendable {
    public let noteId: String
    public let text: String

    enum CodingKeys: String, CodingKey {
        case noteId = "note_id"
        case text
    }
}

public struct AsksResponse: APIModel {
    public static let schemaName = "midstory.api.asks"
    public let schema: String
    public let asks: [Ask]
}

/// `POST /api/v1/asks/<id>/answer`.
public struct AnsweredResponse: APIModel {
    public static let schemaName = "midstory.api.answered"
    public let schema: String
    public let id: String
}

/// `POST /api/v1/asks/<id>/dismiss`.
public struct DismissedResponse: APIModel {
    public static let schemaName = "midstory.api.dismissed"
    public let schema: String
    public let id: String
}

/// `POST /api/v1/changes/<run_id>/undo`.
public struct UndoneResponse: APIModel {
    public static let schemaName = "midstory.api.undone"
    public let schema: String
    public let runId: String

    enum CodingKeys: String, CodingKey { case schema; case runId = "run_id" }
}

/// Answers to the voice-note actions `to-today`, `discard` and `send`: `ok`, a sentence, the note's new `state` (`added`,
/// `discarded` or `answered`) and, for `to-today`, the run id of the change (null otherwise). Matches the golden files.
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
    /// `apply` or `undo`.
    public let kind: String
    public let summary: String
    public let module: String
    /// ISO time of the change.
    public let at: String
    /// How many files it touched.
    public let files: Int
    /// True when the person made the change themselves.
    public let person: Bool
    public let canUndo: Bool
    /// Where a person's change came from (`cli`, `lookout`, `app-iphone`, ...); null for a job's change and older records.
    public let via: String?

    enum CodingKeys: String, CodingKey {
        case kind, summary, module, at, files, person, via
        case runId = "run_id"
        case canUndo = "can_undo"
    }
}

public struct ChangesResponse: APIModel {
    public static let schemaName = "midstory.api.changes"
    public let schema: String
    public let changes: [Change]
}

/// `GET /api/v1/targets`: what a note can be tied to. Checked against the server's golden file `targets.json`.
public struct TargetAsk: Decodable, Equatable, Sendable {
    public let id: String
    public let title: String
    /// `question` or `card`.
    public let kind: String
}

public struct TargetLine: Decodable, Equatable, Sendable {
    /// `path@` and 8 hex characters.
    public let item: String
    public let path: String
    public let text: String
    /// True only for lines of the Commitments list, the one note a reword can change.
    public let canReword: Bool

    enum CodingKeys: String, CodingKey { case item, path, text; case canReword = "can_reword" }
}

public struct TargetsResponse: APIModel {
    public static let schemaName = "midstory.api.targets"
    public let schema: String
    public let asks: [TargetAsk]
    /// At most 50.
    public let lines: [TargetLine]
}

/// `POST /api/v1/note`: a detail is added at once (`run_id` names the change, for undo); a reword is kept as a request
/// (`kept`) for the next Commitments run. Checked against the server's golden file `note.json`.
public struct NoteResponse: APIModel {
    public static let schemaName = "midstory.api.note"
    public let schema: String
    /// `detail` or `reword`.
    public let intent: String
    public let runId: String?
    public let kept: Bool

    enum CodingKeys: String, CodingKey { case schema, intent, kept; case runId = "run_id" }
}

/// `GET` (and the answer to `PUT`) `/api/v1/voice-notes/<id>`: its state and, once done, its transcript and change id. The
/// server shows the device-made fields (`made`, `target`, `intent`) and its own (`device`, `received`, `state`, `transcript`,
/// `engine`, `change`, `request`, and `reason` for a held or failed note). While a question's note is a `draft_reply`, the
/// `transcript` is the draft to show under the question with Send.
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
    public let intent: String?
    public let target: VoiceNoteTarget?
    /// One sentence from the Mac for a `held` or `failed` note (or a try that will be repeated).
    public let reason: String?
    /// The Mac's proof that it stored these bytes (see `Receipt`), on the answer to an upload and on `GET` of a note.
    public let receipt: String?
}
