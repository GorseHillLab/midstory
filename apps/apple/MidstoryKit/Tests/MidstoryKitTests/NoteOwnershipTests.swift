import XCTest
@testable import MidstoryKit

final class NoteOwnershipTests: XCTestCase {
    let paired = Date(timeIntervalSince1970: 1_800_000_000)

    func testAWatchNoteMadeBeforeThePairingIsNotForTheNewMac() {
        XCTAssertFalse(NoteOwnership.madeForCurrentMac(made: paired.addingTimeInterval(-60), pairedAt: paired))
        XCTAssertTrue(NoteOwnership.madeForCurrentMac(made: paired.addingTimeInterval(60), pairedAt: paired))
        XCTAssertTrue(NoteOwnership.madeForCurrentMac(made: paired, pairedAt: paired))
        XCTAssertTrue(NoteOwnership.madeForCurrentMac(made: paired.addingTimeInterval(-60), pairedAt: nil))
    }

    func testLegacyStampingRunsOnce() {
        XCTAssertTrue(NoteOwnership.shouldStampLegacy(alreadyDone: false))
        XCTAssertFalse(NoteOwnership.shouldStampLegacy(alreadyDone: true))
    }

    func testANoteEnqueuedWithoutAMacIsHeldWhileAMacIsPairedAndNeverStamped() throws {
        let o = try Outbox(storage: InMemoryOutboxStorage())
        o.activeMac = "mac-b"
        let id = VoiceNoteID.make()
        try o.enqueue(id: id, sha256: String(repeating: "a", count: 64), bytes: 10, forActiveMac: false)
        XCTAssertNil(o.items.first?.mac)
        XCTAssertEqual(o.held().map(\.id), [id])
        XCTAssertTrue(o.due().isEmpty)
        // The app does not stamp again once it has run once, so the note stays held until the person sends it.
        XCTAssertFalse(NoteOwnership.shouldStampLegacy(alreadyDone: true))
        XCTAssertEqual(o.held().map(\.id), [id])
    }
}
