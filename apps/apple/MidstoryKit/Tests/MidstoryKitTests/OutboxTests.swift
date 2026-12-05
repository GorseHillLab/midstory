import XCTest
@testable import MidstoryKit

final class FakeClock: Clock, @unchecked Sendable {
    private let lock = NSLock()
    private var t: Date
    init(_ t: Date = Date(timeIntervalSince1970: 1_800_000_000)) { self.t = t }
    func now() -> Date { lock.lock(); defer { lock.unlock() }; return t }
    func advance(_ s: TimeInterval) { lock.lock(); t = t.addingTimeInterval(s); lock.unlock() }
}

final class OutboxTests: XCTestCase {
    let sha = String(repeating: "a", count: 64)
    var storage: InMemoryOutboxStorage!
    var clock: FakeClock!

    override func setUp() {
        storage = InMemoryOutboxStorage()
        clock = FakeClock()
    }

    func box() throws -> Outbox { try Outbox(storage: storage, clock: clock) }
    func newID() -> String { VoiceNoteID.make() }

    func testBackoffDoublesAndCaps() {
        let p = RetryPolicy()
        XCTAssertEqual(p.delay(afterAttempts: 1), 15)
        XCTAssertEqual(p.delay(afterAttempts: 2), 30)
        XCTAssertEqual(p.delay(afterAttempts: 3), 60)
        XCTAssertEqual(p.delay(afterAttempts: 7), 900)
        XCTAssertEqual(p.delay(afterAttempts: 8), 900)
        XCTAssertEqual(p.delay(afterAttempts: 500), 900)
        XCTAssertEqual(p.delay(afterAttempts: 0), 15)
    }

    func testStatesThroughRetryToDelivery() throws {
        let o = try box()
        let id = newID()
        XCTAssertEqual(try o.enqueue(id: id, sha256: sha, bytes: 1000).state, .queued)
        XCTAssertEqual(o.due().map(\.id), [id])
        try o.markSending(id: id)
        XCTAssertEqual(o.items[0].state, .sending)
        XCTAssertTrue(o.due().isEmpty)

        try o.record(id: id, outcome: .unreachable("Tailscale is off"))
        XCTAssertEqual(o.items[0].state, .waitingForMac)
        XCTAssertEqual(o.items[0].attempts, 1)
        XCTAssertTrue(o.due().isEmpty)
        XCTAssertEqual(o.nextWake(), clock.now().addingTimeInterval(15))

        clock.advance(15)
        XCTAssertEqual(o.due().count, 1)
        try o.markSending(id: id)
        try o.record(id: id, outcome: .response(status: 503, sha256: nil))
        XCTAssertEqual(o.items[0].nextAttempt, clock.now().addingTimeInterval(30))

        clock.advance(30)
        try o.markSending(id: id)
        XCTAssertTrue(storage.deletedPayloads.isEmpty)
        try o.record(id: id, outcome: .response(status: 201, sha256: sha))
        XCTAssertEqual(o.items[0].state, .delivered)
        XCTAssertEqual(storage.deletedPayloads, [id])
        XCTAssertTrue(o.due().isEmpty)
    }

    func testIdempotentResend() throws {
        let o = try box()
        let id = newID()
        try o.enqueue(id: id, sha256: sha, bytes: 10)
        try o.enqueue(id: id, sha256: sha, bytes: 10)
        XCTAssertEqual(o.items.count, 1)
        XCTAssertThrowsError(try o.enqueue(id: id, sha256: String(repeating: "b", count: 64), bytes: 10)) {
            XCTAssertEqual($0 as? OutboxError, .conflict)
        }
        // A repeated "delivered" answer changes nothing and deletes nothing twice.
        try o.record(id: id, outcome: .response(status: 200, sha256: sha))
        try o.record(id: id, outcome: .response(status: 200, sha256: sha))
        XCTAssertEqual(storage.deletedPayloads, [id])
        XCTAssertEqual(try o.enqueue(id: id, sha256: sha, bytes: 10).state, .delivered)
    }

    func testDigestMismatchIsNotDelivery() throws {
        let o = try box()
        let id = newID()
        try o.enqueue(id: id, sha256: sha, bytes: 10)
        try o.record(id: id, outcome: .response(status: 200, sha256: String(repeating: "c", count: 64)))
        guard case .rejected = o.items[0].state else { return XCTFail() }
        try o.enqueue(id: newID(), sha256: sha, bytes: 10)
        try o.record(id: o.items[1].id, outcome: .response(status: 200, sha256: nil))
        XCTAssertEqual(o.items[1].state, .waitingForMac, "a 2xx with no receipt is retried, not rejected")
        XCTAssertTrue(storage.deletedPayloads.isEmpty, "the payload stays until the Mac confirms")
    }

    func testDeliveredNotesAreDroppedSevenDaysAfterTheMacConfirmedThemAndUndeliveredNever() throws {
        let o = try box()
        let delivered = newID(), waiting = newID()
        try o.enqueue(id: delivered, sha256: sha, bytes: 10)
        try o.enqueue(id: waiting, sha256: sha, bytes: 10)
        try o.record(id: delivered, outcome: .response(status: 200, sha256: sha))
        XCTAssertNotNil(o.items[0].delivered)
        clock.advance(6 * 24 * 3600)
        XCTAssertEqual(try o.pruneDelivered(), [], "not yet 7 days")
        clock.advance(2 * 24 * 3600)
        XCTAssertEqual(try o.pruneDelivered(), [delivered])
        XCTAssertEqual(o.items.map(\.id), [waiting], "an old undelivered note stays")
        let reopened = try box() // the same on the next launch
        XCTAssertEqual(reopened.items.map(\.id), [waiting])
    }

    func testAnOldDeliveredNoteWithoutADeliveredTimeCountsFromWhenItWasMade() throws {
        let o = try box()
        let id = newID()
        try o.enqueue(id: id, sha256: sha, bytes: 10)
        try o.record(id: id, outcome: .response(status: 200, sha256: sha))
        let data = try JSONEncoder().encode(o.items) // strip the field, as a file from an older build lacks it
        var json = try XCTUnwrap(JSONSerialization.jsonObject(with: data) as? [[String: Any]])
        for i in json.indices { json[i].removeValue(forKey: "delivered") }
        let old = try JSONDecoder().decode([OutboxItem].self, from: JSONSerialization.data(withJSONObject: json))
        XCTAssertNil(old[0].delivered)
        try storage.save(old)
        clock.advance(8 * 24 * 3600)
        XCTAssertEqual(try box().items.count, 0)
    }

    func testForgettingAMacDropsItsDeliveredNotesAndKeepsTheRest() throws {
        let o = try box()
        o.activeMac = "https://mac-example.tail0000.ts.net"
        let done = newID(), pending = newID(), other = newID()
        try o.enqueue(id: done, sha256: sha, bytes: 10)
        try o.enqueue(id: pending, sha256: sha, bytes: 10)
        try o.enqueue(id: other, sha256: sha, bytes: 10, mac: "https://desk-example.tail1111.ts.net")
        try o.record(id: done, outcome: .response(status: 200, sha256: sha))
        XCTAssertEqual(try o.removeDelivered(forMac: "https://mac-example.tail0000.ts.net"), [done])
        XCTAssertEqual(Set(o.items.map(\.id)), [pending, other])
    }

    func testVoiceNotesOffKeepsTheNoteAndIsNotPairAgain() throws {
        let o = try box()
        let id = newID()
        try o.enqueue(id: id, sha256: sha, bytes: 10)
        try o.record(id: id, outcome: .response(status: VoiceOff.status, sha256: nil))
        XCTAssertEqual(VoiceOff.status, 423)
        XCTAssertEqual(o.items[0].state, .waitingForMac, "kept and tried again, never needsPairing or rejected")
        XCTAssertEqual(o.items[0].lastError, VoiceOff.sentence)
        XCTAssertTrue(VoiceOff.sentence.contains("Voice notes are off"))
        XCTAssertFalse(VoiceOff.sentence.lowercased().contains("pair"))
        XCTAssertTrue(storage.deletedPayloads.isEmpty, "the audio stays")
        clock.advance(20 * 60)
        XCTAssertTrue(o.due().isEmpty, "never resent by itself, however long it waits")
        XCTAssertNil(o.nextWake(), "no background wake for a paused note")
        try o.retryNow() // foreground, pull to refresh, background refresh
        XCTAssertTrue(o.due().isEmpty, "the automatic retry skips it")
        try o.retryNow(includingVoiceOff: true) // "Try again now"
        XCTAssertEqual(o.due().map(\.id), [id], "it goes again when the person asks")
        try o.record(id: id, outcome: .response(status: 403, sha256: nil))
        XCTAssertEqual(o.items[0].state, .needsPairing, "a real 403 still means pair again")
    }

    func testAPausedNoteDoesNotHoldBackNewOnesAndAnotherFailureUnpausesIt() throws {
        let o = try box()
        let first = newID(), second = newID()
        try o.enqueue(id: first, sha256: sha, bytes: 10)
        try o.record(id: first, outcome: .response(status: VoiceOff.status, sha256: nil))
        try o.enqueue(id: second, sha256: sha, bytes: 10) // a new recording or a watch note
        XCTAssertEqual(o.due().map(\.id), [second], "only the new note is sent")
        XCTAssertTrue(o.isPausedForVoiceOff(o.items[0]))
        // Once the person asks and the Mac is simply unreachable, the ordinary backoff applies again.
        try o.retryNow(includingVoiceOff: true)
        try o.record(id: first, outcome: .unreachable("offline"))
        XCTAssertFalse(o.isPausedForVoiceOff(o.items[0]))
        clock.advance(20 * 60)
        XCTAssertTrue(o.due().map(\.id).contains(first))
    }

    func testAuthAndRefusals() throws {
        let o = try box()
        let a = newID(), b = newID(), c = newID()
        for id in [a, b, c] { try o.enqueue(id: id, sha256: sha, bytes: 10) }
        try o.record(id: a, outcome: .response(status: 401, sha256: nil))
        try o.record(id: b, outcome: .response(status: 413, sha256: nil))
        try o.record(id: c, outcome: .response(status: 429, sha256: nil))
        XCTAssertEqual(o.items[0].state, .needsPairing)
        guard case .rejected = o.items[1].state else { return XCTFail() }
        XCTAssertEqual(o.items[2].state, .waitingForMac)
        XCTAssertTrue(o.due().isEmpty)
        try o.resumeAfterPairing()
        XCTAssertEqual(o.items[0].state, .queued)
        XCTAssertEqual(o.due().map(\.id), [a])
    }

    func testRetryNowKeepsBackoffCount() throws {
        let o = try box()
        let id = newID()
        try o.enqueue(id: id, sha256: sha, bytes: 10)
        try o.record(id: id, outcome: .unreachable("x"))
        try o.record(id: id, outcome: .unreachable("x"))
        try o.retryNow()
        XCTAssertEqual(o.due().count, 1)
        XCTAssertEqual(o.items[0].attempts, 2)
    }

    func testRestartRecoversInterruptedAndKeepsEverything() throws {
        let o = try box()
        let id = newID()
        try o.enqueue(id: id, sha256: sha, bytes: 10)
        try o.markSending(id: id)
        let again = try box()
        XCTAssertEqual(again.items.count, 1)
        XCTAssertEqual(again.items[0].state, .queued)
    }

    func testLimitsNothingDroppedSilently() throws {
        let o = try box()
        XCTAssertThrowsError(try o.enqueue(id: newID(), sha256: sha, bytes: VoiceNoteBody.maxBytes + 1)) { XCTAssertEqual($0 as? OutboxError, .tooLarge) }
        XCTAssertThrowsError(try o.enqueue(id: newID(), sha256: sha, bytes: 10, seconds: 121)) { XCTAssertEqual($0 as? OutboxError, .tooLong) }
        XCTAssertThrowsError(try o.enqueue(id: newID(), sha256: sha, bytes: 10, textCharacters: 2001)) { XCTAssertEqual($0 as? OutboxError, .tooLong) }
        XCTAssertThrowsError(try o.enqueue(id: "bad", sha256: sha, bytes: 10)) { XCTAssertEqual($0 as? OutboxError, .badID) }
        XCTAssertNoThrow(try o.enqueue(id: newID(), sha256: sha, bytes: 10, seconds: 120, textCharacters: 2000))
        for _ in 0..<60 { try o.enqueue(id: newID(), sha256: sha, bytes: 10) }
        XCTAssertEqual(o.items.count, 61)
        XCTAssertTrue(o.isOverLimit)
    }

    func testStaleAfterSevenDaysButKept() throws {
        let o = try box()
        let id = newID()
        try o.enqueue(id: id, sha256: sha, bytes: 10)
        clock.advance(6 * 24 * 3600)
        try o.refreshStale()
        XCTAssertFalse(o.items[0].stale)
        clock.advance(2 * 24 * 3600)
        try o.refreshStale()
        XCTAssertTrue(o.items[0].stale)
        XCTAssertEqual(o.items.count, 1)
        XCTAssertTrue(storage.deletedPayloads.isEmpty)
        try o.remove(id: id)
        XCTAssertEqual(storage.deletedPayloads, [id])
        XCTAssertThrowsError(try o.remove(id: id))
    }

    func testStateIsCodable() throws {
        let item = OutboxItem(id: newID(), sha256: sha, bytes: 1, created: clock.now(), state: .rejected("no"), attempts: 1,
                              nextAttempt: nil, lastError: nil, stale: false)
        let back = try JSONDecoder().decode(OutboxItem.self, from: JSONEncoder().encode(item))
        XCTAssertEqual(back, item)
    }

    // MARK: a list that can't be read is not an empty list

    func tempFile(_ name: String = "outbox.json") -> URL {
        let dir = FileManager.default.temporaryDirectory.appendingPathComponent("midstory-test-\(UUID().uuidString)")
        try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        return dir.appendingPathComponent(name)
    }

    func testAMissingFileIsAnEmptyListButAnUnreadableOneIsNot() throws {
        let decoder = JSONDecoder()
        let missing = tempFile()
        XCTAssertEqual(try StoredJSON.read([Int].self, at: missing, whenMissing: [], decoder: decoder), [])
        try Data("[1,2]".utf8).write(to: missing)
        XCTAssertEqual(try StoredJSON.read([Int].self, at: missing, whenMissing: [], decoder: decoder), [1, 2])
        let garbled = tempFile()
        try Data("{ not json, or a newer app's format".utf8).write(to: garbled)
        XCTAssertThrowsError(try StoredJSON.read([Int].self, at: garbled, whenMissing: [], decoder: decoder)) {
            XCTAssertEqual($0 as? StoredJSON.ReadError, .unreadable)
        }
        XCTAssertEqual(try String(contentsOf: garbled, encoding: .utf8), "{ not json, or a newer app's format", "the file is left alone")
        let folder = tempFile()
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true) // there, but can't be read as a file
        XCTAssertThrowsError(try StoredJSON.read([Int].self, at: folder, whenMissing: [], decoder: decoder))
    }

    final class UnreadableStorage: OutboxStorage, @unchecked Sendable {
        var saves = 0
        func load() throws -> [OutboxItem] { throw StoredJSON.ReadError.unreadable }
        func save(_ items: [OutboxItem]) throws { saves += 1 }
        func deletePayload(id: String) throws { saves += 1 }
    }

    func testAnOutboxThatCantBeReadSaysSoAndNeverWritesOverTheFile() throws {
        let storage = UnreadableStorage()
        let opened = Outbox.open(storage: storage, clock: clock)
        XCTAssertEqual(opened.problem, OutboxProblem.sentence)
        XCTAssertTrue(opened.outbox.items.isEmpty)
        _ = try? opened.outbox.enqueue(id: newID(), sha256: sha, bytes: 10)
        XCTAssertEqual(storage.saves, 0, "nothing is saved over the unreadable file")
        XCTAssertNil(Outbox.open(storage: InMemoryOutboxStorage(), clock: clock).problem)
    }

    // MARK: notes made for another Mac

    func testNotesMadeForAnotherMacAreHeldNeverSent() throws {
        let o = try box()
        o.activeMac = "https://mac-a.example"
        let a = newID(), b = newID()
        try o.enqueue(id: a, sha256: sha, bytes: 10)
        o.activeMac = "https://mac-b.example" // paired again, with another Mac
        try o.enqueue(id: b, sha256: sha, bytes: 10)
        XCTAssertEqual(o.due().map(\.id), [b], "the note made for Mac A is not sent to Mac B")
        XCTAssertEqual(o.held().map(\.id), [a])
        try o.resumeAfterPairing()
        XCTAssertEqual(o.due().map(\.id), [b])
        try o.adoptHeld(id: a) // "Send to this Mac"
        XCTAssertEqual(Set(o.due().map(\.id)), [a, b])
        XCTAssertTrue(o.held().isEmpty)
        XCTAssertEqual(o.items.first { $0.id == a }?.mac, "https://mac-b.example")
    }

    func testAHeldNoteCanBeDeleted() throws {
        let o = try box()
        o.activeMac = "https://mac-a.example"
        let a = newID()
        try o.enqueue(id: a, sha256: sha, bytes: 10)
        o.activeMac = "https://mac-b.example"
        try o.remove(id: a)
        XCTAssertEqual(storage.deletedPayloads, [a])
        XCTAssertTrue(o.held().isEmpty)
    }

    func testOldNotesBelongToTheMacPairedWhenTheyWereMadeAndUnknownOnesAreHeld() throws {
        let id = newID()
        let old = #"[{"id":"\#(id)","sha256":"\#(sha)","bytes":10,"created":"2027-01-15T08:00:00Z","state":{"queued":{}},"attempts":0,"stale":false}]"#
        let decoder = JSONDecoder()
        decoder.dateDecodingStrategy = .iso8601
        let items = try decoder.decode([OutboxItem].self, from: Data(old.utf8))
        XCTAssertNil(items[0].mac, "a file from before the phone recorded the Mac still reads")
        try storage.save(items)
        let o = try box()
        o.activeMac = "https://mac-b.example"
        XCTAssertEqual(o.held().map(\.id), [id], "no Mac known: held")
        try o.stampLegacy(mac: "https://mac-b.example")
        XCTAssertEqual(o.due().map(\.id), [id], "stamped with the Mac paired when it was made")
        let records = [id: NoteRecord(id: id, target: .line(item: "Commitments/Open.md@603515eb"), intent: .detail, made: clock.now(), seconds: 1)]
        XCTAssertEqual(records.stampingLegacy(mac: "https://mac-b.example")[id]?.mac, "https://mac-b.example")
    }
}
