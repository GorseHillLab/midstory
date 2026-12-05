import XCTest
@testable import MidstoryKit

final class FakeUploader: NoteUploading, @unchecked Sendable {
    private let lock = NSLock()
    private(set) var sent: [String] = []
    var outcomes: [UploadOutcome]
    init(_ outcomes: [UploadOutcome]) { self.outcomes = outcomes }
    func upload(_ item: OutboxItem) async -> UploadOutcome {
        lock.lock(); defer { lock.unlock() }
        sent.append(item.id)
        return outcomes.isEmpty ? .unreachable("none") : outcomes.removeFirst()
    }
}

final class PhoneUploadTests: XCTestCase {
    let base = URL(string: "https://mac-example.tail0000.ts.net")!
    let token = "tok-example-0001"
    let sha = String(repeating: "c", count: 64)

    func meta(id: String = VoiceNoteID.make(), bytes: Int = 482_113, type: String = VoiceNoteBody.audioType,
              target: VoiceNoteTarget = .line(item: "Commitments/Open.md@603515eb")) throws -> VoiceNoteMetadata {
        try VoiceNoteMetadata(id: id, made: Date(timeIntervalSince1970: 1_800_000_000), target: target, intent: .detail,
                              body: VoiceNoteBody(type: type, bytes: bytes, sha256: sha, seconds: 41.2))
    }

    // MARK: the request

    func testUploadRequestHasTheHeaderTheSizeTheIdAndTheLength() throws {
        let m = try meta()
        let r = try UploadRequest.make(base: base, token: token, metadata: m, timeZone: TimeZone(identifier: "UTC")!)
        XCTAssertEqual(r.method, "PUT")
        XCTAssertEqual(r.url.absoluteString, "https://mac-example.tail0000.ts.net/api/v1/voice-notes/\(m.id)")
        XCTAssertEqual(r.header("Authorization"), "Bearer \(token)")
        XCTAssertEqual(r.header("Content-Type"), "audio/mp4")
        XCTAssertEqual(r.header("Content-Length"), "482113")
        XCTAssertNil(r.body, "the audio file is the body (uploadTask fromFile), never held in memory")
        XCTAssertNil(r.header("Origin"))
        XCTAssertNil(r.header("Cookie"))
        let header = try XCTUnwrap(r.header(voiceNoteMetadataHeader))
        XCTAssertLessThanOrEqual(Data(header.utf8).count, VoiceNoteMetadata.maxEncodedBytes * 2)
        let back = try VoiceNoteMetadata.decode(headerValue: header)
        XCTAssertEqual(back.id, m.id)
        XCTAssertEqual(back.body, m.body)
        XCTAssertEqual(back.target, m.target)
    }

    func testTheHeaderIsAtMost4KB() throws {
        let long = String(repeating: "a", count: 300)
        let m = try meta(target: .line(item: long))
        let r = try UploadRequest.make(base: base, token: token, metadata: m)
        let decoded = try XCTUnwrap(VoiceNoteMetadata.unbase64url(try XCTUnwrap(r.header(voiceNoteMetadataHeader))))
        XCTAssertLessThanOrEqual(decoded.count, VoiceNoteMetadata.maxEncodedBytes)
    }

    func testOnlyAWatchNoteSaysItCameFromTheWatch() throws {
        let m = try meta()
        XCTAssertNil(try UploadRequest.make(base: base, token: token, metadata: m).header(voiceNoteOriginHeader))
        XCTAssertEqual(voiceNoteOriginHeader, "X-Midstory-Origin")
        XCTAssertEqual(try UploadRequest.make(base: base, token: token, metadata: m, fromWatch: true).header(voiceNoteOriginHeader), "watch")
    }

    func testABadIdIsRefused() {
        XCTAssertThrowsError(try meta(id: "not-an-id"))
        XCTAssertThrowsError(try meta(id: String(repeating: "A", count: 26)))
    }

    func testOnlyAudioAndOnlyHTTPS() throws {
        XCTAssertThrowsError(try UploadRequest.make(base: base, token: token, metadata: try meta(type: VoiceNoteBody.textType)))
        XCTAssertThrowsError(try UploadRequest.make(base: URL(string: "http://mac-example.tail0000.ts.net")!, token: token, metadata: try meta()))
        XCTAssertThrowsError(try UploadRequest.make(base: URL(string: "http://127.0.0.1:8765")!, token: token, metadata: try meta()),
                             "the phone doesn't send to plain http even on loopback")
    }

    func testTheSameNoteBuildsTheSameRequestForAResend() throws {
        let m = try meta()
        let utc = TimeZone(identifier: "UTC")!
        XCTAssertEqual(try UploadRequest.make(base: base, token: token, metadata: m, timeZone: utc),
                       try UploadRequest.make(base: base, token: token, metadata: m, timeZone: utc))
    }

    // MARK: the answer

    func item(_ id: String) -> OutboxItem {
        OutboxItem(id: id, sha256: sha, bytes: 10, created: Date(), state: .sending, attempts: 0, nextAttempt: nil, lastError: nil, stale: false)
    }

    func recordJSON(_ id: String, receipt: String?) -> Data {
        let r = receipt.map { ",\"receipt\":\"\($0)\"" } ?? ""
        return Data("{\"schema\":\"midstory.voice-note/1\",\"id\":\"\(id)\",\"state\":\"received\"\(r)}".utf8)
    }

    func testOutcomeNeedsTheMacsReceipt() {
        let id = VoiceNoteID.make()
        let good = recordJSON(id, receipt: Receipt.expected(token: token, id: id, sha256: sha))
        XCTAssertEqual(UploadRequest.outcome(status: 201, body: good, for: item(id), token: token), .response(status: 201, sha256: sha))
        XCTAssertEqual(UploadRequest.outcome(status: 200, body: good, for: item(id), token: token), .response(status: 200, sha256: sha))
        let retry = UploadOutcome.unreachable("Your Mac's reply didn't confirm the recording, so it was kept and will be sent again.")
        // A 2xx with no receipt (an old Mac, a stand-in): retried, never delivered.
        XCTAssertEqual(UploadRequest.outcome(status: 200, body: recordJSON(id, receipt: nil), for: item(id), token: token), retry)
        // A receipt for other bytes, another note or another token does not verify.
        for bad in [Receipt.expected(token: token, id: id, sha256: String(repeating: "d", count: 64)),
                    Receipt.expected(token: token, id: VoiceNoteID.make(), sha256: sha),
                    Receipt.expected(token: "another-token", id: id, sha256: sha), "", "zz"] {
            XCTAssertEqual(UploadRequest.outcome(status: 200, body: recordJSON(id, receipt: bad), for: item(id), token: token), retry, bad)
        }
        // Another note's record is not this note's answer.
        let other = VoiceNoteID.make()
        XCTAssertEqual(UploadRequest.outcome(status: 200, body: recordJSON(other, receipt: Receipt.expected(token: token, id: other, sha256: sha)),
                                             for: item(id), token: token), retry)
        // A page that isn't the Lookout's: try again later, don't call it delivered or refused.
        XCTAssertEqual(UploadRequest.outcome(status: 200, body: Data("<html>Wi-Fi login</html>".utf8), for: item(id), token: token),
                       .unreachable("The reply didn't come from your Mac."))
        XCTAssertEqual(UploadRequest.outcome(status: 413, body: Data(), for: item(id), token: token), .response(status: 413, sha256: nil))
    }

    func testAnOutboxKeepsTheAudioWhenTheReplyHasNoReceipt() throws {
        let storage = InMemoryOutboxStorage()
        let o = try Outbox(storage: storage, clock: FakeClock())
        let id = VoiceNoteID.make()
        try o.enqueue(id: id, sha256: sha, bytes: 10)
        try o.record(id: id, outcome: UploadRequest.outcome(status: 200, body: recordJSON(id, receipt: nil), for: o.items[0], token: token))
        XCTAssertEqual(o.items[0].state, .waitingForMac, "retried, not rejected")
        XCTAssertTrue(storage.deletedPayloads.isEmpty)
        let receipt = Receipt.expected(token: token, id: id, sha256: sha)
        try o.retryNow()
        try o.record(id: id, outcome: UploadRequest.outcome(status: 200, body: recordJSON(id, receipt: receipt), for: o.items[0], token: token))
        XCTAssertEqual(o.items[0].state, .delivered)
        XCTAssertEqual(storage.deletedPayloads, [id])
    }

    /// One receipt computed by the Lookout's `voice.receipt_for`, kept in tests/fixtures/receipt-vector.json, which
    /// tests/test_voice.py checks against the Python code; so both sides keep computing the same HMAC.
    func testReceiptMatchesTheServer() throws {
        var url = URL(fileURLWithPath: #filePath)
        var file: URL?
        for _ in 0..<8 {
            url.deleteLastPathComponent()
            let candidate = url.appendingPathComponent("tests/fixtures/receipt-vector.json")
            if FileManager.default.fileExists(atPath: candidate.path) { file = candidate; break }
        }
        guard let file else { throw XCTSkip("tests/fixtures/receipt-vector.json isn't reachable from this checkout") }
        let v = try JSONDecoder().decode([String: String].self, from: Data(contentsOf: file))
        let (tok, id, digest, expected) = (v["token"] ?? "", v["id"] ?? "", v["sha256"] ?? "", v["receipt"] ?? "")
        XCTAssertFalse(expected.isEmpty)
        XCTAssertEqual(Receipt.expected(token: tok, id: id, sha256: digest), expected)
        XCTAssertTrue(Receipt.verify(token: tok, id: id, sha256: digest, receipt: expected))
        XCTAssertFalse(Receipt.verify(token: tok, id: id, sha256: String(repeating: "0", count: 64), receipt: expected))
    }

    // MARK: the outbox walk

    func testRunnerSendsDueNotesAndBacksOff() async throws {
        let storage = InMemoryOutboxStorage()
        let clock = FakeClock()
        let outbox = try Outbox(storage: storage, clock: clock)
        let a = VoiceNoteID.make(), b = VoiceNoteID.make()
        try outbox.enqueue(id: a, sha256: sha, bytes: 10)
        clock.advance(1)
        try outbox.enqueue(id: b, sha256: sha, bytes: 10)
        let uploader = FakeUploader([.unreachable("Tailscale is off"), .response(status: 201, sha256: sha)])
        let runner = OutboxRunner(outbox: outbox, uploader: uploader)
        let first = try await runner.runDue()
        XCTAssertEqual(uploader.sent, [a, b], "oldest first, and a failure doesn't stop the rest")
        XCTAssertEqual(first, OutboxRunner.Report(delivered: 1, waiting: 1, needsPairing: 0, rejected: 0))
        XCTAssertEqual(outbox.items.first { $0.id == a }?.state, .waitingForMac)
        XCTAssertEqual(storage.deletedPayloads, [b], "audio goes only after the Mac confirmed it")
        // Not due again until the backoff passes.
        _ = try await runner.runDue()
        XCTAssertEqual(uploader.sent, [a, b])
        clock.advance(16)
        uploader.outcomes = [.response(status: 200, sha256: sha)]
        let second = try await runner.runDue()
        XCTAssertEqual(second.delivered, 1)
        XCTAssertEqual(uploader.sent, [a, b, a])
    }

    func testResendingAfterADeliveredNoteIsHarmless() async throws {
        let outbox = try Outbox(storage: InMemoryOutboxStorage(), clock: FakeClock())
        let id = VoiceNoteID.make()
        try outbox.enqueue(id: id, sha256: sha, bytes: 10)
        let runner = OutboxRunner(outbox: outbox, uploader: FakeUploader([.response(status: 201, sha256: sha)]))
        _ = try await runner.runDue()
        // The same note enqueued again (the person pressed Send twice) is the same item, already delivered, and sends nothing.
        XCTAssertEqual(try outbox.enqueue(id: id, sha256: sha, bytes: 10).state, .delivered)
        let again = try await runner.runDue()
        XCTAssertEqual(again, OutboxRunner.Report())
    }

    func testANoteTheMacRefusesIsKeptAndNeedsPairingWaits() async throws {
        let outbox = try Outbox(storage: InMemoryOutboxStorage(), clock: FakeClock())
        let a = VoiceNoteID.make(), b = VoiceNoteID.make()
        try outbox.enqueue(id: a, sha256: sha, bytes: 10)
        try outbox.enqueue(id: b, sha256: sha, bytes: 10)
        let runner = OutboxRunner(outbox: outbox, uploader: FakeUploader([.response(status: 413, sha256: nil), .response(status: 401, sha256: nil)]))
        let report = try await runner.runDue()
        XCTAssertEqual(report.rejected + report.needsPairing, 2)
        XCTAssertEqual(outbox.items.count, 2, "nothing is dropped")
    }
}

extension UploadOutcome {
    /// The digest of a `.response`, for tests.
    var digest: String? { if case .response(_, let d) = self { return d }; return nil }
}
