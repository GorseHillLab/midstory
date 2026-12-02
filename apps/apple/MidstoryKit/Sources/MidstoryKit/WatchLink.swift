import Foundation

// The wire shapes between the watch and the phone (design, section 3): the note's metadata as a small property-list dictionary
// (for `WCSession.transferFile`), the item list the phone sends as the application context, and the status updates the phone
// sends back with `transferUserInfo`. Pure values: nothing here talks to WatchConnectivity.

// MARK: what the watch can send

/// What a watch note can be for. There are exactly two. A draft reply is something the Mac makes for a question from a *detail*
/// note, and the person sends it from the phone: the watch has no intent, no action and no wire field for answering anything.
public enum WatchIntent: String, CaseIterable, Sendable {
    case detail, reword
    public var voiceIntent: VoiceNoteIntent { self == .detail ? .detail : .reword }
}

public enum WatchRecording {
    public static let maxSeconds = VoiceNoteBody.maxSeconds
    public static let sampleRate = 16_000
    public static let channels = 1
    public static let bitRate = 32_000
    /// A note shorter than this is a slip of the thumb, not a note.
    public static let minSeconds = 0.5
}

/// The countdown shown while recording: 2 minutes, and the recording stops on its own at zero.
public struct RecordingCountdown: Equatable, Sendable {
    public let limit: Double
    public init(limit: Double = WatchRecording.maxSeconds) { self.limit = limit }
    public func remaining(elapsed: Double) -> Double { max(0, limit - max(0, elapsed)) }
    public func isDone(elapsed: Double) -> Bool { elapsed >= limit }
    /// "1:59" style text.
    public func text(elapsed: Double) -> String {
        let s = Int(remaining(elapsed: elapsed).rounded(.up))
        return "\(s / 60):" + String(format: "%02d", s % 60)
    }
}

// MARK: the metadata dictionary

extension VoiceNoteMetadata {
    static let watchKeys: Set<String> = ["schema", "id", "made", "kind", "ref", "intent", "bytes", "sha256", "seconds"]

    /// The metadata as a property list of strings and numbers, for `transferFile(_:metadata:)`.
    public func watchDictionary(timeZone: TimeZone = .current) -> [String: Any] {
        var d: [String: Any] = [
            "schema": Self.schema, "id": id, "made": Self.format(made, in: timeZone),
            "kind": target.kind.rawValue, "ref": target.reference, "intent": intent.rawValue,
            "bytes": body.bytes, "sha256": body.sha256,
        ]
        if let s = body.seconds { d["seconds"] = s }
        return d
    }

    /// The phone's reading of what the watch sent. Strict: an unknown key, a wrong type, a text body or any intent other than the two
    /// notes can have is refused. (The watch is not trusted any more than a stolen token is: the Mac checks everything again.)
    public init(watchDictionary d: [String: Any]) throws {
        guard Set(d.keys).isSubset(of: Self.watchKeys) else { throw VoiceNoteError.badMetadata("unknown field") }
        guard d["schema"] as? String == Self.schema else { throw VoiceNoteError.badMetadata("schema") }
        guard let id = d["id"] as? String, let madeText = d["made"] as? String, let made = Self.parse(madeText),
              let kindText = d["kind"] as? String, let kind = VoiceNoteTarget.Kind(rawValue: kindText),
              let ref = d["ref"] as? String, let intentText = d["intent"] as? String,
              let intent = WatchIntent(rawValue: intentText)?.voiceIntent,
              let bytes = d["bytes"] as? Int, let sha = d["sha256"] as? String else { throw VoiceNoteError.badMetadata("fields") }
        var seconds: Double?
        if let raw = d["seconds"] {
            guard let s = (raw as? Double) ?? (raw as? Int).map(Double.init) else { throw VoiceNoteError.badMetadata("seconds") }
            seconds = s
        }
        try self.init(id: id, made: made, target: VoiceNoteTarget(kind: kind, reference: ref), intent: intent,
                      body: VoiceNoteBody(type: VoiceNoteBody.audioType, bytes: bytes, sha256: sha, seconds: seconds))
    }
}

// MARK: the item list (application context)

public struct WatchItem: Equatable, Sendable {
    public let kind: VoiceNoteTarget.Kind
    public let reference: String
    public let label: String
    public let canReword: Bool

    public var target: VoiceNoteTarget { VoiceNoteTarget(kind: kind, reference: reference) }
    public init(kind: VoiceNoteTarget.Kind, reference: String, label: String, canReword: Bool = false) {
        self.kind = kind
        self.reference = reference
        self.label = label
        self.canReword = canReword && kind == .line
    }
}

/// What the phone tells the watch it can attach notes to: latest state only, at most 20 items, short labels.
public struct WatchContext: Equatable, Sendable {
    public static let schema = "midstory.watch-context/1"
    public static let maxItems = 20
    public static let maxLabel = 60

    public let items: [WatchItem]
    public init(items: [WatchItem]) { self.items = Array(items.prefix(Self.maxItems)) }

    /// Waiting questions first, then cards, then lines (at most 20 in all).
    public init(targets: TargetsResponse) {
        let questions = targets.asks.filter { $0.kind != "card" }
        let cards = targets.asks.filter { $0.kind == "card" }
        var items: [WatchItem] = []
        for a in questions { items.append(WatchItem(kind: .question, reference: a.id, label: Self.shorten(a.title))) }
        for a in cards { items.append(WatchItem(kind: .card, reference: a.id, label: Self.shorten(a.title))) }
        for l in targets.lines { items.append(WatchItem(kind: .line, reference: l.item, label: Self.shorten(l.text), canReword: l.canReword)) }
        self.init(items: items)
    }

    /// The list to send the watch now. A phone that isn't paired (after "Forget this Mac") sends an empty list, so the watch doesn't
    /// keep offering labels from a Mac that is forgotten; a paired phone with no targets yet sends nothing.
    public static func forPhone(paired: Bool, targets: TargetsResponse?) -> WatchContext? {
        guard paired else { return WatchContext(items: []) }
        return targets.map { WatchContext(targets: $0) }
    }

    static func shorten(_ text: String) -> String {
        let one = text.split(whereSeparator: { $0.isWhitespace }).joined(separator: " ")
        guard one.count > maxLabel else { return one }
        return String(one.prefix(maxLabel - 1)) + "…"
    }

    public var dictionary: [String: Any] {
        ["schema": Self.schema, "items": items.map { i -> [String: Any] in
            ["kind": i.kind.rawValue, "ref": i.reference, "label": i.label, "reword": i.canReword]
        }]
    }

    /// Reads what the phone sent; anything that doesn't fit is left out, and at most 20 items are kept.
    public init?(dictionary d: [String: Any]) {
        guard d["schema"] as? String == Self.schema, let raw = d["items"] as? [[String: Any]] else { return nil }
        var items: [WatchItem] = []
        for r in raw {
            guard let k = r["kind"] as? String, let kind = VoiceNoteTarget.Kind(rawValue: k), let ref = r["ref"] as? String,
                  let label = r["label"] as? String, !ref.isEmpty, ref.utf8.count <= 300 else { continue }
            items.append(WatchItem(kind: kind, reference: ref, label: Self.shorten(label), canReword: r["reword"] as? Bool ?? false))
        }
        self.init(items: items)
    }
}

// MARK: status back to the watch

/// What the watch shows under a note.
public enum WatchNoteStatus: String, Codable, CaseIterable, Sendable {
    /// Still on the watch, waiting to go to the phone.
    case onWatch
    /// The phone has it.
    case onPhone
    /// The phone has it and can't reach the Mac yet.
    case waitingForMac
    /// The Mac has it and is writing it down.
    case onMac
    case added
    case kept
    case waitingForYes
    case held
    case failed
    case dropped
    /// Undelivered for more than 7 days. Kept until the person deletes it.
    case notDelivered

    public var words: String {
        switch self {
        case .onWatch: return "Waiting on your watch"
        case .onPhone: return "Sent to your phone"
        case .waitingForMac: return "On your phone, waiting for your Mac"
        case .onMac: return "On your Mac"
        case .added: return "Added on your Mac"
        case .kept: return "Kept for the next Commitments run"
        case .waitingForYes: return "A draft is waiting on your phone"
        case .held: return "Held: see your phone"
        case .failed: return "Failed: see your phone"
        case .dropped: return "Dropped"
        case .notDelivered: return "Not delivered"
        }
    }

    /// Progress only moves forward: a late "sent to phone" never hides "added".
    var rank: Int {
        switch self {
        case .onWatch, .notDelivered: return 0
        case .onPhone, .waitingForMac: return 1
        case .onMac: return 2
        case .added, .kept, .waitingForYes, .held, .failed, .dropped: return 3
        }
    }

    public var isFinal: Bool { rank == 3 }

    /// What the phone says about one watch note, from its outbox state and the Mac's state for it (design, section 5).
    public static func from(outbox: OutboxState?, server: String?) -> WatchNoteStatus {
        switch server {
        case "received", "transcribing": return .onMac
        case "added", "answered": return .added
        case "kept": return .kept
        case "draft_reply": return .waitingForYes
        case "held": return .held
        case "failed": return .failed
        case "discarded", "declined": return .dropped
        default: break
        }
        switch outbox {
        case .delivered?: return .onMac
        case .rejected?: return .held
        case .waitingForMac?, .needsPairing?: return .waitingForMac
        default: return .onPhone
        }
    }
}

/// One status for one note: a small property-list dictionary for `transferUserInfo`.
public struct WatchStatusUpdate: Equatable, Sendable {
    public static let schema = "midstory.watch-status/1"
    public let id: String
    public let status: WatchNoteStatus
    public init(id: String, status: WatchNoteStatus) {
        self.id = id
        self.status = status
    }
    public var dictionary: [String: Any] { ["schema": Self.schema, "id": id, "state": status.rawValue] }
    public init?(dictionary d: [String: Any]) {
        guard d["schema"] as? String == Self.schema, let id = d["id"] as? String, VoiceNoteID.isValid(id),
              let s = d["state"] as? String, let status = WatchNoteStatus(rawValue: s) else { return nil }
        self.init(id: id, status: status)
    }
}
