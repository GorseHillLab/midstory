import XCTest
@testable import MidstoryKit

final class WatchNoteIDsTests: XCTestCase {
    func folder() throws -> URL {
        let d = FileManager.default.temporaryDirectory.appendingPathComponent("watch-ids-\(UUID().uuidString)")
        try FileManager.default.createDirectory(at: d, withIntermediateDirectories: true)
        addTeardownBlock { try? FileManager.default.removeItem(at: d) }
        return d
    }

    func testAMissingFileIsAnEmptyListAndSavesAndReadsBack() throws {
        let ids = WatchNoteIDs(url: try folder().appendingPathComponent("watch-notes.json"))
        XCTAssertEqual(ids.load(), [])
        ids.save(["a", "b"])
        XCTAssertEqual(ids.load(), ["a", "b"])
    }

    func testAnUnreadableFileIsNeverSavedOver() throws {
        let url = try folder().appendingPathComponent("watch-notes.json")
        try Data("not json".utf8).write(to: url)
        let ids = WatchNoteIDs(url: url)
        XCTAssertThrowsError(try ids.loadChecked())
        ids.save(["a"])
        XCTAssertEqual(try String(contentsOf: url), "not json")
    }
}
