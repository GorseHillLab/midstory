import XCTest
import CryptoKit
@testable import MidstoryKit

private func sha(_ data: Data) -> String { SHA256.hash(data: data).map { String(format: "%02x", $0) }.joined() }

private func meta(id: String = VoiceNoteID.make(), data: Data = Data("pretend audio".utf8), kind: VoiceNoteTarget.Kind = .line,
                  ref: String = "Commitments/Open.md@1c908498", intent: VoiceNoteIntent = .detail,
                  made: Date = Date(timeIntervalSince1970: 1_800_000_000)) throws -> VoiceNoteMetadata {
    try VoiceNoteMetadata(id: id, made: made, target: VoiceNoteTarget(kind: kind, reference: ref), intent: intent,
                          body: VoiceNoteBody(type: VoiceNoteBody.audioType, bytes: data.count, sha256: sha(data), seconds: 12.5))
}

// MARK: note ids and the metadata dictionary

final class WatchNoteFormatTests: XCTestCase {
    func testIdsAre26LowercaseBase32CharactersFrom16RandomBytes() {
        var seen = Set<String>()
        for _ in 0..<300 {
            let id = VoiceNoteID.make()
            XCTAssertEqual(id.count, 26)
            XCTAssertNotNil(id.range(of: "^[a-z2-7]{26}$", options: .regularExpression), id)
            XCTAssertTrue(VoiceNoteID.isValid(id))
            seen.insert(id)
        }
        XCTAssertEqual(seen.count, 300)
        // 16 bytes in, 26 characters out: 128 bits is 25.6 characters, so the last one carries 3 bits and 2 spare zero bits.
        XCTAssertEqual(VoiceNoteID.encode([UInt8](repeating: 0, count: 16)), String(repeating: "a", count: 26))
        XCTAssertEqual(VoiceNoteID.encode([UInt8](repeating: 255, count: 16)), String(repeating: "7", count: 25) + "4")
    }

    func testMetadataDictionaryRoundTripsAndIsAPropertyList() throws {
        let m = try meta(intent: .reword)
        let zone = TimeZone(secondsFromGMT: -5 * 3600)!
        let dict = m.watchDictionary(timeZone: zone)
        // `transferFile` only takes a property list: it must survive serialisation, as the system does it.
        let data = try PropertyListSerialization.data(fromPropertyList: dict, format: .binary, options: 0)
        let back = try PropertyListSerialization.propertyList(from: data, format: nil) as! [String: Any]
        let again = try VoiceNoteMetadata(watchDictionary: back)
        XCTAssertEqual(again, m)
        XCTAssertTrue((dict["made"] as? String)?.hasSuffix("-05:00") == true)
        XCTAssertEqual(dict["kind"] as? String, "line")
        XCTAssertEqual(dict["intent"] as? String, "reword")
        // Small: far under what WatchConnectivity allows, and well under the 4 KB header.
        XCTAssertLessThan(data.count, 1024)
    }

    func testDictionaryWithoutSecondsRoundTrips() throws {
        let data = Data("x".utf8)
        let m = try VoiceNoteMetadata(id: VoiceNoteID.make(), made: Date(timeIntervalSince1970: 1_800_000_000),
                                      target: .card(id: "ask-1"), intent: .detail,
                                      body: VoiceNoteBody(type: VoiceNoteBody.audioType, bytes: 1, sha256: sha(data)))
        XCTAssertEqual(try VoiceNoteMetadata(watchDictionary: m.watchDictionary()), m)
    }

    func testBadDictionariesAreRefused() throws {
        let good = try meta().watchDictionary()
        func refuses(_ change: (inout [String: Any]) -> Void, line: UInt = #line) {
            var d = good
            change(&d)
            XCTAssertThrowsError(try VoiceNoteMetadata(watchDictionary: d), line: line)
        }
        refuses { $0["extra"] = "x" }
        refuses { $0["schema"] = "midstory.voice-note/2" }
        refuses { $0["id"] = "short" }
        refuses { $0["bytes"] = "12" }
        refuses { $0["bytes"] = VoiceNoteBody.maxBytes + 1 }
        refuses { $0["sha256"] = String(repeating: "A", count: 64) }
        refuses { $0["seconds"] = 121.0 }
        refuses { $0["kind"] = "ask" }
        refuses { $0["made"] = "yesterday" }
        refuses { $0.removeValue(forKey: "ref") }
        refuses { $0["kind"] = "card"; $0["intent"] = "reword" } // only a line can be reworded
    }
}

// MARK: the watch cannot answer a question

final class WatchHasNoReplyTests: XCTestCase {
    func testTheWatchHasOnlyTwoIntentsAndNoneIsAReply() {
        XCTAssertEqual(WatchIntent.allCases.map(\.rawValue).sorted(), ["detail", "reword"])
        for i in WatchIntent.allCases { XCTAssertFalse(i.rawValue.contains("reply")) }
        XCTAssertEqual(VoiceNoteIntent.detail.rawValue, "detail")
        XCTAssertNil(WatchIntent(rawValue: "draft_reply"))
        XCTAssertNil(WatchIntent(rawValue: "reply"))
        XCTAssertNil(WatchIntent(rawValue: "answer"))
    }

    func testThePhoneRefusesAWatchNoteThatAsksForAReply() throws {
        for word in ["draft_reply", "reply", "answer", "send_reply", "send"] {
            var d = try meta(kind: .question, ref: "ask-1").watchDictionary()
            d["intent"] = word
            XCTAssertThrowsError(try VoiceNoteMetadata(watchDictionary: d), word)
        }
        // A note about a question is a detail note: the Mac turns it into a draft the person sends from the phone.
        let d = try meta(kind: .question, ref: "ask-1").watchDictionary()
        XCTAssertEqual(try VoiceNoteMetadata(watchDictionary: d).intent, .detail)
        // And nothing else can ride along.
        var extra = d
        extra["option"] = "Yes"
        XCTAssertThrowsError(try VoiceNoteMetadata(watchDictionary: extra))
    }

    func testAQuestionOnTheWatchOffersOnlyDetail() {
        let q = WatchItem(kind: .question, reference: "a1", label: "Send the report?", canReword: true)
        XCTAssertFalse(q.canReword)
        XCTAssertFalse(WatchItem(kind: .card, reference: "a2", label: "x", canReword: true).canReword)
        XCTAssertTrue(WatchItem(kind: .line, reference: "Commitments/Open.md@aaaaaaaa", label: "x", canReword: true).canReword)
    }

    func testNoWatchStatusIsAnAction() {
        // Statuses are things the watch reads. None of them is a command that would answer or send something.
        for s in WatchNoteStatus.allCases { XCTAssertFalse(s.rawValue.lowercased().contains("send") && s.rawValue != "waitingForYes") }
        XCTAssertEqual(WatchNoteStatus.waitingForYes.words, "A draft is waiting on your phone")
    }
}

// MARK: the item list

final class WatchContextTests: XCTestCase {
    func testTheListIsCappedAndLabelsAreShort() throws {
        let json = """
        {"schema":"midstory.api.targets/1",
         "asks":[{"id":"q1","title":"Send the report to Example Corp?","kind":"question"},{"id":"c1","title":"Weekly digest","kind":"card"}],
         "lines":[\((0..<40).map { "{\"item\":\"Commitments/Open.md@0000000\($0 % 10)\",\"path\":\"Commitments/Open.md\",\"text\":\"Call Pat Example about item \($0) \(String(repeating: "long ", count: 30))\",\"can_reword\":true}" }.joined(separator: ","))]}
        """
        let targets = try APICodec.decode(TargetsResponse.self, from: Data(json.utf8))
        let ctx = WatchContext(targets: targets)
        XCTAssertEqual(ctx.items.count, 20)
        XCTAssertEqual(ctx.items.map(\.kind).prefix(3), [.question, .card, .line])
        XCTAssertTrue(ctx.items.allSatisfy { $0.label.count <= WatchContext.maxLabel })
        XCTAssertTrue(ctx.items[2].label.hasSuffix("…"))
        XCTAssertEqual(WatchContext(dictionary: ctx.dictionary), ctx)
        _ = try PropertyListSerialization.data(fromPropertyList: ctx.dictionary, format: .binary, options: 0)
    }

    func testAnUnreadableContextIsIgnoredItemByItem() {
        let d: [String: Any] = ["schema": WatchContext.schema, "items": [
            ["kind": "line", "ref": "Notes/a.md@00000000", "label": "ok", "reword": false] as [String: Any],
            ["kind": "weird", "ref": "x", "label": "bad kind"] as [String: Any],
            ["kind": "card", "label": "no ref"] as [String: Any],
        ]]
        XCTAssertEqual(WatchContext(dictionary: d)?.items.map(\.label), ["ok"])
        XCTAssertNil(WatchContext(dictionary: ["schema": "other", "items": []]))
    }
}

// MARK: the watch's outbox

final class WatchOutboxTests: XCTestCase {
    var storage: InMemoryWatchOutboxStorage!
    var clock: FakeClock!
    override func setUp() { storage = InMemoryWatchOutboxStorage(); clock = FakeClock() }
    func box() throws -> WatchOutbox { try WatchOutbox(storage: storage, clock: clock) }

    final class Spy: FileTransferring {
        var sent: [(String, [String: Any])] = []
        func transfer(file: URL, metadata: [String: Any], id: String) { sent.append((id, metadata)) }
    }

    func testACopyIsDeletedOnlyAfterTheTransferSucceeds() throws {
        let o = try box()
        let m = try meta()
        try o.add(m)
        let spy = Spy()
        XCTAssertEqual(try o.sendPending(via: spy, audio: { URL(fileURLWithPath: "/tmp/\($0).m4a") }), 1)
        XCTAssertEqual(o.entries[0].transfer, .transferring)
        XCTAssertEqual(storage.deletedAudio, [], "handing it to the system deletes nothing")
        // A failed transfer keeps the copy and queues it again.
        try o.transferFinished(id: m.id, error: "phone not reachable")
        XCTAssertEqual(o.entries[0].transfer, .pending)
        XCTAssertEqual(o.entries[0].attempts, 1)
        XCTAssertEqual(storage.deletedAudio, [])
        XCTAssertEqual(o.entries[0].shownStatus, .onWatch)
        XCTAssertEqual(try o.sendPending(via: spy, audio: { URL(fileURLWithPath: "/tmp/\($0).m4a") }), 1)
        try o.transferFinished(id: m.id, error: nil)
        XCTAssertEqual(storage.deletedAudio, [m.id])
        XCTAssertEqual(o.entries[0].transfer, .sent)
        XCTAssertEqual(o.entries[0].status, .onPhone)
        // The dictionary handed over is the note's own metadata.
        XCTAssertEqual(try VoiceNoteMetadata(watchDictionary: spy.sent[0].1), m)
    }

    func testOldAndManyNotesAreKeptAndShownNotDropped() throws {
        let o = try box()
        for _ in 0..<55 { try o.add(try meta()) }
        XCTAssertTrue(o.isOverLimit)
        XCTAssertEqual(o.entries.count, 55)
        clock.advance(8 * 24 * 3600)
        try o.refreshStale()
        XCTAssertEqual(o.entries.count, 55)
        XCTAssertTrue(o.entries.allSatisfy { $0.shownStatus == .notDelivered })
        XCTAssertEqual(storage.deletedAudio, [])
        // Reloading (a relaunch) keeps them too.
        let again = try box()
        XCTAssertEqual(again.entries.count, 55)
        XCTAssertEqual(WatchNoteStatus.notDelivered.words, "Not delivered")
        // Only the person removes one, and its audio goes with it.
        let id = again.entries[0].id
        try again.remove(id: id)
        XCTAssertEqual(storage.deletedAudio, [id])
        XCTAssertEqual(again.entries.count, 54)
    }

    func testAddIsIdempotentAndStatusOnlyMovesForward() throws {
        let o = try box()
        let m = try meta()
        try o.add(m); try o.add(m)
        XCTAssertEqual(o.entries.count, 1)
        try o.apply(WatchStatusUpdate(id: m.id, status: .added))
        try o.apply(WatchStatusUpdate(id: m.id, status: .onPhone)) // arrives late
        XCTAssertEqual(o.entries[0].status, .added)
        XCTAssertEqual(storage.deletedAudio, [], "a status from the phone deletes nothing: only the transfer's success does")
        try o.transferFinished(id: m.id, error: nil)
        XCTAssertEqual(storage.deletedAudio, [m.id])
        XCTAssertEqual(o.entries[0].status, .added)
        // A status for a note this watch doesn't know is ignored.
        try o.apply(WatchStatusUpdate(id: VoiceNoteID.make(), status: .held))
        XCTAssertEqual(o.entries.count, 1)
    }

    func testRelaunchPutsLostTransfersBackAndKeepsLiveOnes() throws {
        let o = try box()
        let a = try meta(), b = try meta()
        try o.add(a); try o.add(b)
        _ = try o.sendPending(via: Spy(), audio: { URL(fileURLWithPath: "/tmp/\($0)") })
        try o.reconcile(outstandingIDs: [a.id])
        XCTAssertEqual(o.entries.first { $0.id == a.id }?.transfer, .transferring)
        XCTAssertEqual(o.entries.first { $0.id == b.id }?.transfer, .pending)
    }

    func testStatusUpdateAndCountdownBasics() throws {
        let u = WatchStatusUpdate(id: VoiceNoteID.make(), status: .waitingForYes)
        XCTAssertEqual(WatchStatusUpdate(dictionary: u.dictionary), u)
        XCTAssertNil(WatchStatusUpdate(dictionary: ["schema": WatchStatusUpdate.schema, "id": "bad", "state": "added"]))
        XCTAssertEqual(WatchNoteStatus.from(outbox: .delivered, server: nil), .onMac)
        XCTAssertEqual(WatchNoteStatus.from(outbox: .waitingForMac, server: nil), .waitingForMac)
        XCTAssertEqual(WatchNoteStatus.from(outbox: .delivered, server: "added"), .added)
        XCTAssertEqual(WatchNoteStatus.from(outbox: .delivered, server: "held"), .held)
        XCTAssertEqual(WatchNoteStatus.from(outbox: .delivered, server: "draft_reply"), .waitingForYes)
        XCTAssertEqual(WatchNoteStatus.from(outbox: .queued, server: nil), .onPhone)
        let c = RecordingCountdown()
        XCTAssertEqual(c.text(elapsed: 0), "2:00")
        XCTAssertEqual(c.text(elapsed: 61), "0:59")
        XCTAssertFalse(c.isDone(elapsed: 119.9))
        XCTAssertTrue(c.isDone(elapsed: 120))
        XCTAssertEqual(c.remaining(elapsed: 500), 0)
    }
}

// MARK: the phone receives a file

/// Real files in a temporary folder, and a log of what was done in what order.
final class LoggingOps: InboxFileOps, @unchecked Sendable {
    let real = LocalInboxFileOps()
    private let lock = NSLock()
    private var log: [String] = []
    var events: [String] { lock.lock(); defer { lock.unlock() }; return log }
    func note(_ s: String) { lock.lock(); log.append(s); lock.unlock() }
    func createFolder(_ url: URL) throws { try real.createFolder(url) }
    func move(_ from: URL, to: URL) throws { note("move"); try real.move(from, to: to) }
    func write(_ data: Data, to url: URL) throws { note("write"); try real.write(data, to: url) }
    func read(_ url: URL) throws -> Data { try real.read(url) }
    func remove(_ url: URL) { note("remove"); real.remove(url) }
    func exists(_ url: URL) -> Bool { real.exists(url) }
    func size(_ url: URL) -> Int? { real.size(url) }
    func list(_ folder: URL) -> [URL] { real.list(folder) }
}

/// Counts what was read, and can be told to fail a kind of write.
final class ReadSpyOps: InboxFileOps, @unchecked Sendable {
    let real = LocalInboxFileOps()
    private let lock = NSLock()
    private(set) var reads: [String] = []
    var failWrites = false
    var failFirstMove = false
    func createFolder(_ url: URL) throws { try real.createFolder(url) }
    func move(_ from: URL, to: URL) throws {
        if failFirstMove && !to.path.contains("refused") { failFirstMove = false; throw CocoaError(.fileWriteOutOfSpace) }
        try real.move(from, to: to)
    }
    func write(_ data: Data, to url: URL) throws {
        if failWrites && !url.path.contains("refused") { throw CocoaError(.fileWriteOutOfSpace) }
        try real.write(data, to: url)
    }
    func read(_ url: URL) throws -> Data { lock.lock(); reads.append(url.lastPathComponent); lock.unlock(); return try real.read(url) }
    func remove(_ url: URL) { real.remove(url) }
    func exists(_ url: URL) -> Bool { real.exists(url) }
    func size(_ url: URL) -> Int? { real.size(url) }
    func list(_ folder: URL) -> [URL] { real.list(folder) }
}

/// The phone's real outbox in memory, with the same moves the app makes: staged file to the audio folder, then `enqueue`.
final class OutboxSink: WatchNoteSink {
    let outbox: Outbox
    let audioFolder: URL
    var records: [String: NoteRecord] = [:]
    var failNext = false
    init(outbox: Outbox, audioFolder: URL) { self.outbox = outbox; self.audioFolder = audioFolder }
    func accept(_ m: VoiceNoteMetadata, stagedFile: URL) throws {
        if failNext { failNext = false; throw CocoaError(.fileWriteOutOfSpace) }
        if outbox.items.contains(where: { $0.id == m.id }) {
            guard outbox.items.first(where: { $0.id == m.id })?.sha256 == m.body.sha256 else { throw OutboxError.conflict }
            try? FileManager.default.removeItem(at: stagedFile)
            return
        }
        try FileManager.default.createDirectory(at: audioFolder, withIntermediateDirectories: true)
        try FileManager.default.moveItem(at: stagedFile, to: audioFolder.appendingPathComponent(m.id + ".m4a"))
        try outbox.enqueue(id: m.id, sha256: m.body.sha256, bytes: m.body.bytes, seconds: m.body.seconds)
        records[m.id] = NoteRecord(id: m.id, target: m.target, intent: m.intent, made: m.made, seconds: m.body.seconds)
    }
}

final class WatchInboxTests: XCTestCase {
    var root: URL!
    var ops: LoggingOps!
    var inbox: WatchInbox!
    var sink: OutboxSink!

    override func setUpWithError() throws {
        root = FileManager.default.temporaryDirectory.appendingPathComponent("midstory-watch-test-\(UUID().uuidString)", isDirectory: true)
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)
        ops = LoggingOps()
        inbox = WatchInbox(folder: root.appendingPathComponent("inbox"), files: ops)
        sink = OutboxSink(outbox: try Outbox(storage: InMemoryOutboxStorage()), audioFolder: root.appendingPathComponent("audio"))
    }
    override func tearDown() { try? FileManager.default.removeItem(at: root) }

    /// A file as WatchConnectivity hands it over: in a folder the system will clean up after the delegate returns.
    func delivered(_ data: Data, as name: String = "incoming.m4a") throws -> URL {
        let dir = root.appendingPathComponent("system-\(UUID().uuidString)")
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        let url = dir.appendingPathComponent(name)
        try data.write(to: url)
        return url
    }

    func testTheFileIsMovedBeforeReceiveReturnsThenQueued() throws {
        let data = Data(repeating: 7, count: 4000)
        let m = try meta(id: VoiceNoteID.make(), data: data)
        let file = try delivered(data)
        let result = inbox.stage(file: file, metadata: m.watchDictionary())
        // What the system does after the delegate method returns: it deletes the file it handed over.
        try? FileManager.default.removeItem(at: file.deletingLastPathComponent())
        XCTAssertEqual(result, .staged(id: m.id))
        XCTAssertEqual(ops.events.first, "move", "the move is the first thing that happens")
        XCTAssertTrue(FileManager.default.fileExists(atPath: inbox.folder.appendingPathComponent(m.id + ".m4a").path))
        XCTAssertTrue(sink.outbox.items.isEmpty, "nothing is queued until the drain")
        XCTAssertEqual(inbox.stagedIDs(), [m.id])

        let report = inbox.drain(into: sink)
        XCTAssertEqual(report.queued, [m.id])
        XCTAssertEqual(sink.outbox.items.map(\.id), [m.id])
        XCTAssertEqual(sink.outbox.items[0].state, .queued)
        XCTAssertEqual(sink.outbox.due().map(\.id), [m.id], "the existing upload path picks it up")
        XCTAssertEqual(try Data(contentsOf: root.appendingPathComponent("audio/\(m.id).m4a")), data)
        XCTAssertTrue(inbox.stagedIDs().isEmpty)
        XCTAssertEqual(sink.records[m.id]?.target, m.target)
    }

    func testAStagedNoteSurvivesTheAppDyingBeforeTheDrain() throws {
        let data = Data(repeating: 1, count: 100)
        let m = try meta(data: data)
        inbox.stage(file: try delivered(data), metadata: m.watchDictionary())
        let fresh = WatchInbox(folder: inbox.folder) // a new process
        XCTAssertEqual(fresh.drain(into: sink).queued, [m.id])
    }

    func testAStaleListStillSendsTheNote() throws {
        // The phone's list of targets doesn't contain this line any more (ticked or changed). The intake never asks: the note goes up
        // with its target as the watch recorded it, and the Mac holds it if the item changed.
        let data = Data("words about a line that has since changed".utf8)
        let m = try meta(data: data, ref: "Commitments/Open.md@deadbeef")
        let targetsNow = WatchContext(items: [WatchItem(kind: .line, reference: "Commitments/Open.md@11111111", label: "A different line")])
        XCTAssertFalse(targetsNow.items.contains { $0.reference == m.target.reference })
        inbox.stage(file: try delivered(data), metadata: m.watchDictionary())
        XCTAssertEqual(inbox.drain(into: sink).queued, [m.id])
        let item = sink.outbox.items[0]
        // And the request that goes to the Mac carries the old target unchanged.
        let sent = try VoiceNoteMetadata(id: item.id, made: m.made, target: sink.records[item.id]!.target, intent: sink.records[item.id]!.intent,
                                         body: VoiceNoteBody(type: VoiceNoteBody.audioType, bytes: item.bytes, sha256: item.sha256, seconds: 12.5))
        let request = try UploadRequest.make(base: URL(string: "https://mac-example.tail0000.ts.net")!, token: "tok", metadata: sent)
        let header = try XCTUnwrap(request.headers[voiceNoteMetadataHeader])
        XCTAssertEqual(try VoiceNoteMetadata.decode(headerValue: header).target.reference, "Commitments/Open.md@deadbeef")
        XCTAssertEqual(request.method, "PUT")
    }

    func testTheSameNoteTwiceIsOneNote() throws {
        let data = Data(repeating: 3, count: 500)
        let m = try meta(data: data)
        inbox.stage(file: try delivered(data), metadata: m.watchDictionary())
        inbox.drain(into: sink)
        inbox.stage(file: try delivered(data), metadata: m.watchDictionary())
        let report = inbox.drain(into: sink)
        XCTAssertEqual(report.queued, [m.id])
        XCTAssertEqual(sink.outbox.items.count, 1)
        XCTAssertTrue(inbox.stagedIDs().isEmpty)
    }

    func testTheSameIdWithDifferentBytesIsRefusedAndKept() throws {
        let a = Data(repeating: 3, count: 500), b = Data(repeating: 4, count: 500)
        let id = VoiceNoteID.make()
        inbox.stage(file: try delivered(a), metadata: try meta(id: id, data: a).watchDictionary())
        inbox.drain(into: sink)
        inbox.stage(file: try delivered(b), metadata: try meta(id: id, data: b).watchDictionary())
        let report = inbox.drain(into: sink)
        XCTAssertEqual(report.refused, [id])
        XCTAssertEqual(sink.outbox.items.count, 1)
        XCTAssertTrue(FileManager.default.fileExists(atPath: inbox.folder.appendingPathComponent("refused/\(id).m4a").path), "kept, not deleted")
    }

    func testBytesThatDontMatchTheMetadataAreNeverQueued() throws {
        let m = try meta(data: Data(repeating: 9, count: 300))
        inbox.stage(file: try delivered(Data(repeating: 8, count: 300)), metadata: m.watchDictionary())
        XCTAssertEqual(inbox.drain(into: sink).refused, [m.id])
        XCTAssertTrue(sink.outbox.items.isEmpty)
    }

    func testBadMetadataIsRefusedAtOnce() throws {
        var d = try meta().watchDictionary()
        d["intent"] = "draft_reply"
        if case .refused = inbox.stage(file: try delivered(Data("x".utf8)), metadata: d) {} else { XCTFail("should refuse") }
        XCTAssertTrue(inbox.stagedIDs().isEmpty)
    }

    // MARK: a refused or unmovable file is kept, with its raw metadata

    func refusedFiles() -> [String] {
        ((try? FileManager.default.contentsOfDirectory(atPath: inbox.folder.appendingPathComponent("refused").path)) ?? []).sorted()
    }

    func testARefusedNoteIsMovedToRefusedWithItsRawMetadataBeforeReturning() throws {
        // A newer watch build adds a key the phone doesn't know: refused as "unknown field".
        let data = Data(repeating: 6, count: 300)
        let m = try meta(data: data)
        var d = try m.watchDictionary()
        d["newer_key"] = "from a newer watch build"
        let file = try delivered(data, as: "../../not-the-id.m4a".replacingOccurrences(of: "/", with: "_"))
        guard case .refused = inbox.stage(file: file, metadata: d) else { return XCTFail("should refuse") }
        XCTAssertFalse(FileManager.default.fileExists(atPath: file.path), "moved, not left for the system to delete")
        XCTAssertEqual(refusedFiles(), ["\(m.id).json", "\(m.id).m4a"], "named from the checked id, never the watch's file name")
        XCTAssertEqual(try Data(contentsOf: inbox.folder.appendingPathComponent("refused/\(m.id).m4a")), data)
        let raw = try JSONSerialization.jsonObject(with: Data(contentsOf: inbox.folder.appendingPathComponent("refused/\(m.id).json"))) as? [String: Any]
        XCTAssertEqual(raw?["newer_key"] as? String, "from a newer watch build")
        XCTAssertEqual(inbox.refusedNotes(), [m.id])
        XCTAssertTrue(inbox.stagedIDs().isEmpty)
        inbox.deleteRefused(m.id)
        XCTAssertTrue(inbox.refusedNotes().isEmpty)
    }

    func testMetadataWithNoUsableIdStillKeepsTheFileUnderAFreshName() throws {
        let data = Data(repeating: 2, count: 50)
        let file = try delivered(data, as: "weird name.m4a")
        guard case .refused = inbox.stage(file: file, metadata: ["id": "../../etc/passwd", "when": Date()]) else { return XCTFail() }
        let names = inbox.refusedNotes()
        XCTAssertEqual(names.count, 1)
        XCTAssertTrue(VoiceNoteID.isValid(names[0]), "a fresh id, never the watch's text")
        XCTAssertFalse(FileManager.default.fileExists(atPath: file.path))
    }

    func testANoteThatCantBeStagedIsKeptInRefusedToo() throws {
        let spy = ReadSpyOps()
        let inbox = WatchInbox(folder: root.appendingPathComponent("inbox2"), files: spy)
        let data = Data(repeating: 4, count: 120)
        let m = try meta(data: data)
        spy.failFirstMove = true // the move into the inbox fails (out of space, say)
        let file = try delivered(data)
        guard case .failed = inbox.stage(file: file, metadata: m.watchDictionary()) else { return XCTFail("should fail") }
        XCTAssertEqual(inbox.refusedNotes(), [m.id])
        // And when the move works but writing the metadata beside it fails after the audio has moved:
        spy.failWrites = true
        let other = try meta(data: data)
        guard case .failed = inbox.stage(file: try delivered(data), metadata: other.watchDictionary()) else { return XCTFail("should fail") }
        XCTAssertEqual(inbox.refusedNotes(), [m.id, other.id].sorted())
        XCTAssertFalse(FileManager.default.fileExists(atPath: inbox.folder.appendingPathComponent(other.id + ".m4a").path))
    }

    // MARK: size before reading

    func testAFileBiggerThanItsMetadataSaysIsRefusedWithoutReadingIt() throws {
        let spy = ReadSpyOps()
        let inbox = WatchInbox(folder: root.appendingPathComponent("inbox3"), files: spy)
        let small = Data(repeating: 1, count: 1000)
        let m = try meta(data: small) // the metadata says 1,000 bytes
        let big = Data(count: VoiceNoteBody.maxBytes + 1024) // the file is over the 4 MB limit
        inbox.stage(file: try delivered(big), metadata: m.watchDictionary())
        let report = inbox.drain(into: sink)
        XCTAssertEqual(report.refused, [m.id])
        XCTAssertFalse(spy.reads.contains(m.id + ".m4a"), "the audio was never read")
        XCTAssertTrue(sink.outbox.items.isEmpty)
    }

    func testANoteThatMatchesItsMetadataIsStillReadAndQueued() throws {
        let spy = ReadSpyOps()
        let inbox = WatchInbox(folder: root.appendingPathComponent("inbox4"), files: spy)
        let data = Data(repeating: 3, count: 700)
        let m = try meta(data: data)
        inbox.stage(file: try delivered(data), metadata: m.watchDictionary())
        XCTAssertEqual(inbox.drain(into: sink).queued, [m.id])
    }

    func testANoteStaysStagedIfTheOutboxCantTakeItYet() throws {
        let data = Data(repeating: 5, count: 200)
        let m = try meta(data: data)
        inbox.stage(file: try delivered(data), metadata: m.watchDictionary())
        sink.failNext = true
        XCTAssertEqual(inbox.drain(into: sink).waiting, [m.id])
        XCTAssertEqual(inbox.stagedIDs(), [m.id])
        XCTAssertEqual(inbox.drain(into: sink).queued, [m.id])
    }

    func testAnUnpairedPhoneSendsTheWatchAnEmptyList() throws {
        let json = "{\"schema\":\"midstory.api.targets/1\",\"asks\":[],\"lines\":[{\"item\":\"Notes/a.md@00ff00ff\",\"path\":\"Notes/a.md\",\"text\":\"Call Pat\",\"can_reword\":false}]}"
        let targets = try APICodec.decode(TargetsResponse.self, from: Data(json.utf8))
        let paired = try XCTUnwrap(WatchContext.forPhone(paired: true, targets: targets))
        XCTAssertFalse(paired.items.isEmpty)
        let empty = try XCTUnwrap(WatchContext.forPhone(paired: false, targets: targets), "after Forget this Mac")
        XCTAssertTrue(empty.items.isEmpty)
        XCTAssertEqual(WatchContext(dictionary: empty.dictionary), empty, "it travels as an ordinary context")
        XCTAssertNotNil(WatchContext.forPhone(paired: false, targets: nil), "even before any list was loaded")
        XCTAssertNil(WatchContext.forPhone(paired: true, targets: nil), "paired, nothing loaded yet: nothing to send")
    }

    func testAWatchOutboxThatCantBeReadSaysSoAndNeverWritesOverTheFile() {
        final class Unreadable: WatchOutboxStorage, @unchecked Sendable {
            var writes = 0
            func load() throws -> [WatchOutboxEntry] { throw StoredJSON.ReadError.unreadable }
            func save(_ entries: [WatchOutboxEntry]) throws { writes += 1 }
            func deleteAudio(id: String) throws { writes += 1 }
        }
        let storage = Unreadable()
        let opened = WatchOutbox.open(storage: storage)
        XCTAssertEqual(opened.problem, OutboxProblem.sentence)
        try? opened.outbox.refreshStale()
        XCTAssertEqual(storage.writes, 0)
        XCTAssertNil(WatchOutbox.open(storage: InMemoryWatchOutboxStorage()).problem)
    }
}
