import Foundation

/// The voice upload as the iPhone makes it (design, sections 2, 3 and 5): `PUT /api/v1/voice-notes/<id>` with the audio as its body.
/// The request is built here, in plain code, so it can be tested without a phone; the app hands it to a background `URLSession`
/// (`uploadTask(with:fromFile:)`) with the audio file as the body.
/// Set to `watch` on an upload whose recording came from the watch, so the Mac can tell it from a phone's own (`voice-watch`).
public let voiceNoteOriginHeader = "X-Midstory-Origin"

public enum UploadRequest {
    /// What the background session needs: the request (no body: the file is the body) and the file's length.
    /// - Throws: for a base that isn't `https://`, a bad id, a text body (typed text goes through `note`), or a header over 4 KB.
    public static func make(base: URL, token: String, metadata: VoiceNoteMetadata, fromWatch: Bool = false,
                            timeZone: TimeZone = .current) throws -> HTTPRequest {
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
        var headers = [
            "Authorization": "Bearer \(token)",
            voiceNoteMetadataHeader: header,
            "Content-Type": VoiceNoteBody.audioType,
            "Content-Length": String(metadata.body.bytes),
            "Accept": "application/json",
        ]
        if fromWatch { headers[voiceNoteOriginHeader] = "watch" }
        return HTTPRequest(url: url, method: "PUT", headers: headers, body: nil)
    }

    /// What an upload's answer means for the outbox. A 2xx counts as delivery only when it is the Lookout's record of this note and
    /// carries a receipt (`Receipt`) that verifies against this phone's own token and the note's own digest: the Mac proves it holds
    /// the exact bytes. A 2xx without a good receipt (a captive portal's page, an old Mac, a wrong digest) is treated as "couldn't
    /// confirm with the Mac" and retried; the audio stays.
    public static func outcome(status: Int, body: Data, for item: OutboxItem, token: String) -> UploadOutcome {
        guard (200..<300).contains(status) else { return .response(status: status, sha256: nil) }
        guard let note = try? APICodec.decode(VoiceNoteStatus.self, from: body) else {
            return .unreachable("The reply didn't come from your Mac.")
        }
        guard note.id == item.id, Receipt.verify(token: token, id: item.id, sha256: item.sha256, receipt: note.receipt) else {
            return .unreachable("Your Mac's reply didn't confirm the recording, so it was kept and will be sent again.")
        }
        return .response(status: status, sha256: item.sha256)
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
