import Foundation

/// The voice upload as the iPhone makes it (design, sections 2, 3 and 5): `PUT /api/v1/voice-notes/<id>` with the audio as its body.
/// The request is built here, in plain code, so it can be tested without a phone; the app hands it to a background `URLSession`
/// (`uploadTask(with:fromFile:)`) with the audio file as the body.
public enum UploadRequest {
    /// What the background session needs: the request (no body: the file is the body) and the file's length.
    /// - Throws: for a base that isn't `https://`, a bad id, a text body (typed text goes through `note`), or a header over 4 KB.
    public static func make(base: URL, token: String, metadata: VoiceNoteMetadata, timeZone: TimeZone = .current) throws -> HTTPRequest {
        guard base.scheme?.lowercased() == "https" else {
            throw APIError.insecureBase("The phone only sends to an https:// address.")
        }
        _ = try BaseURL.validate(base)
        guard VoiceNoteID.isValid(metadata.id) else { throw VoiceNoteError.badID }
        guard metadata.body.type == VoiceNoteBody.audioType else {
            throw VoiceNoteError.badMetadata("the voice upload carries audio only")
        }
        var text = base.absoluteString
        while text.hasSuffix("/") { text.removeLast() }
        guard let url = URL(string: text + "/api/v1/voice-notes/" + metadata.id) else { throw APIError.invalidArgument("Bad address.") }
        let header = try metadata.headerValue(timeZone: timeZone)
        return HTTPRequest(url: url, method: "PUT", headers: [
            "Authorization": "Bearer \(token)",
            voiceNoteMetadataHeader: header,
            "Content-Type": VoiceNoteBody.audioType,
            "Content-Length": String(metadata.body.bytes),
            "Accept": "application/json",
        ], body: nil)
    }

    /// What an upload's answer means for the outbox. The Mac refuses a body whose SHA-256 isn't the one in the header, so a 2xx can
    /// only follow a matching digest: the item's own digest is passed on, provided the answer is the Lookout's note record with this
    /// note's id. Anything else with a 2xx (a captive portal's page, say) is treated as "couldn't reach the Mac" and retried.
    public static func outcome(status: Int, body: Data, for item: OutboxItem) -> UploadOutcome {
        guard (200..<300).contains(status) else { return .response(status: status, sha256: nil) }
        guard let note = try? APICodec.decode(VoiceNoteStatus.self, from: body) else {
            return .unreachable("The reply didn't come from your Mac.")
        }
        return .response(status: status, sha256: note.id == item.id ? item.sha256 : nil)
    }
}

/// Starts one upload and says how it ended. The app's version hands the file to a background session; a test's is a fake.
public protocol NoteUploading: Sendable {
    func upload(_ item: OutboxItem) async -> UploadOutcome
}

/// Walks the outbox. Call it from one actor (the app's main actor), because `Outbox` isn't thread-safe.
public final class OutboxRunner {
    public let outbox: Outbox
    private let uploader: NoteUploading

    public init(outbox: Outbox, uploader: NoteUploading) {
        self.outbox = outbox
        self.uploader = uploader
    }

    public struct Report: Equatable, Sendable {
        public var delivered = 0
        public var waiting = 0
        public var needsPairing = 0
        public var rejected = 0
    }

    /// Sends every note that is due, oldest first. A note that failed waits (the outbox schedules it); the rest still go.
    @discardableResult
    public func runDue() async throws -> Report {
        var report = Report()
        for item in outbox.due() {
            try outbox.markSending(id: item.id)
            let outcome = await uploader.upload(item)
            try outbox.record(id: item.id, outcome: outcome)
            switch outbox.items.first(where: { $0.id == item.id })?.state {
            case .delivered: report.delivered += 1
            case .needsPairing: report.needsPairing += 1
            case .rejected: report.rejected += 1
            default: report.waiting += 1
            }
        }
        return report
    }
}

extension Dictionary where Key == String, Value == NoteRecord {
    /// Records written before the phone recorded a Mac belong to the Mac that was paired when they were made.
    public func stampingLegacy(mac: String?) -> [String: NoteRecord] {
        guard let mac = mac else { return self }
        return mapValues { var r = $0; if r.mac == nil { r.mac = mac }; return r }
    }
}

/// A voice note made on the phone: its id, what it is tied to and what the person said it is for. The outbox doesn't keep the
/// target, and a draft reply must be shown on its question, so the app keeps this small record by note id.
public struct NoteRecord: Codable, Equatable, Sendable {
    public let id: String
    public let target: VoiceNoteTarget
    public let intent: VoiceNoteIntent
    public let made: Date
    public let seconds: Double?
    /// The Mac it was made for (its base address). Absent in older files; see `OutboxItem.mac`.
    public var mac: String?

    public init(id: String, target: VoiceNoteTarget, intent: VoiceNoteIntent, made: Date, seconds: Double?, mac: String? = nil) {
        self.mac = mac
        self.id = id
        self.target = target
        self.intent = intent
        self.made = made
        self.seconds = seconds
    }
}
